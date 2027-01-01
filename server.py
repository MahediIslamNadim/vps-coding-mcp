"""
VPS & Local Coding MCP Server (Cross-Platform: Linux, macOS & Windows)
----------------------------------------------------------------------
A full coding-agent Model Context Protocol (MCP) server built with FastMCP
and Playwright for remote coding, background app management, live headless
browser screenshot previews, console/network error inspection, and interactive
UI testing on Ubuntu/Linux VPS or Windows PCs.
"""

from __future__ import annotations

import fnmatch
import json
import os
import platform
import re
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
from starlette.responses import JSONResponse

load_dotenv()

IS_WINDOWS = os.name == "nt"

MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8765"))
MCP_SECRET_TOKEN = os.getenv("MCP_SECRET_TOKEN", "").strip()
_raw_workspace = os.getenv("WORKSPACE_DIR", "").strip()
WORKSPACE_DIR = Path(_raw_workspace if _raw_workspace else os.path.expanduser("~")).resolve()
CMD_TIMEOUT_SECONDS = int(os.getenv("CMD_TIMEOUT_SECONDS", "60"))
MAX_OUTPUT_CHARS = int(os.getenv("MAX_OUTPUT_CHARS", "20000"))

APP_ROOT = Path(__file__).resolve().parent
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

    # Give the process a brief moment to catch immediate startup crashes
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

    (PREVIEWS_DIR / "latest_interaction.png").write_bytes(png_bytes)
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
            "MCP_SECRET_TOKEN is not set! Run ./setup.sh (Linux/macOS) or "
            "powershell -ExecutionPolicy Bypass -File setup.ps1 (Windows), "
            "or set a strong random MCP_SECRET_TOKEN in .env before starting."
        )

    mcp_path = f"/mcp/{MCP_SECRET_TOKEN}"
    print(f"Starting vps-coding-mcp ({platform.system()}) on http://{MCP_HOST}:{MCP_PORT}{mcp_path}")
    print(f"Workspace root: {WORKSPACE_DIR}")
    print(f"Health check:   http://{MCP_HOST}:{MCP_PORT}/health")

    mcp.run(
        transport="http",
        host=MCP_HOST,
        port=MCP_PORT,
        path=mcp_path,
    )


if __name__ == "__main__":
    main()
