"""
VPS & Local Coding + 3D Motion Graphics + Pro Video Editing MCP Server
(Cross-Platform: Linux, macOS & Windows + Built-in Web Control Panel)
----------------------------------------------------------------------
A full coding-agent, 3D motion-graphics studio, CapCut-style pro video
editor, and tool/package installer exposed via Model Context Protocol
(FastMCP Streamable HTTP).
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
import sys
import tempfile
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

import video_editor as ve

APP_ROOT = Path(__file__).resolve().parent
ENV_FILE = APP_ROOT / ".env"
load_dotenv(ENV_FILE)

IS_WINDOWS = os.name == "nt"

MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8765"))
MCP_SECRET_TOKEN = os.getenv("MCP_SECRET_TOKEN", "").strip()
_raw_workspace = os.getenv("WORKSPACE_DIR", "").strip()
WORKSPACE_DIR = Path(_raw_workspace if _raw_workspace else os.path.expanduser("~")).resolve()
ALLOW_TOOL_INSTALL = os.getenv("ALLOW_TOOL_INSTALL", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
CMD_TIMEOUT_SECONDS = int(os.getenv("CMD_TIMEOUT_SECONDS", "60"))
MAX_OUTPUT_CHARS = int(os.getenv("MAX_OUTPUT_CHARS", "20000"))

LOGS_DIR = APP_ROOT / ".mcp_logs"
PREVIEWS_DIR = APP_ROOT / ".mcp_previews"
LOGS_DIR.mkdir(parents=True, exist_ok=True)
PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

WEBGL_LAUNCH_ARGS = [
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-webgl",
    "--ignore-gpu-blocklist",
]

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

SAFE_PACKAGE_RE = re.compile(r"^[a-zA-Z0-9._@/:+\[\],>=<~=-]+$")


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
        "Full cross-platform remote coding, 3D motion graphics, CapCut-style video editing, "
        "and self-installing tool server (Linux, macOS, Windows). "
        "If a required CLI or library is missing, call check_installed_tools and install_tool "
        "(supports apt, pip, npm, winget, playwright) when ALLOW_TOOL_INSTALL is enabled. "
        "Coding: list_directory, search_files, read_file, edit_file, write_file, start_app, wait_for_port, "
        "get_app_logs, preview_page, inspect_page, interact_and_preview. "
        "3D Motion Graphics: create_3d_scene_template, preview_3d_frame, render_3d_video. "
        "Pro Video Editing: probe_video, preview_video_frame, trim_and_speed_video, concat_with_transitions, "
        "color_grade_and_effects, add_subtitles_and_text, mix_audio_tracks, resize_for_platform, overlay_pip_or_watermark."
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


def _update_latest_video(video_file: Path) -> None:
    try:
        shutil.copy2(video_file, PREVIEWS_DIR / "latest_video.mp4")
    except Exception:
        pass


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
            "allow_tool_install": ALLOW_TOOL_INSTALL,
            "running_apps": sum(1 for app in MANAGED_APPS.values() if app.is_running()),
            "has_ffmpeg": shutil.which("ffmpeg") is not None,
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
  <title>VPS Coding & Video Studio MCP</title>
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
    <h1>VPS Coding & Video Studio MCP</h1>
    <p>Enter your <code>MCP_SECRET_TOKEN</code> (from your terminal or <code>.env</code> file) to open the Control Panel, copy your Gemini Connector URL, manage permissions & running apps, and watch rendered videos.</p>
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
    has_video = (PREVIEWS_DIR / "latest_video.mp4").exists()
    safe_ws = html.escape(str(WORKSPACE_DIR))
    safe_token = html.escape(token)
    checked_attr = "checked" if ALLOW_TOOL_INSTALL else ""
    ts = int(time.time())

    preview_html = (
        f'<img class="preview" src="/api/{safe_token}/preview/latest?t={ts}" alt="Latest preview">'
        if has_preview
        else '<p style="color:#64748b;">No preview captured yet. Ask Gemini to preview a web app, 3D scene, or video frame.</p>'
    )
    video_html = (
        f'<video class="preview" controls src="/api/{safe_token}/video/latest?t={ts}"></video>'
        f'<div style="margin-top:10px;"><a class="btn btn-secondary" download="studio_output.mp4" href="/api/{safe_token}/video/latest?t={ts}">Download Latest MP4</a></div>'
        if has_video
        else '<p style="color:#64748b;">No video rendered or edited yet. Ask Gemini to create a 3D motion graphic or edit a video.</p>'
    )

    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Control Panel · VPS Coding & Video Studio MCP</title>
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
    img.preview, video.preview {{ width: 100%; border-radius: 12px; border: 1px solid #334155; margin-top: 10px; background: #020617; }}
    .toast {{ color: #4ade80; font-size: 13px; margin-left: 8px; }}
    .check-row {{ display: flex; align-items: center; gap: 10px; margin: 12px 0 16px; color: #e2e8f0; font-size: 14px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <div>
        <h1>VPS Coding & Video Studio MCP</h1>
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
      <h2>2. Workspace & Permission Settings</h2>
      <div class="row" style="margin-bottom:10px;">
        <label style="width:150px;">Workspace Folder</label>
        <input id="wsInput" type="text" value="{safe_ws}">
      </div>
      <div class="row" style="margin-bottom:10px;">
        <label style="width:150px;">Command Timeout (s)</label>
        <input id="timeoutInput" type="number" value="{CMD_TIMEOUT_SECONDS}" min="5" max="300">
      </div>
      <label class="check-row">
        <input id="installToggle" type="checkbox" {checked_attr} style="width:18px;height:18px;">
        <span><strong>Allow AI to install needed tools & packages</strong> (<code>apt</code>, <code>pip</code>, <code>npm</code>, <code>winget</code>, <code>playwright</code>)</span>
      </label>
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
      <h2>4. Latest Rendered / Edited Video</h2>
      <p>Watch and download your latest 3D motion graphic or CapCut-style edited MP4 right here.</p>
      {video_html}
    </div>

    <div class="card">
      <h2>5. Latest Live Preview Screenshot</h2>
      <p>Whenever Gemini previews a web app, 3D scene frame, or video timeline frame, it appears here too.</p>
      {preview_html}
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
          cmd_timeout_seconds: Number(document.getElementById("timeoutInput").value),
          allow_tool_install: document.getElementById("installToggle").checked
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
    """Update WORKSPACE_DIR, CMD_TIMEOUT_SECONDS, and ALLOW_TOOL_INSTALL from the Control Panel."""
    global WORKSPACE_DIR, CMD_TIMEOUT_SECONDS, ALLOW_TOOL_INSTALL

    token = request.path_params.get("token", "")
    if not _is_valid_token(token):
        return JSONResponse({"error": "Forbidden"}, status_code=403)

    body = await request.json()
    new_ws_raw = str(body.get("workspace_dir", "")).strip()
    new_timeout = int(body.get("cmd_timeout_seconds", CMD_TIMEOUT_SECONDS))
    new_allow_install = bool(body.get("allow_tool_install", ALLOW_TOOL_INSTALL))

    if not new_ws_raw:
        return JSONResponse({"error": "Workspace folder cannot be empty."}, status_code=400)

    new_ws = Path(new_ws_raw).expanduser().resolve()
    if not new_ws.exists() or not new_ws.is_dir():
        return JSONResponse({"error": f"Folder does not exist: {new_ws}"}, status_code=400)

    new_timeout = max(5, min(new_timeout, 300))
    WORKSPACE_DIR = new_ws
    CMD_TIMEOUT_SECONDS = new_timeout
    ALLOW_TOOL_INSTALL = new_allow_install
    _save_env_values(
        {
            "WORKSPACE_DIR": str(WORKSPACE_DIR),
            "CMD_TIMEOUT_SECONDS": str(CMD_TIMEOUT_SECONDS),
            "ALLOW_TOOL_INSTALL": "true" if ALLOW_TOOL_INSTALL else "false",
        }
    )
    return JSONResponse(
        {
            "status": "ok",
            "message": f"Saved! Workspace: {WORKSPACE_DIR} | Tool Install: {'ON' if ALLOW_TOOL_INSTALL else 'OFF'}",
            "workspace_dir": str(WORKSPACE_DIR),
            "cmd_timeout_seconds": CMD_TIMEOUT_SECONDS,
            "allow_tool_install": ALLOW_TOOL_INSTALL,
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


@mcp.custom_route("/api/{token}/video/latest", methods=["GET"])
async def latest_video_api(request: Request) -> FileResponse | JSONResponse:
    token = request.path_params.get("token", "")
    if not _is_valid_token(token):
        return JSONResponse({"error": "Forbidden"}, status_code=403)
    video_file = PREVIEWS_DIR / "latest_video.mp4"
    if not video_file.exists():
        return JSONResponse({"error": "No rendered video available yet."}, status_code=404)
    return FileResponse(video_file, media_type="video/mp4")


# ============================================================================
# 1. File, Codebase & Tool Installer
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
    """Return host system metrics (OS, disk usage, Python/Node/Playwright/FFmpeg availability & permissions)."""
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
        "allow_tool_install": ALLOW_TOOL_INSTALL,
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "has_git": shutil.which("git") is not None,
        "has_node": shutil.which("node") is not None,
        "has_npm": shutil.which("npm") is not None,
        "has_playwright": has_playwright,
        "has_ffmpeg": shutil.which("ffmpeg") is not None,
        "has_ffprobe": shutil.which("ffprobe") is not None,
        "has_winget": shutil.which("winget") is not None,
        "has_apt": shutil.which("apt-get") is not None,
        "managed_apps_running": sum(1 for a in MANAGED_APPS.values() if a.is_running()),
    }


@mcp.tool()
def check_installed_tools(tools_json: str | None = None) -> dict[str, Any]:
    """
    Check whether common CLI tools are installed on this machine (and where they live).
    Optionally pass tools_json as a JSON array (e.g. '["ffmpeg", "node", "imagemagick"]').
    """
    default_tools = [
        "python3" if not IS_WINDOWS else "python",
        "git",
        "node",
        "npm",
        "npx",
        "ffmpeg",
        "ffprobe",
        "curl",
        "cloudflared",
        "sox",
        "convert",
    ]
    tools = json.loads(tools_json) if tools_json else default_tools
    if not isinstance(tools, list):
        return {"error": "tools_json must be a JSON array of tool names."}

    results: dict[str, Any] = {}
    for t in tools:
        name = str(t).strip()
        found = shutil.which(name)
        results[name] = {"installed": found is not None, "path": found}
    return {
        "platform": platform.system(),
        "allow_tool_install": ALLOW_TOOL_INSTALL,
        "tools": results,
    }


@mcp.tool()
def install_tool(
    package: str,
    manager: str = "auto",
    cwd: str = ".",
    global_install: bool = True,
    timeout: int = 300,
) -> dict[str, Any]:
    """
    Install a needed tool, CLI, or library when ALLOW_TOOL_INSTALL=true.
    - package: package name/spec (e.g. 'ffmpeg', 'pillow', 'typescript', 'Gyan.FFmpeg', 'chromium').
    - manager: 'auto', 'pip', 'apt', 'npm', 'winget', or 'playwright'.
    - cwd: project folder (used when manager='npm' and global_install=False).
    - timeout: max install time in seconds (default 300).
    """
    if not ALLOW_TOOL_INSTALL:
        return {
            "error": (
                "Tool installation is currently disabled (ALLOW_TOOL_INSTALL=false). "
                "Enable it in the Web Control Panel or set ALLOW_TOOL_INSTALL=true in .env."
            )
        }

    pkg = package.strip()
    if not pkg or not SAFE_PACKAGE_RE.match(pkg):
        return {"error": f"Invalid package name: '{package}'"}

    mgr = manager.lower().strip()
    if mgr == "auto":
        mgr = "winget" if IS_WINDOWS else "apt"

    timeout = max(15, min(int(timeout), 600))
    work_dir = _resolve_safe_path(cwd)
    env = os.environ.copy()

    if mgr == "pip":
        cmd = [sys.executable, "-m", "pip", "install", pkg]
    elif mgr == "playwright":
        cmd = [sys.executable, "-m", "playwright", "install", pkg]
    elif mgr == "npm":
        npm_bin = shutil.which("npm.cmd" if IS_WINDOWS else "npm") or shutil.which("npm")
        if not npm_bin:
            return {"error": "npm is not installed. Install Node.js first."}
        cmd = [npm_bin, "install", "-g", pkg] if global_install else [npm_bin, "install", pkg]
    elif mgr == "apt":
        if IS_WINDOWS:
            return {"error": "apt is only available on Debian/Ubuntu Linux. Use manager='winget' or 'pip' on Windows."}
        apt_bin = shutil.which("apt-get")
        if not apt_bin:
            return {"error": "apt-get not found on this Linux distribution."}
        env["DEBIAN_FRONTEND"] = "noninteractive"
        is_root = hasattr(os, "geteuid") and os.geteuid() == 0
        prefix = [] if is_root else ["sudo", "-n"]
        # Run apt-get update first, then install
        subprocess.run(
            prefix + [apt_bin, "update", "-y"],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        cmd = prefix + [apt_bin, "install", "-y", pkg]
    elif mgr == "winget":
        if not IS_WINDOWS:
            return {"error": "winget is only available on Windows. Use manager='apt' or 'pip' on Linux."}
        winget_bin = shutil.which("winget")
        if not winget_bin:
            return {"error": "winget not found on this Windows machine."}
        cmd = [
            winget_bin,
            "install",
            "--id",
            pkg,
            "-e",
            "--accept-package-agreements",
            "--accept-source-agreements",
            "--silent",
        ]
    else:
        return {"error": f"Unsupported manager '{manager}'. Use: auto, pip, apt, npm, winget, playwright."}

    t0 = time.time()
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(work_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return {
            "status": "installed" if proc.returncode == 0 else "failed",
            "manager": mgr,
            "package": pkg,
            "exit_code": proc.returncode,
            "elapsed_sec": round(time.time() - t0, 2),
            "stdout": _truncate(proc.stdout, 8000),
            "stderr": _truncate(proc.stderr, 8000),
        }
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "manager": mgr, "package": pkg, "error": f"Timed out after {timeout}s"}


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
    """Start or restart a background application or dev server (Linux, macOS & Windows)."""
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
    """Open a URL in headless Chromium and return a live PNG screenshot for visual inspection."""
    from playwright.async_api import async_playwright

    target_url = _validate_preview_url(url)
    viewport_width = max(320, min(viewport_width, 2560))
    viewport_height = max(320, min(viewport_height, 2560))
    wait_ms = max(0, min(wait_ms, 15000))

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=WEBGL_LAUNCH_ARGS)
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
    """Collect HTTP status, console errors/warnings, JS exceptions, failed 4xx/5xx requests, and DOM elements."""
    from playwright.async_api import async_playwright

    target_url = _validate_preview_url(url)
    wait_ms = max(0, min(wait_ms, 15000))

    console_errors: list[str] = []
    console_warnings: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[dict[str, Any]] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=WEBGL_LAUNCH_ARGS)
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
    """Run a JSON array of UI interactions (click, fill, press, scroll, wait_for_selector, wait_ms) and return PNG screenshot."""
    from playwright.async_api import async_playwright

    target_url = _validate_preview_url(url)
    actions = json.loads(actions_json)
    if not isinstance(actions, list):
        raise ValueError("actions_json must be a JSON array of action objects.")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=WEBGL_LAUNCH_ARGS)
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


# ============================================================================
# 4. 3D Motion Graphics Video Studio (Three.js + Playwright WebGL + FFmpeg)
# ============================================================================


@mcp.tool()
def create_3d_scene_template(
    output_path: str = "scenes/demo_3d.html",
    title: str = "3D Motion Graphics",
    subtitle: str = "Rendered with Three.js + VPS Coding MCP",
    accent_color: str = "#38bdf8",
    bg_color: str = "#070b1a",
) -> str:
    """Generate a ready-to-render Three.js 3D motion graphics HTML scene with window.renderFrame(frame, totalFrames, timeSec)."""
    target = _resolve_safe_path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)
    safe_accent = html.escape(accent_color)
    safe_bg = html.escape(bg_color)

    template = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{safe_title}</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{ width: 100%; height: 100%; overflow: hidden; background: {safe_bg}; font-family: system-ui, -apple-system, 'Segoe UI', sans-serif; }}
    canvas {{ display: block; width: 100%; height: 100%; }}
    .overlay {{
      position: fixed; inset: 0; display: flex; flex-direction: column;
      align-items: center; justify-content: flex-end; padding-bottom: 10%;
      pointer-events: none; text-align: center;
    }}
    .title {{
      font-size: clamp(32px, 5vw, 76px); font-weight: 800; letter-spacing: -0.02em;
      color: #f8fafc; text-shadow: 0 8px 32px rgba(0,0,0,0.65);
      opacity: 0; transform: translateY(28px);
    }}
    .subtitle {{
      margin-top: 12px; font-size: clamp(16px, 2vw, 28px); font-weight: 500;
      color: {safe_accent}; text-shadow: 0 4px 18px rgba(0,0,0,0.6);
      opacity: 0; transform: translateY(20px);
    }}
  </style>
</head>
<body>
  <div class="overlay">
    <div id="title" class="title">{safe_title}</div>
    <div id="subtitle" class="subtitle">{safe_subtitle}</div>
  </div>

  <script src="https://cdn.jsdelivr.net/npm/three@0.169.0/build/three.min.js"></script>
  <script>
    const scene = new THREE.Scene();
    scene.fog = new THREE.FogExp2("{safe_bg}", 0.08);

    const camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 0.1, 100);
    camera.position.set(0, 1.2, 6.5);

    const renderer = new THREE.WebGLRenderer({{ antialias: true, preserveDrawingBuffer: true }});
    renderer.setSize(window.innerWidth, window.innerHeight);
    renderer.setPixelRatio(1);
    renderer.setClearColor("{safe_bg}", 1);
    document.body.appendChild(renderer.domElement);

    const ambient = new THREE.AmbientLight(0xffffff, 0.55);
    scene.add(ambient);

    const keyLight = new THREE.DirectionalLight(0xffffff, 1.8);
    keyLight.position.set(5, 8, 6);
    scene.add(keyLight);

    const rimLight = new THREE.PointLight("{safe_accent}", 5.0, 25);
    rimLight.position.set(-4, 2, -2);
    scene.add(rimLight);

    const heroGroup = new THREE.Group();
    const knotGeo = new THREE.TorusKnotGeometry(1.1, 0.34, 180, 28);
    const knotMat = new THREE.MeshStandardMaterial({{
      color: "{safe_accent}",
      metalness: 0.55,
      roughness: 0.2,
      emissive: "{safe_accent}",
      emissiveIntensity: 0.18
    }});
    const heroMesh = new THREE.Mesh(knotGeo, knotMat);
    heroGroup.add(heroMesh);

    const ringGeo = new THREE.TorusGeometry(2.2, 0.035, 16, 100);
    const ringMat = new THREE.MeshStandardMaterial({{ color: 0xe2e8f0, metalness: 0.8, roughness: 0.15 }});
    const ring1 = new THREE.Mesh(ringGeo, ringMat);
    const ring2 = new THREE.Mesh(ringGeo, ringMat);
    ring1.rotation.x = Math.PI / 3;
    ring2.rotation.y = Math.PI / 3;
    heroGroup.add(ring1, ring2);
    scene.add(heroGroup);

    const particleCount = 240;
    const positions = new Float32Array(particleCount * 3);
    for (let i = 0; i < particleCount; i++) {{
      const angle = (i / particleCount) * Math.PI * 12;
      const radius = 3.2 + (i % 7) * 0.65;
      positions[i * 3] = Math.cos(angle) * radius;
      positions[i * 3 + 1] = ((i % 19) - 9) * 0.45;
      positions[i * 3 + 2] = Math.sin(angle) * radius - 2.0;
    }}
    const pGeo = new THREE.BufferGeometry();
    pGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    const pMat = new THREE.PointsMaterial({{ color: "{safe_accent}", size: 0.06, transparent: true, opacity: 0.85 }});
    const particles = new THREE.Points(pGeo, pMat);
    scene.add(particles);

    const titleEl = document.getElementById("title");
    const subEl = document.getElementById("subtitle");

    function easeOutCubic(x) {{
      return 1 - Math.pow(1 - Math.max(0, Math.min(1, x)), 3);
    }}

    window.renderFrame = function(frame, totalFrames, t) {{
      const p = totalFrames > 1 ? frame / (totalFrames - 1) : 0;

      heroMesh.rotation.x = t * 0.65;
      heroMesh.rotation.y = t * 0.95;
      ring1.rotation.z = t * 0.5;
      ring2.rotation.x = -t * 0.4;
      heroGroup.position.y = Math.sin(t * 1.8) * 0.18 + 0.35;
      particles.rotation.y = t * 0.18;

      camera.position.x = Math.sin(p * Math.PI * 2 * 0.35) * 1.4;
      camera.position.z = 6.8 - Math.sin(p * Math.PI) * 1.1;
      camera.lookAt(0, 0.25, 0);

      const titleProg = easeOutCubic((t - 0.3) / 0.9);
      const subProg = easeOutCubic((t - 0.7) / 0.9);
      titleEl.style.opacity = titleProg.toFixed(3);
      titleEl.style.transform = `translateY(${{(1 - titleProg) * 28}}px)`;
      subEl.style.opacity = subProg.toFixed(3);
      subEl.style.transform = `translateY(${{(1 - subProg) * 20}}px)`;

      renderer.render(scene, camera);
    }};

    window.renderFrame(0, 150, 0);
  </script>
</body>
</html>
"""
    target.write_text(template, encoding="utf-8")
    return f"Created 3D motion graphics scene template at {target}"


