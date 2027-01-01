"""
VPS Coding MCP Server (Streamable HTTP)
---------------------------------------
A lightweight, workspace-scoped Model Context Protocol (MCP) server built with
FastMCP for remote coding, file editing, search, and shell automation on an
Ubuntu / Instabox VPS via Gemini Custom Connectors.
"""

from __future__ import annotations

import fnmatch
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

load_dotenv()

MCP_HOST = os.getenv("MCP_HOST", "0.0.0.0")
MCP_PORT = int(os.getenv("MCP_PORT", "8765"))
MCP_SECRET_TOKEN = os.getenv("MCP_SECRET_TOKEN", "").strip()
WORKSPACE_DIR = Path(os.getenv("WORKSPACE_DIR", os.path.expanduser("~"))).resolve()
CMD_TIMEOUT_SECONDS = int(os.getenv("CMD_TIMEOUT_SECONDS", "60"))
MAX_OUTPUT_CHARS = int(os.getenv("MAX_OUTPUT_CHARS", "20000"))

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
}

BLOCKED_COMMAND_PATTERNS = [
    r"\brm\s+-rf\s+/\s*$",
    r"\brm\s+-rf\s+/\*",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;\s*:",
    r"\bshutdown\b",
    r"\breboot\b",
]

mcp = FastMCP(
    name="vps-coding-mcp",
    instructions=(
        "Remote VPS coding assistant server. Use list_directory, search_files, "
        "read_file, edit_file, write_file, git_status, and run_command to inspect "
        "and build software inside the configured workspace directory."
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
        if re.search(pattern, command):
            raise ValueError(
                f"Blocked potentially destructive command matching pattern: {pattern}"
            )


@mcp.custom_route("/health", methods=["GET"])
async def health_check(_request: Request) -> JSONResponse:
    """Public health check endpoint (never exposes secret token)."""
    return JSONResponse(
        {
            "status": "ok",
            "service": "vps-coding-mcp",
            "workspace": str(WORKSPACE_DIR),
        }
    )


@mcp.tool()
def list_directory(path: str = ".", max_depth: int = 2) -> str:
    """List files and folders inside the VPS workspace up to max_depth."""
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

    updated = original.replace(old_text, new_text) if replace_all else original.replace(old_text, new_text, 1)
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
                    rel = fpath.relative_to(WORKSPACE_DIR)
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
    """Return basic VPS system metrics (OS, disk usage, Python/Node availability)."""
    disk = shutil.disk_usage(WORKSPACE_DIR)
    return {
        "hostname": platform.node(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "workspace": str(WORKSPACE_DIR),
        "disk_total_gb": round(disk.total / (1024**3), 2),
        "disk_free_gb": round(disk.free / (1024**3), 2),
        "has_git": shutil.which("git") is not None,
        "has_node": shutil.which("node") is not None,
        "has_npm": shutil.which("npm") is not None,
    }


def main() -> None:
    if not MCP_SECRET_TOKEN or MCP_SECRET_TOKEN == "CHANGE_ME_TO_A_STRONG_RANDOM_TOKEN":
        raise RuntimeError(
            "MCP_SECRET_TOKEN is not set! Run ./setup.sh or set a strong random "
            "MCP_SECRET_TOKEN in .env before exposing this server."
        )

    mcp_path = f"/mcp/{MCP_SECRET_TOKEN}"
    print(f"Starting vps-coding-mcp on http://{MCP_HOST}:{MCP_PORT}{mcp_path}")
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
