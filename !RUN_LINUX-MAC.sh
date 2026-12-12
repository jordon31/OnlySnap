#!/usr/bin/env bash
# Linux/macOS retain the terminal workflow, including on SSH without a clipboard.
set -u
unset CDPATH
SCRIPT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || exit 1
cd "$SCRIPT_DIR" || exit 1
export ONLYSNAP_AUTH_MODE=manual

VENV="$SCRIPT_DIR/.venv"
VENV_PYTHON="$VENV/bin/python"

usable_venv() {
    [ -x "$VENV_PYTHON" ] && "$VENV_PYTHON" -c \
        'import sys; sys.exit(not (sys.version_info >= (3, 10) and sys.prefix != sys.base_prefix))' 2>/dev/null
}

if usable_venv; then
    ONLYSNAP_PYTHON="$VENV_PYTHON"
elif python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    ONLYSNAP_PYTHON=python3
    if [ -e "$VENV" ] || [ -L "$VENV" ]; then
        printf 'Cannot use %s with Python 3.10+. Falling back to python3 for launch.\n' "$VENV" >&2
    fi
else
    printf '%s\n' 'OnlySnap needs Python 3.10 or newer. Install python3 with venv support, then try again.' >&2
    exit 1
fi

# Registered commands come back through this launcher so they also pick up
# an environment created after registration. OnlySnap.py selects the UI.
if [ "$#" -gt 0 ]; then
    case "$1" in
        --run-onlyfans|--run-patreon)
            platform=OnlyFans
            [ "$1" = --run-patreon ] && platform=Patreon
            shift
            if [ "$#" -eq 1 ] && [ "$1" = --version ]; then
                exec "$ONLYSNAP_PYTHON" "$SCRIPT_DIR/OnlySnap.py" --version
            fi
            cd "$SCRIPT_DIR/Site" || exit 1
            exec "$ONLYSNAP_PYTHON" "$SCRIPT_DIR/Site/$platform.py" "$@"
            ;;
        --run-onlysnap) shift ;;
    esac
    exec "$ONLYSNAP_PYTHON" "$SCRIPT_DIR/OnlySnap.py" "$@"
fi

pause_menu() {
    read -r -p "Press Enter to return to the menu..." _response || return
}

run_onlysnap() {
    "$ONLYSNAP_PYTHON" "$SCRIPT_DIR/OnlySnap.py" --cli
    pause_menu
}

install_requirements() {
    if [ ! -e "$VENV" ] && [ ! -L "$VENV" ]; then
        printf 'Creating the project environment in %s\n' "$VENV"
        if ! python3 -m venv "$VENV"; then
            printf '%s\n' 'Could not create .venv. Check project write access and Python venv support (python3-venv on Debian/Ubuntu).' >&2
            return 1
        fi
    fi
    if ! usable_venv; then
        printf 'Unusable environment at %s. Move it aside and retry option 2.\n' "$VENV" >&2
        return 1
    fi
    ONLYSNAP_PYTHON="$VENV_PYTHON"
    if ! "$VENV_PYTHON" -m pip --version; then
        printf '%s\n' 'Missing pip in .venv. Check Python venv support, move the incomplete .venv aside and retry option 2.' >&2
        return 1
    fi
    printf 'Installing requirements with %s\n' "$VENV_PYTHON"
    if ! PIP_REQUIRE_VIRTUALENV=1 "$VENV_PYTHON" -m pip install -r "$SCRIPT_DIR/Site/requirements.txt"; then
        printf '%s\n' 'Installation failed. Review the pip error above.' >&2
        return 1
    fi
    printf '%s\n' 'Requirements are ready. You can run OnlySnap now.'
}

install_drm_tools() {
    printf '\n%s\n' 'Checking FFmpeg, mp4decrypt and N_m3u8DL-RE...'
    "$ONLYSNAP_PYTHON" "$SCRIPT_DIR/Site/OnlySnapServices.py" --install-tools
    pause_menu
}

