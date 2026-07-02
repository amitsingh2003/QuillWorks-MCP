"""
cache/document_registry.py  -- Persistent document registry with FTS5 full-text search.

Every document saved via approve_document is automatically registered here.
Manual enrichment (title, doc_type, tags, summary) can be added via
register_document().

Storage: SQLite at ~/.ms-word-mcp/registry.db
   -- Kept SEPARATE from workspace.db so it survives clear_cache()
   -- FTS5 virtual table enables full-text search across all metadata
   -- Triggers keep the FTS index in sync automatically

Searchable fields: filename, title, doc_type, tags, summary
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# Registry DB  -- separate from workspace cache so it persists across clear_cache()
_DATA_HOME = Path.home() / ".ms-word-mcp"
_REGISTRY_DIR = _DATA_HOME / "registry"
_REGISTRY_DB = _REGISTRY_DIR / "document_registry.db"

_lock = threading.Lock()


# -- Schema ----------------------------------------------------------------

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT    NOT NULL,
    file_path   TEXT    NOT NULL UNIQUE,
    file_type   TEXT    NOT NULL DEFAULT '',
    title       TEXT    NOT NULL DEFAULT '',
    doc_type    TEXT    NOT NULL DEFAULT '',
    tags        TEXT    NOT NULL DEFAULT '',
    summary     TEXT    NOT NULL DEFAULT '',
    file_size_kb REAL   NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    filename,
    title,
    doc_type,
    tags,
    summary,
    content='documents',
    content_rowid='id'
);

-- Keep FTS in sync with triggers
CREATE TRIGGER IF NOT EXISTS _docs_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, filename, title, doc_type, tags, summary)
    VALUES (new.id, new.filename, new.title, new.doc_type, new.tags, new.summary);
END;

CREATE TRIGGER IF NOT EXISTS _docs_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, filename, title, doc_type, tags, summary)
    VALUES ('delete', old.id, old.filename, old.title, old.doc_type, old.tags, old.summary);
END;

CREATE TRIGGER IF NOT EXISTS _docs_au AFTER UPDATE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, filename, title, doc_type, tags, summary)
    VALUES ('delete', old.id, old.filename, old.title, old.doc_type, old.tags, old.summary);
    INSERT INTO documents_fts(rowid, filename, title, doc_type, tags, summary)
    VALUES (new.id, new.filename, new.title, new.doc_type, new.tags, new.summary);
END;
"""


def _get_db() -> sqlite3.Connection:
    """Return a WAL-mode connection to the registry database."""
    _REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_REGISTRY_DB), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-8192")   # 8 MB
    conn.execute("PRAGMA busy_timeout=5000")  # 5s wait if another process holds lock
    conn.executescript(_SCHEMA_SQL)
    conn.commit()
    return conn


# Module-level persistent connection (avoids open/close per call).
# SQLite WAL mode supports concurrent readers + one writer across processes.
_conn_instance: Optional[sqlite3.Connection] = None
_conn_lock = threading.Lock()


def _get_conn() -> sqlite3.Connection:
    """Return the module-level persistent connection (thread-safe)."""
    global _conn_instance
    if _conn_instance is None:
        with _conn_lock:
            if _conn_instance is None:
                _conn_instance = _get_db()
    return _conn_instance


# -- Public helpers --------------------------------------------------------