@mcp.tool()
async def preview_3d_frame(
    html_path: str,
    time_sec: float = 1.5,
    duration_sec: float = 5.0,
    fps: int = 30,
    width: int = 1280,
    height: int = 720,
) -> Image:
    """Render a single keyframe of a 3D motion graphics HTML scene at time_sec and return a PNG Image."""
    from playwright.async_api import async_playwright

    scene_file = _resolve_safe_path(html_path)
    if not scene_file.is_file():
        raise ValueError(f"Scene HTML file not found: {scene_file}")

    width = max(320, min(width, 3840))
    height = max(320, min(height, 3840))
    fps = max(1, min(fps, 60))
    total_frames = max(1, int(round(duration_sec * fps)))
    frame_idx = max(0, min(total_frames - 1, int(round(time_sec * fps))))

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=WEBGL_LAUNCH_ARGS)
        try:
            page = await browser.new_page(viewport={"width": width, "height": height})
            await page.goto(scene_file.as_uri(), wait_until="networkidle", timeout=30000)
            await page.evaluate(
                "([f, total, t]) => { if (typeof window.renderFrame === 'function') window.renderFrame(f, total, t); }",
                [frame_idx, total_frames, float(time_sec)],
            )
            await page.wait_for_timeout(100)
            png_bytes = await page.screenshot(type="png")
        finally:
            await browser.close()

    (PREVIEWS_DIR / "latest_preview.png").write_bytes(png_bytes)
    return Image(data=png_bytes, format="png")


