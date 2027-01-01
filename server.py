"""
VPS & Local Coding MCP Server (Cross-Platform + Beginner-Friendly Web Dashboard)
--------------------------------------------------------------------------------
A full coding-agent Model Context Protocol (MCP) server built with FastMCP
and Playwright for remote coding, background app management, live headless
browser screenshot previews, console/network error inspection, interactive
UI testing, and a built-in Web Control Panel on Linux, macOS, and Windows.
"""

from __future__ import annotations

import fnmatch
import html
import json
import os
import platform
import re
import secrets
import shutil
import signal
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from fastmcp import FastMCP
from fastmcp.utilities.types import Image
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse

APP_ROOT = Path(__file__).resolve().parent
ENV_FILE = APP_ROOT / ".env"
load_dotenv(ENV_FILE)

IS_WINDOWS = os.name == "nt"

MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8765"))
MCP_SECRET_TOKEN = os.getenv("MCP_SECRET_TOKEN", "").strip()
_raw_workspace = os.getenv("WORKSPACE_DIR", "").strip()
WORKSPACE_DIR = Path(_raw_workspace if _raw_workspace else os.path.expanduser("~")).resolve()
CMD_TIMEOUT_SECONDS = int(os.getenv("CMD_TIMEOUT_SECONDS", "60"))
MAX_OUTPUT_CHARS = int(os.getenv("MAX_OUTPUT_CHARS", "20000"))

LOGS_DIR = APP_ROOT / ".mcp_logs"
PREVIEWS_DIR = APP_ROOT / ".mcp_previews"
LOGS_DIR.mkdir(parents=True, exist_ok=True)
PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
    ".next",
    ".mcp_logs",
    ".mcp_previews",
}

BLOCKED_COMMAND_PATTERNS = [
    r"\brm\s+-rf\s+/\s*$",
    r"\brm\s+-rf\s+/\*",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;\s*:",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bformat\s+[a-zA-Z]:",
    r"\brd\s+/s\s+/q\s+[a-zA-Z]:\\?\s*$",
    r"\bdel\s+/f\s+/s\s+/q\s+[a-zA-Z]:\\?\*?\s*$",
]


@dataclass
class ManagedApp:
    name: str
    command: str
    cwd: str
    port: int | None
    process: subprocess.Popen[str]
    log_path: Path
    started_at: float = field(default_factory=time.time)

    def is_running(self) -> bool:
        return self.process.poll() is None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "pid": self.process.pid,
            "running": self.is_running(),
            "exit_code": self.process.poll(),
            "port": self.port,
            "cwd": self.cwd,
            "command": self.command,
            "log_file": str(self.log_path),
            "uptime_seconds": round(time.time() - self.started_at, 1),
        }


MANAGED_APPS: dict[str, ManagedApp] = {}

mcp = FastMCP(
    name="vps-coding-mcp",
    instructions=(
        "Full cross-platform remote coding agent server (Linux, macOS, Windows). "
        "Workflow: inspect code (list_directory, search_files, read_file), "
        "edit code (edit_file, write_file), launch dev servers (start_app, wait_for_port, get_app_logs), "
        "and visually verify the live running app using preview_page (returns a rendered screenshot), "
        "inspect_page (console errors, failed network requests, DOM summary), and interact_and_preview "
        "(click/fill/test UI flows and see updated screenshots)."
    ),
)


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n... [truncated {len(text) - limit} chars]"


def _resolve_safe_path(relative_or_abs_path: str) -> Path:
    """Resolve a path and guarantee it stays within WORKSPACE_DIR."""
    raw = Path(relative_or_abs_path)
    target = raw.resolve() if raw.is_absolute() else (WORKSPACE_DIR / raw).resolve()
    try:
        target.relative_to(WORKSPACE_DIR)
    except ValueError as exc:
        raise ValueError(
            f"Access denied: '{target}' is outside WORKSPACE_DIR '{WORKSPACE_DIR}'."
        ) from exc
    return target


def _check_command_safety(command: str) -> None:
    for pattern in BLOCKED_COMMAND_PATTERNS:
        if re.search(pattern, command, flags=re.IGNORECASE):
            raise ValueError(
                f"Blocked potentially destructive command matching pattern: {pattern}"
            )


def _sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", name.strip())
    if not cleaned:
        raise ValueError("App name must contain alphanumeric characters.")
    return cleaned


def _validate_preview_url(url: str) -> str:
    url = url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise ValueError("URL must start with http:// or https://")
    return url


def _is_valid_token(candidate: str) -> bool:
    return bool(MCP_SECRET_TOKEN) and secrets.compare_digest(candidate, MCP_SECRET_TOKEN)


