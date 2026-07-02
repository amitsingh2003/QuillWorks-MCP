"""
core/metrics.py – In-process metrics collection.

Lightweight metrics with zero external dependencies.
Tracks counters, histograms (with percentiles), and gauges.

Usage:
    from core.metrics import get_metrics
    m = get_metrics()
    m.increment("scan.count")
    m.record_duration("scan.duration_ms", elapsed_ms)
    m.set_gauge("com_pool.active", 2)
    print(m.summary())
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class Metrics:
    """In-process metrics collector (no external dependencies)."""

    counters: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    histograms: Dict[str, List[float]] = field(default_factory=lambda: defaultdict(list))
    gauges: Dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _start_time: float = field(default_factory=time.time, repr=False)

    # Max histogram entries per metric (prevents memory growth)
    _MAX_HISTOGRAM_SIZE: int = 1000

    def increment(self, name: str, value: int = 1) -> None:
        """Increment a counter."""
        with self._lock:
            self.counters[name] += value

    def record_duration(self, name: str, duration_ms: float) -> None:
        """Record a duration measurement in a histogram."""
        with self._lock:
            hist = self.histograms[name]
            hist.append(duration_ms)
            # Trim to last N measurements to prevent unbounded growth
            if len(hist) > self._MAX_HISTOGRAM_SIZE:
                self.histograms[name] = hist[-self._MAX_HISTOGRAM_SIZE // 2:]

    def set_gauge(self, name: str, value: float) -> None:
        """Set a gauge value (current state)."""
        with self._lock:
            self.gauges[name] = value

    def timer(self, name: str) -> "_Timer":
        """Context manager that records elapsed time in ms."""
        return _Timer(self, name)

    def summary(self) -> dict:
        """Return a snapshot of all metrics."""
        with self._lock:
            result: dict = {
                "uptime_seconds": round(time.time() - self._start_time, 1),
                "counters": dict(self.counters),
                "gauges": dict(self.gauges),
            }
            histograms = {}
            for name, values in self.histograms.items():
                if values:
                    sorted_v = sorted(values)
                    n = len(sorted_v)
                    histograms[name] = {
                        "count": n,
                        "min": round(sorted_v[0], 2),
                        "p50": round(sorted_v[n // 2], 2),
                        "p95": round(sorted_v[int(n * 0.95)], 2),
                        "p99": round(sorted_v[min(int(n * 0.99), n - 1)], 2),
                        "max": round(sorted_v[-1], 2),
                    }
            if histograms:
                result["histograms"] = histograms
            return result

    def reset(self) -> None:
        """Reset all metrics (for testing)."""
        with self._lock:
            self.counters.clear()
            self.histograms.clear()
            self.gauges.clear()


class _Timer:
    """Context manager for timing operations."""

    def __init__(self, metrics: Metrics, name: str):
        self._metrics = metrics
        self._name = name
        self._start: float = 0.0

    def __enter__(self) -> "_Timer":
        self._start = time.perf_counter()
        return self

    def __exit__(self, *_) -> None:
        elapsed_ms = (time.perf_counter() - self._start) * 1000
        self._metrics.record_duration(self._name, elapsed_ms)


# ── Singleton ─────────────────────────────────────────────────────────────────

_metrics_instance: Metrics | None = None
_metrics_lock = threading.Lock()


def get_metrics() -> Metrics:
    """Get the global metrics singleton."""
    global _metrics_instance
    if _metrics_instance is None:
        with _metrics_lock:
            if _metrics_instance is None:
                _metrics_instance = Metrics()
    return _metrics_instance