@mcp.tool()
async def render_3d_video(
    html_path: str,
    output_mp4_path: str = "videos/output_3d.mp4",
    duration_sec: float = 5.0,
    fps: int = 30,
    width: int = 1280,
    height: int = 720,
    audio_path: str | None = None,
) -> dict[str, Any]:
    """Render a deterministic 3D motion graphics MP4 video from a Three.js / WebGL HTML scene using Playwright + FFmpeg."""
    from playwright.async_api import async_playwright

    ffmpeg_bin = ve.require_ffmpeg()
    scene_file = _resolve_safe_path(html_path)
    if not scene_file.is_file():
        return {"error": f"Scene HTML file not found: {scene_file}"}

    out_mp4 = _resolve_safe_path(output_mp4_path)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    audio_file: Path | None = None
    if audio_path:
        audio_file = _resolve_safe_path(audio_path)
        if not audio_file.is_file():
            return {"error": f"Audio file not found: {audio_file}"}

    duration_sec = max(0.5, min(duration_sec, 60.0))
    fps = max(10, min(fps, 60))
    width = max(320, min(width, 2560))
    height = max(320, min(height, 2560))
    width -= width % 2
    height -= height % 2

    total_frames = max(1, int(round(duration_sec * fps)))
    start_ts = time.time()

    with tempfile.TemporaryDirectory(prefix="mcp_3d_frames_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=WEBGL_LAUNCH_ARGS)
            try:
                page = await browser.new_page(viewport={"width": width, "height": height})
                await page.goto(scene_file.as_uri(), wait_until="networkidle", timeout=30000)

                for i in range(total_frames):
                    t = i / fps
                    await page.evaluate(
                        "([f, total, sec]) => { if (typeof window.renderFrame === 'function') window.renderFrame(f, total, sec); }",
                        [i, total_frames, t],
                    )
                    frame_file = tmp_path / f"frame_{i:06d}.png"
                    await page.screenshot(path=str(frame_file), type="png")
            finally:
                await browser.close()

        cmd = [
            ffmpeg_bin,
            "-y",
            "-framerate",
            str(fps),
            "-i",
            str(tmp_path / "frame_%06d.png"),
        ]
        if audio_file:
            cmd.extend(["-i", str(audio_file), "-c:a", "aac", "-b:a", "192k", "-shortest"])

        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "18",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ]
        )

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
        if proc.returncode != 0:
            return {"error": "FFmpeg encoding failed.", "stderr": _truncate(proc.stderr, 4000)}

    _update_latest_video(out_mp4)
    return {
        "status": "rendered",
        "output_mp4": str(out_mp4),
        "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
        "resolution": f"{width}x{height}",
        "fps": fps,
        "duration_sec": duration_sec,
        "total_frames": total_frames,
        "render_time_sec": round(time.time() - start_ts, 2),
        "has_audio": audio_file is not None,
    }


