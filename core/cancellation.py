"""
core/cancellation.py – Cooperative cancellation for long-running operations.

Provides a CancellationToken that can be checked between iterations
in renderers and scan operations to allow early termination.
"""

from __future__ import annotations

import threading
from typing import Optional


class OperationCancelled(Exception):
    """Raised when an operation is cancelled via its token."""
    pass


class CancellationToken:
    """
    Cooperative cancellation token for long-running operations.

    Usage:
        token = CancellationToken()
        # In the operation:
        for item in items:
            token.check()  # Raises OperationCancelled if cancelled
            process(item)

        # From another thread:
        token.cancel()
    """

    def __init__(self):
        self._cancelled = threading.Event()
        self._reason: Optional[str] = None

    def cancel(self, reason: str = "Operation cancelled") -> None:
        """Signal cancellation."""
        self._reason = reason
        self._cancelled.set()

    @property
    def is_cancelled(self) -> bool:
        """Check if cancellation was requested (non-blocking)."""
        return self._cancelled.is_set()

    @property
    def reason(self) -> Optional[str]:
        """Get the cancellation reason, if cancelled."""
        return self._reason if self._cancelled.is_set() else None

    def check(self) -> None:
        """
        Check if cancelled; raise OperationCancelled if so.

        Call this between iterations in long-running loops.
        """
        if self._cancelled.is_set():
            raise OperationCancelled(self._reason or "Operation cancelled")

    def wait(self, timeout: float = 0) -> bool:
        """
        Wait for cancellation signal.

        Args:
            timeout: Max seconds to wait (0 = non-blocking check).

        Returns:
            True if cancelled, False if timeout elapsed.
        """
        return self._cancelled.wait(timeout=timeout)

    def reset(self) -> None:
        """Reset token for reuse (not recommended in most cases)."""
        self._cancelled.clear()
        self._reason = None
