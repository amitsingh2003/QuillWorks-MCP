"""
core/sandbox.py – Security: workspace isolation and path validation.

Prevents path traversal attacks, secrets leakage, macro-enabled template
loading, and unsafe shell execution.

Usage:
    from core.sandbox import (
        validate_path, validate_output_path, sanitize_filename,
        validate_workspace_path, validate_template_path,
        validate_startfile_target, redact_secrets,
    )
"""

from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path

from config import settings

logger = logging.getLogger(__name__)


class SecurityError(Exception):
    """Raised when a security check fails."""
    pass


class WorkspaceSandbox:
    """
    Ensures file operations stay within workspace boundaries.

    Validates that all read/write paths resolve to authorized directories.
    """

    def __init__(self, workspace_root: Path) -> None:
        self._root = workspace_root.resolve()

    @property
    def root(self) -> Path:
        return self._root

    def validate_read_path(self, path: str | Path) -> Path:
        """
        Ensure a read path is within the workspace.

        Raises SecurityError on path traversal attempt.
        """
        resolved = Path(path).resolve()
        try:
            resolved.relative_to(self._root)
        except ValueError:
            raise SecurityError(
                f"Path traversal blocked: '{path}' resolves outside workspace "
                f"(workspace: {self._root})"
            )
        return resolved


def validate_path(path: str | Path, workspace_root: str | Path) -> Path:
    """
    Validate that a path is within the given workspace root.

    Args:
        path: Path to validate (may be relative or absolute).
        workspace_root: The workspace root to validate against.

    Returns:
        Resolved absolute Path.

    Raises:
        SecurityError: If path escapes the workspace.
    """
    root = Path(workspace_root).resolve()
    resolved = (root / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()

    try:
        resolved.relative_to(root)
    except ValueError:
        raise SecurityError(
            f"Path traversal blocked: '{path}' resolves outside workspace"
        )
    return resolved


def validate_output_path(path: str | Path) -> Path:
    """
    Validate that an output path is in an allowed output directory.

    Allowed directories:
      - settings.output_dir (~/Downloads)
      - System temp directory (for previews)

    Raises SecurityError if path is not in an allowed directory.
    """
    resolved = Path(path).resolve()
    allowed_dirs = {
        settings.output_dir.resolve(),
        Path(tempfile.gettempdir()).resolve(),
    }

    for allowed in allowed_dirs:
        try:
            resolved.relative_to(allowed)
            return resolved
        except ValueError:
            continue

    raise SecurityError(
        f"Output path not in allowed directories: '{path}'. "
        f"Allowed: {[str(d) for d in allowed_dirs]}"
    )


def sanitize_filename(name: str) -> str:
    """
    Remove dangerous characters from filenames.

    Strips path separators, null bytes, and special characters.
    Prevents directory traversal via filename.
    """
    # Strip dangerous characters
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name)
    # Prevent directory traversal
    sanitized = sanitized.replace('..', '_')
    # Strip leading/trailing dots and spaces
    sanitized = sanitized.strip('. ')
    # Limit length
    sanitized = sanitized[:200] if sanitized else "document"
    return sanitized


# Maximum allowed spec sizes (prevent resource exhaustion)
MAX_SPEC_SIZE_BYTES = 5 * 1024 * 1024  # 5MB
MAX_SECTIONS = 100
MAX_SLIDES = 200
MAX_SHEETS = 50
MAX_ROWS_PER_SHEET = 10_000
MAX_NESTING_DEPTH = 10


def validate_spec_size(json_str: str) -> str | None:
    """Validate that a spec JSON is within size limits. Returns error string or None."""
    if len(json_str) > MAX_SPEC_SIZE_BYTES:
        return f"Spec too large: {len(json_str)} bytes (max {MAX_SPEC_SIZE_BYTES})"
    return None


def validate_spec_limits(spec_dict: dict, doc_type: str = "word") -> str | None:
    """
    Validate spec content limits to prevent resource exhaustion.

    Returns error message string if limits exceeded, None otherwise.

    Args:
        spec_dict: The spec as a dictionary.
        doc_type: "word", "ppt", or "excel".
    """
    if doc_type == "word":
        sections = spec_dict.get("sections", [])
        if len(sections) > MAX_SECTIONS:
            return f"Too many sections: {len(sections)} (max {MAX_SECTIONS})"
        depth_err = _check_nesting_depth(sections, "subsections")
        if depth_err:
            return depth_err

    elif doc_type == "ppt":
        slides = spec_dict.get("slides", [])
        if len(slides) > MAX_SLIDES:
            return f"Too many slides: {len(slides)} (max {MAX_SLIDES})"

    elif doc_type == "excel":
        sheets = spec_dict.get("sheets", [])
        if len(sheets) > MAX_SHEETS:
            return f"Too many sheets: {len(sheets)} (max {MAX_SHEETS})"
        for sheet in sheets:
            rows = sheet.get("rows", [])
            if len(rows) > MAX_ROWS_PER_SHEET:
                return (
                    f"Sheet '{sheet.get('name', '?')}' has {len(rows)} rows "
                    f"(max {MAX_ROWS_PER_SHEET})"
                )

    return None


