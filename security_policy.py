"""Security guardrails and atomic file utilities for vps-coding-mcp.

Zero external dependencies (Python stdlib only) so every guardrail can be
independently unit-tested without starting the FastMCP server.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile


MIN_SECRET_TOKEN_LENGTH = 24
PLACEHOLDER_TOKENS = {
    "",
    "CHANGE_ME_TO_A_STRONG_RANDOM_TOKEN",
    "changeme",
    "secret",
    "token",
}

BLOCKED_COMMAND_PATTERNS = [
    # Destructive root deletion variants (rm -rf /, rm -fr /*, --no-preserve-root)
    r"\brm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+(--no-preserve-root\s+)?/(\*|\s|$)",
    r"\brm\s+.*--no-preserve-root",
    r"\bmkfs(\.[a-z0-9]+)?\b",
    r"\bdd\s+if=.*\bof=/dev/",
    r"\bdd\s+if=",
    r":\(\)\s*\{\s*:\|:\s*&\s*\}\s*;\s*:",
    r"\b(shutdown|reboot|poweroff|halt)\b",
    r"\binit\s+[06]\b",
    r">\s*/dev/(sd[a-z]|nvme\d+n\d+|vd[a-z])",
    r"\bchmod\s+-R\s+777\s+/(\s|$)",
    r"\b(curl|wget)\b[^|\n]*\|\s*(ba)?sh\b",
]


def resolve_safe_path(relative_or_abs_path: str, workspace_dir: Path) -> Path:
    """Resolve a path (following symlinks) and guarantee it stays within workspace_dir."""
    root = workspace_dir.resolve()
    raw = Path(relative_or_abs_path)
    target = raw.resolve() if raw.is_absolute() else (root / raw).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"Access denied: '{target}' is outside WORKSPACE_DIR '{root}'."
        ) from exc
    return target


def check_command_safety(command: str) -> None:
    """Raise ValueError if a shell command matches a destructive or unsafe pattern."""
    for pattern in BLOCKED_COMMAND_PATTERNS:
        if re.search(pattern, command, flags=re.IGNORECASE):
            raise ValueError(
                f"Blocked potentially destructive command matching pattern: {pattern}"
            )


def validate_secret_token(token: str) -> None:
    """Ensure MCP_SECRET_TOKEN is set, non-placeholder, and at least 24 characters."""
    cleaned = (token or "").strip()
    if cleaned in PLACEHOLDER_TOKENS:
        raise RuntimeError(
            "MCP_SECRET_TOKEN is not set! Run ./setup.sh or set a strong random "
            "MCP_SECRET_TOKEN in .env before exposing this server."
        )
    if len(cleaned) < MIN_SECRET_TOKEN_LENGTH:
        raise RuntimeError(
            f"MCP_SECRET_TOKEN must be at least {MIN_SECRET_TOKEN_LENGTH} characters "
            f"(got {len(cleaned)}). Generate one with: openssl rand -hex 32"
        )
    if any(ch.isspace() for ch in cleaned):
        raise RuntimeError("MCP_SECRET_TOKEN must not contain whitespace characters.")


def mask_secret_in_text(text: str, secret: str) -> str:
    """Replace any occurrence of secret in logs/output with a redacted placeholder."""
    cleaned = (secret or "").strip()
    if not cleaned:
        return text
    return text.replace(cleaned, "<redacted>")


def atomic_write_text(target: Path, content: str, encoding: str = "utf-8") -> None:
    """Atomically write text to target using a same-directory temp file + os.replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".tmp_mcp_")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
