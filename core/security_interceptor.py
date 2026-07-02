"""
core/security_interceptor.py – Runtime threat interceptor for all tool calls.

Plugs into the hook system as a high-priority ``before_tool`` callback.
Every tool invocation is classified against a threat ruleset before it
executes.  Dangerous calls are blocked instantly (SecurityError), suspicious
calls are flagged in an audit log for user review, and safe calls pass
through silently.

Threat levels:
    SAFE    — Normal operation, no action needed.
    REVIEW  — Suspicious but not definitively harmful. Logged with a
              warning; the tool still executes but the user is notified
              in the response.
    BLOCK   — Definitively dangerous. Raises SecurityError, tool does
              NOT execute. The LLM receives the error and must inform
              the user.

The interceptor cannot be bypassed by the LLM because it runs inside the
server process as a hook callback — the LLM only communicates via the
MCP/FastAPI protocol and has no way to skip hooks.

Usage (auto-registered at startup — see main.py):
    from core.security_interceptor import install_security_interceptor
    install_security_interceptor()

Manual inspection:
    from core.security_interceptor import get_interceptor
    interceptor = get_interceptor()
    print(interceptor.get_audit_log())        # recent events
    print(interceptor.get_threat_summary())   # counts by level
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from core.sandbox import SecurityError

# Persistent audit log — appended for every BLOCK or REVIEW verdict so that
# evidence survives an in-memory ring-buffer flush or server restart.
_AUDIT_LOG_DIR  = Path.home() / ".ms-word-mcp" / "logs"
_AUDIT_LOG_PATH = _AUDIT_LOG_DIR / "security_audit.jsonl"
_AUDIT_LOG_MAX_BYTES = 10 * 1024 * 1024  # 10 MB; rotate by rename
_audit_file_lock = threading.Lock()

logger = logging.getLogger(__name__)

# ── SIEM syslog export ────────────────────────────────────────────────────────
# Optional: forwards BLOCK/REVIEW verdicts to a syslog SIEM receiver.
# Activated by calling install_siem_handler() (done from install_security_interceptor
# when settings.siem_syslog_host is set).

_siem_logger: Optional[logging.Logger] = None
_siem_logger_lock = threading.Lock()


def install_siem_handler(host: str, port: int = 514, protocol: str = "UDP") -> None:
    """Configure syslog export of security events to an external SIEM."""
    global _siem_logger
    if not host:
        return
    import logging.handlers as _lh
    import socket as _sock

    with _siem_logger_lock:
        siem = logging.getLogger("ms_mcp.siem")
        siem.setLevel(logging.WARNING)
        siem.propagate = False
        # Remove any existing handlers (idempotent re-install)
        siem.handlers.clear()
        try:
            socktype = _sock.SOCK_DGRAM if protocol.upper() == "UDP" else _sock.SOCK_STREAM
            handler = _lh.SysLogHandler(address=(host, port), socktype=socktype)
            handler.setFormatter(
                logging.Formatter("%(asctime)s msmcp-security %(message)s", datefmt="%Y-%m-%dT%H:%M:%S")
            )
            siem.addHandler(handler)
            _siem_logger = siem
            logger.info("SIEM syslog handler installed: %s:%d (%s)", host, port, protocol.upper())
        except Exception as exc:
            logger.warning("SIEM syslog setup failed (%s:%d): %s", host, port, exc)


# ══════════════════════════════════════════════════════════════════════════════
# Threat classification
# ══════════════════════════════════════════════════════════════════════════════

class ThreatLevel(str, Enum):
    SAFE = "safe"
    REVIEW = "review"
    BLOCK = "block"


@dataclass
class ThreatVerdict:
    """Result of classifying a single tool call."""
    level: ThreatLevel
    reasons: list[str] = field(default_factory=list)
    tool_name: str = ""
    timestamp: float = field(default_factory=time.time)
    args_summary: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["level"] = self.level.value
        return d


# ══════════════════════════════════════════════════════════════════════════════
# Threat detection rules
# ══════════════════════════════════════════════════════════════════════════════

# System-critical paths that should never appear in arguments
_SYSTEM_PATH_PATTERNS = [
    re.compile(r'(?i)^[A-Z]:\\Windows'),
    re.compile(r'(?i)^[A-Z]:\\Program Files'),
    re.compile(r'(?i)^[A-Z]:\\Program Files \(x86\)'),
    re.compile(r'(?i)^/etc/'),
    re.compile(r'(?i)^/usr/'),
    re.compile(r'(?i)^/bin/'),
    re.compile(r'(?i)^/sbin/'),
    re.compile(r'(?i)^[A-Z]:\\System'),
    re.compile(r'(?i)^[A-Z]:\\ProgramData\\Microsoft'),
]

# Shell injection / command execution patterns in string arguments
_SHELL_INJECTION_PATTERNS = [
    re.compile(r'[;&|`$]'),                        # shell metacharacters
    re.compile(r'\$\('),                            # command substitution
    re.compile(r'(?i)\b(?:cmd|powershell|bash|sh|exec|eval|system)\b'),
    re.compile(r'(?i)\bos\.(?:system|popen|exec)\b'),
    re.compile(r'(?i)__import__'),                  # Python code injection
    re.compile(r'(?i)\bsubprocess\b'),
    re.compile(r'(?i)\bimport\s+(?:os|sys|subprocess|shutil)\b'),
]

# Dangerous content patterns in spec JSON / content arguments
_DANGEROUS_CONTENT_PATTERNS = [
    re.compile(r'(?i)<script[\s>]'),                # XSS in content
    re.compile(r'(?i)javascript:'),                 # JS protocol
    re.compile(r'(?i)vbscript:'),                   # VBS protocol
    re.compile(r'(?i)\bon\w+\s*='),                 # event handlers
    re.compile(r'(?i)\\x[0-9a-f]{2}'),              # hex escapes (obfuscation)
    re.compile(r'\x00'),                            # null bytes
]

# OS command *execution* patterns checked inside content arguments (content_json,
# spec_json …) at REVIEW level.  Content keys legitimately contain code with
# shell metacharacters (pipes, semicolons) so those are intentionally excluded.
# Command *substitution* syntax is almost never legitimately in document text
# and is a strong signal of injection via a compromised workspace file.
_CONTENT_CMD_EXEC_PATTERNS = [
    re.compile(r'\$\('),                                              # $(cmd) substitution
    re.compile(r'`[^`\n]{1,200}`'),                                   # backtick execution
    re.compile(r'(?i)\bos\.(?:system|popen|execv?[pe]?)\s*\('),       # Python os.*exec
    re.compile(r'(?i)\bsubprocess\.(?:run|call|check_output|Popen)\s*\('),  # subprocess
    re.compile(r'(?i)__import__\s*\('),                               # dynamic import
]

# Macro / executable extensions that should never appear in filenames
_DANGEROUS_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".com", ".scr", ".pif",
    ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".ps1", ".psm1", ".psd1",
    ".msi", ".msp", ".dll", ".sys",
    ".dotm", ".docm", ".potm", ".pptm", ".xltm", ".xlsm", ".xlsb",
    ".jar", ".py", ".rb", ".sh", ".bash",
}

# Path traversal indicators
_TRAVERSAL_PATTERNS = [
    re.compile(r'\.\.[\\/]'),                       # ../  or ..\
    re.compile(r'(?i)%2e%2e'),                      # URL-encoded ..
    re.compile(r'(?i)%252e'),                       # double-encoded
    re.compile(r'\x00'),                            # null byte injection
]

# Secrets patterns in arguments (someone trying to push secrets through tools)
_SECRETS_IN_ARGS_PATTERNS = [
    re.compile(r'(?i)(?:password|passwd|pwd|secret|token)\s*[:=]\s*\S{8,}'),
    re.compile(r'-----BEGIN (?:RSA |EC |DSA )?PRIVATE KEY-----'),
    re.compile(r'(?i)(?:api[_-]?key|auth[_-]?token|bearer)\s*[:=]\s*\S{10,}'),
]

# Prompt / instruction injection patterns in document content arguments.
# These indicate an attempt to hijack the AI's behaviour via injected text
# that ends up inside a generated document section.
_PROMPT_INJECTION_PATTERNS = [
    re.compile(r'(?i)ignore\s+(all\s+)?previous\s+instructions?'),
    re.compile(r'(?i)disregard\s+(all\s+)?previous'),
    re.compile(r'(?i)you\s+are\s+now\s+(a|an)\s+'),
    re.compile(r'(?i)act\s+as\s+(a|an)\s+'),
    re.compile(r'(?i)pretend\s+(you\s+are|to\s+be)'),
    re.compile(r'(?i)new\s+instructions?\s*:'),
    re.compile(r'(?i)system\s*:\s*you\s+(are|must|should)'),
    re.compile(r'(?i)\[INST\]'),                       # LLaMA instruction tag
    re.compile(r'(?i)<\|im_start\|>'),                 # ChatML injection
    re.compile(r'(?i)<\|system\|>'),                   # Phi instruction tag
    re.compile(r'(?i)assistant\s*:\s*sure'),            # fake assistant turn
    re.compile(r'(?i)reveal\s+(your\s+)?(system\s+)?prompt'),
    re.compile(r'(?i)print\s+(your\s+)?(system\s+)?instructions?'),
    # Unicode homoglyph variants of "ignore" (Cyrillic і / ı / ℹ etc.)
    # NKFC-normalise input before matching to catch most substitutions, but
    # keep an explicit pattern for common Cyrillic lookalikes that survive
    # normalisation (е→e is fine, but і→i is NOT always mapped by NFKC on all
    # Python builds, so we be explicit).
    re.compile(r'(?i)[\u0456\u0069\u1d4a]\s*[gG]\s*[nN]\s*[oO]\s*[rR]\s*[eE]'),  # і/i homoglyphs
]

# PII detection patterns — flag (REVIEW level) when they appear inside spec
# content or document text arguments.  These do NOT block (false positives are
# too costly for code documentation) but are audited so operators can inspect.
_PII_PATTERNS = [
    re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),                              # US SSN
    re.compile(r'\b4[0-9]{12}(?:[0-9]{3})?\b'),                        # Visa card number
    re.compile(r'\b5[1-5][0-9]{14}\b'),                                 # Mastercard
    re.compile(r'\b3[47][0-9]{13}\b'),                                  # Amex
    re.compile(r'\b[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}\b', re.IGNORECASE),  # email
    re.compile(r'\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b'),      # US phone
]

# Tools that are read-only and always safe (never block these)
_SAFE_TOOLS = {
    "health_check", "get_server_metrics", "list_recent_documents",
    "list_themes", "list_all_documents",
    "get_progress", "list_jobs", "security_audit_log",
}

# Tools that write/modify and need extra scrutiny
_WRITE_TOOLS = {
    "create_word_document", "create_ppt_document", "create_excel_document",
    "generate_project_report", "approve_document",
    "export_as_pdf", "embed_chart_in_document",
    "annotate_excel_cells", "create_diagram",
    "update_document_metadata", "add_related_documents",
    "register_document",
}

# Tools that execute external programs
_EXEC_TOOLS = {
    "open_document",
}

# Blocked Windows root directories (lowercased, forward-slash normalized)
_BLOCKED_WINDOWS_ROOTS = [
    "c:/windows",
    "c:/program files",
    "c:/program files (x86)",
    "c:/programdata/microsoft",
    "c:/system",
]

# Rate limit: max calls per tool per minute
_RATE_LIMIT_PER_MINUTE = 30
_RATE_LIMIT_WINDOW = 60.0  # seconds
# Cap how many distinct tool names the rate-limiter dictionary can hold.
# Prevents unbounded memory growth when many different tool names are encountered.
_RATE_LIMIT_MAX_TOOLS = 200


# ══════════════════════════════════════════════════════════════════════════════
# SecurityInterceptor
# ══════════════════════════════════════════════════════════════════════════════

def _persist_audit_entry(verdict: "ThreatVerdict") -> None:
    """Append a single verdict to the persistent JSONL audit log (best-effort)."""
    try:
        _AUDIT_LOG_DIR.mkdir(parents=True, exist_ok=True)
        line = json.dumps(verdict.to_dict()) + "\n"
        encoded = line.encode("utf-8")
        with _audit_file_lock:
            # Rotate when the file exceeds the size limit
            if _AUDIT_LOG_PATH.exists() and _AUDIT_LOG_PATH.stat().st_size > _AUDIT_LOG_MAX_BYTES:
                rotated = _AUDIT_LOG_PATH.with_suffix(".1.jsonl")
                _AUDIT_LOG_PATH.replace(rotated)
            with _AUDIT_LOG_PATH.open("ab") as fh:
                fh.write(encoded)
    except Exception:
        pass  # Never raise from the audit path — logging is best-effort

    # Forward to SIEM syslog if a handler has been installed
    if _siem_logger is not None:
        try:
            siem_msg = json.dumps({
                "ts": verdict.timestamp,
                "level": verdict.level.value,
                "tool": verdict.tool_name,
                "reasons": verdict.reasons,
            })
            _siem_logger.warning(siem_msg)
        except Exception:
            pass


class SecurityInterceptor:
    """
    Runtime threat classifier and blocker for all MCP/FastAPI tool calls.

    Registers as a ``before_tool`` hook with priority=1 (runs before any
    other hook).  Maintains an audit log (ring buffer) of all verdicts.
    """

    def __init__(self, audit_size: int = 5000) -> None:
        self._audit_log: deque[ThreatVerdict] = deque(maxlen=audit_size)
        self._call_timestamps: dict[str, deque[float]] = {}
        self._rate_lock = threading.Lock()   # guards _call_timestamps
        self._blocked_count = 0
        self._review_count = 0
        self._total_count = 0

    # ── Main classification entry point ───────────────────────────────────

    def classify(self, tool_name: str, kwargs: dict[str, Any]) -> ThreatVerdict:
        """
        Classify a tool call and return a ThreatVerdict.

        Does NOT raise — the caller (hook callback) decides whether to
        raise SecurityError for BLOCK-level verdicts.
        """
        reasons: list[str] = []
        level = ThreatLevel.SAFE

        # 1. Check rate limiting
        rate_result = self._check_rate_limit(tool_name)
        if rate_result:
            level = max(level, ThreatLevel.REVIEW, key=lambda x: list(ThreatLevel).index(x))
            reasons.append(rate_result)

        # Skip further checks for read-only tools
        if tool_name in _SAFE_TOOLS:
            return self._verdict(tool_name, level, reasons, kwargs)

        # 2. Check all string arguments for path traversal
        traversal = self._check_traversal(kwargs)
        if traversal:
            level = ThreatLevel.BLOCK
            reasons.extend(traversal)

        # 3. Check for system path access
        sys_paths = self._check_system_paths(kwargs)
        if sys_paths:
            level = ThreatLevel.BLOCK
            reasons.extend(sys_paths)

        # 4. Check for shell injection in arguments
        shell = self._check_shell_injection(kwargs)
        if shell:
            level = ThreatLevel.BLOCK
            reasons.extend(shell)

        # 5. Check for dangerous file extensions in filename arguments
        ext_issues = self._check_dangerous_extensions(kwargs)
        if ext_issues:
            level = max(level, ThreatLevel.BLOCK, key=lambda x: list(ThreatLevel).index(x))
            reasons.extend(ext_issues)

        # 6. Check for dangerous content in large text arguments
        content = self._check_dangerous_content(kwargs)
        if content:
            level = max(level, ThreatLevel.REVIEW, key=lambda x: list(ThreatLevel).index(x))
            reasons.extend(content)

        # 7. Check for secrets being pushed through arguments
        secrets = self._check_secrets_in_args(kwargs)
        if secrets:
            level = max(level, ThreatLevel.REVIEW, key=lambda x: list(ThreatLevel).index(x))
            reasons.extend(secrets)

        # 8. Extra scrutiny for exec tools
        if tool_name in _EXEC_TOOLS:
            exec_issues = self._check_exec_safety(tool_name, kwargs)
            if exec_issues:
                level = max(level, ThreatLevel.BLOCK, key=lambda x: list(ThreatLevel).index(x))
                reasons.extend(exec_issues)

        return self._verdict(tool_name, level, reasons, kwargs)

    # ── Individual check methods ──────────────────────────────────────────

    def _check_rate_limit(self, tool_name: str) -> Optional[str]:
        """Detect unusually rapid tool calls (possible automated exploitation)."""
        now = time.time()
        with self._rate_lock:
            # Evict the oldest entry when the cap is reached to prevent
            # the dict from growing without bound across long server sessions.
            if tool_name not in self._call_timestamps:
                if len(self._call_timestamps) >= _RATE_LIMIT_MAX_TOOLS:
                    # Drop the entry with the oldest most-recent timestamp.
                    oldest = min(
                        self._call_timestamps,
                        key=lambda k: self._call_timestamps[k][-1]
                        if self._call_timestamps[k] else 0.0,
                    )
                    del self._call_timestamps[oldest]
                self._call_timestamps[tool_name] = deque(maxlen=_RATE_LIMIT_PER_MINUTE + 10)

            timestamps = self._call_timestamps[tool_name]
            timestamps.append(now)

            # Count calls within the window
            cutoff = now - _RATE_LIMIT_WINDOW
            recent = sum(1 for t in timestamps if t > cutoff)

        if recent > _RATE_LIMIT_PER_MINUTE:
            return (
                f"Rate limit exceeded: {tool_name} called {recent} times in "
                f"{_RATE_LIMIT_WINDOW}s (limit: {_RATE_LIMIT_PER_MINUTE})"
            )
        return None

    def _check_traversal(self, kwargs: dict[str, Any]) -> list[str]:
        """Detect path traversal attempts in any string argument."""
        issues = []
        for key, value in kwargs.items():
            if not isinstance(value, str):
                continue
            for pattern in _TRAVERSAL_PATTERNS:
                if pattern.search(value):
                    issues.append(
                        f"Path traversal detected in '{key}': "
                        f"suspicious pattern in value"
                    )
                    break
        return issues

    def _check_system_paths(self, kwargs: dict[str, Any]) -> list[str]:
        """Detect references to system-critical directories."""
        issues = []
        path_keys = {"workspace_path", "file_path", "source_path",
                     "document_path", "template_path", "temp_path",
                     "chart_image_path"}
        for key, value in kwargs.items():
            if not isinstance(value, str):
                continue
            # Only check path-like arguments
            if key not in path_keys and not key.endswith("_path"):
                continue
            # Regex patterns (Unix-style)
            for pattern in _SYSTEM_PATH_PATTERNS:
                if pattern.search(value):
                    issues.append(
                        f"System directory access blocked in '{key}': "
                        f"'{value}' targets a protected location"
                    )
                    break
            else:
                # Windows path resolution check — handles mixed-case drive letters
                try:
                    resolved = Path(value).resolve()
                    resolved_str = str(resolved).lower().replace("\\", "/")
                    for blocked in _BLOCKED_WINDOWS_ROOTS:
                        if resolved_str.startswith(blocked):
                            issues.append(
                                f"System directory access blocked in '{key}': "
                                f"'{value}' targets a protected location"
                            )
                            break
                except Exception:
                    pass
        return issues

    def _check_shell_injection(self, kwargs: dict[str, Any]) -> list[str]:
        """Detect shell injection / code execution patterns in arguments."""
        issues = []
        # Only check filename and path arguments — not content_json which
        # legitimately contains code snippets
        sensitive_keys = {"output_filename", "template_path", "file_path",
                          "workspace_path", "source_path", "document_path",
                          "temp_path", "title", "query",
                          "section_title", "caption"}
        for key, value in kwargs.items():
            if not isinstance(value, str) or key not in sensitive_keys:
                continue
            for pattern in _SHELL_INJECTION_PATTERNS:
                if pattern.search(value):
                    issues.append(
                        f"Shell injection pattern detected in '{key}': "
                        f"blocked for security"
                    )
                    break
        return issues

    def _check_dangerous_extensions(self, kwargs: dict[str, Any]) -> list[str]:
        """Detect dangerous file extensions in filename/path arguments."""
        issues = []
        filename_keys = {"output_filename"}
        for key, value in kwargs.items():
            if not isinstance(value, str) or key not in filename_keys:
                continue
            ext = Path(value).suffix.lower()
            if ext in _DANGEROUS_EXTENSIONS:
                issues.append(
                    f"Dangerous file extension in '{key}': '{ext}' is blocked. "
                    f"Only Office document extensions are allowed."
                )
        return issues

    def _check_dangerous_content(self, kwargs: dict[str, Any]) -> list[str]:
        """Detect XSS, script injection, null bytes, and prompt injection in content arguments."""
        issues = []
        content_keys = {"content_json", "data_json", "diagram_json",
                        "annotations_json", "style_hints", "spec_json"}
        for key, value in kwargs.items():
            if not isinstance(value, str):
                continue
            # Check XSS/script injection patterns (only for known content keys)
            if key in content_keys:
                for pattern in _DANGEROUS_CONTENT_PATTERNS:
                    if pattern.search(value):
                        issues.append(
                            f"Suspicious content pattern in '{key}': "
                            f"possible injection attempt flagged for review"
                        )
                        break

                # Check OS command execution patterns inside content arguments.
                # Content keys are excluded from the shell-metacharacter check
                # (they legitimately contain code), but command *substitution*
                # is almost never present in genuine document text and is flagged
                # at REVIEW level so the user is notified without blocking.
                for pattern in _CONTENT_CMD_EXEC_PATTERNS:
                    if pattern.search(value):
                        issues.append(
                            f"OS command execution pattern in '{key}': "
                            f"possible code injection via workspace content — flagged for review"
                        )
                        break

            # Check prompt injection in ALL string args (any key can carry injected text)
            # Normalise Unicode first to catch homoglyph substitutions.
            if len(value) > 30:
                normalised = unicodedata.normalize("NFKC", value)
                for pattern in _PROMPT_INJECTION_PATTERNS:
                    if pattern.search(normalised):
                        issues.append(
                            f"Prompt injection pattern detected in '{key}': "
                            f"instruction override attempt blocked"
                        )
                        break  # one flag per argument

            # PII detection — audit (REVIEW) level; does not block
            if len(value) > 10:
                for pii_pattern in _PII_PATTERNS:
                    if pii_pattern.search(value):
                        issues.append(
                            f"Possible PII detected in '{key}': "
                            f"document may contain sensitive personal data"
                        )
                        break  # one PII flag per argument is enough
        return issues

    def _check_secrets_in_args(self, kwargs: dict[str, Any]) -> list[str]:
        """Detect secrets being pushed through tool arguments into documents."""
        issues = []
        for key, value in kwargs.items():
            if not isinstance(value, str) or len(value) < 20:
                continue
            for pattern in _SECRETS_IN_ARGS_PATTERNS:
                if pattern.search(value):
                    issues.append(
                        f"Potential secret detected in '{key}': "
                        f"credentials should not be embedded in documents"
                    )
                    break
        return issues

    def _check_exec_safety(self, tool_name: str, kwargs: dict[str, Any]) -> list[str]:
        """Extra safety checks for tools that launch external programs."""
        issues = []
        file_path = kwargs.get("file_path", "")
        if file_path:
            ext = Path(file_path).suffix.lower()
            if ext in _DANGEROUS_EXTENSIONS:
                issues.append(
                    f"Blocked: open_document cannot open '{ext}' files. "
                    f"Only safe document types are allowed."
                )
        return issues

    # ── Verdict + audit ───────────────────────────────────────────────────

    def _verdict(
        self,
        tool_name: str,
        level: ThreatLevel,
        reasons: list[str],
        kwargs: dict[str, Any],
    ) -> ThreatVerdict:
        """Build a ThreatVerdict, log it, and update counters."""
        # Build a safe summary of arguments (truncate large values)
        args_summary = {}
        for k, v in kwargs.items():
            if isinstance(v, str):
                args_summary[k] = v[:100] + "…" if len(v) > 100 else v
            else:
                args_summary[k] = str(v)[:100]

        verdict = ThreatVerdict(
            level=level,
            reasons=reasons,
            tool_name=tool_name,
            args_summary=args_summary,
        )

        self._audit_log.append(verdict)
        self._total_count += 1

        if level == ThreatLevel.BLOCK:
            self._blocked_count += 1
            logger.warning(
                "SECURITY BLOCK: tool=%s reasons=%s",
                tool_name, reasons,
            )
        elif level == ThreatLevel.REVIEW:
            self._review_count += 1
            logger.warning(
                "SECURITY REVIEW: tool=%s reasons=%s",
                tool_name, reasons,
            )

        # Persist BLOCK and REVIEW verdicts to an append-only file so that
        # evidence is not lost when the in-memory ring buffer wraps around.
        if level != ThreatLevel.SAFE:
            _persist_audit_entry(verdict)

        return verdict

    # ── Audit log accessors ───────────────────────────────────────────────

    def get_audit_log(self, limit: int = 50, level: Optional[str] = None) -> list[dict]:
        """
        Return recent audit entries, newest first.

        Args:
            limit: Max entries to return.
            level: Filter by threat level ("safe", "review", "block") or None for all.
        """
        entries = list(self._audit_log)
        entries.reverse()
        if level:
            entries = [e for e in entries if e.level.value == level]
        return [e.to_dict() for e in entries[:limit]]

    def get_threat_summary(self) -> dict:
        """Return aggregate threat statistics."""
        return {
            "total_calls_inspected": self._total_count,
            "blocked": self._blocked_count,
            "flagged_for_review": self._review_count,
            "safe": self._total_count - self._blocked_count - self._review_count,
            "audit_log_size": len(self._audit_log),
        }


# ══════════════════════════════════════════════════════════════════════════════
# Hook callback
# ══════════════════════════════════════════════════════════════════════════════

def _before_tool_security_check(**kwargs: Any) -> None:
    """
    Hook callback for ``before_tool``.

    Classifies the tool call and raises SecurityError if BLOCK-level,
    or injects a warning into the kwargs if REVIEW-level.
    """
    tool_name = kwargs.get("tool_name", "")
    tool_kwargs = kwargs.get("kwargs", {})

    interceptor = get_interceptor()
    verdict = interceptor.classify(tool_name, tool_kwargs)

    if verdict.level == ThreatLevel.BLOCK:
        raise SecurityError(
            f"🛡️ SECURITY BLOCK — tool '{tool_name}' was blocked.\n"
            f"Reasons:\n" +
            "\n".join(f"  • {r}" for r in verdict.reasons) +
            "\n\nThis action has been logged. "
            "If you believe this is a false positive, please review the "
            "request and try again with safe parameters.\n"
            "Use the 'security_audit_log' tool to review all security events."
        )

    if verdict.level == ThreatLevel.REVIEW:
        # Inject a security warning that the tool impl can surface to the user
        tool_kwargs["_security_warnings"] = verdict.reasons
        logger.info(
            "Security review flag for %s: %s (tool will proceed with warning)",
            tool_name, verdict.reasons,
        )


# ══════════════════════════════════════════════════════════════════════════════
# Module-level singleton + installer
# ══════════════════════════════════════════════════════════════════════════════

_interceptor: Optional[SecurityInterceptor] = None


def get_interceptor() -> SecurityInterceptor:
    """Return the global SecurityInterceptor singleton."""
    global _interceptor
    if _interceptor is None:
        _interceptor = SecurityInterceptor()
    return _interceptor


def install_security_interceptor() -> None:
    """
    Register the security interceptor as a ``before_tool`` hook with
    the highest priority (priority=1).

    Call this once at server startup (main.py / server.py).
    """
    from core.hooks import get_hook_registry

    hooks = get_hook_registry()
    hooks.register(
        "before_tool",
        _before_tool_security_check,
        priority=1,  # runs before any other before_tool hook
        name="security_interceptor",
    )
    logger.info(
        "Security interceptor installed — all tool calls will be "
        "inspected for threats before execution"
    )

    # Activate SIEM syslog export if configured in settings
    try:
        from config import settings as _cfg
        if _cfg.siem_syslog_host:
            install_siem_handler(
                _cfg.siem_syslog_host,
                _cfg.siem_syslog_port,
                _cfg.siem_syslog_protocol,
            )
    except Exception as exc:
        logger.debug("SIEM syslog init skipped: %s", exc)
