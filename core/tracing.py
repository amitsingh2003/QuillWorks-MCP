"""
core/tracing.py – Request-scoped context propagation.

Assigns a unique request_id to each MCP tool invocation, enabling
correlated logging across all modules for a single request.

Usage:
    from core.tracing import new_request_id, get_request_id, TracingFilter

    # At the start of each tool call:
    rid = new_request_id()

    # In any module:
    logger.info("doing work", extra={"request_id": get_request_id()})

    # Or attach TracingFilter to logger for automatic injection:
    logging.getLogger().addFilter(TracingFilter())
"""

from __future__ import annotations

import contextvars
import logging
import uuid

# Context variable for request ID (async-safe, thread-safe)
_request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "request_id", default="---"
)


def new_request_id() -> str:
    """Generate and set a new request ID for the current context."""
    rid = uuid.uuid4().hex[:12]
    _request_id_var.set(rid)
    return rid


def get_request_id() -> str:
    """Get the current request ID."""
    return _request_id_var.get()


class TracingFilter(logging.Filter):
    """
    Logging filter that injects request_id into all log records.

    Add to root logger:
        logging.getLogger().addFilter(TracingFilter())

    Then use %(request_id)s in format string.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = _request_id_var.get()  # type: ignore[attr-defined]
        return True


# ══════════════════════════════════════════════════════════════════════════════
# Optional OpenTelemetry integration
# ══════════════════════════════════════════════════════════════════════════════

_otel_available = False
_tracer = None

try:
    from opentelemetry import trace as _otel_trace  # type: ignore[import]
    from opentelemetry.sdk.trace import TracerProvider as _TracerProvider  # type: ignore[import]

    # Only set up provider if one hasn't been configured externally already.
    if not isinstance(_otel_trace.get_tracer_provider(), _TracerProvider):
        _provider = _TracerProvider()
        _otel_trace.set_tracer_provider(_provider)

    _tracer = _otel_trace.get_tracer("ms-mcp", "1.0")
    _otel_available = True
except ImportError:
    pass  # opentelemetry-sdk not installed — fall back to no-op


import contextlib  # noqa: E402


@contextlib.contextmanager
def span(name: str, attributes: dict | None = None):
    """
    Context manager that creates an OTEL span when the SDK is available,
    otherwise is a transparent no-op.

    Args:
        name:       Span name, e.g. ``"BuilderAgent.build_document"``.
        attributes: Optional key/value metadata added to the span.

    Example::

        with span("Orchestrator.generate_document", {"doc_type": "word"}):
            result = orchestrator.generate_document(...)
    """
    if _otel_available and _tracer is not None:
        with _tracer.start_as_current_span(name) as s:
            if attributes:
                for k, v in attributes.items():
                    s.set_attribute(k, str(v))
            yield s
    else:
        yield None