# ============================================================================
# 5. Pro Video Editing Suite (CapCut-Style FFmpeg Tools)
# ============================================================================


@mcp.tool()
def probe_video(video_path: str) -> dict[str, Any]:
    """Inspect a video/audio file (duration, resolution, FPS, codecs, audio streams, bitrate)."""
    target = _resolve_safe_path(video_path)
    if not target.is_file():
        return {"error": f"File not found: {target}"}
    return ve.probe_media(target)


@mcp.tool()
def preview_video_frame(video_path: str, time_sec: float = 1.0) -> Image:
    """Extract a PNG frame from any video at time_sec so Gemini can visually inspect edits, captions, or color grading."""
    target = _resolve_safe_path(video_path)
    if not target.is_file():
        raise ValueError(f"Video file not found: {target}")
    png_bytes = ve.extract_frame_png(target, time_sec)
    (PREVIEWS_DIR / "latest_preview.png").write_bytes(png_bytes)
    return Image(data=png_bytes, format="png")


@mcp.tool()
def trim_and_speed_video(
    input_path: str,
    output_path: str,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    speed: float = 1.0,
) -> dict[str, Any]:
    """Trim a video clip (start_sec to end_sec) and optionally apply speed ramping (0.25x slow-mo to 4.0x timelapse)."""
    src = _resolve_safe_path(input_path)
    dst = _resolve_safe_path(output_path)
    if not src.is_file():
        return {"error": f"Input video not found: {src}"}
    res = ve.trim_and_speed(src, dst, start_sec=start_sec, end_sec=end_sec, speed=speed)
    _update_latest_video(dst)
    return res


