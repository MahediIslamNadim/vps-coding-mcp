$ErrorActionPreference = "Stop"

$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $AppDir

Write-Host "==> Setting up vps-coding-mcp on Windows in $AppDir" -ForegroundColor Cyan

# Locate Python 3
$PythonCmd = $null
if (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonCmd = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonCmd = "py -3"
} else {
    Write-Error "Python 3.10+ is required. Install it from https://www.python.org/downloads/ and check 'Add Python to PATH'."
    exit 1
}

if (-not (Test-Path ".venv")) {
    Write-Host "==> Creating Python virtual environment (.venv)..."
    Invoke-Expression "$PythonCmd -m venv .venv"
}

$VenvPython = Join-Path $AppDir ".venv\Scripts\python.exe"
$VenvPip = Join-Path $AppDir ".venv\Scripts\pip.exe"
$VenvPlaywright = Join-Path $AppDir ".venv\Scripts\playwright.exe"

Write-Host "==> Installing Python dependencies..."
& $VenvPython -m pip install --upgrade pip | Out-Null
& $VenvPip install -r requirements.txt

Write-Host "==> Installing Playwright headless Chromium for live UI previews..."
& $VenvPlaywright install chromium

if (-not (Test-Path ".env")) {
    $Token = & $VenvPython -c "import secrets; print(secrets.token_urlsafe(32))"
    $DefaultWs = $env:USERPROFILE
    @"
MCP_HOST=0.0.0.0
MCP_PORT=8765
MCP_SECRET_TOKEN=$Token
WORKSPACE_DIR=$DefaultWs
CMD_TIMEOUT_SECONDS=60
MAX_OUTPUT_CHARS=20000
"@ | Set-Content -Path ".env" -Encoding UTF8
    Write-Host "==> Created .env with a fresh random MCP_SECRET_TOKEN and WORKSPACE_DIR=$DefaultWs" -ForegroundColor Green
} else {
    Write-Host "==> Existing .env found; keeping current configuration."
}

# Read MCP_PORT and MCP_SECRET_TOKEN from .env
$EnvMap = @{}
Get-Content ".env" | ForEach-Object {
    if ($_ -match '^\s*([^#][^=]+)=(.*)$') {
        $EnvMap[$matches[1].Trim()] = $matches[2].Trim()
    }
}
$Port = if ($EnvMap["MCP_PORT"]) { $EnvMap["MCP_PORT"] } else { "8765" }
$SecretToken = $EnvMap["MCP_SECRET_TOKEN"]

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "Windows Setup Complete! (Includes Playwright Live Preview)" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host "1) Start the MCP server:"
Write-Host "   .\.venv\Scripts\python.exe server.py"
Write-Host ""
Write-Host "2) Expose your local Windows port over HTTPS (in a 2nd terminal):"
Write-Host "   cloudflared tunnel --url http://127.0.0.1:$Port"
Write-Host "   (Install cloudflared via: winget install Cloudflare.cloudflared)"
Write-Host ""
Write-Host "3) Combine your HTTPS tunnel URL with your secret path:"
Write-Host "   https://<your-tunnel-host>/mcp/$SecretToken"
Write-Host ""
Write-Host "4) Open https://gemini.google.com/customize/connectors -> + Custom"
Write-Host "   Paste the full URL above, click Next, and Connect."
Write-Host "============================================================" -ForegroundColor Green