def auto_register(
    file_path: Path,
    title: str = "",
    doc_type: str = "",
    tags: str = "",
    summary: str = "",
) -> None:
    """
    Register or update a document in the registry.

    Called automatically by approve_document_impl after every save.
    Safe to call multiple times for the same path (UPSERT semantics).
    """
    try:
        size_kb = round(file_path.stat().st_size / 1024, 1) if file_path.exists() else 0
    except OSError:
        size_kb = 0

    row = {
        "filename":    file_path.name,
        "file_path":   str(file_path.resolve()),
        "file_type":   file_path.suffix.lstrip(".").lower(),
        "title":       title,
        "doc_type":    doc_type,
        "tags":        tags,
        "summary":     summary,
        "file_size_kb": size_kb,
        "created_at":  datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "default_title": title or file_path.stem.replace("_", " ").title(),
    }

    try:
        with _lock:
            conn = _get_conn()
            conn.execute(
                """
                INSERT INTO documents (filename, file_path, file_type, title, doc_type,
                                       tags, summary, file_size_kb, created_at)
                VALUES (:filename, :file_path, :file_type, :default_title, :doc_type,
                        :tags, :summary, :file_size_kb, :created_at)
                ON CONFLICT(file_path) DO UPDATE SET
                    title       = CASE WHEN :title != '' THEN :title ELSE title END,
                    doc_type    = CASE WHEN excluded.doc_type != '' THEN excluded.doc_type ELSE doc_type END,
                    tags        = CASE WHEN excluded.tags != '' THEN excluded.tags ELSE tags END,
                    summary     = CASE WHEN excluded.summary != '' THEN excluded.summary ELSE summary END,
                    file_size_kb = excluded.file_size_kb
                """,
                row,
            )
            conn.commit()

            # Get the inserted/updated doc_id for Tantivy sync
            doc_id_row = conn.execute(
                "SELECT id FROM documents WHERE file_path = ?", (row["file_path"],)
            ).fetchone()
            # conn kept open (persistent singleton)

        # Sync to Tantivy index for fast BM25 search
        if doc_id_row:
            try:
                from cache.tantivy_search import get_document_searcher
                searcher = get_document_searcher()
                searcher.add_document(
                    doc_id=doc_id_row[0],
                    filename=row["filename"],
                    title=title or row.get("default_title", ""),
                    doc_type=doc_type,
                    tags=tags,
                    summary=summary,
                    file_type=row["file_type"],
                )
            except Exception as tantivy_exc:
                logger.debug("Tantivy sync skipped: %s", tantivy_exc)

        logger.info("Registry: registered %s", file_path.name)
    except Exception as exc:
        logger.warning("Registry auto_register failed (non-fatal): %s", exc)


# -- MCP tool implementations ----------------------------------------------

async def register_document_impl(
    file_path: str,
    title: str = "",
    doc_type: str = "",
    tags: str = "",
    summary: str = "",
) -> str:
    """
    Manually register or enrich a document in the registry.

    Called by the agent right after approve_document to attach rich metadata
    (title, doc_type, tags, summary) that approve_document doesn't have access to.
    Can also register documents that were created outside this server.

    Args:
        file_path: Absolute path to the .docx / .pptx / .xlsx / .pdf file.
        title:     Human-readable title (e.g. "Q3 Status Report").
        doc_type:  Category (e.g. "Status Report", "Technical Spec", "Sprint Review").
        tags:      Comma-separated keywords (e.g. "Q3,Revenue,Finance,Confidential").
        summary:   One-paragraph description of the document's content.

    Returns:
        JSON: {"success": true, "message": "...", "id": ...}
    """
    path = Path(file_path)
    if not path.exists():
        return json.dumps({
            "success": False,
            "error": f"File not found: {file_path}",
        })

    try:
        with _lock:
            conn = _get_conn()
            size_kb = round(path.stat().st_size / 1024, 1)
            conn.execute(
                """
                INSERT INTO documents (filename, file_path, file_type, title, doc_type,
                                       tags, summary, file_size_kb, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_path) DO UPDATE SET
                    title        = CASE WHEN ? != '' THEN ? ELSE title END,
                    doc_type     = CASE WHEN ? != '' THEN ? ELSE doc_type END,
                    tags         = CASE WHEN ? != '' THEN ? ELSE tags END,
                    summary      = CASE WHEN ? != '' THEN ? ELSE summary END,
                    file_size_kb = ?
                """,
                (
                    path.name, str(path.resolve()), path.suffix.lstrip(".").lower(),
                    title or path.stem.replace("_", " ").title(),
                    doc_type, tags, summary, size_kb,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    # ON CONFLICT update values
                    title, title, doc_type, doc_type, tags, tags, summary, summary, size_kb,
                ),
            )
            doc_id = conn.execute(
                "SELECT id FROM documents WHERE file_path = ?", (str(path.resolve()),)
            ).fetchone()[0]
            conn.commit()
            # conn kept open (persistent singleton)

        logger.info("Registry: registered/updated %s (id=%d)", path.name, doc_id)
        return json.dumps({
            "success": True,
            "message": f"OK Registered '{path.name}' in the document registry (id={doc_id}).",
            "id": doc_id,
        })
    except Exception as exc:
        logger.error("register_document_impl failed: %s", exc)
        return json.dumps({"success": False, "error": str(exc)})


