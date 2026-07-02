"""
core/com_guard.py — single source of truth for whether COM automation is usable.

COM (pywin32 / Office automation) only works on Windows with Office installed,
and the Docker image explicitly disables it via MS_MCP_NO_COM=1. Tools that drive
COM should gate on `com_available()` and fall back to a cross-platform renderer
(Typst / Pandoc / Mermaid-PNG) when it returns False, instead of crashing on a
non-Windows / containerized host.
"""

from __future__ import annotations

import os
import sys

_FALSEY = {"1", "true", "yes", "on"}


def com_available() -> bool:
    """True only on Windows with COM not explicitly disabled via MS_MCP_NO_COM."""
    if sys.platform != "win32":
        return False
    return os.environ.get("MS_MCP_NO_COM", "").strip().lower() not in _FALSEY
