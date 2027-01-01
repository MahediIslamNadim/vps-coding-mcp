#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

if [ ! -x ".venv/bin/python" ] || [ ! -f ".env" ]; then
  echo "==> First-time setup detected. Running setup.sh..."
  chmod +x setup.sh
  ./setup.sh
fi

echo "==> Starting VPS Coding MCP Server..."
exec .venv/bin/python server.py
