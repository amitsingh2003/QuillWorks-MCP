"""
cache/zep_memory.py – Zep-inspired long-term memory for document generation sessions.

Zep (https://www.getzep.com) is a long-term memory service for AI assistants.
This module implements the same concepts locally using SQLite — no external
service required.

What it stores:
  - Session facts:  key insights extracted during a document generation run
                    (e.g. "project uses FastAPI", "team = 3 devs")
  - User signals:   implicit preferences captured from prior runs
                    (e.g. preferred theme, audience, doc type)
  - Document memory: summaries of previously generated documents for context
                    handoff between sessions

Why this matters:
  - Without memory, every scan_and_preview starts from zero
  - With Zep-style memory, the second document for the same project
    picks up context from the first: same theme, same detected stack,
    same terminology preferences

Design:
  - SQLite-backed, stored at ~/.ms-word-mcp/zep_memory.db
  - Three tables: sessions, facts, user_signals
  - Thread-safe, lazy-open connection
  - Automatic TTL: facts expire after 30 days, signals persist indefinitely
  - All facts are workspace-scoped (keyed by resolved workspace_path)
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# ── Storage path ──────────────────────────────────────────────────────────────

_DB_DIR  = Path.home() / ".ms-word-mcp"
_DB_PATH = _DB_DIR / "zep_memory.db"

# ── TTL ───────────────────────────────────────────────────────────────────────

_FACT_TTL_DAYS    = 30     # session facts expire after N days
_SIGNAL_TTL_DAYS  = 365    # user signals persist for 1 year


# ── Data models ───────────────────────────────────────────────────────────────

@dataclass
class SessionFact:
    """A single grounded fact extracted during a document generation session."""
    workspace_path: str
    session_id: str
    key: str               # e.g. "primary_language", "framework", "entry_point"
    value: str             # e.g. "Python", "FastAPI", "main.py"
    confidence: float = 1.0
    source: str = ""       # where the fact came from ("rag", "ast", "user")
    created_at: float = field(default_factory=time.time)


@dataclass
class UserSignal:
    """Long-term user preference extracted from implicit feedback."""
    key: str               # e.g. "preferred_theme", "preferred_audience", "preferred_doc_type"
    value: str             # e.g. "executive", "development team", "Technical Specification"
    workspace_path: str = ""   # "" = global, otherwise workspace-specific
    weight: float = 1.0    # higher = stronger signal (incremented on repeated pattern)
    last_seen: float = field(default_factory=time.time)


# ── Database schema ───────────────────────────────────────────────────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS session_facts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace     TEXT    NOT NULL,
    session_id    TEXT    NOT NULL,
    key           TEXT    NOT NULL,
    value         TEXT    NOT NULL,
    confidence    REAL    DEFAULT 1.0,
    source        TEXT    DEFAULT '',
    created_at    REAL    NOT NULL,
    expires_at    REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_facts_workspace ON session_facts(workspace);
CREATE INDEX IF NOT EXISTS idx_facts_session   ON session_facts(session_id);

CREATE TABLE IF NOT EXISTS user_signals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    key           TEXT    NOT NULL,
    value         TEXT    NOT NULL,
    workspace     TEXT    DEFAULT '',
    weight        REAL    DEFAULT 1.0,
    last_seen     REAL    NOT NULL,
    expires_at    REAL    NOT NULL,
    UNIQUE(key, value, workspace) ON CONFLICT REPLACE
);
CREATE INDEX IF NOT EXISTS idx_signals_workspace ON user_signals(workspace);

CREATE TABLE IF NOT EXISTS document_summaries (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace     TEXT    NOT NULL,
    doc_type      TEXT    NOT NULL,
    title         TEXT    NOT NULL,
    summary       TEXT    NOT NULL,
    sections_json TEXT    DEFAULT '[]',
    created_at    REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_summaries_workspace ON document_summaries(workspace);
"""


# ── ZepMemory ─────────────────────────────────────────────────────────────────