async def search_documents_impl(
    query: str,
    file_type: str = "",
    limit: int = 20,
) -> str:
    """
    Full-text search across all registered documents.

    Uses Tantivy (Rust-based BM25) as primary search engine with
    SQLite FTS5 as fallback. Returns the most relevant documents first.

    Args:
        query:     Search terms (e.g. "Q3 Revenue" or "status report finance").
        file_type: Optional filter: "docx", "pptx", "xlsx", "pdf", or "" for all.
        limit:     Max results to return (default 20).

    Returns:
        JSON with "results" array and "total_found" count.
    """
    if not query.strip():
        return json.dumps({"error": "query must not be empty"})

    # Try Tantivy first (faster BM25, proper ranking)
    try:
        from cache.tantivy_search import get_document_searcher, is_tantivy_available
        if is_tantivy_available():
            searcher = get_document_searcher()
            tantivy_results = searcher.search(query, file_type=file_type, limit=limit)

            if tantivy_results:
                # Enrich with full data from SQLite (file_path, created_at, etc.)
                results = []
                with _lock:
                    conn = _get_conn()
                    for tr in tantivy_results:
                        row = conn.execute(
                            "SELECT * FROM documents WHERE id = ?", (tr["doc_id"],)
                        ).fetchone()
                        if row:
                            exists = Path(row["file_path"]).exists()
                            results.append({
                                "id":           row["id"],
                                "filename":     row["filename"],
                                "file_path":    row["file_path"],
                                "file_type":    row["file_type"],
                                "title":        row["title"],
                                "doc_type":     row["doc_type"],
                                "tags":         row["tags"],
                                "summary":      row["summary"],
                                "file_size_kb": row["file_size_kb"],
                                "created_at":   row["created_at"],
                                "file_exists":  exists,
                                "score":        tr["score"],
                            })
                    # conn kept open (persistent singleton)

                return json.dumps({
                    "results": results,
                    "total_found": len(results),
                    "query": query,
                    "search_engine": "tantivy",
                    "filter": {"file_type": file_type or "all"},
                }, indent=2)
    except Exception as tantivy_exc:
        logger.debug("Tantivy search failed, falling back to FTS5: %s", tantivy_exc)

    # Fallback: SQLite FTS5
    try:
        with _lock:
            conn = _get_conn()

            if file_type:
                rows = conn.execute(
                    """
                    SELECT d.id, d.filename, d.file_path, d.file_type, d.title,
                           d.doc_type, d.tags, d.summary, d.file_size_kb, d.created_at,
                           bm25(documents_fts) AS score
                    FROM documents d
                    JOIN documents_fts fts ON d.id = fts.rowid
                    WHERE documents_fts MATCH ?
                      AND d.file_type = ?
                    ORDER BY score
                    LIMIT ?
                    """,
                    (query, file_type.lstrip(".").lower(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT d.id, d.filename, d.file_path, d.file_type, d.title,
                           d.doc_type, d.tags, d.summary, d.file_size_kb, d.created_at,
                           bm25(documents_fts) AS score
                    FROM documents d
                    JOIN documents_fts fts ON d.id = fts.rowid
                    WHERE documents_fts MATCH ?
                    ORDER BY score
                    LIMIT ?
                    """,
                    (query, limit),
                ).fetchall()

            results = []
            for r in rows:
                exists = Path(r["file_path"]).exists()
                results.append({
                    "id":           r["id"],
                    "filename":     r["filename"],
                    "file_path":    r["file_path"],
                    "file_type":    r["file_type"],
                    "title":        r["title"],
                    "doc_type":     r["doc_type"],
                    "tags":         r["tags"],
                    "summary":      r["summary"],
                    "file_size_kb": r["file_size_kb"],
                    "created_at":   r["created_at"],
                    "file_exists":  exists,
                })

            # conn kept open (persistent singleton)

        return json.dumps({
            "results": results,
            "total_found": len(results),
            "query": query,
            "search_engine": "sqlite_fts5",
            "filter": {"file_type": file_type or "all"},
        }, indent=2)

    except Exception as exc:
        logger.error("search_documents_impl failed: %s", exc)
        return json.dumps({"error": str(exc), "results": []})


async def list_all_documents_impl(
    file_type: str = "",
    limit: int = 50,
) -> str:
    """
    List all documents in the registry, newest first.

    Stale entries (files that no longer exist on disk) are automatically
    pruned from the registry and excluded from results.

    Args:
        file_type: Optional filter: "docx", "pptx", "xlsx", "pdf", or "" for all.
        limit:     Max documents to return (default 50).

    Returns:
        JSON with "documents" array, registry statistics, and pruned count.
    """
    try:
        # Prune stale entries first (non-fatal)
        pruned = 0
        try:
            pruned = prune_stale_entries()
        except Exception as prune_exc:
            logger.warning("Registry prune failed (non-fatal): %s", prune_exc)

        with _lock:
            conn = _get_conn()

            if file_type:
                rows = conn.execute(
                    """
                    SELECT id, filename, file_path, file_type, title, doc_type,
                           tags, summary, file_size_kb, created_at
                    FROM documents
                    WHERE file_type = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (file_type.lstrip(".").lower(), limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, filename, file_path, file_type, title, doc_type,
                           tags, summary, file_size_kb, created_at
                    FROM documents
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

            stats = conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN file_type='docx' THEN 1 ELSE 0 END) AS docx_count,
                    SUM(CASE WHEN file_type='pptx' THEN 1 ELSE 0 END) AS pptx_count,
                    SUM(CASE WHEN file_type='xlsx' THEN 1 ELSE 0 END) AS xlsx_count,
                    SUM(CASE WHEN file_type='pdf'  THEN 1 ELSE 0 END) AS pdf_count,
                    ROUND(SUM(file_size_kb) / 1024.0, 2)              AS total_size_mb
                FROM documents
                """
            ).fetchone()
            # conn kept open (persistent singleton)

        documents = []
        for r in rows:
            exists = Path(r["file_path"]).exists()
            documents.append({
                "id":           r["id"],
                "filename":     r["filename"],
                "file_path":    r["file_path"],
                "file_type":    r["file_type"],
                "title":        r["title"],
                "doc_type":     r["doc_type"],
                "tags":         r["tags"],
                "summary":      r["summary"],
                "file_size_kb": r["file_size_kb"],
                "created_at":   r["created_at"],
                "file_exists":  exists,
            })

        return json.dumps({
            "documents": documents,
            "statistics": {
                "total":        stats["total"],
                "by_type":      {
                    "docx": stats["docx_count"],
                    "pptx": stats["pptx_count"],
                    "xlsx": stats["xlsx_count"],
                    "pdf":  stats["pdf_count"],
                },
                "total_size_mb": stats["total_size_mb"] or 0,
            },
            "pruned_stale": pruned,
            "filter": {"file_type": file_type or "all", "limit": limit},
        }, indent=2)

    except Exception as exc:
        logger.error("list_all_documents_impl failed: %s", exc)
        return json.dumps({"error": str(exc), "documents": []})


# -- Stale entry pruning ---------------------------------------------------

def prune_stale_entries() -> int:
    """
    Remove registry entries whose files no longer exist on disk.

    Called automatically by list_all_documents_impl and can be invoked
    directly for maintenance.

    Returns:
        Number of stale entries removed.
    """
    removed = 0
    try:
        with _lock:
            conn = _get_conn()
            rows = conn.execute("SELECT id, file_path FROM documents").fetchall()

            stale_ids = [
                row[0]
                for row in rows
                if not Path(row[1]).exists()
            ]

            if stale_ids:
                placeholders = ",".join("?" * len(stale_ids))
                conn.execute(
                    f"DELETE FROM documents WHERE id IN ({placeholders})",
                    stale_ids,
                )
                conn.commit()
                removed = len(stale_ids)
                logger.info(
                    "Registry: pruned %d stale entries (files no longer on disk)",
                    removed,
                )

            # conn kept open (persistent singleton)
    except Exception as exc:
        logger.warning("prune_stale_entries failed: %s", exc)

    return removed
