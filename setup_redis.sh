#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# Install and start Redis Server (~20 MB RAM) for LangGraph distributed queue
# ==============================================================================

echo "==> Installing redis-server..."
sudo apt-get update -qq
sudo apt-get install -y redis-server

echo "==> Enabling and starting redis-server..."
sudo systemctl enable --now redis-server
redis-cli ping