def _save_env_values(updates: dict[str, str]) -> None:
    lines: list[str] = []
    if ENV_FILE.exists():
        lines = ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        matched = False
        for key, val in list(remaining.items()):
            if re.match(rf"^\s*{re.escape(key)}\s*=", line):
                new_lines.append(f"{key}={val}")
                del remaining[key]
                matched = True
                break
        if not matched:
            new_lines.append(line)

    for key, val in remaining.items():
        new_lines.append(f"{key}={val}")

    ENV_FILE.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


# ============================================================================
# 0. Health Check & Beginner-Friendly Web Control Panel
# ============================================================================


@mcp.custom_route("/health", methods=["GET"])
async def health_check(_request: Request) -> JSONResponse:
    """Public health check endpoint (never exposes secret token)."""
    return JSONResponse(
        {
            "status": "ok",
            "service": "vps-coding-mcp",
            "platform": platform.system(),
            "workspace": str(WORKSPACE_DIR),
            "running_apps": sum(1 for app in MANAGED_APPS.values() if app.is_running()),
        }
    )


@mcp.custom_route("/", methods=["GET"])
async def landing_page(_request: Request) -> HTMLResponse:
    """Safe public landing page that lets the owner unlock the Control Panel with their token."""
    running = sum(1 for app in MANAGED_APPS.values() if app.is_running())
    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>VPS Coding MCP Server</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 32px 16px; display: flex; justify-content: center; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 16px; max-width: 520px; width: 100%; padding: 28px; box-shadow: 0 12px 32px rgba(0,0,0,0.35); }}
    .badge {{ display: inline-flex; align-items: center; gap: 8px; background: rgba(34,197,94,0.15); color: #4ade80; padding: 6px 12px; border-radius: 999px; font-size: 13px; font-weight: 600; }}
    h1 {{ margin: 14px 0 8px; font-size: 24px; }}
    p {{ color: #94a3b8; line-height: 1.5; font-size: 14px; }}
    input {{ width: 100%; box-sizing: border-box; padding: 12px; border-radius: 10px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; font-size: 14px; margin: 12px 0; }}
    button {{ width: 100%; padding: 12px; border: 0; border-radius: 10px; background: #3b82f6; color: #fff; font-weight: 600; font-size: 15px; cursor: pointer; }}
    button:hover {{ background: #2563eb; }}
    .meta {{ margin-top: 18px; font-size: 12px; color: #64748b; display: flex; justify-content: space-between; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">● Online · {html.escape(platform.system())}</div>
    <h1>VPS Coding MCP Server</h1>
    <p>Enter your <code>MCP_SECRET_TOKEN</code> (from your terminal or <code>.env</code> file) to open the Control Panel, copy your Gemini Connector URL, manage running apps, and view live previews.</p>
    <form onsubmit="event.preventDefault(); const t=document.getElementById('tok').value.trim(); if(t) location.href='/dashboard/'+encodeURIComponent(t);">
      <input id="tok" type="password" placeholder="Paste MCP_SECRET_TOKEN here..." required>
      <button type="submit">Open Control Panel</button>
    </form>
    <div class="meta">
      <span>Running apps: {running}</span>
      <span>Health: /health</span>
    </div>
  </div>
</body>
</html>"""
    return HTMLResponse(page)


@mcp.custom_route("/dashboard/{token}", methods=["GET"])
async def dashboard_page(request: Request) -> HTMLResponse:
    """Protected beginner-friendly Control Panel Web UI."""
    token = request.path_params.get("token", "")
    if not _is_valid_token(token):
        return HTMLResponse(
            "<h2>403 Forbidden</h2><p>Invalid MCP_SECRET_TOKEN. Check your <code>.env</code> file.</p>",
            status_code=403,
        )

    apps_json = json.dumps([a.to_dict() for a in MANAGED_APPS.values()])
    has_preview = (PREVIEWS_DIR / "latest_preview.png").exists()
    safe_ws = html.escape(str(WORKSPACE_DIR))
    safe_token = html.escape(token)

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Control Panel · VPS Coding MCP</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 24px 16px; }}
    .wrap {{ max-width: 960px; margin: 0 auto; display: grid; gap: 20px; }}
    .header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }}
    .badge {{ background: rgba(34,197,94,0.15); color: #4ade80; padding: 6px 12px; border-radius: 999px; font-size: 13px; font-weight: 600; }}
    .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 16px; padding: 20px; }}
    h1 {{ margin: 0; font-size: 24px; }}
    h2 {{ margin: 0 0 12px; font-size: 17px; color: #f8fafc; }}
    p, label {{ color: #94a3b8; font-size: 14px; }}
    .row {{ display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }}
    input[type=text], input[type=number] {{ flex: 1; min-width: 200px; padding: 10px 12px; border-radius: 10px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; font-family: ui-monospace, monospace; font-size: 13px; }}
    button, .btn {{ padding: 10px 16px; border: 0; border-radius: 10px; background: #3b82f6; color: #fff; font-weight: 600; font-size: 14px; cursor: pointer; text-decoration: none; display: inline-block; }}
    button:hover, .btn:hover {{ background: #2563eb; }}
    .btn-secondary {{ background: #334155; }}
    .btn-secondary:hover {{ background: #475569; }}
    .btn-danger {{ background: #ef4444; padding: 6px 12px; font-size: 12px; }}
    .btn-danger:hover {{ background: #dc2626; }}
    .steps {{ margin: 12px 0 0; padding-left: 20px; color: #cbd5e1; font-size: 14px; line-height: 1.7; }}
    .app-item {{ background: #0f172a; border: 1px solid #334155; border-radius: 12px; padding: 14px; margin-bottom: 10px; display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
    .pill-run {{ color: #4ade80; font-weight: 600; font-size: 12px; }}
    .pill-stop {{ color: #f87171; font-weight: 600; font-size: 12px; }}
    pre {{ background: #020617; border: 1px solid #334155; border-radius: 10px; padding: 12px; overflow: auto; max-height: 260px; font-size: 12px; color: #cbd5e1; }}
    img.preview {{ width: 100%; border-radius: 12px; border: 1px solid #334155; margin-top: 10px; }}
    .toast {{ color: #4ade80; font-size: 13px; margin-left: 8px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <div>
        <h1>VPS Coding MCP · Control Panel</h1>
        <p style="margin:4px 0 0;">Platform: <strong>{html.escape(platform.platform())}</strong></p>
      </div>
      <div class="badge">● Server Active</div>
    </div>

    <div class="card">
      <h2>1. Connect to Gemini (Copy-Paste URL)</h2>
      <p>Your ready-to-use Gemini Custom Connector URL is generated automatically below:</p>
      <div class="row">
        <input id="mcpUrl" type="text" readonly>
        <button onclick="copyUrl()">Copy URL</button>
        <a class="btn btn-secondary" href="https://gemini.google.com/customize/connectors" target="_blank" rel="noopener">Open Gemini Connectors ↗</a>
      </div>
      <span id="copyMsg" class="toast"></span>
      <ol class="steps">
        <li>Click <strong>Copy URL</strong> above (make sure you opened this dashboard via your <code>https://</code> Instabox or Cloudflare Tunnel link).</li>
        <li>Click <strong>Open Gemini Connectors</strong> → click <strong>+ Custom</strong>.</li>
        <li>Paste the URL → click <strong>Next</strong> → click <strong>Connect</strong>.</li>
      </ol>
    </div>

    <div class="card">
      <h2>2. Workspace Settings (No .env editing needed)</h2>
      <div class="row" style="margin-bottom:10px;">
        <label style="width:140px;">Workspace Folder</label>
        <input id="wsInput" type="text" value="{safe_ws}">
      </div>
      <div class="row" style="margin-bottom:14px;">
        <label style="width:140px;">Command Timeout (s)</label>
        <input id="timeoutInput" type="number" value="{CMD_TIMEOUT_SECONDS}" min="5" max="300">
      </div>
      <button onclick="saveSettings()">Save Settings</button>
      <span id="saveMsg" class="toast"></span>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between; margin-bottom:10px;">
        <h2 style="margin:0;">3. Running Apps & Dev Servers</h2>
        <button class="btn-secondary" onclick="location.reload()">Refresh</button>
      </div>
      <div id="appsList"></div>
      <pre id="logsBox" style="display:none;"></pre>
    </div>

    <div class="card">
      <h2>4. Latest Live Preview Screenshot</h2>
      <p>Whenever Gemini calls <code>preview_page</code>, the latest screenshot appears here too.</p>
      {f'<img class="preview" src="/api/{safe_token}/preview/latest?t={int(time.time())}" alt="Latest preview">' if has_preview else '<p style="color:#64748b;">No preview captured yet. Ask Gemini: <em>"Start my app and take a preview screenshot."</em></p>'}
    </div>
  </div>

  <script>
    const TOKEN = {json.dumps(token)};
    const APPS = {apps_json};
    document.getElementById("mcpUrl").value = window.location.origin + "/mcp/" + TOKEN;

    function copyUrl() {{
      const el = document.getElementById("mcpUrl");
      el.select();
      navigator.clipboard.writeText(el.value);
      document.getElementById("copyMsg").textContent = "Copied! Now paste it in Gemini Connectors.";
    }}

    async function saveSettings() {{
      const res = await fetch("/api/" + encodeURIComponent(TOKEN) + "/settings", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{
          workspace_dir: document.getElementById("wsInput").value.trim(),
          cmd_timeout_seconds: Number(document.getElementById("timeoutInput").value)
        }})
      }});
      const data = await res.json();
      const msg = document.getElementById("saveMsg");
      msg.style.color = res.ok ? "#4ade80" : "#f87171";
      msg.textContent = data.message || data.error || "Saved.";
    }}

    async function stopApp(name) {{
      await fetch("/api/" + encodeURIComponent(TOKEN) + "/apps/" + encodeURIComponent(name) + "/stop", {{ method: "POST" }});
      location.reload();
    }}

    async function viewLogs(name) {{
      const res = await fetch("/api/" + encodeURIComponent(TOKEN) + "/apps/" + encodeURIComponent(name) + "/logs");
      const data = await res.json();
      const box = document.getElementById("logsBox");
      box.style.display = "block";
      box.textContent = data.logs || "No logs available.";
    }}

    const listEl = document.getElementById("appsList");
    if (!APPS.length) {{
      listEl.innerHTML = '<p style="color:#64748b;">No background apps started yet. Ask Gemini to start a dev server with <code>start_app</code>.</p>';
    }} else {{
      listEl.innerHTML = APPS.map(a => `
        <div class="app-item">
          <div>
            <strong>${{a.name}}</strong>
            <span class="${{a.running ? 'pill-run' : 'pill-stop'}}"> · ${{a.running ? 'Running' : 'Exited'}}</span>
            <div style="font-size:12px;color:#94a3b8;margin-top:4px;">PID: ${{a.pid}} ${{a.port ? '· Port: ' + a.port : ''}} · <code>${{a.command}}</code></div>
          </div>
          <div class="row">
            <button class="btn-secondary" style="padding:6px 12px;font-size:12px;" onclick="viewLogs('${{a.name}}')">Logs</button>
            ${{a.running ? `<button class="btn-danger" onclick="stopApp('${{a.name}}')">Stop</button>` : ''}}
          </div>
        </div>
      `).join("");
    }}
  </script>
</body>
</html>"""
    return HTMLResponse(page)


@mcp.custom_route("/api/{token}/settings", methods=["POST"])
async def update_settings_api(request: Request) -> JSONResponse:
    """Update WORKSPACE_DIR and CMD_TIMEOUT_SECONDS from the Control Panel."""
    global WORKSPACE_DIR, CMD_TIMEOUT_SECONDS

    token = request.path_params.get("token", "")
    if not _is_valid_token(token):
        return JSONResponse({"error": "Forbidden"}, status_code=403)

    body = await request.json()
    new_ws_raw = str(body.get("workspace_dir", "")).strip()
    new_timeout = int(body.get("cmd_timeout_seconds", CMD_TIMEOUT_SECONDS))

    if not new_ws_raw:
        return JSONResponse({"error": "Workspace folder cannot be empty."}, status_code=400)

    new_ws = Path(new_ws_raw).expanduser().resolve()
    if not new_ws.exists() or not new_ws.is_dir():
        return JSONResponse({"error": f"Folder does not exist: {new_ws}"}, status_code=400)

    new_timeout = max(5, min(new_timeout, 300))
    WORKSPACE_DIR = new_ws
    CMD_TIMEOUT_SECONDS = new_timeout
    _save_env_values(
        {
            "WORKSPACE_DIR": str(WORKSPACE_DIR),
            "CMD_TIMEOUT_SECONDS": str(CMD_TIMEOUT_SECONDS),
        }
    )
    return JSONResponse(
        {
            "status": "ok",
            "message": f"Saved! Workspace is now {WORKSPACE_DIR}",
            "workspace_dir": str(WORKSPACE_DIR),
            "cmd_timeout_seconds": CMD_TIMEOUT_SECONDS,
        }
    )


@mcp.custom_route("/api/{token}/apps/{name}/stop", methods=["POST"])
async def stop_app_api(request: Request) -> JSONResponse:
    token = request.path_params.get("token", "")
    if not _is_valid_token(token):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    name = request.path_params.get("name", "")
    return JSONResponse(stop_app(name))


@mcp.custom_route("/api/{token}/apps/{name}/logs", methods=["GET"])
async def app_logs_api(request: Request) -> JSONResponse:
    token = request.path_params.get("token", "")
    if not _is_valid_token(token):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    name = request.path_params.get("name", "")
    return JSONResponse({"logs": get_app_logs(name, tail_lines=120)})


@mcp.custom_route("/api/{token}/preview/latest", methods=["GET"])
async def latest_preview_api(request: Request) -> FileResponse | JSONResponse:
    token = request.path_params.get("token", "")
    if not _is_valid_token(token):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    preview_file = PREVIEWS_DIR / "latest_preview.png"
    if not preview_file.exists():
        return JSONResponse({"error": "No preview available yet."}, status_code=404)
    return FileResponse(preview_file, media_type="image/png")


# ============================================================================
# 1. File & Codebase Tools
# ============================================================================


@mcp.tool()
def list_directory(path: str = ".", max_depth: int = 2) -> str:
    """List files and folders inside the workspace up to max_depth."""
    root = _resolve_safe_path(path)
    if not root.exists():
        return f"Error: path does not exist: {root}"
    if not root.is_dir():
        return f"Error: not a directory: {root}"

    max_depth = max(1, min(max_depth, 5))
    lines: list[str] = [f"Directory: {root}"]

    def _walk(current: Path, depth: int, prefix: str) -> None:
        if depth > max_depth:
            return
        try:
            entries = sorted(
                current.iterdir(),
                key=lambda p: (not p.is_dir(), p.name.lower()),
            )
        except PermissionError:
            lines.append(f"{prefix}[permission denied]")
            return

        for entry in entries:
            if entry.name in SKIP_DIRS:
                continue
            marker = "/" if entry.is_dir() else ""
            lines.append(f"{prefix}{entry.name}{marker}")
            if entry.is_dir() and depth < max_depth:
                _walk(entry, depth + 1, prefix + "  ")

    _walk(root, 1, "  ")
    return _truncate("\n".join(lines))


@mcp.tool()
def read_file(path: str, start_line: int = 1, end_line: int = 200) -> str:
    """Read a text file with 1-indexed line numbers."""
    target = _resolve_safe_path(path)
    if not target.exists():
        return f"Error: file not found: {target}"
    if not target.is_file():
        return f"Error: not a file: {target}"

    start_line = max(1, start_line)
    end_line = max(start_line, end_line)

    try:
        all_lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return f"Error reading file: {exc}"

    total = len(all_lines)
    slice_lines = all_lines[start_line - 1 : end_line]
    numbered = [
        f"{idx}: {line}" for idx, line in enumerate(slice_lines, start=start_line)
    ]
    header = f"File: {target} (lines {start_line}-{min(end_line, total)} of {total})"
    return _truncate(header + "\n" + "\n".join(numbered))


@mcp.tool()
def write_file(path: str, content: str) -> str:
    """Create or overwrite a text file inside the workspace (auto-creates parent dirs)."""
    target = _resolve_safe_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to {target}"


@mcp.tool()
def edit_file(path: str, old_text: str, new_text: str, replace_all: bool = False) -> str:
    """Replace exact text inside an existing file."""
    target = _resolve_safe_path(path)
    if not target.is_file():
        return f"Error: file not found: {target}"

    original = target.read_text(encoding="utf-8")
    count = original.count(old_text)
    if count == 0:
        return "Error: old_text not found in file."
    if count > 1 and not replace_all:
        return (
            f"Error: old_text matched {count} times. Provide a more specific snippet "
            "or set replace_all=True."
        )

    updated = (
        original.replace(old_text, new_text)
        if replace_all
        else original.replace(old_text, new_text, 1)
    )
    target.write_text(updated, encoding="utf-8")
    replaced = count if replace_all else 1
    return f"Updated {target} ({replaced} occurrence(s) replaced)."


@mcp.tool()
def delete_file(path: str) -> str:
    """Delete a single file inside the workspace."""
    target = _resolve_safe_path(path)
    if not target.exists():
        return f"Error: file not found: {target}"
    if target.is_dir():
        return "Error: refusing to delete a directory with delete_file."
    target.unlink()
    return f"Deleted file: {target}"


@mcp.tool()
def search_files(
    query: str,
    path: str = ".",
    file_glob: str = "*",
    case_sensitive: bool = False,
    max_matches: int = 50,
) -> str:
    """Search for text or regex across files in the workspace."""
    root = _resolve_safe_path(path)
    if not root.exists():
        return f"Error: path does not exist: {root}"

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(query, flags)
    except re.error:
        pattern = re.compile(re.escape(query), flags)

    matches: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fname in filenames:
            if not fnmatch.fnmatch(fname, file_glob):
                continue
            fpath = Path(dirpath) / fname
            try:
                if fpath.stat().st_size > 2 * 1024 * 1024:
                    continue
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue

            for lineno, line in enumerate(text.splitlines(), start=1):
                if pattern.search(line):
                    rel = fpath.relative_to(WORKSPACE_DIR).as_posix()
                    matches.append(f"{rel}:{lineno}: {line.strip()}")
                    if len(matches) >= max_matches:
                        matches.append(f"... [reached max_matches={max_matches}]")
                        return _truncate("\n".join(matches))

    if not matches:
        return f"No matches found for '{query}' under {root}."
    return _truncate("\n".join(matches))


@mcp.tool()
def run_command(command: str, cwd: str = ".", timeout: int = CMD_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Execute a shell command inside the workspace and return exit code, stdout, and stderr."""
    _check_command_safety(command)
    work_dir = _resolve_safe_path(cwd)
    if not work_dir.is_dir():
        return {"exit_code": -1, "stdout": "", "stderr": f"Not a directory: {work_dir}"}

    timeout = max(1, min(timeout, 300))
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(work_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return {
            "exit_code": proc.returncode,
            "cwd": str(work_dir),
            "stdout": _truncate(proc.stdout),
            "stderr": _truncate(proc.stderr),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "exit_code": -1,
            "cwd": str(work_dir),
            "stdout": _truncate(exc.stdout or "" if isinstance(exc.stdout, str) else ""),
            "stderr": f"Command timed out after {timeout} seconds.",
        }


@mcp.tool()
def git_status(path: str = ".") -> str:
    """Return git branch, status, and last 5 commits for a repository in the workspace."""
    work_dir = _resolve_safe_path(path)
    res_status = run_command("git status -sb", cwd=str(work_dir), timeout=15)
    res_log = run_command("git log -n 5 --oneline", cwd=str(work_dir), timeout=15)
    return (
        f"=== git status ({work_dir}) ===\n"
        f"{res_status['stdout'] or res_status['stderr']}\n\n"
        f"=== recent commits ===\n"
        f"{res_log['stdout'] or res_log['stderr']}"
    )


@mcp.tool()
def system_info() -> dict[str, Any]:
    """Return host system metrics (OS, disk usage, Python/Node/Playwright availability)."""
    disk = shutil.disk_usage(WORKSPACE_DIR)
    try:
        import playwright  # noqa: F401
        has_playwright = True
    except ImportError:
        has_playwright = False

    return {
        "hostname": platform.node(),
        "os": platform.platform(),
        "system": platform.system(),
        "python": platform.python_version(),
        "workspace": str(WORKSPACE_DIR),
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "has_git": shutil.which("git") is not None,
        "has_node": shutil.which("node") is not None,
        "has_npm": shutil.which("npm") is not None,
        "has_playwright": has_playwright,
        "managed_apps_running": sum(1 for a in MANAGED_APPS.values() if a.is_running()),
    }


# ============================================================================
# 2. Cross-Platform Background App / Dev Server Manager Tools
# ============================================================================


def _terminate_managed_app(app: ManagedApp) -> None:
    if not app.is_running():
        return
    if IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(app.process.pid)],
                capture_output=True,
                timeout=10,
            )
            app.process.wait(timeout=5)
        except Exception:
            try:
                app.process.kill()
            except Exception:
                pass
    else:
        try:
            os.killpg(os.getpgid(app.process.pid), signal.SIGTERM)
            app.process.wait(timeout=5)
        except Exception:
            try:
                os.killpg(os.getpgid(app.process.pid), signal.SIGKILL)
            except Exception:
                pass


@mcp.tool()
def start_app(
    name: str,
    command: str,
    cwd: str = ".",
    port: int | None = None,
) -> dict[str, Any]:
    """
    Start a background application or dev server (e.g. 'npm run dev', 'uvicorn app:app --port 3000').
    Works on both Linux/macOS and Windows. Restarts cleanly if an app with the same name is running.
    """
    _check_command_safety(command)
    safe_name = _sanitize_name(name)
    work_dir = _resolve_safe_path(cwd)
    if not work_dir.is_dir():
        return {"error": f"Not a directory: {work_dir}"}

    if safe_name in MANAGED_APPS:
        _terminate_managed_app(MANAGED_APPS[safe_name])

    log_path = LOGS_DIR / f"{safe_name}.log"
    log_file = open(log_path, "w", encoding="utf-8", errors="replace", buffering=1)

    popen_kwargs: dict[str, Any] = {
        "shell": True,
        "cwd": str(work_dir),
        "stdout": log_file,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if IS_WINDOWS:
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(command, **popen_kwargs)

    app = ManagedApp(
        name=safe_name,
        command=command,
        cwd=str(work_dir),
        port=port,
        process=proc,
        log_path=log_path,
    )
    MANAGED_APPS[safe_name] = app

    time.sleep(0.5)
    result = app.to_dict()
    if not app.is_running():
        result["warning"] = "Process exited immediately. Check get_app_logs for details."
    return result


@mcp.tool()
def list_apps() -> list[dict[str, Any]]:
    """List all background applications managed by the MCP server."""
    return [app.to_dict() for app in MANAGED_APPS.values()]


@mcp.tool()
def get_app_logs(name: str, tail_lines: int = 100) -> str:
    """Read the latest stdout/stderr log lines of a managed background app."""
    safe_name = _sanitize_name(name)
    log_path = LOGS_DIR / f"{safe_name}.log"
    if not log_path.exists():
        return f"Error: no log file found for app '{safe_name}'."

    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    tail_lines = max(1, min(tail_lines, 500))
    selected = lines[-tail_lines:]
    status = "unknown"
    if safe_name in MANAGED_APPS:
        status = (
            "running"
            if MANAGED_APPS[safe_name].is_running()
            else f"exited({MANAGED_APPS[safe_name].process.poll()})"
        )
    header = f"Logs for '{safe_name}' (status: {status}, showing last {len(selected)} of {len(lines)} lines):"
    return _truncate(header + "\n" + "\n".join(selected))


@mcp.tool()
def stop_app(name: str) -> dict[str, Any]:
    """Stop a running background application managed by the MCP server."""
    safe_name = _sanitize_name(name)
    app = MANAGED_APPS.get(safe_name)
    if not app:
        return {"error": f"No managed app named '{safe_name}'."}
    _terminate_managed_app(app)
    return {"status": "stopped", **app.to_dict()}


@mcp.tool()
def wait_for_port(port: int, host: str = "127.0.0.1", timeout: int = 30) -> dict[str, Any]:
    """Wait until a local TCP port accepts connections (useful after start_app)."""
    timeout = max(1, min(timeout, 120))
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(1.0)
            if sock.connect_ex((host, port)) == 0:
                return {"ready": True, "host": host, "port": port}
        time.sleep(0.5)
    return {"ready": False, "host": host, "port": port, "error": f"Timed out after {timeout}s"}


# ============================================================================
# 3. Live Visual Preview & Headless Browser Inspection Tools (Playwright)
# ============================================================================


@mcp.tool()
async def preview_page(
    url: str,
    viewport_width: int = 1280,
    viewport_height: int = 800,
    full_page: bool = False,
    wait_ms: int = 1500,
    selector: str | None = None,
) -> Image:
    """
    Open a URL (e.g. 'http://127.0.0.1:3000') in headless Chromium and return a
    live PNG screenshot directly so the AI coding agent can visually inspect the UI.
    Use viewport_width=390, viewport_height=844 to preview mobile layouts.
    """
    from playwright.async_api import async_playwright

    target_url = _validate_preview_url(url)
    viewport_width = max(320, min(viewport_width, 2560))
    viewport_height = max(320, min(viewport_height, 2560))
    wait_ms = max(0, min(wait_ms, 15000))

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page(
                viewport={"width": viewport_width, "height": viewport_height}
            )
            await page.goto(target_url, wait_until="networkidle", timeout=30000)
            if wait_ms > 0:
                await page.wait_for_timeout(wait_ms)

            if selector:
                locator = page.locator(selector).first
                png_bytes = await locator.screenshot(type="png")
            else:
                png_bytes = await page.screenshot(type="png", full_page=full_page)
        finally:
            await browser.close()

    (PREVIEWS_DIR / "latest_preview.png").write_bytes(png_bytes)
    return Image(data=png_bytes, format="png")


@mcp.tool()
async def inspect_page(
    url: str,
    viewport_width: int = 1280,
    viewport_height: int = 800,
    wait_ms: int = 1500,
) -> dict[str, Any]:
    """
    Open a URL in headless Chromium and collect runtime diagnostics:
    HTTP status, page title, console errors/warnings, uncaught JS exceptions,
    failed network requests (4xx/5xx), visible text preview, and interactive elements.
    """
    from playwright.async_api import async_playwright

    target_url = _validate_preview_url(url)
    wait_ms = max(0, min(wait_ms, 15000))

    console_errors: list[str] = []
    console_warnings: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict[str, Any]] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page(
                viewport={"width": viewport_width, "height": viewport_height}
            )

            page.on(
                "console",
                lambda msg: (
                    console_errors.append(msg.text)
                    if msg.type == "error"
                    else console_warnings.append(msg.text)
                    if msg.type == "warning"
                    else None
                ),
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "response",
                lambda res: failed_requests.append(
                    {"status": res.status, "url": res.url, "method": res.request.method}
                )
                if res.status >= 400
                else None,
            )

            response = await page.goto(target_url, wait_until="networkidle", timeout=30000)
            if wait_ms > 0:
                await page.wait_for_timeout(wait_ms)

            title = await page.title()
            final_url = page.url
            body_text = await page.evaluate("() => (document.body?.innerText || '').slice(0, 4000)")
            interactive = await page.evaluate(
                """() => {
                    const els = Array.from(document.querySelectorAll('a, button, input, select, textarea, [role="button"]'));
                    return els.slice(0, 40).map(el => ({
                        tag: el.tagName.toLowerCase(),
                        id: el.id || null,
                        name: el.getAttribute('name') || null,
                        type: el.getAttribute('type') || null,
                        text: (el.innerText || el.getAttribute('placeholder') || el.getAttribute('aria-label') || '').trim().slice(0, 80)
                    }));
                }"""
            )
        finally:
            await browser.close()

    return {
        "url": final_url,
        "http_status": response.status if response else None,
        "title": title,
        "console_errors": console_errors[:30],
        "console_warnings": console_warnings[:20],
        "page_errors": page_errors[:20],
        "failed_requests": failed_requests[:30],
        "interactive_elements": interactive,
        "visible_text_snippet": _truncate(body_text, 4000),
    }


@mcp.tool()
async def interact_and_preview(
    url: str,
    actions_json: str,
    viewport_width: int = 1280,
    viewport_height: int = 800,
    full_page: bool = False,
) -> Image:
    """
    Open a URL, run a JSON list of browser interactions, and return the resulting PNG screenshot.

    Supported actions in actions_json (JSON array):
    - {"type": "click", "selector": "button#submit"}
    - {"type": "fill", "selector": "input[name='email']", "value": "user@example.com"}
    - {"type": "press", "selector": "input", "key": "Enter"}
    - {"type": "wait_for_selector", "selector": ".dashboard", "timeout": 5000}
    - {"type": "wait_ms", "ms": 1000}
    - {"type": "scroll", "y": 600}
    """
    from playwright.async_api import async_playwright

    target_url = _validate_preview_url(url)
    actions = json.loads(actions_json)
    if not isinstance(actions, list):
        raise ValueError("actions_json must be a JSON array of action objects.")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page(
                viewport={"width": viewport_width, "height": viewport_height}
            )
            await page.goto(target_url, wait_until="networkidle", timeout=30000)

            for step in actions:
                action_type = step.get("type")
                if action_type == "click":
                    await page.locator(step["selector"]).first.click(timeout=10000)
                elif action_type == "fill":
                    await page.locator(step["selector"]).first.fill(
                        str(step.get("value", "")), timeout=10000
                    )
                elif action_type == "press":
                    await page.locator(step["selector"]).first.press(
                        str(step["key"]), timeout=10000
                    )
                elif action_type == "wait_for_selector":
                    await page.wait_for_selector(
                        step["selector"], timeout=int(step.get("timeout", 5000))
                    )
                elif action_type == "wait_ms":
                    await page.wait_for_timeout(min(int(step.get("ms", 500)), 10000))
                elif action_type == "scroll":
                    await page.evaluate(f"window.scrollBy(0, {int(step.get('y', 500))})")
                else:
                    raise ValueError(f"Unsupported action type: {action_type}")

            await page.wait_for_timeout(500)
            png_bytes = await page.screenshot(type="png", full_page=full_page)
        finally:
            await browser.close()

    (PREVIEWS_DIR / "latest_preview.png").write_bytes(png_bytes)
    return Image(data=png_bytes, format="png")


@mcp.tool()
async def fetch_http(
    url: str,
    method: str = "GET",
    headers_json: str | None = None,
    body: str | None = None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Send an HTTP request (ideal for testing local REST/JSON APIs)."""
    target_url = _validate_preview_url(url)
    headers = json.loads(headers_json) if headers_json else {}
    timeout = max(1, min(timeout, 60))

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        resp = await client.request(
            method=method.upper(),
            url=target_url,
            headers=headers,
            content=body.encode("utf-8") if body is not None else None,
        )
        return {
            "status_code": resp.status_code,
            "url": str(resp.url),
            "headers": dict(resp.headers),
            "body": _truncate(resp.text, 10000),
        }


def main() -> None:
    if not MCP_SECRET_TOKEN or MCP_SECRET_TOKEN == "CHANGE_ME_TO_A_STRONG_RANDOM_TOKEN":
        raise RuntimeError(
            "MCP_SECRET_TOKEN is not set! Run ./start.sh (Linux/macOS) or double-click "
            "start.bat (Windows) to auto-configure .env before starting."
        )

    mcp_path = f"/mcp/{MCP_SECRET_TOKEN}"
    print("")
    print("============================================================")
    print(f"  VPS Coding MCP Server ({platform.system()}) is LIVE!")
    print("============================================================")
    print(f"  Control Panel: http://127.0.0.1:{MCP_PORT}/dashboard/{MCP_SECRET_TOKEN}")
    print(f"  MCP Endpoint:  http://127.0.0.1:{MCP_PORT}{mcp_path}")
    print(f"  Workspace:     {WORKSPACE_DIR}")
    print("============================================================")
    print("")

    mcp.run(
        transport="http",
        host=MCP_HOST,
        port=MCP_PORT,
        path=mcp_path,
    )


if __name__ == "__main__":
    main()