@mcp.tool()
def concat_with_transitions(
    clip_paths_json: str,
    output_path: str,
    transition: str = "fade",
    transition_duration: float = 0.5,
    width: int | None = None,
    height: int | None = None,
    fps: int = 30,
) -> dict[str, Any]:
    """Join multiple video clips with CapCut-style smooth xfade transitions and audio crossfades."""
    raw_list = json.loads(clip_paths_json)
    if not isinstance(raw_list, list) or len(raw_list) < 2:
        return {"error": "clip_paths_json must be a JSON array with at least 2 video paths."}
    clips = [_resolve_safe_path(str(p)) for p in raw_list]
    for c in clips:
        if not c.is_file():
            return {"error": f"Clip not found: {c}"}
    dst = _resolve_safe_path(output_path)
    res = ve.concat_with_transitions(
        clips,
        dst,
        transition=transition,
        transition_duration=transition_duration,
        width=width,
        height=height,
        fps=fps,
    )
    _update_latest_video(dst)
    return res


@mcp.tool()
def color_grade_and_effects(
    input_path: str,
    output_path: str,
    preset: str = "cinematic",
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    vignette: bool = False,
    sharpen: bool = False,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
) -> dict[str, Any]:
    """Apply CapCut-style cinematic color grading and visual effects."""
    src = _resolve_safe_path(input_path)
    dst = _resolve_safe_path(output_path)
    if not src.is_file():
        return {"error": f"Input video not found: {src}"}
    res = ve.color_grade_and_effects(
        src,
        dst,
        preset=preset,
        brightness=brightness,
        contrast=contrast,
        saturation=saturation,
        vignette=vignette,
        sharpen=sharpen,
        fade_in_sec=fade_in_sec,
        fade_out_sec=fade_out_sec,
    )
    _update_latest_video(dst)
    return res