def _check_nesting_depth(items: list, child_key: str, depth: int = 0) -> str | None:
    """Check that recursive nesting doesn't exceed max depth. Returns error or None."""
    if depth > MAX_NESTING_DEPTH:
        return f"Content nesting exceeds max depth ({MAX_NESTING_DEPTH})"
    for item in items:
        if isinstance(item, dict):
            children = item.get(child_key, [])
            if children:
                err = _check_nesting_depth(children, child_key, depth + 1)
                if err:
                    return err
    return None


# ══════════════════════════════════════════════════════════════════════════════
# Security guard functions — called from tool implementations
# ══════════════════════════════════════════════════════════════════════════════

def validate_workspace_path(workspace_path: str | Path) -> Path:
    """
    Validate that a workspace path is a real directory and not a system-critical
    location.  Returns the resolved Path.

    Raises SecurityError on suspicious paths.
    """
    resolved = Path(workspace_path).resolve()
    if not resolved.exists():
        raise SecurityError(f"Workspace path does not exist: {workspace_path}")
    if not resolved.is_dir():
        raise SecurityError(f"Workspace path is not a directory: {workspace_path}")

    # Block system-critical roots (Windows)
    _blocked = {
        Path("C:/Windows").resolve(),
        Path("C:/Program Files").resolve(),
        Path("C:/Program Files (x86)").resolve(),
        Path(tempfile.gettempdir()).resolve().parent,  # block scanning all of %TEMP%'s parent
    }
    for blocked in _blocked:
        try:
            resolved.relative_to(blocked)
            raise SecurityError(
                f"Scanning system directories is blocked: {resolved}"
            )
        except ValueError:
            pass  # not under this blocked root — OK

    return resolved


# ── Template safety ───────────────────────────────────────────────────────────

# Macro-enabled Office extensions that can execute VBA code on open
_MACRO_EXTENSIONS = {
    ".dotm", ".docm",   # Word macro-enabled
    ".potm", ".pptm",   # PowerPoint macro-enabled
    ".xltm", ".xlsm",   # Excel macro-enabled
    ".xlsb",            # Excel binary (can contain macros)
}

# Only these template extensions are allowed
_SAFE_TEMPLATE_EXTENSIONS = {
    ".dotx",   # Word template (no macros)
    ".potx",   # PowerPoint template (no macros)
    ".xltx",   # Excel template (no macros)
}


def validate_template_path(template_path: str | Path) -> Path:
    """
    Validate a template file path:
      - Must exist
      - Must NOT be macro-enabled (.dotm, .potm, .xltm, etc.)
      - Must be a safe template extension

    Returns resolved Path.
    Raises SecurityError on macro-enabled or suspicious templates.
    """
    resolved = Path(template_path).resolve()
    if not resolved.exists():
        raise SecurityError(f"Template not found: {template_path}")

    ext = resolved.suffix.lower()
    if ext in _MACRO_EXTENSIONS:
        raise SecurityError(
            f"Macro-enabled templates are blocked for security: {resolved.name} "
            f"(extension {ext}). Use a macro-free template ({', '.join(sorted(_SAFE_TEMPLATE_EXTENSIONS))})."
        )
    if ext not in _SAFE_TEMPLATE_EXTENSIONS:
        raise SecurityError(
            f"Unsupported template extension: {ext}. "
            f"Allowed: {', '.join(sorted(_SAFE_TEMPLATE_EXTENSIONS))}"
        )
    return resolved


# ── os.startfile safety ───────────────────────────────────────────────────────

_SAFE_OPEN_EXTENSIONS = {
    ".docx", ".pptx", ".xlsx", ".pdf",
    ".doc", ".ppt", ".xls",
    ".md", ".txt",
}


def validate_startfile_target(file_path: str | Path) -> Path:
    """
    Validate that a file is safe to open via os.startfile().

    Only allows known document extensions — blocks executables, scripts, etc.

    Returns resolved Path.
    Raises SecurityError on unsafe extensions.
    """
    resolved = Path(file_path).resolve()
    if not resolved.exists():
        raise SecurityError(f"File not found: {file_path}")

    ext = resolved.suffix.lower()
    if ext not in _SAFE_OPEN_EXTENSIONS:
        raise SecurityError(
            f"Opening '{ext}' files is blocked for security. "
            f"Allowed: {', '.join(sorted(_SAFE_OPEN_EXTENSIONS))}"
        )
    # Also block macro-enabled Office docs from auto-open
    if ext in _MACRO_EXTENSIONS:
        raise SecurityError(
            f"Auto-opening macro-enabled files is blocked: {resolved.name}"
        )
    return resolved


