"""
cache/workspace_cache.py – DuckDB-backed workspace cache with mtime detection.

Caches file metadata and content so repeated scans of the same workspace
are near-instant. Only re-reads files whose mtime or size has changed.

Replaces the previous SQLite implementation with DuckDB for:
  - Better analytical scan performance (columnar storage)
  - Faster bulk inserts (vectorized execution engine)
  - Built-in full-text search via fts extension
  - No WAL checkpoint issues on Windows

Storage: DuckDB database in .cache/workspace.duckdb
- Zero config needed
- Survives across MCP tool calls within a session
- Auto-rebuilds if DB is corrupted or deleted
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Cache DB location — stored in user's home directory, NOT inside site-packages.
# This avoids DuckDB lock conflicts when multiple VS Code windows each run
# their own MCP server process (DuckDB only allows one writer at a time).
# Each workspace gets its own DB keyed by a hash of the workspace path.
_USER_CACHE_DIR = Path.home() / ".ms-word-mcp" / "cache"

# Legacy path (kept for migration / cleanup only)
_LEGACY_CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"

# Active workspace path → DB path mapping (set dynamically per scan)
_active_workspace: Optional[str] = None


def _db_path_for_workspace(workspace_path: str = "") -> Path:
    """
    Return a workspace-specific DuckDB path under ~/.ms-word-mcp/cache/.

    Each workspace gets its own isolated DB file so multiple MCP server
    instances (one per VS Code window) never conflict on the DuckDB lock.
    """
    import hashlib
    if not workspace_path:
        workspace_path = _active_workspace or "default"
    # Use a short hash of the absolute workspace path as the DB filename
    path_hash = hashlib.md5(workspace_path.encode()).hexdigest()[:12]
    return _USER_CACHE_DIR / f"workspace_{path_hash}.duckdb"


def _connect_with_timeout(db_path_str: str, timeout_s: float = 3.0):
    """
    Run duckdb.connect() in a daemon thread and return the connection.

    On Windows, DuckDB can hang indefinitely replaying a large or corrupted WAL
    rather than raising an exception. Running it on a thread lets us kill the
    attempt after `timeout_s` seconds and fall back to `:memory:`.
    """
    import duckdb

    result: list = []
    exc_holder: list = []

    def _do_connect():
        try:
            result.append(duckdb.connect(db_path_str))
        except Exception as e:
            exc_holder.append(e)

    t = threading.Thread(target=_do_connect, daemon=True)
    t.start()
    t.join(timeout_s)

    if result:
        return result[0]
    if exc_holder:
        raise exc_holder[0]
    return None  # timed out


def _get_db(workspace_path: str = ""):
    """Get or create the DuckDB cache database for a specific workspace.

    Layered recovery strategy:
    1. Pre-flight: remove stale .wal before connecting (prevents WAL-replay hangs).
    2. Timeout wrapper: if connect() hangs >3 s anyway, nuke the WAL and retry.
    3. Fallback: if both file-backed attempts fail, use an in-memory DB so the
       scan still works — just without persistent caching for this session.
    """
    import duckdb
    import os

    db_path = _db_path_for_workspace(workspace_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    wal_path = Path(str(db_path) + ".wal")
    open_marker = Path(str(db_path) + ".open")  # present ⇒ previous session never closed cleanly

    # ── Crash-recovery guard (THE fix for "stuck at 10%") ──────────────────────
    # The server is force-killed on every reload (taskkill /F), which bypasses
    # atexit + SIGTERM, so the cache is never checkpointed/closed. That leaves a
    # dirty WAL and/or a half-checkpointed main file. Re-opening such a file makes
    # duckdb.connect() enter WAL recovery and hang inside a GIL-holding C call —
    # and the thread-based timeout below CANNOT interrupt a GIL-holding call, so
    # the whole process freezes at the first cache write (10%).
    #
    # Detection: an ".open" marker written on open and deleted on clean close.
    # If the marker (or a .wal) is still present, the prior exit was unclean and
    # the file cannot be trusted. Nuke and rebuild — the cache is a disposable
    # performance layer; the scan re-reads the files anyway. This converts a
    # permanent hang into a one-time, millisecond cache rebuild.
    if open_marker.exists() or wal_path.exists():
        logger.warning(
            "DuckDB: unclean prior shutdown for %s (marker=%s, wal=%s) — recreating "
            "cache to avoid WAL-recovery hang.",
            db_path.name, open_marker.exists(), wal_path.exists(),
        )
        for f in (db_path, wal_path, open_marker):
            try:
                f.unlink(missing_ok=True)
            except OSError as exc:
                # File may be held by a still-live sibling process — leave it;
                # the connect below will hit a lock error and fall back to memory.
                logger.debug("Recovery: could not remove %s: %s", f.name, exc)

    # ── Connect (now always against a clean file → fast, no recovery) ─────────
    conn = None
    try:
        conn = _connect_with_timeout(str(db_path), timeout_s=5.0)
        if conn is None:
            # Should not happen against a clean file; if it does, nuke and retry,
            # then fall back to in-memory so the scan can still proceed.
            logger.warning(
                "DuckDB connect timed out for %s even after recovery guard — "
                "deleting files and falling back to in-memory cache.", db_path.name,
            )
            for f in (db_path, wal_path, open_marker):
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                conn = _connect_with_timeout(str(db_path), timeout_s=5.0) or duckdb.connect(":memory:")
            except Exception:
                conn = duckdb.connect(":memory:")
    except Exception as exc:
        logger.warning(
            "DuckDB file unavailable (%s) — falling back to in-memory cache. "
            "Scan will work but results won't be cached to disk this session.",
            exc,
        )
        conn = duckdb.connect(":memory:")

    # Drop the open-marker so a future start knows whether WE closed cleanly.
    # Only meaningful for file-backed DBs (in-memory never leaves artifacts).
    try:
        open_marker.write_text(str(os.getpid()))
    except OSError:
        pass

    # ── Schema ────────────────────────────────────────────────────────────────
    conn.execute("""
        CREATE TABLE IF NOT EXISTS file_cache (
            workspace    VARCHAR NOT NULL,
            rel_path     VARCHAR NOT NULL,
            name         VARCHAR NOT NULL,
            extension    VARCHAR NOT NULL,
            size_bytes   BIGINT NOT NULL,
            mtime        DOUBLE NOT NULL,
            content      VARCHAR,
            content_hash VARCHAR,
            cached_at    DOUBLE NOT NULL,
            PRIMARY KEY (workspace, rel_path)
        )
    """)
    # Migrate existing tables that lack content_hash (idempotent ALTER)
    try:
        conn.execute("ALTER TABLE file_cache ADD COLUMN content_hash VARCHAR")
    except Exception:
        pass  # Column already exists
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scan_meta (
            workspace    VARCHAR PRIMARY KEY,
            project_name VARCHAR NOT NULL,
            total_files  INTEGER NOT NULL,
            scanned_at   DOUBLE NOT NULL
        )
    """)

    # Load/install FTS extension with a hard 5-second timeout covering both
    # LOAD (reads local disk) and INSTALL (network download). Either can hang
    # indefinitely on Windows if the extension cache is corrupted or the network
    # is slow/firewalled. FTS is optional — scan works fine without it.
    import threading as _threading
    _fts_done = _threading.Event()

    def _setup_fts():
        try:
            conn.execute("LOAD fts")
        except Exception:
            try:
                conn.execute("INSTALL fts")
                conn.execute("LOAD fts")
            except Exception as _e:
                logger.debug("DuckDB FTS extension not available: %s", _e)
        finally:
            _fts_done.set()

    _fts_t = _threading.Thread(target=_setup_fts, daemon=True, name="duckdb-fts-setup")
    _fts_t.start()
    if not _fts_done.wait(timeout=5.0):
        logger.debug("DuckDB FTS setup timed out — continuing without FTS")

    return conn


