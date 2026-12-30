#!/usr/bin/env bash
set -euo pipefail

if ! command -v npm >/dev/null 2>&1 || ! command -v node >/dev/null 2>&1; then
    echo "Install Node.js and npm before running this helper." >&2
    exit 2
fi

prefix="${OMNIROUTE_INSTALL_PREFIX:-$HOME/.local}"
version="${OMNIROUTE_VERSION:-3.8.56}"
npm install --global --prefix "$prefix" "omniroute@$version"
printf 'Installed %s/bin/omniroute. Configure a loopback listener in the gateway before connecting.\n' "$prefix"
