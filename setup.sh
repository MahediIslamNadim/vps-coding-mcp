#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

echo "==> Setting up VPS Coding & Video Studio MCP Server in $APP_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required (Python 3.10+)."
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "==> FFmpeg not found. Attempting to install ffmpeg (needed for 3D & Pro Video Editing)..."
  if command -v sudo >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y ffmpeg || true
  elif command -v apt-get >/dev/null 2>&1; then
    apt-get update && apt-get install -y ffmpeg || true
  else
    echo "Warning: Please install ffmpeg manually to enable video rendering/editing."
  fi
fi

if [ ! -d ".venv" ]; then
  echo "==> Creating Python virtual environment (.venv)..."
  python3 -m venv .venv
fi

echo "==> Installing Python packages..."
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -r requirements.txt

echo "==> Installing Playwright Chromium (for live UI previews & 3D WebGL video rendering)..."
.venv/bin/playwright install chromium
if command -v sudo >/dev/null 2>&1; then
  sudo .venv/bin/playwright install-deps chromium || true
else
  .venv/bin/playwright install-deps chromium || true
fi

if [ ! -f ".env" ]; then
  TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
  DEFAULT_WS="${HOME}"
  cat > .env <<EOF
MCP_HOST=0.0.0.0
MCP_PORT=8765
MCP_SECRET_TOKEN=${TOKEN}
WORKSPACE_DIR=${DEFAULT_WS}
ALLOW_TOOL_INSTALL=true
CMD_TIMEOUT_SECONDS=60
MAX_OUTPUT_CHARS=20000
EOF
  chmod 600 .env
  echo "==> Created .env automatically with a secure random token (ALLOW_TOOL_INSTALL=true)."
else
  echo "==> Existing .env found; keeping your current settings."
fi

set -a
source .env
set +a

echo ""
echo "============================================================"
echo "  Setup Complete!"
echo "============================================================"
echo "  1) Start server:    ./start.sh"
echo "  2) Publish port:    ${MCP_PORT} (Instabox -> Connect -> + Publish port)"
echo "  3) Open Dashboard:  https://<your-https-host>/dashboard/${MCP_SECRET_TOKEN}"
echo "     -> Click 'Copy URL' in the Dashboard & paste in Gemini Connectors!"
echo "============================================================"