@mcp.tool()
def add_subtitles_and_text(
    input_path: str,
    output_path: str,
    srt_path: str | None = None,
    title_text: str | None = None,
    title_start_sec: float = 0.0,
    title_end_sec: float = 3.5,
    font_size: int = 48,
    text_color: str = "white",
    position: str = "bottom",
    subtitle_style: str = "capcut_bold",
) -> dict[str, Any]:
    """Burn styled CapCut-like subtitles (.srt) and/or bold title text overlays onto a video."""
    src = _resolve_safe_path(input_path)
    dst = _resolve_safe_path(output_path)
    if not src.is_file():
        return {"error": f"Input video not found: {src}"}
    srt_file = _resolve_safe_path(srt_path) if srt_path else None
    if srt_file and not srt_file.is_file():
        return {"error": f"SRT file not found: {srt_file}"}

    res = ve.add_subtitles_and_text(
        src,
        dst,
        srt_path=srt_file,
        title_text=title_text,
        title_start_sec=title_start_sec,
        title_end_sec=title_end_sec,
        font_size=font_size,
        text_color=text_color,
        position=position,
        subtitle_style=subtitle_style,
    )
    _update_latest_video(dst)
    return res


@mcp.tool()
def mix_audio_tracks(
    video_path: str,
    output_path: str,
    voiceover_path: str | None = None,
    bgm_path: str | None = None,
    original_volume: float = 1.0,
    voiceover_volume: float = 1.0,
    bgm_volume: float = 0.18,
    normalize_loudness: bool = True,
    fade_out_audio_sec: float = 1.0,
) -> dict[str, Any]:
    """Pro multi-track audio mixer: combine video audio, voiceover, and looping BGM with -14 LUFS loudnorm."""
    src = _resolve_safe_path(video_path)
    dst = _resolve_safe_path(output_path)
    if not src.is_file():
        return {"error": f"Video not found: {src}"}
    vo = _resolve_safe_path(voiceover_path) if voiceover_path else None
    bgm = _resolve_safe_path(bgm_path) if bgm_path else None
    if vo and not vo.is_file():
        return {"error": f"Voiceover file not found: {vo}"}
    if bgm and not bgm.is_file():
        return {"error": f"BGM file not found: {bgm}"}

    res = ve.mix_audio_tracks(
        src,
        dst,
        voiceover_path=vo,
        bgm_path=bgm,
        original_volume=original_volume,
        voiceover_volume=voiceover_volume,
        bgm_volume=bgm_volume,
        normalize_loudness=normalize_loudness,
        fade_out_audio_sec=fade_out_audio_sec,
    )
    _update_latest_video(dst)
    return res


