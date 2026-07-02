"""
core/progress.py – Job progress tracking for long-running MCP operations.

Design:
  - Each long-running tool call gets a unique `job_id` (UUID).
  - During execution, tools call `emit(job_id, stage, message, pct)` to
    record progress events into an in-memory circular buffer.
  - The `get_progress` MCP tool lets AI agents poll the progress of any
    active or recently completed job.
  - Completed/failed job records are kept for 10 minutes then evicted.
  - Thread-safe; no external dependencies.

Usage in tools:
    from core.progress import new_job, emit, finish_job, fail_job

    job_id = new_job("scan_and_preview", workspace_path)
    emit(job_id, "scan",    "Scanning workspace…",      10)
    emit(job_id, "rag",     "Indexing RAG…",             30)
    emit(job_id, "quality", "Running quality gate…",     60)
    emit(job_id, "render",  "Rendering to temp file…",   85)
    finish_job(job_id, "Preview ready")

Usage in the MCP layer:
    from core.progress import get_progress_snapshot
    snapshot = get_progress_snapshot(job_id)

"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class ProgressEvent:
    """A single progress event emitted during a job."""
    timestamp: float
    stage: str
    message: str
    percent: int          # 0–100


@dataclass
class JobRecord:
    """All tracking state for one job."""
    job_id: str
    operation: str
    context: str          # e.g. workspace path or filename
    status: str           # "running" | "completed" | "failed"
    events: List[ProgressEvent] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    final_message: str = ""
    current_percent: int = 0
    result_json: str = ""  # full tool result stored on completion for get_scan_result()

    # Keep at most this many events (oldest evicted when exceeded)
    _MAX_EVENTS: int = field(default=50, init=False, repr=False, compare=False)

    def add_event(self, stage: str, message: str, percent: int) -> None:
        evt = ProgressEvent(
            timestamp=time.time(),
            stage=stage,
            message=message,
            percent=max(0, min(100, percent)),
        )
        self.events.append(evt)
        if len(self.events) > self._MAX_EVENTS:
            self.events = self.events[-self._MAX_EVENTS :]
        self.current_percent = evt.percent

    def to_dict(self) -> dict:
        elapsed = (
            (self.finished_at or time.time()) - self.started_at
        )
        return {
            "job_id":          self.job_id,
            "operation":       self.operation,
            "context":         self.context,
            "status":          self.status,
            "current_percent": self.current_percent,
            "elapsed_s":       round(elapsed, 2),
            "final_message":   self.final_message,
            "events": [
                {
                    "stage":   e.stage,
                    "message": e.message,
                    "percent": e.percent,
                    "elapsed_s": round(e.timestamp - self.started_at, 2),
                }
                for e in self.events
            ],
        }


# ── ProgressTracker singleton ─────────────────────────────────────────────────

class ProgressTracker:
    """
    Thread-safe in-process job registry.

    Completed jobs are retained for `_TTL_SECONDS` (default 10 min) before
    being evicted so agents can still query them after a tool returns.
    """

    _TTL_SECONDS: float = 600.0   # 10 minutes
    _MAX_JOBS: int = 200          # hard cap to prevent unbounded growth

    def __init__(self) -> None:
        self._jobs: Dict[str, JobRecord] = {}
        self._lock = threading.Lock()

    # ── Write API ─────────────────────────────────────────────────────────────

    def new_job(self, operation: str, context: str = "") -> str:
        """Register a new job; return its job_id."""
        job_id = str(uuid.uuid4())[:8]   # short 8-char prefix for readability
        record = JobRecord(
            job_id=job_id,
            operation=operation,
            context=context,
            status="running",
        )
        with self._lock:
            self._evict_expired()
            # If at cap, remove oldest completed job
            if len(self._jobs) >= self._MAX_JOBS:
                oldest_done = next(
                    (jid for jid, j in self._jobs.items() if j.status != "running"),
                    None,
                )
                if oldest_done:
                    del self._jobs[oldest_done]
            self._jobs[job_id] = record
        return job_id

    def emit(
        self,
        job_id: str,
        stage: str,
        message: str,
        percent: int = 0,
    ) -> None:
        """Record a progress event for job_id (no-op if job not found)."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None:
            job.add_event(stage, message, percent)

    def finish_job(self, job_id: str, message: str = "Done") -> None:
        """Mark a job as completed."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None:
            job.status = "completed"
            job.finished_at = time.time()
            job.final_message = message
            job.current_percent = 100
            job.add_event("done", message, 100)

    def fail_job(self, job_id: str, error: str) -> None:
        """Mark a job as failed."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None:
            job.status = "failed"
            job.finished_at = time.time()
            job.final_message = error
            job.add_event("error", error, job.current_percent)

    def store_result(self, job_id: str, result_json: str) -> None:
        """Attach the full tool result to a job so get_scan_result() can retrieve it."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is not None:
            job.result_json = result_json

    def get_result(self, job_id: str) -> Optional[str]:
        """Return the stored result JSON for a completed job, or None."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return None
        return job.result_json if job.result_json else None

    # ── Read API ──────────────────────────────────────────────────────────────

    def get_snapshot(self, job_id: str) -> Optional[dict]:
        """Return progress snapshot for job_id, or None if not found."""
        with self._lock:
            job = self._jobs.get(job_id)
        return job.to_dict() if job else None

    def list_jobs(self, status: Optional[str] = None) -> list:
        """List all jobs (optionally filtered by status)."""
        with self._lock:
            jobs = list(self._jobs.values())
        result = [j.to_dict() for j in jobs]
        if status:
            result = [j for j in result if j["status"] == status]
        result.sort(key=lambda j: j.get("elapsed_s", 0), reverse=True)
        return result

    # ── Maintenance ───────────────────────────────────────────────────────────

    def _evict_expired(self) -> None:
        """Remove completed/failed jobs older than TTL (call under _lock)."""
        now = time.time()
        stale = [
            jid for jid, j in self._jobs.items()
            if j.status != "running"
            and j.finished_at is not None
            and (now - j.finished_at) > self._TTL_SECONDS
        ]
        for jid in stale:
            del self._jobs[jid]


# ── Module-level singleton ────────────────────────────────────────────────────

_tracker: ProgressTracker = ProgressTracker()


def get_tracker() -> ProgressTracker:
    """Return the global ProgressTracker singleton."""
    return _tracker


# ── Convenience top-level functions ──────────────────────────────────────────

def new_job(operation: str, context: str = "") -> str:
    """Create a new progress job; return job_id."""
    return get_tracker().new_job(operation, context)


def emit(job_id: str, stage: str, message: str, percent: int = 0) -> None:
    """Emit a progress event for a job."""
    get_tracker().emit(job_id, stage, message, percent)


def finish_job(job_id: str, message: str = "Done") -> None:
    """Mark a job as completed."""
    get_tracker().finish_job(job_id, message)


def fail_job(job_id: str, error: str) -> None:
    """Mark a job as failed."""
    get_tracker().fail_job(job_id, error)


def get_progress_snapshot(job_id: str) -> Optional[dict]:
    """Get the current progress snapshot for a job."""
    return get_tracker().get_snapshot(job_id)


def store_result(job_id: str, result_json: str) -> None:
    """Attach the full tool result JSON to a job record."""
    get_tracker().store_result(job_id, result_json)


def get_result(job_id: str) -> Optional[str]:
    """Return the stored result JSON for a completed job, or None."""
    return get_tracker().get_result(job_id)
