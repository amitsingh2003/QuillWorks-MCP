"""
core/com_resilience.py – COM crash detection and recovery.

Detects when Office COM servers become unresponsive or crash,
and provides retry-with-fresh-instance logic.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from typing import Callable, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Process name mapping
_PROCESS_NAMES = {
    "Word": "WINWORD.EXE",
    "PowerPoint": "POWERPNT.EXE",
    "Excel": "EXCEL.EXE",
}

# ── PID tracking ─────────────────────────────────────────────────────────────
# Track PIDs of Office processes we spawned so kill_orphan_processes only
# terminates *our* instances, not user-opened documents.

_tracked_pids: dict[str, set[int]] = {}  # app_type -> {pid, ...}
_pid_lock = threading.Lock()


def track_pid(app_type: str, pid: int) -> None:
    """Register a PID as spawned by this MCP server."""
    with _pid_lock:
        _tracked_pids.setdefault(app_type, set()).add(pid)
    logger.debug("Tracking PID %d for %s", pid, app_type)


def untrack_pid(app_type: str, pid: int) -> None:
    """Remove a PID from tracking (e.g. after clean shutdown)."""
    with _pid_lock:
        if app_type in _tracked_pids:
            _tracked_pids[app_type].discard(pid)


def get_tracked_pids(app_type: str | None = None) -> dict[str, set[int]]:
    """Return a snapshot of tracked PIDs, optionally filtered by app_type."""
    with _pid_lock:
        if app_type:
            return {app_type: set(_tracked_pids.get(app_type, set()))}
        return {k: set(v) for k, v in _tracked_pids.items()}


def is_office_process_alive(app_type: str) -> bool:
    """
    Check if an Office process is still running.

    Args:
        app_type: "Word", "PowerPoint", or "Excel"

    Returns:
        True if the process is found running.
    """
    name = _PROCESS_NAMES.get(app_type, "")
    if not name:
        return False

    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {name}", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return name.lower() in result.stdout.lower()
    except Exception:
        return False


def kill_orphan_processes(app_type: str | None = None) -> int:
    """
    Kill orphaned Office processes that lost their COM connection.

    Only kills processes whose PIDs were registered via ``track_pid()``.
    Falls back to killing by image name if no PIDs are tracked (backward
    compatibility).

    Args:
        app_type: Specific app to kill, or None for all Office apps.

    Returns:
        Number of processes killed.
    """
    tracked = get_tracked_pids(app_type)
    all_pids: set[int] = set()
    for pids in tracked.values():
        all_pids |= pids

    killed = 0

    if all_pids:
        # Kill only our tracked PIDs
        for pid in all_pids:
            try:
                result = subprocess.run(
                    ["taskkill", "/F", "/PID", str(pid)],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if "SUCCESS" in result.stdout:
                    killed += 1
                    logger.warning("Killed tracked orphan PID %d", pid)
            except Exception:
                pass
        # Clear tracked PIDs for killed apps
        with _pid_lock:
            for key in tracked:
                _tracked_pids.pop(key, None)
    else:
        # Fallback: no tracked PIDs, kill by image name (legacy behaviour)
        targets = (
            [_PROCESS_NAMES[app_type]] if app_type and app_type in _PROCESS_NAMES
            else list(_PROCESS_NAMES.values())
        )
        for proc_name in targets:
            try:
                result = subprocess.run(
                    ["taskkill", "/F", "/IM", proc_name],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if "SUCCESS" in result.stdout:
                    killed += 1
                    logger.warning("Killed orphan process: %s (no PID tracking)", proc_name)
            except Exception:
                pass

    return killed


def retry_with_recovery(
    fn: Callable[[], T],
    app_type: str,
    max_retries: int = 2,
    retry_delay: float = 1.0,
) -> T:
    """
    Execute a COM operation with automatic retry on failure.

    On failure:
      1. Kill the orphaned Office process
      2. Wait briefly
      3. Retry with a fresh COM instance

    Args:
        fn: The operation to execute.
        app_type: "Word", "PowerPoint", or "Excel".
        max_retries: Maximum retry attempts.
        retry_delay: Seconds to wait between retries.

    Returns:
        The result of fn().

    Raises:
        The last exception if all retries are exhausted.
    """
    last_exc: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc

            if attempt == max_retries:
                break

            logger.warning(
                "COM operation failed (attempt %d/%d): %s",
                attempt + 1,
                max_retries + 1,
                exc,
            )

            # Kill orphaned process and wait before retry
            kill_orphan_processes(app_type)
            time.sleep(retry_delay)

            # Invalidate COM pool entry if available
            try:
                from renderers.com_pool import get_com_pool
                pool = get_com_pool()
                pool.invalidate(app_type)
            except Exception:
                pass

    raise RuntimeError(
        f"COM operation failed after {max_retries + 1} attempts: {last_exc}"
    ) from last_exc
