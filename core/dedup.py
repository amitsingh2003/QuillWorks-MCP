"""
core/dedup.py – Async request deduplication.

Prevents duplicate concurrent operations (e.g. two rapid scan calls
for the same workspace). If a key is already in-flight, callers wait
for the existing result instead of re-executing.

Usage:
    from core.dedup import get_deduplicator

    dedup = get_deduplicator()

    async def scan_workspace_impl(path: str) -> str:
        key = f"scan:{Path(path).resolve()}"
        return await dedup.execute(key, _scan_internal, path)
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)


class RequestDeduplicator:
    """
    Async-safe request deduplicator.

    If a coroutine with the same key is already in-flight, new callers
    join that existing execution instead of starting a duplicate.
    """

    def __init__(self) -> None:
        self._in_flight: dict[str, asyncio.Future] = {}
        self._lock = asyncio.Lock()

    # Joiners abort after this many seconds so a stalled owner never permanently
    # blocks new callers.  Owners get a separate hard cap via asyncio.wait_for.
    JOINER_TIMEOUT_S: float = 90.0
    OWNER_TIMEOUT_S: float = 120.0

    async def execute(
        self,
        key: str,
        fn: Callable[..., Awaitable[Any]],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """
        Execute fn(*args, **kwargs) with deduplication on key.

        If key is already in-flight, waits for and returns its result.
        Joiners time out after JOINER_TIMEOUT_S; owners after OWNER_TIMEOUT_S.
        This prevents a stalled owner from permanently blocking all callers.
        """
        # Phase 1: atomically check in-flight or register as owner.
        async with self._lock:
            if key in self._in_flight:
                logger.debug("Dedup: joining in-flight request for key=%s", key)
                fut: asyncio.Future = self._in_flight[key]
                is_owner = False
            else:
                fut = asyncio.get_running_loop().create_future()
                self._in_flight[key] = fut
                is_owner = True

        # Phase 2a: joiner — wait with timeout so a stalled owner can't block forever.
        if not is_owner:
            try:
                return await asyncio.wait_for(asyncio.shield(fut), timeout=self.JOINER_TIMEOUT_S)
            except asyncio.TimeoutError:
                logger.warning(
                    "Dedup: joiner timed out after %.0fs waiting for key=%s — running independently",
                    self.JOINER_TIMEOUT_S, key,
                )
                # Fall through: become an independent runner for this request.
                return await asyncio.wait_for(fn(*args, **kwargs), timeout=self.OWNER_TIMEOUT_S)

        # Phase 2b: owner — execute with hard cap and always settle the future.
        try:
            result = await asyncio.wait_for(fn(*args, **kwargs), timeout=self.OWNER_TIMEOUT_S)
            fut.set_result(result)
            return result
        except asyncio.TimeoutError as exc:
            timeout_exc = TimeoutError(
                f"scan_workspace timed out after {self.OWNER_TIMEOUT_S:.0f}s for key={key}"
            )
            if not fut.done():
                fut.set_exception(timeout_exc)
            logger.warning("Dedup: owner timed out for key=%s", key)
            raise timeout_exc from exc
        except Exception as exc:
            if not fut.done():
                fut.set_exception(exc)
            raise
        finally:
            async with self._lock:
                self._in_flight.pop(key, None)

    @property
    def in_flight_count(self) -> int:
        """Number of currently in-flight requests."""
        return len(self._in_flight)


# ── Singleton ─────────────────────────────────────────────────────────────────

_dedup_instance: RequestDeduplicator | None = None
_dedup_lock = threading.Lock()


def get_deduplicator() -> RequestDeduplicator:
    """Get the global deduplicator singleton."""
    global _dedup_instance
    if _dedup_instance is None:
        with _dedup_lock:
            if _dedup_instance is None:
                _dedup_instance = RequestDeduplicator()
    return _dedup_instance