class ZepMemory:
    """
    SQLite-backed long-term memory store (Zep-compatible API subset).

    Thread-safe via per-instance lock + SQLite WAL mode.
    """

    def __init__(self, db_path: Path = _DB_PATH) -> None:
        self._db_path = db_path
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = None
        self._ensure_db()

    def _ensure_db(self) -> None:
        """Create the database and schema if they don't exist."""
        try:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript(_SCHEMA)
        except Exception as exc:
            logger.debug("ZepMemory: DB setup error (non-fatal): %s", exc)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path), timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.row_factory = sqlite3.Row
        return conn

    # ── Session facts ─────────────────────────────────────────────────────────

    def store_facts(self, facts: List[SessionFact]) -> None:
        """Persist a batch of session facts."""
        if not facts:
            return
        ttl = _FACT_TTL_DAYS * 86400
        rows = [
            (
                f.workspace_path, f.session_id, f.key, f.value,
                f.confidence, f.source, f.created_at, f.created_at + ttl,
            )
            for f in facts
        ]
        try:
            with self._lock, self._connect() as conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO session_facts "
                    "(workspace, session_id, key, value, confidence, source, created_at, expires_at) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    rows,
                )
        except Exception as exc:
            logger.debug("ZepMemory.store_facts failed: %s", exc)

    def get_facts(
        self,
        workspace_path: str,
        session_id: str = "",
        min_confidence: float = 0.5,
    ) -> List[SessionFact]:
        """Retrieve non-expired facts for a workspace (optionally filtered by session)."""
        try:
            now = time.time()
            with self._lock, self._connect() as conn:
                if session_id:
                    rows = conn.execute(
                        "SELECT * FROM session_facts WHERE workspace=? AND session_id=? "
                        "AND expires_at>? AND confidence>=? ORDER BY created_at DESC",
                        (workspace_path, session_id, now, min_confidence),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM session_facts WHERE workspace=? "
                        "AND expires_at>? AND confidence>=? ORDER BY created_at DESC",
                        (workspace_path, now, min_confidence),
                    ).fetchall()
                return [
                    SessionFact(
                        workspace_path=r["workspace"],
                        session_id=r["session_id"],
                        key=r["key"],
                        value=r["value"],
                        confidence=r["confidence"],
                        source=r["source"],
                        created_at=r["created_at"],
                    )
                    for r in rows
                ]
        except Exception as exc:
            logger.debug("ZepMemory.get_facts failed: %s", exc)
            return []

    def get_facts_as_context(self, workspace_path: str) -> str:
        """
        Return stored facts as a compact context string for injection
        into prompts or spec builders.

        Example output:
            Project memory:
            - primary_language: Python (confidence: high)
            - framework: FastMCP (confidence: high)
            - preferred_audience: development team
        """
        facts = self.get_facts(workspace_path)
        if not facts:
            return ""

        # Deduplicate by key (keep highest confidence)
        by_key: Dict[str, SessionFact] = {}
        for f in facts:
            if f.key not in by_key or f.confidence > by_key[f.key].confidence:
                by_key[f.key] = f

        lines = ["Project memory:"]
        for key, fact in sorted(by_key.items()):
            conf_label = "high" if fact.confidence >= 0.8 else "medium" if fact.confidence >= 0.5 else "low"
            lines.append(f"  - {key}: {fact.value} (confidence: {conf_label})")

        return "\n".join(lines)

    # ── User signals ──────────────────────────────────────────────────────────

    def record_signal(
        self,
        key: str,
        value: str,
        workspace_path: str = "",
        delta: float = 1.0,
    ) -> None:
        """
        Record or reinforce a user preference signal.

        Called implicitly when the user approves a document:
          - Theme used → record_signal("preferred_theme", "executive")
          - Doc type   → record_signal("preferred_doc_type", "Technical Specification")
        """
        ttl = _SIGNAL_TTL_DAYS * 86400
        now = time.time()
        try:
            with self._lock, self._connect() as conn:
                existing = conn.execute(
                    "SELECT weight FROM user_signals WHERE key=? AND value=? AND workspace=?",
                    (key, value, workspace_path),
                ).fetchone()
                new_weight = (existing["weight"] + delta) if existing else delta
                conn.execute(
                    "INSERT OR REPLACE INTO user_signals "
                    "(key, value, workspace, weight, last_seen, expires_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (key, value, workspace_path, new_weight, now, now + ttl),
                )
        except Exception as exc:
            logger.debug("ZepMemory.record_signal failed: %s", exc)

    def get_top_signal(
        self,
        key: str,
        workspace_path: str = "",
    ) -> Optional[str]:
        """
        Return the highest-weight value for a preference key.

        Checks workspace-specific signals first, then global ones.
        Returns None if no signal exists.
        """
        now = time.time()
        try:
            with self._lock, self._connect() as conn:
                # Try workspace-specific first
                for ws in (workspace_path, ""):
                    row = conn.execute(
                        "SELECT value FROM user_signals WHERE key=? AND workspace=? "
                        "AND expires_at>? ORDER BY weight DESC LIMIT 1",
                        (key, ws, now),
                    ).fetchone()
                    if row:
                        return row["value"]
        except Exception as exc:
            logger.debug("ZepMemory.get_top_signal failed: %s", exc)
        return None

    # ── Document summaries ────────────────────────────────────────────────────

    def store_document_summary(
        self,
        workspace_path: str,
        doc_type: str,
        title: str,
        summary: str,
        sections: Optional[List[str]] = None,
    ) -> None:
        """Store a summary of a generated document for cross-session context."""
        try:
            with self._lock, self._connect() as conn:
                conn.execute(
                    "INSERT INTO document_summaries "
                    "(workspace, doc_type, title, summary, sections_json, created_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (
                        workspace_path, doc_type, title, summary,
                        json.dumps(sections or []), time.time(),
                    ),
                )
        except Exception as exc:
            logger.debug("ZepMemory.store_document_summary failed: %s", exc)

    def get_document_summaries(
        self,
        workspace_path: str,
        doc_type: str = "",
        limit: int = 5,
    ) -> List[dict]:
        """Return recent document summaries for a workspace."""
        try:
            with self._lock, self._connect() as conn:
                if doc_type:
                    rows = conn.execute(
                        "SELECT * FROM document_summaries WHERE workspace=? AND doc_type=? "
                        "ORDER BY created_at DESC LIMIT ?",
                        (workspace_path, doc_type, limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM document_summaries WHERE workspace=? "
                        "ORDER BY created_at DESC LIMIT ?",
                        (workspace_path, limit),
                    ).fetchall()
                return [
                    {
                        "doc_type": r["doc_type"],
                        "title": r["title"],
                        "summary": r["summary"],
                        "sections": json.loads(r["sections_json"] or "[]"),
                        "created_at": r["created_at"],
                    }
                    for r in rows
                ]
        except Exception as exc:
            logger.debug("ZepMemory.get_document_summaries failed: %s", exc)
            return []

    # ── Maintenance ───────────────────────────────────────────────────────────

    def prune_expired(self) -> int:
        """Delete expired facts and signals. Returns total rows deleted."""
        now = time.time()
        deleted = 0
        try:
            with self._lock, self._connect() as conn:
                c1 = conn.execute(
                    "DELETE FROM session_facts WHERE expires_at<?", (now,)
                ).rowcount
                c2 = conn.execute(
                    "DELETE FROM user_signals WHERE expires_at<?", (now,)
                ).rowcount
                deleted = c1 + c2
        except Exception as exc:
            logger.debug("ZepMemory.prune_expired failed: %s", exc)
        return deleted


# ── Module-level singleton ────────────────────────────────────────────────────

_memory_instance: Optional[ZepMemory] = None
_memory_lock = threading.Lock()


def get_zep_memory() -> ZepMemory:
    """Return the global ZepMemory singleton."""
    global _memory_instance
    if _memory_instance is None:
        with _memory_lock:
            if _memory_instance is None:
                _memory_instance = ZepMemory()
    return _memory_instance


# ── Convenience helpers used by the scan pipeline ─────────────────────────────

def extract_and_store_facts(
    workspace_path: str,
    session_id: str,
    workspace_data: dict,
    profile=None,
) -> None:
    """
    Extract key facts from a workspace scan and store them in Zep memory.

    Called automatically at the end of scan_and_preview so subsequent
    sessions can benefit from the accumulated knowledge.

    Args:
        workspace_path: Absolute path to the workspace.
        session_id:     Unique ID for this generation session (job_id).
        workspace_data: The scan result dict from workspace_tools.
        profile:        Optional ProjectProfile from smart_content.
    """
    facts: List[SessionFact] = []

    def _fact(key: str, value: str, confidence: float = 0.9, source: str = "scan"):
        if value:
            facts.append(SessionFact(
                workspace_path=workspace_path,
                session_id=session_id,
                key=key,
                value=str(value),
                confidence=confidence,
                source=source,
            ))

    # From workspace scan
    _fact("project_name", workspace_data.get("project_name", ""))
    for lang in (workspace_data.get("languages") or [])[:3]:
        _fact("language", lang, source="scan")

    # From profile (if available)
    if profile:
        _fact("project_type", getattr(profile, "project_type", ""), 0.85, "profile")
        for fw in (getattr(profile, "frameworks", None) or [])[:3]:
            _fact("framework", fw, 0.85, "profile")
        if getattr(profile, "entry_points", None):
            _fact("entry_point", profile.entry_points[0], 0.9, "ast")

    if facts:
        get_zep_memory().store_facts(facts)
        logger.debug("ZepMemory: stored %d facts for workspace %s", len(facts), workspace_path)
