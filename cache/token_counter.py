"""
Exact token counting via tiktoken with graceful length-estimate fallback.

Used by workspace_tools.py _token_hint fields to give LLMs accurate token
budgets. tiktoken uses the same cl100k_base BPE as Claude/GPT-4, which means
counts are within ~2% for typical code and prose.

Install: pip install tiktoken
"""
from __future__ import annotations

import logging
from functools import lru_cache

logger = logging.getLogger(__name__)

try:
    import tiktoken as _tiktoken

    _enc = _tiktoken.get_encoding("cl100k_base")
    _TIKTOKEN_AVAILABLE = True
    logger.debug("token_counter: tiktoken loaded (cl100k_base)")
except ImportError:
    _enc = None  # type: ignore[assignment]
    _TIKTOKEN_AVAILABLE = False
    logger.debug("token_counter: tiktoken not installed — using len//4 estimate")


# ── Public API ────────────────────────────────────────────────────────────────


def count_tokens(text: str) -> int:
    """Return exact BPE token count (tiktoken) or len//4 estimate."""
    if not text:
        return 0
    if _TIKTOKEN_AVAILABLE and _enc is not None:
        try:
            return len(_enc.encode(text, disallowed_special=()))
        except Exception:
            pass
    return max(1, len(text) // 4)


def budget_text(text: str, max_tokens: int, *, snap_to_line: bool = True) -> tuple[str, bool]:
    """
    Truncate *text* to stay within *max_tokens*.

    Returns (truncated_text, was_truncated).

    When *snap_to_line* is True (default), the result is snapped back to the
    last complete newline so the caller never receives a half-written code line
    or broken sentence — important for document generation quality.
    """
    if not text:
        return text, False

    def _snap(result: str, original: str) -> str:
        """Snap to last newline, but only if it keeps at least half the text."""
        if not snap_to_line:
            return result
        nl = result.rfind("\n")
        # Keep at least half the chars; >= handles the exact-midpoint case
        if nl >= len(result) // 2:
            return result[:nl + 1]
        return result

    if _TIKTOKEN_AVAILABLE and _enc is not None:
        try:
            tokens = _enc.encode(text, disallowed_special=())
            if len(tokens) <= max_tokens:
                return text, False
            raw = _enc.decode(tokens[:max_tokens])
            return _snap(raw, text), True
        except Exception:
            pass
    # Fallback: char-based estimate (4 chars ≈ 1 token)
    char_limit = max_tokens * 4
    if len(text) <= char_limit:
        return text, False
    return _snap(text[:char_limit], text), True


def token_fraction(text: str, sample_chars: int = 2000) -> float:
    """
    Estimate chars-per-token ratio for *text* (used to scale estimates
    when tiktoken is unavailable).

    Samples the first *sample_chars* to avoid encoding huge blobs.
    Returns a ratio like 3.8 (code) or 4.2 (prose).
    """
    if not text:
        return 4.0
    if _TIKTOKEN_AVAILABLE and _enc is not None:
        try:
            sample = text[:sample_chars]
            toks = len(_enc.encode(sample, disallowed_special=()))
            if toks > 0:
                return len(sample) / toks
        except Exception:
            pass
    return 4.0


@lru_cache(maxsize=1)
def tiktoken_available() -> bool:
    """Return True if tiktoken is installed."""
    return _TIKTOKEN_AVAILABLE
