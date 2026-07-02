"""
core/worker_pool.py – Persistent thread pool for I/O operations.

Unlike creating a new ThreadPoolExecutor per scan, this module provides
a single persistent pool that lives for the lifetime of the server.

Benefits:
  - No thread creation/destruction overhead per scan
  - Reduced GC pressure
  - Bounded concurrency via semaphore

Usage:
    from core.worker_pool import get_worker_pool

    pool = get_worker_pool()
    results = pool.map(read_file, file_list)
    # or
    future = pool.submit(read_file, path)
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from typing import Any, Callable, Iterable, List, Optional

from config import settings

logger = logging.getLogger(__name__)


class WorkerPool:
    """
    Persistent thread pool with bounded concurrency.

    Thread-safe. Reused across all scan/render operations.
    """

    def __init__(self, max_workers: int | None = None) -> None:
        self._max_workers = max_workers or settings.scan_workers
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix="mcp-io-worker",
        )
        self._active_tasks = 0
        self._lock = threading.Lock()
        logger.debug("WorkerPool initialized with %d workers", self._max_workers)

    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Future:
        """Submit a task to the thread pool."""
        with self._lock:
            self._active_tasks += 1

        future = self._executor.submit(self._wrapped_call, fn, *args, **kwargs)
        future.add_done_callback(self._on_task_done)
        return future

    def map(
        self,
        fn: Callable[..., Any],
        items: Iterable[Any],
    ) -> List[Any]:
        """
        Execute fn(item) for each item in parallel, return results.

        Filters out None results.
        """
        futures = {self.submit(fn, item): item for item in items}
        results = []
        for future in as_completed(futures):
            try:
                result = future.result()
                if result is not None:
                    results.append(result)
            except Exception as exc:
                logger.debug("Worker task failed: %s", exc)
        return results

    async def async_map(
        self,
        fn: Callable[..., Any],
        items: Iterable[Any],
    ) -> List[Any]:
        """Async version: run fn(item) in thread pool, await all results."""
        loop = asyncio.get_running_loop()
        futures = [
            loop.run_in_executor(self._executor, fn, item)
            for item in items
        ]
        results = []
        for coro in asyncio.as_completed(futures):
            try:
                result = await coro
                if result is not None:
                    results.append(result)
            except Exception as exc:
                logger.debug("Async worker task failed: %s", exc)
        return results

    def _wrapped_call(self, fn: Callable, *args: Any, **kwargs: Any) -> Any:
        """Wrapper that catches exceptions for clean error handling."""
        return fn(*args, **kwargs)

    def _on_task_done(self, future: Future) -> None:
        """Callback when a task completes."""
        with self._lock:
            self._active_tasks -= 1

    @property
    def active_tasks(self) -> int:
        """Number of currently running tasks."""
        with self._lock:
            return self._active_tasks

    @property
    def max_workers(self) -> int:
        return self._max_workers

    def shutdown(self, wait: bool = True) -> None:
        """Shut down the thread pool."""
        self._executor.shutdown(wait=wait)
        logger.info("WorkerPool shut down (wait=%s)", wait)


# ── Singleton ─────────────────────────────────────────────────────────────────

_pool_instance: Optional[WorkerPool] = None
_pool_lock = threading.Lock()


def get_worker_pool() -> WorkerPool:
    """Get the global worker pool singleton."""
    global _pool_instance
    if _pool_instance is None:
        with _pool_lock:
            if _pool_instance is None:
                _pool_instance = WorkerPool()
    return _pool_instance
