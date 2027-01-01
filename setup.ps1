$ErrorActionPreference = "Stop"

$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $AppDir

Write-Host "==> Setting up VPS Coding & Video Studio MCP Server on Windows..." -ForegroundColor Cyan

$PythonCmd = $null
if (Get-Command python -ErrorAction SilentlyContinue) {
    $PythonCmd = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $PythonCmd = "py -3"
} else {
    Write-Error "Python 3.10+ is required. Download it from https://www.python.org/downloads/ and check 'Add Python to PATH'."
    exit 1
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Host "==> Note: ffmpeg not found in PATH. For 3D & Pro Video Editing, install it via:" -ForegroundColor Yellow
    Write-Host "    winget install Gyan.FFmpeg" -ForegroundColor Yellow
}

if (-not (Test-Path ".venv")) {
    Write-Host "==> Creating Python virtual environment (.venv)..."
    Invoke-Expression "$PythonCmd -m venv .venv"
}

$VenvPython = Join-Path $AppDir ".venv\Scripts\python.exe"
$VenvPip = Join-Path $AppDir ".venv\Scripts\pip.exe"
$VenvPlaywright = Join-Path $AppDir ".venv\Scripts\playwright.exe"

Write-Host "==> Installing Python packages..."
& $VenvPython -m pip install --upgrade pip | Out-Null
& $VenvPip install -r requirements.txt

Write-Host "==> Installing Playwright Chromium (for live UI previews & 3D WebGL video rendering)..."
& $VenvPlaywright install chromium

if (-not (Test-Path ".env")) {
    $Token = & $VenvPython -c "import secrets; print(secrets.token_urlsafe(32))"
    $DefaultWs = $env:USERPROFILE
    @"
MCP_HOST=0.0.0.0
MCP_PORT=8765
MCP_SECRET_TOKEN=$Token
WORKSPACE_DIR=$DefaultWs
ALLOW_TOOL_INSTALL=true
CMD_TIMEOUT_SECONDS=60
MAX_OUTPUT_CHARS=20000
"@ | Set-Content -Path ".env" -Encoding UTF8
    Write-Host "==> Created .env automatically with a secure random token (ALLOW_TOOL_INSTALL=true)." -ForegroundColor Green
} else {
    Write-Host "==> Existing .env found; keeping your current settings."
}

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
Write-Host "  Windows Setup Complete!" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
Write-Host "  1) Start server:    Double-click start.bat"
Write-Host "  2) Local Dashboard: http://127.0.0.1:$Port/dashboard/$SecretToken"
Write-Host "  3) Get HTTPS URL (2nd terminal):"
Write-Host "     cloudflared tunnel --url http://127.0.0.1:$Port"
Write-Host "     (Install once: winget install Cloudflare.cloudflared)"
Write-Host "  4) Open https://<tunnel-url>/dashboard/$SecretToken -> click 'Copy URL'"
Write-Host "     and paste it into https://gemini.google.com/customize/connectors"
Write-Host "============================================================" -ForegroundColor Green
