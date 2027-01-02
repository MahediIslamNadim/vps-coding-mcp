"""Command Safety Policy, Workspace Path Guard & Hash-Chained Audit Log for vps-coding-mcp.

Zero-dependency (Python stdlib only) defense-in-depth helpers for remote MCP execution:
  1. Classifies shell commands into `allow`, `require_confirm`, or `deny`.
  2. Enforces workspace root containment and blocks sensitive secret filenames.
  3. Writes a tamper-evident SHA-256 hash-chained JSONL audit log with secret redaction.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Pattern, Tuple

DENY_COMMAND_PATTERNS: Tuple[Tuple[str, Pattern[str]], ...] = (
    ("destructive_root_rm", re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f[a-zA-Z]*\s+/(?:\s|$|\*)")),
    ("fork_bomb", re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;")),
    ("raw_disk_overwrite", re.compile(r"\b(?:mkfs(?:\.[a-z0-9]+)?|dd\s+.*\bof=/dev/(?:sd|nvme|vd|hd))")),
    ("curl_pipe_shell", re.compile(r"\b(?:curl|wget)\b[^|\n]*\|\s*(?:sudo\s+)?(?:ba)?sh\b")),
    ("shadow_or_ssh_key_read", re.compile(r"/etc/shadow\b|\.ssh/id_(?:rsa|ed25519)\b")),
)

CONFIRM_COMMAND_PATTERNS: Tuple[Tuple[str, Pattern[str]], ...] = (
    ("system_reboot_shutdown", re.compile(r"\b(?:reboot|shutdown|poweroff|halt)\b")),
    ("firewall_change", re.compile(r"\b(?:ufw|iptables|nft)\b")),
    ("service_restart_stop", re.compile(r"\bsystemctl\s+(?:stop|disable|mask)\b")),
    ("recursive_chmod_chown", re.compile(r"\b(?:chmod|chown)\s+-R\b")),
)

BLOCKED_SECRET_FILENAMES = frozenset({".env", ".env.local", ".env.production", "id_rsa", "id_ed25519"})
BLOCKED_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")

SECRET_REDACT_PATTERNS: Tuple[Pattern[str], ...] = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9_\-\.=]{8,}", re.IGNORECASE),
    re.compile(r"\b(sk-(?:proj-)?)[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\b(ghp_)[A-Za-z0-9]{12,}"),
    re.compile(r"\b(AIza)[0-9A-Za-z_\-]{16,}"),
)


@dataclass(frozen=True)
class PolicyDecision:
    action: str  # "allow", "require_confirm", "deny"
    rule: str
    reason: str


def evaluate_shell_command(command: str) -> PolicyDecision:
    """Classify a shell command against safety rules."""
    cmd = (command or "").strip()
    if not cmd:
        return PolicyDecision(action="deny", rule="empty_command", reason="Empty command is not allowed.")

    for rule_name, pattern in DENY_COMMAND_PATTERNS:
        if pattern.search(cmd):
            return PolicyDecision(
                action="deny",
                rule=rule_name,
                reason=f"Blocked by security policy ({rule_name}).",
            )

    for rule_name, pattern in CONFIRM_COMMAND_PATTERNS:
        if pattern.search(cmd):
            return PolicyDecision(
                action="require_confirm",
                rule=rule_name,
                reason=f"Requires explicit operator confirmation ({rule_name}).",
            )

    return PolicyDecision(action="allow", rule="safe_default", reason="Allowed.")


def validate_workspace_path(
    workspace_root: Path,
    requested_path: str | Path,
    allow_secret_files: bool = False,
) -> Path:
    """Resolve requested_path and ensure it stays strictly inside workspace_root."""
    root = workspace_root.resolve()
    candidate = (root / Path(requested_path)).resolve()

    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PermissionError(f"Path escapes workspace root: {requested_path}") from exc

    if not allow_secret_files:
        name_lower = candidate.name.lower()
        if name_lower in BLOCKED_SECRET_FILENAMES or name_lower.endswith(BLOCKED_SECRET_SUFFIXES):
            raise PermissionError(f"Access to sensitive secret file is blocked: {candidate.name}")

    return candidate


def redact_sensitive_text(text: str) -> str:
    """Redact tokens and API keys before writing to logs or returning output."""
    out = text or ""
    for pat in SECRET_REDACT_PATTERNS:
        out = pat.sub(r"\1[REDACTED]", out)
    return out


class AuditLogger:
    """Thread-safe SHA-256 hash-chained JSONL audit logger."""

    GENESIS_HASH = "0" * 64

    def __init__(self, log_path: Path) -> None:
        self.log_path = Path(log_path)
        self._lock = threading.RLock()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._last_hash = self._read_last_hash()

    def _read_last_hash(self) -> str:
        if not self.log_path.exists():
            return self.GENESIS_HASH
        last_line = ""
        with self.log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last_line = line.strip()
        if not last_line:
            return self.GENESIS_HASH
        try:
            return str(json.loads(last_line).get("entry_hash", self.GENESIS_HASH))
        except json.JSONDecodeError:
            return self.GENESIS_HASH

    @staticmethod
    def _compute_hash(payload: Dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def log_event(
        self,
        tool_name: str,
        actor: str,
        status: str,
        detail: str = "",
        ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            payload = {
                "ts": round(float(ts if ts is not None else time.time()), 3),
                "tool": tool_name,
                "actor": actor,
                "status": status,
                "detail": redact_sensitive_text(detail),
                "prev_hash": self._last_hash,
            }
            entry_hash = self._compute_hash(payload)
            record = {**payload, "entry_hash": entry_hash}
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, sort_keys=True) + "\n")
            self._last_hash = entry_hash
            return record

    def verify_chain(self) -> Tuple[bool, int]:
        """Verify the entire SHA-256 chain. Returns (is_valid, entry_count)."""
        if not self.log_path.exists():
            return True, 0
        expected_prev = self.GENESIS_HASH
        count = 0
        with self._lock, self.log_path.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    return False, count
                if entry.get("prev_hash") != expected_prev:
                    return False, count
                recorded_hash = entry.get("entry_hash")
                payload = {k: v for k, v in entry.items() if k != "entry_hash"}
                if self._compute_hash(payload) != recorded_hash:
                    return False, count
                expected_prev = recorded_hash
                count += 1
        return True, count
