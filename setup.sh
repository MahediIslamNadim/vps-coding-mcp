#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

echo "==> Setting up vps-coding-mcp in $APP_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "==> Creating Python virtual environment (.venv)..."
  python3 -m venv .venv
fi

echo "==> Installing Python dependencies..."
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -r requirements.txt

echo "==> Installing Playwright headless Chromium for live UI previews..."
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
CMD_TIMEOUT_SECONDS=60
MAX_OUTPUT_CHARS=20000
EOF
  chmod 600 .env
  echo "==> Created .env with a fresh random MCP_SECRET_TOKEN and WORKSPACE_DIR=${DEFAULT_WS}"
else
  echo "==> Existing .env found; keeping current configuration."
fi

# Load values for display
set -a
source .env
set +a

echo ""
echo "============================================================"
echo "Setup complete! (Includes Playwright Live Visual Preview)"
echo "============================================================"
echo "1) Run the server now:"
echo "   cd $APP_DIR && .venv/bin/python server.py"
echo ""
echo "2) In Instabox (Connect tab -> + Publish port), publish port: ${MCP_PORT}"
echo "   Instabox will give you a URL like:"
echo "   https://${MCP_PORT}-<your-instance-id>.instabox.tech"
echo ""
echo "3) Your secret MCP Server URL for Gemini Connectors is:"
echo "   https://${MCP_PORT}-<your-instance-id>.instabox.tech/mcp/${MCP_SECRET_TOKEN}"
echo ""
echo "4) Open https://gemini.google.com/customize/connectors -> + Custom"
echo "   Paste the URL above, click Next, and Connect."
echo "============================================================"