write_command() {
    local dest="$1" command_name="$2" tmp
    [ ! -d "$dest" ] || return 1
    tmp="$(mktemp "$dest.XXXXXX")" || return 1
    if printf '#!/usr/bin/env bash\nexec bash %q --run-%s "$@"\n' \
            "$SCRIPT_DIR/!RUN_LINUX-MAC.sh" "$command_name" > "$tmp" &&
            chmod 700 "$tmp" && mv -f "$tmp" "$dest"; then
        return 0
    fi
    rm -f "$tmp"
    return 1
}

add_to_path() {
    if [ -z "${HOME:-}" ]; then
        printf '%s\n' 'Set HOME before registering commands.' >&2
        return 1
    fi
    local onlysnap_bin="$HOME/.onlysnap/bin"
    local onlysnap_rc onlysnap_shell="${SHELL:-bash}" onlysnap_path_line command_name profile
    mkdir -p "$onlysnap_bin" || return 1
    for command_name in onlysnap onlyfans patreon; do
        if ! write_command "$onlysnap_bin/$command_name" "$command_name"; then
            printf 'Could not install %s/%s.\n' "$onlysnap_bin" "$command_name" >&2
            return 1
        fi
    done

    onlysnap_path_line='export PATH="$HOME/.onlysnap/bin:$PATH"'
    case "${onlysnap_shell##*/}" in
        zsh) onlysnap_rc="${ZDOTDIR:-$HOME}/.zshrc" ;;
        fish)
            onlysnap_rc="${XDG_CONFIG_HOME:-$HOME/.config}/fish/config.fish"
            onlysnap_path_line='fish_add_path "$HOME/.onlysnap/bin"'
            ;;
        bash)
            onlysnap_rc="$HOME/.bashrc"
            if [[ "$OSTYPE" == darwin* ]]; then
                onlysnap_rc="$HOME/.bash_profile"
                for profile in .bash_profile .bash_login .profile; do
                    if [ -f "$HOME/$profile" ]; then onlysnap_rc="$HOME/$profile"; break; fi
                done
            fi
            ;;
        *) onlysnap_rc="$HOME/.profile" ;;
    esac
    mkdir -p "$(dirname "$onlysnap_rc")" || return 1
    if [ -e "$onlysnap_rc" ] && [ ! -f "$onlysnap_rc" ]; then
        printf 'Cannot update %s. Expected a regular file.\n' "$onlysnap_rc" >&2
        return 1
    fi
    local path_status=1
    if [ -f "$onlysnap_rc" ]; then
        grep -Fxq "$onlysnap_path_line" "$onlysnap_rc"
        path_status=$?
        [ "$path_status" -le 1 ] || return 1
    fi
    if [ "$path_status" = 1 ]; then
        printf '\n# OnlySnap commands\n%s\n' "$onlysnap_path_line" >> "$onlysnap_rc" || return 1
    fi
    export PATH="$onlysnap_bin:$PATH"
    printf '\n%s\n' 'Commands created: onlysnap, onlyfans, patreon.'
    printf '%s\n' 'Open a new terminal to use them. Run this option again if you move OnlySnap.'
}

while true; do
    printf '\n%s\n' '=========================================='
    printf '%s\n' '       ONLYSNAP / TERMINAL'
    printf '%s\n' '=========================================='
    printf '%s\n' '1) Run OnlySnap'
    printf '%s\n' '2) Install requirements'
    printf '%s\n' '3) Check and install missing media tools'
    printf '%s\n' '4) Add terminal commands to PATH'
    printf '%s\n' '0) Exit'
    if ! read -r -p 'Select an option: ' choice; then
        exit 0
    fi
    case "$choice" in
        1) run_onlysnap ;;
        2) install_requirements; pause_menu ;;
        3) install_drm_tools ;;
        4) add_to_path; pause_menu ;;
        0) exit 0 ;;
        *) printf '%s\n' 'Choose 0, 1, 2, 3 or 4.' ;;
    esac
done
