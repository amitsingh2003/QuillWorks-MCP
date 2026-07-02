"""
core/ – Infrastructure modules for performance, reliability, and observability.

Provides:
  - metrics:         In-process metrics collection (counters, histograms, gauges)
  - tracing:         Request-scoped context (request_id propagation)
  - dedup:           Async request deduplication (prevent duplicate concurrent ops)
  - com_thread:      Dedicated STA thread for all COM operations
  - com_resilience:  COM crash detection and recovery
  - sandbox:         Workspace security (path traversal prevention)
  - health:          Health monitoring and self-diagnostics
  - worker_pool:     Persistent thread pool (not recreated per scan)
  - cancellation:    Cooperative cancellation tokens
  - ignore_patterns: .mcpignore / .gitignore support
  - crash_handler:   Global crash diagnostics
  - hooks:           Lifecycle hook registry for pipeline extensibility
"""

from core.metrics import get_metrics, Metrics
from core.tracing import new_request_id, get_request_id
from core.dedup import RequestDeduplicator
from core.com_thread import get_com_thread, COMThread
from core.sandbox import WorkspaceSandbox, validate_path, validate_output_path
from core.health import HealthStatus
from core.worker_pool import get_worker_pool
from core.cancellation import CancellationToken, OperationCancelled
from core.com_resilience import retry_with_recovery, kill_orphan_processes
from core.hooks import get_hook_registry, HookRegistry

__all__ = [
    "get_metrics",
    "Metrics",
    "new_request_id",
    "get_request_id",
    "RequestDeduplicator",
    "get_com_thread",
    "COMThread",
    "WorkspaceSandbox",
    "validate_path",
    "validate_output_path",
    "HealthStatus",
    "get_worker_pool",
    "CancellationToken",
    "OperationCancelled",
    "retry_with_recovery",
    "kill_orphan_processes",
    "get_hook_registry",
    "HookRegistry",
]