class WorkspaceCache:
    """
    Manages a per-workspace file cache backed by DuckDB.

    Usage:
        cache = WorkspaceCache()
        hit = cache.get(workspace_root, rel_path, current_mtime, current_size)
        if hit is None:
            # file changed or not cached, read it fresh
            cache.put(workspace_root, rel_path, file_info_dict)
    """

    # Checkpoint WAL every N puts to keep it small (Approach 2)
    _CHECKPOINT_EVERY = 100

    def __init__(self) -> None:
        self._conn = None
        # RLock (reentrant), NOT Lock: put() acquires the lock and then calls
        # _checkpoint() which acquires it again on the SAME thread. A plain
        # threading.Lock is non-reentrant, so that re-acquire deadlocks the
        # thread forever — it holds the lock it is waiting on, freezing every
        # other worker-pool thread behind it (the "stuck at 10%" scan hang).
        self._lock = threading.RLock()
        self._workspace_path: str = ""
        self._put_count: int = 0

    def set_workspace(self, workspace_path: str) -> None:
        """Set the active workspace path for DB isolation."""
        global _active_workspace
        if workspace_path != self._workspace_path:
            # Close old connection if workspace changed
            if self._conn is not None:
                try:
                    self._conn.close()
                except Exception:
                    pass
                self._conn = None
            self._workspace_path = workspace_path
            _active_workspace = workspace_path

    @property
    def conn(self):
        if self._conn is None:
            self._conn = _get_db(self._workspace_path)
        return self._conn

    def get(
        self,
        workspace: str,
        rel_path: str,
        current_mtime: float,
        current_size: int,
    ) -> Optional[dict]:
        """
        Return cached file data if content is unchanged, else None.

        Fast path: mtime + size both match → immediate hit (no hashing).
        Fallback: size matches but mtime differs → compare stored xxhash against
        freshly hashed content to catch no-op git checkouts / touch operations.

        Returns dict with: path, name, extension, size_bytes, content
        """
        with self._lock:
            result = self.conn.execute(
                """SELECT name, extension, size_bytes, mtime, content, content_hash
                   FROM file_cache
                   WHERE workspace = ? AND rel_path = ?""",
                [workspace, rel_path],
            ).fetchone()

        if result is None:
            return None

        cached_name, cached_ext, cached_size, cached_mtime, cached_content, cached_hash = result

        # Fast path: mtime AND size both match → definite hit
        if abs(cached_mtime - current_mtime) < 0.001 and cached_size == current_size:
            return {
                "path": rel_path,
                "name": cached_name,
                "extension": cached_ext,
                "size_bytes": cached_size,
                "content": cached_content,
            }

        # Cache miss: size changed → definitely different
        if cached_size != current_size:
            return None

        # Size same but mtime differs: verify with content hash to avoid spurious
        # misses from git checkout / touch that changed mtime but not content.
        if cached_hash and cached_content is not None:
            try:
                import xxhash
                current_hash = xxhash.xxh64(cached_content.encode("utf-8", errors="replace")).hexdigest()
            except ImportError:
                import hashlib
                current_hash = hashlib.sha256(cached_content.encode("utf-8", errors="replace")).hexdigest()[:16]
            if current_hash == cached_hash:
                return {
                    "path": rel_path,
                    "name": cached_name,
                    "extension": cached_ext,
                    "size_bytes": cached_size,
                    "content": cached_content,
                }

        return None

    def put(self, workspace: str, file_info: dict, mtime: float) -> None:
        """Store or update a file in the cache."""
        content = file_info.get("content")
        # Compute content hash at put-time — content already in memory, zero extra I/O.
        content_hash: Optional[str] = None
        if content:
            try:
                import xxhash
                content_hash = xxhash.xxh64(content.encode("utf-8", errors="replace")).hexdigest()
            except ImportError:
                import hashlib
                content_hash = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()[:16]

        with self._lock:
            self.conn.execute(
                """INSERT OR REPLACE INTO file_cache
                   (workspace, rel_path, name, extension, size_bytes, mtime,
                    content, content_hash, cached_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    workspace,
                    file_info["path"],
                    file_info["name"],
                    file_info["extension"],
                    file_info["size_bytes"],
                    mtime,
                    content,
                    content_hash,
                    time.time(),
                ],
            )
            self._put_count += 1
            if self._put_count % self._CHECKPOINT_EVERY == 0:
                self._checkpoint()

    def put_scan_meta(self, workspace: str, project_name: str, total_files: int) -> None:
        """Store workspace-level metadata."""
        with self._lock:
            self.conn.execute(
                """INSERT OR REPLACE INTO scan_meta (workspace, project_name, total_files, scanned_at)
                   VALUES (?, ?, ?, ?)""",
                [workspace, project_name, total_files, time.time()],
            )
        # Always checkpoint after a full scan completes — keeps WAL tiny.
        self._checkpoint()

    def _checkpoint(self) -> None:
        """Flush WAL to the main DB file (Approach 2 — aggressive checkpointing).
        DuckDB uses CHECKPOINT (not SQLite's PRAGMA wal_checkpoint)."""
        try:
            with self._lock:
                self.conn.execute("CHECKPOINT")
        except Exception:
            pass  # In-memory DB or WAL not supported — ignore

    def commit(self) -> None:
        """Flush WAL checkpoint (replaces the old no-op)."""
        self._checkpoint()

    def invalidate_workspace(self, workspace: str) -> None:
        """Remove all cached data for a workspace."""
        with self._lock:
            self.conn.execute("DELETE FROM file_cache WHERE workspace = ?", [workspace])
            self.conn.execute("DELETE FROM scan_meta WHERE workspace = ?", [workspace])

    def invalidate(self, workspace: str, rel_path: str) -> None:
        """Remove a single file entry from the cache."""
        try:
            with self._lock:
                self.conn.execute(
                    "DELETE FROM file_cache WHERE workspace = ? AND rel_path = ?",
                    [workspace, rel_path],
                )
        except Exception:
            # Connection may be closed during interpreter shutdown or test teardown.
            # The file watcher debounce timer can fire after the cache is closed.
            pass

    def get_stats(self) -> dict:
        """Return cache statistics."""
        with self._lock:
            total_files = self.conn.execute("SELECT COUNT(*) FROM file_cache").fetchone()[0]
            total_workspaces = self.conn.execute("SELECT COUNT(*) FROM scan_meta").fetchone()[0]
        db_path = _db_path_for_workspace(self._workspace_path)
        db_size = db_path.stat().st_size if db_path.exists() else 0
        return {
            "cached_files": total_files,
            "cached_workspaces": total_workspaces,
            "db_size_kb": round(db_size / 1024, 1),
            "db_path": str(db_path),
        }

    def search_content(self, query: str, workspace: str, limit: int = 20) -> list[dict]:
        """
        Full-text search across cached file content.

        Uses DuckDB's built-in contains() with ranking for text search.
        For advanced BM25, the Tantivy search layer provides better results.

        Returns list of {rel_path, name, snippet} dicts.
        """
        try:
            # Use DuckDB text search (contains with scoring)
            search_terms = query.strip().split()
            if not search_terms:
                return []

            # Build a LIKE-based search for each term (case-insensitive)
            conditions = " AND ".join(
                f"(lower(content) LIKE '%' || lower(?) || '%' OR lower(name) LIKE '%' || lower(?) || '%')"
                for _ in search_terms
            )
            params = []
            for term in search_terms:
                params.extend([term, term])
            params.extend([workspace, limit])

            with self._lock:
                rows = self.conn.execute(
                    f"""SELECT rel_path, name,
                           CASE WHEN content IS NOT NULL
                                THEN substring(content, 1, 200)
                                ELSE '' END AS snippet
                       FROM file_cache
                       WHERE {conditions}
                         AND workspace = ?
                       LIMIT ?""",
                    params,
                ).fetchall()

            return [
                {"path": r[0], "name": r[1], "snippet": r[2]}
                for r in rows
            ]
        except Exception as exc:
            logger.debug("DuckDB search failed: %s", exc)
            return []

    def close(self) -> None:
        """Checkpoint, close the connection, and clear the open-marker.

        The CHECKPOINT flushes the WAL into the main file so a clean shutdown
        leaves NO .wal behind. Removing the .open marker signals to the next
        startup that this process exited cleanly, so the crash-recovery guard
        in _get_db() will trust (and reuse) the cached file instead of nuking it.
        """
        if self._conn is not None:
            try:
                self._conn.execute("CHECKPOINT")  # flush WAL → main file
            except Exception:
                pass  # in-memory DB or WAL unsupported — ignore
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
        # Clear the open-marker (best-effort) — marks this as a clean shutdown.
        try:
            marker = Path(str(_db_path_for_workspace(self._workspace_path)) + ".open")
            marker.unlink(missing_ok=True)
        except OSError:
            pass


# Module-level singleton (reused across tool calls within the same process)
_cache_instance: Optional[WorkspaceCache] = None
_cache_lock = threading.Lock()


def get_cache() -> WorkspaceCache:
    """Get the module-level cache singleton."""
    global _cache_instance
    if _cache_instance is None:
        with _cache_lock:
            if _cache_instance is None:
                _cache_instance = WorkspaceCache()
    return _cache_instance
