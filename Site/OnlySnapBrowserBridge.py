"""One-use, loopback browser-extension handoff; no credentials in public status."""
from __future__ import annotations

import copy
import secrets
import threading
import time

try:
    from . import OnlySnapServices as services
except ImportError:
    import OnlySnapServices as services


# The public manifest key makes the unpacked extension ID stable on Chrome/Edge.
EXTENSION_ID = "pgpglopdgbpcnebdoglpbdddknaepiam"
EXTENSION_ORIGIN = "chrome-extension://" + EXTENSION_ID
ACTIVE_STATUSES = {"pending", "waiting", "saving"}
ERROR_MESSAGES = {
    "cancelled": "Browser connection cancelled.",
    "tab_closed": "The sign-in tab was closed. Click Connect to try again.",
    "timeout": "No complete session was received. Sign in to the site and try again.",
    "permission_denied": "The browser helper was not allowed to connect to this local app.",
    "browser_error": "The browser could not open the sign-in tab. Try again.",
    "bridge_unavailable": "The local app stopped responding. Open OnlySnap and try again.",
}


class BridgeError(Exception):
    def __init__(self, message, status=400, code="browser_bridge_error"):
        super().__init__(message)
        self.status = status
        self.code = code


class BrowserBridge:
    """An explicit dashboard request authorizes exactly one credential save.

    The dashboard receives only a short-lived ticket. A private random pairing
    token is supplied by the extension and remains outside page JavaScript.
    The handler must retain its normal loopback Host validation on these routes.
    """

    def __init__(self, save_auth=None, timeout=180, clock=time.time):
        self._save_auth = save_auth or (lambda platform, headers: services.save_auth(platform, headers, method="auto"))
        self._timeout = timeout
        self._clock = clock
        self._lock = threading.RLock()
        self._attempt = None

    @staticmethod
    def validate_origin(origin):
        if not isinstance(origin, str) or origin != EXTENSION_ORIGIN:
            raise BridgeError("This endpoint accepts only the OnlySnap browser helper.", 403, "invalid_extension_origin")

    def _expire(self):
        if self._attempt and self._attempt["status"] in {"pending", "waiting"} and self._clock() >= self._attempt["expiresAt"]:
            self._attempt.update(status="error", errorCode="timeout", message=ERROR_MESSAGES["timeout"])

    def _public(self):
        if not self._attempt:
            return {"status": "idle", "requestId": None, "platform": None, "message": "", "expiresAt": None, "errorCode": None}
        return copy.deepcopy({key: self._attempt.get(key) for key in ("status", "requestId", "platform", "message", "expiresAt", "errorCode")})

    def snapshot(self):
        with self._lock:
            self._expire()
            return self._public()

    def begin(self, platform):
        if not isinstance(platform, str) or platform not in {"onlyfans", "patreon"}:
            raise BridgeError("Choose OnlyFans or Patreon.")
        with self._lock:
            self._expire()
            if self._attempt and self._attempt["status"] in ACTIVE_STATUSES:
                raise BridgeError("Finish or cancel the current browser connection first.", 409, "browser_busy")
            self._attempt = {
                "requestId": secrets.token_urlsafe(16), "ticket": secrets.token_urlsafe(32),
                "pairing": None, "platform": platform, "status": "pending",
                "message": "Opening the site in your current browser…", "errorCode": None,
                "expiresAt": self._clock() + self._timeout,
            }
            return {**self._public(), "ticket": self._attempt["ticket"]}

    def cancel(self, request_id=None):
        with self._lock:
            self._expire()
            if self._attempt and request_id is not None and request_id != self._attempt["requestId"]:
                raise BridgeError("This browser connection has already ended.", 409, "stale_browser_request")
            if self._attempt and self._attempt["status"] == "saving":
                raise BridgeError("The session is being saved. Wait a moment.", 409, "browser_busy")
            if self._attempt and self._attempt["status"] in ACTIVE_STATUSES:
                self._attempt.update(status="cancelled", errorCode="cancelled", message=ERROR_MESSAGES["cancelled"])
            return self._public()

    def _authenticated(self, body, claimed=True):
        if not isinstance(body, dict):
            raise BridgeError("A browser request object is required.")
        ticket, pairing = body.get("ticket"), body.get("pairing")
        if not isinstance(ticket, str) or not ticket.isascii() or len(ticket) > 128 or not self._attempt or not secrets.compare_digest(ticket, self._attempt["ticket"]):
            raise BridgeError("This browser connection is unavailable or has expired.", 403, "invalid_browser_ticket")
        if not isinstance(pairing, str) or not 32 <= len(pairing) <= 128 or not all(character.isascii() and (character.isalnum() or character in "-_") for character in pairing):
            raise BridgeError("Invalid browser pairing.", 403, "invalid_browser_pairing")
        if claimed and (not self._attempt["pairing"] or not secrets.compare_digest(pairing, self._attempt["pairing"])):
            raise BridgeError("This request belongs to a different browser connection.", 403, "invalid_browser_pairing")
        return self._attempt

    def handle(self, action, body, origin):
        self.validate_origin(origin)
        if action not in {"claim", "status", "complete", "fail"}:
            raise BridgeError("Unknown browser helper action.", 404, "not_found")
        with self._lock:
            self._expire()
            attempt = self._authenticated(body, claimed=action != "claim")
            if action == "claim":
                if attempt["status"] != "pending":
                    raise BridgeError("This browser ticket has already been used or expired.", 409, "browser_ticket_used")
                attempt.update(pairing=body["pairing"], status="waiting", message="Waiting for your signed-in session. Complete any sign-in in the new tab.")
                return self._public()
            if action == "status":
                return self._public()
            if attempt["status"] != "waiting":
                raise BridgeError("This browser connection has already ended.", 409, "browser_ticket_used")
            if action == "fail":
                code = body.get("errorCode")
                if code not in ERROR_MESSAGES:
                    code = "browser_error"
                attempt.update(status="cancelled" if code == "cancelled" else "error", errorCode=code, message=ERROR_MESSAGES[code])
                return self._public()
            headers = body.get("headers")
            if not isinstance(headers, dict) or len(headers) > 24 or any(not isinstance(key, str) or not isinstance(value, str) for key, value in headers.items()) or sum(len(key) + len(value) for key, value in headers.items()) > 65536:
                raise BridgeError("The browser sent invalid session headers.", 400, "invalid_browser_headers")
            attempt.update(status="saving", message="Saving your browser session…")
            # AppState can take its own lock here; do not nest it under ours.
            platform = attempt["platform"]
        try:
            self._save_auth(platform, headers)
        except Exception:
            with self._lock:
                attempt.update(status="error", errorCode="invalid_browser_headers", message="A complete session could not be saved. Sign in and retry, or paste the request headers manually.")
            raise BridgeError("A complete browser session could not be saved.", 400, "invalid_browser_headers") from None
        with self._lock:
            attempt.update(status="complete", message="Session saved from your current browser.", errorCode=None)
            return {**self._public(), "saved": True}