@mcp.tool()
def resize_for_platform(
    input_path: str,
    output_path: str,
    platform_preset: str = "shorts",
    blur_background: bool = True,
) -> dict[str, Any]:
    """Reframe video for Shorts/Reels/TikTok (9:16), YouTube (16:9), Square (1:1), or Portrait (4:5)."""
    src = _resolve_safe_path(input_path)
    dst = _resolve_safe_path(output_path)
    if not src.is_file():
        return {"error": f"Input video not found: {src}"}
    res = ve.resize_for_platform(
        src,
        dst,
        platform_preset=platform_preset,
        blur_background=blur_background,
    )
    _update_latest_video(dst)
    return res


@mcp.tool()
def overlay_pip_or_watermark(
    base_video_path: str,
    overlay_path: str,
    output_path: str,
    position: str = "top_right",
    scale_width: int = 320,
    opacity: float = 1.0,
    start_sec: float = 0.0,
    end_sec: float | None = None,
) -> dict[str, Any]:
    """Add a Picture-in-Picture (PiP) video or PNG logo/watermark overlay onto a video."""
    base = _resolve_safe_path(base_video_path)
    ov = _resolve_safe_path(overlay_path)
    dst = _resolve_safe_path(output_path)
    if not base.is_file():
        return {"error": f"Base video not found: {base}"}
    if not ov.is_file():
        return {"error": f"Overlay file not found: {ov}"}
    res = ve.overlay_pip_or_watermark(
        base,
        ov,
        dst,
        position=position,
        scale_width=scale_width,
        opacity=opacity,
        start_sec=start_sec,
        end_sec=end_sec,
    )
    _update_latest_video(dst)
    return res


def main() -> None:
    if not MCP_SECRET_TOKEN or MCP_SECRET_TOKEN == "CHANGE_ME_TO_A_STRONG_RANDOM_TOKEN":
        raise RuntimeError(
            "MCP_SECRET_TOKEN is not set! Run ./start.sh (Linux/macOS) or double-click "
            "start.bat (Windows) to auto-configure .env before starting."
        )

    mcp_path = f"/mcp/{MCP_SECRET_TOKEN}"
    print("")
    print("============================================================")
    print(f"  VPS Coding & Video Studio MCP ({platform.system()}) is LIVE!")
    print("============================================================")
    print(f"  Control Panel: http://127.0.0.1:{MCP_PORT}/dashboard/{MCP_SECRET_TOKEN}")
    print(f"  MCP Endpoint:  http://127.0.0.1:{MCP_PORT}{mcp_path}")
    print(f"  Workspace:     {WORKSPACE_DIR}")
    print(f"  Tool Install:  {'ENABLED' if ALLOW_TOOL_INSTALL else 'DISABLED'}")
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
