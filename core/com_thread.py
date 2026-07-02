"""
core/com_thread.py – Per-application STA threads for COM automation.

Each Office application type (Word, PowerPoint, Excel) gets its own
dedicated Single-Threaded Apartment (STA) thread.  This means:

  - A hung Word render CANNOT block a PowerPoint or Excel render
  - Each app's COM objects live on their own thread — no cross-apartment
    marshalling errors
  - Independent timeouts per app type
  - Clean per-app shutdown without disturbing other apps

Usage:
    from core.com_thread import get_com_thread

    # Get the Word-specific STA thread
    com = get_com_thread("word")
    result = com.execute(my_word_fn, arg1, timeout=30.0)

    # Generic (backward-compatible) — routes to the "default" thread
    com = get_com_thread()
    result = com.execute(my_fn, arg1)

Supported app_type values: "word", "pptx", "excel", "default"
"""

from __future__ import annotations

import logging
import queue
import threading
from typing import Any, Callable, Dict, Literal, Optional

logger = logging.getLogger(__name__)

# Default timeout for COM operations (seconds)
_DEFAULT_TIMEOUT = 60.0

# Recognised app types — each gets its own isolated STA thread
AppType = Literal["word", "pptx", "excel", "default"]


class COMThread:
    """
    Dedicated Single-Threaded Apartment (STA) thread for one Office app type.

    Each instance owns its own thread, queue, and COM apartment.
    A fault on one thread (e.g. Word hangs) does not affect threads for
    other app types (PowerPoint, Excel).
    """

    def __init__(self, app_type: str = "default") -> None:
        self.app_type = app_type
        self._queue: queue.Queue = queue.Queue(maxsize=100)
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._ready = threading.Event()
        self._start()

    def _start(self) -> None:
        """Start the COM STA thread for this app type."""
        self._running = True
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name=f"com-sta-{self.app_type}",
        )
        self._thread.start()
        # Wait for COM initialization to complete
        if not self._ready.wait(timeout=10.0):
            logger.error("COM thread (%s) failed to initialize within 10s", self.app_type)

    def _run_loop(self) -> None:
        """Main loop: initialize COM, process tasks, uninitialize on exit."""
        import pythoncom
        pythoncom.CoInitialize()
        logger.debug(
            "COM STA thread started (app=%s thread=%s)",
            self.app_type,
            threading.current_thread().ident,
        )
        self._ready.set()

        try:
            while self._running:
                try:
                    task = self._queue.get(timeout=1.0)
                except queue.Empty:
                    continue

                if task is None:
                    break  # Shutdown signal

                fn, args, kwargs, result_holder, done_event = task
                try:
                    result_holder["value"] = fn(*args, **kwargs)
                except Exception as exc:
                    result_holder["error"] = exc
                finally:
                    done_event.set()
        finally:
            pythoncom.CoUninitialize()
            logger.debug("COM STA thread exited")

    def execute(
        self,
        fn: Callable[..., Any],
        *args: Any,
        timeout: float = _DEFAULT_TIMEOUT,
        **kwargs: Any,
    ) -> Any:
        """
        Execute a function on the COM thread and wait for the result.

        Args:
            fn:      Function to execute (will run on COM STA thread).
            *args:   Positional arguments for fn.
            timeout: Maximum wait time in seconds (default 60s).
            **kwargs: Keyword arguments for fn.

        Returns:
            The return value of fn(*args, **kwargs).

        Raises:
            TimeoutError: If fn doesn't complete within timeout.
            RuntimeError: If COM thread is not running.
            Exception:    Re-raises any exception from fn.
        """
        if not self._running or self._thread is None or not self._thread.is_alive():
            raise RuntimeError(f"COM thread ({self.app_type}) is not running")

        result_holder: dict[str, Any] = {}
        done_event = threading.Event()

        try:
            self._queue.put(
                (fn, args, kwargs, result_holder, done_event),
                timeout=5.0,
            )
        except queue.Full:
            raise RuntimeError(
                f"COM task queue is full for {self.app_type} (100 pending tasks)"
            )

        if not done_event.wait(timeout=timeout):
            logger.warning(
                "COM operation timed out after %.1fs for app=%s — forcing thread restart",
                timeout, self.app_type,
            )
            self._force_restart()
            raise TimeoutError(
                f"COM operation timed out after {timeout}s for app={self.app_type}. "
                "The Office application may be unresponsive. Thread was restarted."
            )

        if "error" in result_holder:
            raise result_holder["error"]
        return result_holder.get("value")

    def shutdown(self, timeout: float = 10.0) -> None:
        """Gracefully shut down this COM thread."""
        self._running = False
        try:
            self._queue.put(None, timeout=2.0)
        except queue.Full:
            pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        logger.info("COM thread (%s) shut down", self.app_type)

    def _force_restart(self) -> None:
        """Force-restart this COM thread after a timeout or hang."""
        logger.warning("Force-restarting COM thread (%s)", self.app_type)
        self._running = False
        # Drain the queue so the old thread can exit
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        try:
            self._queue.put(None, timeout=1.0)
        except queue.Full:
            pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        # Start fresh
        self._start()

    @property
    def is_alive(self) -> bool:
        """Check if the COM thread is running."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def pending_tasks(self) -> int:
        """Number of tasks waiting in the queue."""
        return self._queue.qsize()


# ── Per-app-type singleton registry ──────────────────────────────────────────

_com_threads: Dict[str, COMThread] = {}
_com_threads_lock = threading.Lock()


def get_com_thread(app_type: str = "default") -> COMThread:
    """
    Get (or lazily create) the STA thread for a specific Office app type.

    Args:
        app_type: One of "word", "pptx", "excel", or "default".
                  Each type has its own isolated STA thread so that a
                  hung Word render cannot block Excel or PowerPoint renders.

    Returns:
        The COMThread singleton for the requested app type.
    """
    if app_type not in _com_threads or not _com_threads[app_type].is_alive:
        with _com_threads_lock:
            if app_type not in _com_threads or not _com_threads[app_type].is_alive:
                _com_threads[app_type] = COMThread(app_type=app_type)
                logger.debug("Created COM STA thread for app_type=%s", app_type)
    return _com_threads[app_type]


def shutdown_com_thread(app_type: Optional[str] = None) -> None:
    """
    Shut down one or all COM threads.

    Args:
        app_type: If given, shuts down only that app type's thread.
                  If None, shuts down ALL registered threads.
    """
    with _com_threads_lock:
        targets = [app_type] if app_type else list(_com_threads.keys())
        for key in targets:
            if key in _com_threads:
                _com_threads[key].shutdown()
                del _com_threads[key]


def get_all_com_thread_stats() -> Dict[str, dict]:
    """Return status info for all active COM threads (for health checks)."""
    return {
        app: {
            "alive": thread.is_alive,
            "pending_tasks": thread.pending_tasks,
        }
        for app, thread in _com_threads.items()
    }
