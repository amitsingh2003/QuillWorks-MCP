"""
core/checkpoint.py – Lightweight pipeline checkpoint & recovery.

Saves pipeline state between orchestrator stages (Context → Build → Review)
to a SQLite database. If the process crashes mid-pipeline, the next run can
resume from the last completed stage instead of restarting from scratch.

Design principles:
  - Zero-config: checkpoint DB auto-created in ~/.ms-word-mcp/checkpoints/
  - Per-workspace isolation: checkpoint keyed by workspace + request hash
  - Automatic cleanup: completed checkpoints expire after 1 hour
  - Thread-safe: uses WAL mode + busy_timeout

Inspired by Temporal's durable execution model, but implemented as a
lightweight local alternative with no external infrastructure.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Checkpoint DB location
_CHECKPOINT_DIR = Path.home() / ".ms-word-mcp" / "checkpoints"
_CHECKPOINT_DB = _CHECKPOINT_DIR / "pipeline_checkpoints.db"
_CHECKPOINT_MAX_AGE_SECONDS = 3600  # 1 hour


class PipelineStage(str, Enum):
    """Stages in the document generation pipeline."""
    INITIALIZED = "initialized"
    CONTEXT_DONE = "context_done"
    BUILD_DONE = "build_done"
    REVIEW_DONE = "review_done"
    RETRY_START = "retry_start"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Checkpoint:
    """Snapshot of pipeline state at a given stage."""
    checkpoint_id: str
    workspace_path: str
    request_hash: str
    stage: str
    doc_type: str
    section_headings: List[str]
    state_data: Dict[str, Any]  # serializable pipeline state
    created_at: float
    updated_at: float
    retries_used: int = 0


class CheckpointStore:
    """
    SQLite-backed checkpoint store for pipeline recovery.

    Usage:
        store = get_checkpoint_store()
        cp_id = store.create(workspace_path, doc_type, headings)
        store.advance(cp_id, PipelineStage.CONTEXT_DONE, {"context": ...})
        ...
        # On crash recovery:
        cp = store.get_latest(workspace_path, doc_type, headings)
        if cp and cp.stage == PipelineStage.CONTEXT_DONE.value:
            # Resume from build stage using cp.state_data["context"]
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = None

    def _get_conn(self) -> sqlite3.Connection:
        """Lazy-init connection with WAL mode."""
        if self._conn is None:
            _CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(_CHECKPOINT_DB),
                check_same_thread=False,
                timeout=10.0,
            )
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    workspace_path TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    doc_type TEXT NOT NULL,
                    section_headings TEXT NOT NULL,
                    state_data TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    retries_used INTEGER DEFAULT 0
                )
            """)
            self._conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_cp_lookup
                ON checkpoints(workspace_path, request_hash)
            """)
            self._conn.commit()
        return self._conn

    @staticmethod
    def _request_hash(workspace_path: str, doc_type: str, headings: List[str]) -> str:
        """Deterministic hash for a specific pipeline request."""
        key = f"{workspace_path}|{doc_type}|{'|'.join(sorted(headings))}"
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    def create(
        self,
        workspace_path: str,
        doc_type: str,
        section_headings: List[str],
    ) -> str:
        """Create a new checkpoint at INITIALIZED stage. Returns checkpoint_id."""
        req_hash = self._request_hash(workspace_path, doc_type, section_headings)
        cp_id = f"cp_{req_hash}_{int(time.time() * 1000)}"
        now = time.time()

        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """INSERT INTO checkpoints
                   (checkpoint_id, workspace_path, request_hash, stage,
                    doc_type, section_headings, state_data, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    cp_id, workspace_path, req_hash,
                    PipelineStage.INITIALIZED.value,
                    doc_type, json.dumps(section_headings),
                    json.dumps({}), now, now,
                ),
            )
            conn.commit()

        logger.debug("Checkpoint created: %s (stage=%s)", cp_id, PipelineStage.INITIALIZED.value)
        return cp_id

    def advance(
        self,
        checkpoint_id: str,
        stage: PipelineStage,
        state_data: Dict[str, Any],
        retries_used: int = 0,
    ) -> None:
        """Advance checkpoint to the next stage with serialized state."""
        now = time.time()
        # Ensure state_data is JSON-serializable (strip non-serializable objects)
        safe_state = _safe_serialize(state_data)

        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """UPDATE checkpoints
                   SET stage = ?, state_data = ?, updated_at = ?, retries_used = ?
                   WHERE checkpoint_id = ?""",
                (stage.value, json.dumps(safe_state), now, retries_used, checkpoint_id),
            )
            conn.commit()

        logger.debug("Checkpoint advanced: %s → %s", checkpoint_id, stage.value)

    def get_latest(
        self,
        workspace_path: str,
        doc_type: str,
        section_headings: List[str],
    ) -> Optional[Checkpoint]:
        """
        Get the most recent checkpoint for a matching request.

        Only returns checkpoints that are not yet COMPLETED/FAILED and
        not older than _CHECKPOINT_MAX_AGE_SECONDS.
        """
        req_hash = self._request_hash(workspace_path, doc_type, section_headings)
        cutoff = time.time() - _CHECKPOINT_MAX_AGE_SECONDS

        with self._lock:
            conn = self._get_conn()
            row = conn.execute(
                """SELECT checkpoint_id, workspace_path, request_hash, stage,
                          doc_type, section_headings, state_data,
                          created_at, updated_at, retries_used
                   FROM checkpoints
                   WHERE workspace_path = ? AND request_hash = ?
                         AND stage NOT IN (?, ?)
                         AND created_at > ?
                   ORDER BY updated_at DESC LIMIT 1""",
                (
                    workspace_path, req_hash,
                    PipelineStage.COMPLETED.value,
                    PipelineStage.FAILED.value,
                    cutoff,
                ),
            ).fetchone()

        if not row:
            return None

        return Checkpoint(
            checkpoint_id=row[0],
            workspace_path=row[1],
            request_hash=row[2],
            stage=row[3],
            doc_type=row[4],
            section_headings=json.loads(row[5]),
            state_data=json.loads(row[6]),
            created_at=row[7],
            updated_at=row[8],
            retries_used=row[9],
        )

    def mark_complete(self, checkpoint_id: str) -> None:
        """Mark a checkpoint as successfully completed."""
        self.advance(checkpoint_id, PipelineStage.COMPLETED, {})

    def mark_failed(self, checkpoint_id: str, error: str = "") -> None:
        """Mark a checkpoint as failed."""
        self.advance(checkpoint_id, PipelineStage.FAILED, {"error": error})

    def cleanup_expired(self) -> int:
        """Remove checkpoints older than max age. Returns count removed."""
        cutoff = time.time() - _CHECKPOINT_MAX_AGE_SECONDS

        with self._lock:
            conn = self._get_conn()
            cursor = conn.execute(
                "DELETE FROM checkpoints WHERE created_at < ?", (cutoff,)
            )
            conn.commit()
            return cursor.rowcount

    def get_active_checkpoints(self, workspace_path: Optional[str] = None) -> List[Checkpoint]:
        """List all active (non-completed, non-failed) checkpoints."""
        with self._lock:
            conn = self._get_conn()
            if workspace_path:
                rows = conn.execute(
                    """SELECT checkpoint_id, workspace_path, request_hash, stage,
                              doc_type, section_headings, state_data,
                              created_at, updated_at, retries_used
                       FROM checkpoints
                       WHERE workspace_path = ?
                             AND stage NOT IN (?, ?)
                       ORDER BY updated_at DESC""",
                    (workspace_path, PipelineStage.COMPLETED.value, PipelineStage.FAILED.value),
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT checkpoint_id, workspace_path, request_hash, stage,
                              doc_type, section_headings, state_data,
                              created_at, updated_at, retries_used
                       FROM checkpoints
                       WHERE stage NOT IN (?, ?)
                       ORDER BY updated_at DESC""",
                    (PipelineStage.COMPLETED.value, PipelineStage.FAILED.value),
                ).fetchall()

        return [
            Checkpoint(
                checkpoint_id=r[0], workspace_path=r[1], request_hash=r[2],
                stage=r[3], doc_type=r[4], section_headings=json.loads(r[5]),
                state_data=json.loads(r[6]), created_at=r[7], updated_at=r[8],
                retries_used=r[9],
            )
            for r in rows
        ]


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _safe_serialize(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Make a dict JSON-serializable by converting non-serializable values.

    Handles dataclasses, Path objects, sets, and custom objects gracefully.
    """
    result = {}
    for key, value in data.items():
        try:
            json.dumps(value)
            result[key] = value
        except (TypeError, ValueError):
            if hasattr(value, "__dataclass_fields__"):
                result[key] = asdict(value)
            elif isinstance(value, Path):
                result[key] = str(value)
            elif isinstance(value, set):
                result[key] = list(value)
            elif hasattr(value, "model_dump"):
                result[key] = value.model_dump()
            elif hasattr(value, "__dict__"):
                result[key] = {k: str(v) for k, v in value.__dict__.items()
                               if not k.startswith("_")}
            else:
                result[key] = str(value)
    return result


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════════════════

_store: Optional[CheckpointStore] = None
_store_lock = threading.Lock()


def get_checkpoint_store() -> CheckpointStore:
    """Return the global CheckpointStore singleton."""
    global _store
    with _store_lock:
        if _store is None:
            _store = CheckpointStore()
        return _store
