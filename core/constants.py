"""
core/constants.py – Shared constants and helpers used across multiple modules.

Centralises duplicated definitions to a single source of truth.
"""

from __future__ import annotations

import tempfile
from pathlib import Path


# ══════════════════════════════════════════════════════════════════════════════
# Preview directory (used by preview_tools, ppt_tools, excel_tools, utility_tools)
# ══════════════════════════════════════════════════════════════════════════════

PREVIEW_DIR = Path(tempfile.gettempdir()) / "ms-word-mcp" / "previews"


# ══════════════════════════════════════════════════════════════════════════════
# File extension sets (used by report_tools, ppt_tools, excel_tools)
# ══════════════════════════════════════════════════════════════════════════════

SOURCE_EXTS = frozenset({
    ".py", ".js", ".ts", ".tsx", ".jsx", ".cs", ".java",
    ".go", ".rs", ".cpp", ".c", ".h", ".rb", ".php", ".swift", ".kt",
})

CONFIG_EXTS = frozenset({
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml",
})

DOC_EXTS = frozenset({
    ".md", ".txt", ".rst", ".adoc",
})


# ══════════════════════════════════════════════════════════════════════════════
# Hex-to-Office-color conversion (used by renderers + tools)
# ══════════════════════════════════════════════════════════════════════════════

def hex_to_office_color(hex_str: str) -> int:
    """
    Convert a ``"#RRGGBB"`` hex string to an Office COM color integer.

    Office COM applications (Word, PowerPoint, Excel) all use the same
    formula: ``R + G*256 + B*65536``.

    Returns 0 (black) for malformed input.
    """
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return 0x000000
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return r + (g * 256) + (b * 65536)


def _parse_hex(hex_str: str) -> tuple[int, int, int] | None:
    """Parse ``"#RRGGBB"`` to (R, G, B) or *None* for malformed input."""
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return None
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def lighten_color(hex_str: str, factor: float = 0.85) -> str:
    """Lighten a hex color by blending toward white."""
    rgb = _parse_hex(hex_str)
    if rgb is None:
        return hex_str
    r, g, b = rgb
    r2 = min(255, int(r + (255 - r) * factor))
    g2 = min(255, int(g + (255 - g) * factor))
    b2 = min(255, int(b + (255 - b) * factor))
    return f"#{r2:02X}{g2:02X}{b2:02X}"


def darken_color(hex_str: str, factor: float = 0.3) -> str:
    """Darken a hex color by blending toward black."""
    rgb = _parse_hex(hex_str)
    if rgb is None:
        return hex_str
    r, g, b = rgb
    r2 = int(r * (1 - factor))
    g2 = int(g * (1 - factor))
    b2 = int(b * (1 - factor))
    return f"#{r2:02X}{g2:02X}{b2:02X}"


def derive_secondary(hex_str: str) -> str:
    """Derive a lighter secondary color (30 % toward white)."""
    return lighten_color(hex_str, 0.30) if _parse_hex(hex_str) else "#2E74B5"


def derive_tertiary(hex_str: str) -> str:
    """Derive an even lighter tertiary color (55 % toward white)."""
    return lighten_color(hex_str, 0.55) if _parse_hex(hex_str) else "#5B9BD5"


# ══════════════════════════════════════════════════════════════════════════════
# COM timeout (used by all renderers — actual enforcement is in com_thread.py)
# ══════════════════════════════════════════════════════════════════════════════

COM_TIMEOUT = 30  # seconds
