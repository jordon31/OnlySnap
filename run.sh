#!/usr/bin/env bash
# Keep the 1.0.x entry point working for existing installations.
unset CDPATH
root="$(cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || exit 1
exec bash "$root/!RUN_LINUX-MAC.sh" "$@"
