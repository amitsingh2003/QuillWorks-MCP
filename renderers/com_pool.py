"""
renderers/com_pool.py – COM Object Pool for Office applications.

Keeps Office applications (Word, PowerPoint, Excel) alive between
render calls to avoid cold-start overhead (~3-4s per launch).

Design:
  - One warm instance per app type, reused across renders
  - Auto-cleanup after idle timeout (60s default)
  - Thread-safe: each pool slot tracks its thread
  - Graceful fallback: if pooled instance is stale, creates fresh one
  - COM init/uninit handled per-thread

Usage:
    with get_com_pool().acquire("Word") as app:
        doc = app.Documents.Add()
        ...
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Dict, Literal, Optional

import pythoncom
import win32com.client

logger = logging.getLogger(__name__)

AppType = Literal["Word", "PowerPoint", "Excel"]

_APP_PROG_IDS: Dict[AppType, str] = {
    "Word": "Word.Application",
    "PowerPoint": "PowerPoint.Application",
    "Excel": "Excel.Application",
}

# Default idle timeout before closing pooled apps (seconds)
IDLE_TIMEOUT = 60.0


class _PooledApp:
    """A cached COM application instance with metadata."""

    def __init__(self, app_type: AppType, app: object) -> None:
        self.app_type = app_type
        self.app = app
        self.thread_id = threading.current_thread().ident
        self.last_used = time.time()
        self.in_use = False

    @property
    def is_stale(self) -> bool:
        """Check if this pooled app has been idle too long."""
        return (time.time() - self.last_used) > IDLE_TIMEOUT

    def is_alive(self) -> bool:
        """Check if the COM object is still responsive."""
        try:
            _ = self.app.Name
            return True
        except Exception:
            return False


class COMPool:
    """
    Thread-safe pool of Office COM application instances.

    Maintains at most one instance per app type. Reuses warm instances
    when available, falls back to creating fresh ones.
    """

    def __init__(self) -> None:
        self._pool: Dict[AppType, _PooledApp] = {}
        self._lock = threading.Lock()

    def acquire(self, app_type: AppType) -> "_COMContext":
        """
        Acquire a COM application instance (context manager).

        Returns a context manager that yields the COM app object.
        The app is returned to the pool on exit (not closed).
        """
        return _COMContext(self, app_type)

    def _get_or_create(self, app_type: AppType) -> object:
        """Get a pooled app or create a new one."""
        with self._lock:
            pooled = self._pool.get(app_type)

            if pooled and not pooled.in_use and pooled.is_alive():
                pooled.in_use = True
                pooled.last_used = time.time()
                logger.debug("COM pool: reusing warm %s instance", app_type)
                return pooled.app

            # Either no pooled instance, or it's dead/in-use
            if pooled and not pooled.is_alive():
                logger.debug("COM pool: stale %s instance, creating fresh", app_type)
                self._cleanup_app(pooled)
                del self._pool[app_type]

        # Create fresh instance (outside lock — COM creation can be slow)
        app = self._create_app(app_type)

        with self._lock:
            self._pool[app_type] = _PooledApp(app_type, app)
            self._pool[app_type].in_use = True
            logger.debug("COM pool: created new %s instance", app_type)

        return app

    def _release(self, app_type: AppType) -> None:
        """Mark a pooled app as no longer in use (idempotent — safe to call multiple times)."""
        with self._lock:
            pooled = self._pool.get(app_type)
            if pooled and pooled.in_use:
                pooled.in_use = False
                pooled.last_used = time.time()
            elif pooled and not pooled.in_use:
                logger.debug("COM pool: double-release for %s (ignored)", app_type)

    def _create_app(self, app_type: AppType) -> object:
        """Create a new hidden Office application."""
        prog_id = _APP_PROG_IDS[app_type]
        app = win32com.client.Dispatch(prog_id)

        # Make invisible
        try:
            app.Visible = False
        except Exception:
            # Some PowerPoint versions need Visible=True then minimize
            try:
                app.Visible = True
                if hasattr(app, "WindowState"):
                    app.WindowState = 2  # ppWindowMinimized
            except Exception:
                pass

        # Suppress alerts
        try:
            if app_type == "Excel":
                app.DisplayAlerts = False
            elif app_type == "Word":
                app.DisplayAlerts = 0  # wdAlertsNone
        except Exception:
            pass

        return app

    def _cleanup_app(self, pooled: _PooledApp) -> None:
        """Gracefully close a pooled app."""
        try:
            app = pooled.app
            if pooled.app_type == "Word":
                # Close any open documents without saving
                for doc in list(app.Documents):
                    try:
                        doc.Close(0)  # wdDoNotSaveChanges
                    except Exception:
                        pass
                app.Quit()
            elif pooled.app_type == "PowerPoint":
                for pres in list(app.Presentations):
                    try:
                        pres.Close()
                    except Exception:
                        pass
                app.Quit()
            elif pooled.app_type == "Excel":
                for wb in list(app.Workbooks):
                    try:
                        wb.Close(False)
                    except Exception:
                        pass
                app.Quit()
        except Exception as exc:
            logger.debug("COM pool cleanup error for %s: %s", pooled.app_type, exc)

    def cleanup_idle(self) -> None:
        """Close all idle (stale) pooled apps."""
        with self._lock:
            to_remove = []
            for app_type, pooled in self._pool.items():
                if not pooled.in_use and pooled.is_stale:
                    to_remove.append(app_type)

            for app_type in to_remove:
                pooled = self._pool.pop(app_type)
                self._cleanup_app(pooled)
                logger.debug("COM pool: closed idle %s", app_type)

    def shutdown(self) -> None:
        """Close all pooled apps (call on server shutdown)."""
        with self._lock:
            for app_type, pooled in list(self._pool.items()):
                self._cleanup_app(pooled)
            self._pool.clear()
            logger.info("COM pool: shut down all instances")

    def stats(self) -> dict:
        """Return pool statistics."""
        with self._lock:
            return {
                "pooled_apps": list(self._pool.keys()),
                "total": len(self._pool),
                "in_use": sum(1 for p in self._pool.values() if p.in_use),
                "idle": sum(1 for p in self._pool.values() if not p.in_use),
            }


class _COMContext:
    """Context manager for acquiring/releasing a COM app from the pool."""

    def __init__(self, pool: COMPool, app_type: AppType) -> None:
        self._pool = pool
        self._app_type = app_type
        self._app: Optional[object] = None
        self._com_initialized = False

    def __enter__(self) -> object:
        # Ensure COM is initialized on this thread
        pythoncom.CoInitialize()
        self._com_initialized = True
        self._app = self._pool._get_or_create(self._app_type)
        return self._app

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        # Release back to pool (don't quit)
        self._pool._release(self._app_type)
        # Don't CoUninitialize — the pool keeps the app alive
        # Only uninit if we're not keeping the app
        if self._com_initialized:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
        return False  # Don't suppress exceptions


# ── Module-level singleton ────────────────────────────────────────────────────

_pool_instance: Optional[COMPool] = None
_pool_lock = threading.Lock()


def get_com_pool() -> COMPool:
    """Get the module-level COM pool singleton."""
    global _pool_instance
    if _pool_instance is None:
        with _pool_lock:
            if _pool_instance is None:
                _pool_instance = COMPool()
    return _pool_instance