# ── Secrets redaction ─────────────────────────────────────────────────────────

# Patterns that match common secret formats
_SECRET_PATTERNS = [
    # Generic key=value secrets in env files / configs
    re.compile(
        r'(?i)'
        r'(?:api[_-]?key|api[_-]?secret|secret[_-]?key|access[_-]?key'
        r'|auth[_-]?token|bearer|password|passwd|pwd|token|private[_-]?key'
        r'|client[_-]?secret|db[_-]?password|database[_-]?url|connection[_-]?string'
        r'|aws[_-]?secret|azure[_-]?key|gcp[_-]?key|openai[_-]?key'
        r'|anthropic[_-]?key|stripe[_-]?key|sendgrid[_-]?key|twilio[_-]?key)'
        r'\s*[:=]\s*["\']?([^\s"\']{8,})["\']?',
    ),
    # JWT tokens (eyJ...)
    re.compile(r'eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}'),
    # AWS access keys (AKIA...)
    re.compile(r'AKIA[0-9A-Z]{16}'),
    # GitHub tokens (ghp_, gho_, ghs_, ghr_)
    re.compile(r'gh[psotr]_[A-Za-z0-9_]{36,}'),
    # Generic long hex secrets (32+ chars, likely API keys)
    re.compile(r'(?i)(?:key|token|secret|password)\s*[:=]\s*["\']?([0-9a-f]{32,})["\']?'),
    # Private key blocks
    re.compile(r'-----BEGIN (?:RSA |EC |DSA )?PRIVATE KEY-----'),
    # Connection strings with passwords
    re.compile(r'(?i)(?:mysql|postgres|mongodb|redis|amqp)://[^:\s]+:[^@\s]+@'),
]

# File names/patterns that are always secrets
_SECRET_FILENAMES = {
    ".env", ".env.local", ".env.production", ".env.staging",
    ".env.development", ".env.test",
    "credentials", "secrets.yaml", "secrets.yml", "secrets.json",
    ".npmrc", ".pypirc", ".netrc", ".pgpass",
    "id_rsa", "id_ed25519", "id_ecdsa",
}


def is_secrets_file(filename: str) -> bool:
    """Check if a filename is a known secrets file that should never be scanned."""
    name_lower = Path(filename).name.lower()
    stem_lower = Path(filename).stem.lower()
    return name_lower in _SECRET_FILENAMES or stem_lower in _SECRET_FILENAMES


def redact_secrets(content: str) -> str:
    """
    Redact potential secrets from file content.

    Replaces matched secret values with [REDACTED] to prevent
    secrets from being cached, returned in scan results, or
    rendered into documents.
    """
    redacted = content
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(lambda m: m.group(0)[:10] + "…[REDACTED]", redacted)
    return redacted


# ── Document path validation ─────────────────────────────────────────────────

_SAFE_DOCUMENT_EXTENSIONS = {
    ".docx", ".pptx", ".xlsx", ".pdf",
    ".doc", ".ppt", ".xls",
}


def validate_document_path(file_path: str | Path) -> Path:
    """
    Validate that a file path points to a real Office document.

    Returns resolved Path.
    Raises SecurityError if path doesn't exist or has wrong extension.
    """
    resolved = Path(file_path).resolve()
    if not resolved.exists():
        raise SecurityError(f"Document not found: {file_path}")

    ext = resolved.suffix.lower()
    if ext not in _SAFE_DOCUMENT_EXTENSIONS:
        raise SecurityError(
            f"Not a supported document type: '{ext}'. "
            f"Allowed: {', '.join(sorted(_SAFE_DOCUMENT_EXTENSIONS))}"
        )
    return resolved


# ── Disk space pre-check ──────────────────────────────────────────────────────

# Minimum free disk space required before rendering (50 MB)
_MIN_DISK_SPACE_BYTES = 50 * 1024 * 1024


def check_disk_space(output_path: str | Path) -> None:
    """
    Verify there is enough free disk space to render a document.

    Raises RuntimeError if the drive has less than 50 MB free.
    """
    import shutil
    target = Path(output_path).resolve()
    # Use the parent directory (the file may not exist yet)
    check_dir = target.parent if target.parent.exists() else Path.home()
    try:
        usage = shutil.disk_usage(str(check_dir))
        if usage.free < _MIN_DISK_SPACE_BYTES:
            free_mb = round(usage.free / (1024 * 1024), 1)
            raise RuntimeError(
                f"Insufficient disk space: {free_mb} MB free on {check_dir.drive or check_dir}. "
                f"At least {_MIN_DISK_SPACE_BYTES // (1024 * 1024)} MB is required to render documents."
            )
    except OSError as exc:
        logger.debug("Disk space check failed (non-fatal): %s", exc)
