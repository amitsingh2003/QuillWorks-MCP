"""
core/crash_handler.py – Global crash diagnostics.

Installs a global exception handler that persists crash information
to disk for post-mortem debugging. Captures metrics, COM pool state,
and system info at the time of crash.
"""

from __future__ import annotations

import json
import logging
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

_DATA_HOME = Path.home() / ".ms-word-mcp"
_CRASH_DIR = _DATA_HOME / "crashes"
_MAX_CRASH_FILES = 10  # Keep only the most recent crashes

_original_excepthook = sys.excepthook
_installed = False


def install_crash_handler() -> None:
    """
    Install global exception handler for unhandled exceptions.

    Captures:
      - Full traceback
      - Metrics snapshot
      - System info (memory, uptime)
      - Timestamp

    Crash reports are saved to ~/.ms-word-mcp/crashes/
    """
    global _installed
    if _installed:
        return

    sys.excepthook = _crash_handler
    _installed = True
    logger.debug("Crash handler installed")


def _crash_handler(exc_type, exc_value, exc_tb) -> None:
    """Global exception handler — persists crash info to disk."""
    try:
        _CRASH_DIR.mkdir(parents=True, exist_ok=True)

        crash_report = {
            "timestamp": datetime.now().isoformat(),
            "exception_type": exc_type.__name__ if exc_type else "Unknown",
            "exception_message": str(exc_value),
            "traceback": traceback.format_exception(exc_type, exc_value, exc_tb),
        }

        # Capture metrics (non-fatal)
        try:
            from core.metrics import get_metrics
            crash_report["metrics"] = get_metrics().summary()
        except Exception:
            crash_report["metrics"] = "unavailable"

        # Capture system info (non-fatal)
        try:
            import os
            crash_report["system"] = {
                "pid": os.getpid(),
                "cwd": os.getcwd(),
            }
            try:
                import psutil
                proc = psutil.Process()
                crash_report["system"]["memory_mb"] = round(
                    proc.memory_info().rss / 1024 / 1024, 1
                )
                crash_report["system"]["cpu_percent"] = proc.cpu_percent()
            except ImportError:
                pass
        except Exception:
            pass

        # Write crash file. Include PID so two server processes that crash
        # in the same wall-clock second don't overwrite each other's report.
        crash_file = _CRASH_DIR / f"crash_{int(time.time())}_{os.getpid()}.json"
        crash_file.write_text(
            json.dumps(crash_report, indent=2, default=str),
            encoding="utf-8",
        )
        logger.error("Crash report saved: %s", crash_file)

        # Cleanup old crash files
        _cleanup_old_crashes()

    except Exception:
        pass  # Don't let crash handler crash

    # Call original handler
    _original_excepthook(exc_type, exc_value, exc_tb)


def _cleanup_old_crashes() -> None:
    """Keep only the most recent crash files."""
    try:
        crash_files = sorted(
            _CRASH_DIR.glob("crash_*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old_file in crash_files[_MAX_CRASH_FILES:]:
            old_file.unlink()
    except Exception:
        pass


def get_recent_crashes(limit: int = 5) -> list[dict]:
    """
    Get recent crash reports for diagnostics.

    Returns:
        List of crash report dicts, most recent first.
    """
    if not _CRASH_DIR.exists():
        return []

    crashes = []
    files = sorted(
        _CRASH_DIR.glob("crash_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )

    for f in files[:limit]:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            crashes.append(data)
        except Exception:
            continue

    return crashes
