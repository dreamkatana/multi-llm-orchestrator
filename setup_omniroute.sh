#!/usr/bin/env bash
set -euo pipefail

# Optional helper to install Node.js 22 (via apt/NodeSource) and OmniRoute
# on loopback port 20128 for free-tier API aggregation.
if ! command -v node >/dev/null 2>&1; then
    echo "==> Installing Node.js 22..."
    curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
    sudo apt-get install -y nodejs
fi

echo "==> Node version: $(node -v)"
echo "==> Installing omniroute globally..."
sudo npm install -g omniroute

echo "==> Ready! Start OmniRoute on localhost:20128 with:"
echo "    omniroute"
echo "==> Then add to .env:"
echo "    WORKERS=gpu,npu,omni"
echo "    OMNI_API_URL=http://127.0.0.1:20128/v1/chat/completions"
echo "    OMNI_MODEL=auto"
echo "    OMNI_API_KEY=<key from http://localhost:20128 dashboard>"
