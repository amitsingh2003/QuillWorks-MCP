"""
core/offload.py – Tool result offloading for token-budget management.

When a tool response would exceed the LLM's context budget (typically
3000+ tokens of JSON), we write the full payload to a local file and
return only a pointer + preview to the AI. The AI can then call
`read_offloaded_result(token)` if it needs the full data.

This is the "Tool Result Offloading" pattern popularized by LangGraph
and adopted by the 2026 agentic-OS community.

Storage:
    ~/.ms-word-mcp/offload/{sha1}.json

Files older than OFFLOAD_TTL_HOURS are pruned on startup.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Tuple

logger = logging.getLogger(__name__)

# Roughly 4 chars per token. 12_000 chars ≈ 3_000 tokens.
DEFAULT_OFFLOAD_THRESHOLD_CHARS = 12_000

# Preview length included in the AI-visible response.
DEFAULT_PREVIEW_CHARS = 1_500

# How long offloaded files live before being pruned.
OFFLOAD_TTL_HOURS = 24

_OFFLOAD_DIR = Path.home() / ".ms-word-mcp" / "offload"


def _ensure_dir() -> Path:
    _OFFLOAD_DIR.mkdir(parents=True, exist_ok=True)
    return _OFFLOAD_DIR


def _prune_stale() -> None:
    """Delete offload files older than TTL."""
    try:
        cutoff = time.time() - (OFFLOAD_TTL_HOURS * 3600)
        for f in _OFFLOAD_DIR.glob("*.json"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass
    except Exception as exc:
        logger.debug("offload prune failed: %s", exc)


def offload_payload(
    payload: str,
    *,
    tool_name: str = "tool",
    threshold_chars: int = DEFAULT_OFFLOAD_THRESHOLD_CHARS,
    preview_chars: int = DEFAULT_PREVIEW_CHARS,
) -> str:
    """
    If `payload` is large, write it to disk and return a JSON pointer
    + preview that the AI can consume directly. Otherwise return
    the payload unchanged.

    The returned string is ALWAYS valid JSON.

    Returned shape when offloaded::

        {
          "_offloaded": true,
          "token": "<sha1>",
          "tool": "scan_workspace",
          "full_path": "C:/Users/.../offload/abc123.json",
          "full_size_kb": 412.7,
          "preview": "<first 1500 chars of payload>",
          "instructions": "Call read_offloaded_result(token=...) for full data."
        }
    """
    if not payload or len(payload) <= threshold_chars:
        return payload

    _ensure_dir()
    _prune_stale()

    token = hashlib.sha1(
        f"{tool_name}:{time.time()}:{len(payload)}".encode("utf-8")
    ).hexdigest()[:16]
    full_path = _OFFLOAD_DIR / f"{token}.json"

    try:
        full_path.write_text(payload, encoding="utf-8")
    except OSError as exc:
        logger.warning("offload write failed (%s); returning truncated payload", exc)
        return payload[:threshold_chars] + "\n…[truncated, offload disk write failed]…"

    preview = payload[:preview_chars]
    # Try to make preview valid JSON-ish if it looks like JSON
    if payload.lstrip().startswith("{") and preview.rstrip().endswith(","):
        preview = preview.rstrip().rstrip(",") + " …"

    pointer = {
        "_offloaded": True,
        "token": token,
        "tool": tool_name,
        "full_path": str(full_path.resolve()),
        "full_size_kb": round(len(payload) / 1024, 1),
        "preview_chars": len(preview),
        "preview": preview,
        "instructions": (
            f"Response was {len(payload):,} chars (~{len(payload)//4:,} tokens). "
            f"Full data offloaded. Call read_offloaded_result(token='{token}') "
            "to retrieve. Preview above usually contains enough info to proceed."
        ),
    }
    logger.info(
        "offloaded %s: %d chars → %s (%.1f KB)",
        tool_name, len(payload), token, len(payload) / 1024,
    )
    return json.dumps(pointer, indent=2)


def read_offloaded(token: str, *, max_chars: int = 0) -> Tuple[bool, str]:
    """
    Read a previously offloaded payload by token.

    Returns (success, content_or_error).
    """
    if not token or not token.isalnum() or len(token) > 64:
        return False, json.dumps({"error": "invalid token format"})

    path = _OFFLOAD_DIR / f"{token}.json"
    if not path.exists():
        return False, json.dumps({
            "error": f"offload token not found (expired or invalid): {token}",
            "hint": f"Files expire after {OFFLOAD_TTL_HOURS}h.",
        })

    try:
        data = path.read_text(encoding="utf-8")
    except OSError as exc:
        return False, json.dumps({"error": f"read failed: {exc}"})

    if max_chars and len(data) > max_chars:
        data = data[:max_chars] + f"\n…[truncated to {max_chars} chars]…"
    return True, data


def get_offload_stats() -> dict[str, Any]:
    """Return cache stats for diagnostics."""
    if not _OFFLOAD_DIR.exists():
        return {"files": 0, "total_kb": 0.0, "dir": str(_OFFLOAD_DIR)}
    files = list(_OFFLOAD_DIR.glob("*.json"))
    total = sum(f.stat().st_size for f in files)
    return {
        "files": len(files),
        "total_kb": round(total / 1024, 1),
        "dir": str(_OFFLOAD_DIR),
        "ttl_hours": OFFLOAD_TTL_HOURS,
    }
