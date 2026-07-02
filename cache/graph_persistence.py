"""
cache/graph_persistence.py – SQLite-backed graph persistence layer.

Serializes the NetworkX code knowledge graph to SQLite for instant warm starts.
Eliminates the cold-start penalty of full AST re-parsing on every server reload.

Storage layout (single .db file per workspace):
    nodes     – id, kind, name, file_path, line_start, line_end, signature, ...
    edges     – source_id, target_id, relation
    metadata  – build_time, file_count, node_count, edge_count, schema_version

Design principles:
    - WAL mode for concurrent reads during writes
    - Full rebuild takes priority over incremental (consistency guarantee)
    - Invalidation: file mtime/size + content hash per file
    - Schema versioned — auto-migrates or rebuilds on version mismatch
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2
DB_FILENAME = "code_graph.db"


def _get_db_path(workspace_path: str) -> Path:
    """Compute the graph DB path for a workspace."""
    # Store in ~/.ms-word-mcp/cache/graphs/<workspace_hash>/code_graph.db
    workspace_hash = hashlib.sha256(
        os.path.abspath(workspace_path).encode()
    ).hexdigest()[:16]
    cache_dir = Path.home() / ".ms-word-mcp" / "cache" / "graphs" / workspace_hash
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / DB_FILENAME


def _init_db(conn: sqlite3.Connection) -> None:
    """Create tables if they don't exist."""
    conn.executescript("""
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;
        PRAGMA cache_size = -8192;

        CREATE TABLE IF NOT EXISTS metadata (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS file_hashes (
            file_path TEXT PRIMARY KEY,
            mtime     REAL NOT NULL,
            size      INTEGER NOT NULL,
            hash      TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS nodes (
            id         TEXT PRIMARY KEY,
            kind       TEXT NOT NULL,
            name       TEXT NOT NULL,
            file_path  TEXT DEFAULT '',
            line_start INTEGER DEFAULT 0,
            line_end   INTEGER DEFAULT 0,
            signature  TEXT DEFAULT '',
            docstring  TEXT DEFAULT '',
            language   TEXT DEFAULT '',
            is_exported INTEGER DEFAULT 0,
            is_async   INTEGER DEFAULT 0,
            parent     TEXT DEFAULT '',
            parameters TEXT DEFAULT '',
            decorators TEXT DEFAULT '',
            return_type TEXT DEFAULT '',
            extra_json TEXT DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS edges (
            source_id TEXT NOT NULL,
            target_id TEXT NOT NULL,
            relation  TEXT NOT NULL,
            PRIMARY KEY (source_id, target_id, relation)
        );

        CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
        CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
        CREATE INDEX IF NOT EXISTS idx_nodes_file ON nodes(file_path);
        CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_id);
        CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_id);
        CREATE INDEX IF NOT EXISTS idx_edges_relation ON edges(relation);
    """)


def _get_metadata(conn: sqlite3.Connection, key: str) -> Optional[str]:
    """Get a metadata value."""
    row = conn.execute("SELECT value FROM metadata WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def _set_metadata(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Set a metadata value."""
    conn.execute(
        "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
        (key, value),
    )


class GraphPersistence:
    """
    SQLite-backed persistence for the code knowledge graph.

    Provides:
    - save_graph(): Serialize full NetworkX DiGraph to SQLite
    - load_graph(): Deserialize from SQLite back to NetworkX DiGraph
    - is_valid(): Check if persisted graph matches current workspace state
    - get_changed_files(): Detect which files need re-indexing
    - save_file_hash(): Track per-file content for incremental invalidation
    """

    def __init__(self, workspace_path: str) -> None:
        self._workspace_path = os.path.abspath(workspace_path)
        self._db_path = _get_db_path(workspace_path)
        self._conn: Optional[sqlite3.Connection] = None

    def _get_conn(self) -> sqlite3.Connection:
        """Get or create DB connection."""
        if self._conn is None:
            self._conn = sqlite3.connect(str(self._db_path), timeout=10.0)
            self._conn.row_factory = sqlite3.Row
            _init_db(self._conn)
        return self._conn

    def close(self) -> None:
        """Close the database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    # ──────────────────────────────────────────────────────────────────────────
    # SAVE
    # ──────────────────────────────────────────────────────────────────────────

    def save_graph(self, graph: nx.DiGraph, file_hashes: Dict[str, Tuple[float, int, str]]) -> None:
        """
        Persist the full graph to SQLite.

        Args:
            graph: The NetworkX DiGraph to persist.
            file_hashes: {file_path: (mtime, size, content_hash)} for invalidation.
        """
        conn = self._get_conn()
        start = time.perf_counter()

        try:
            conn.execute("BEGIN EXCLUSIVE")

            # Clear existing data
            conn.execute("DELETE FROM nodes")
            conn.execute("DELETE FROM edges")
            conn.execute("DELETE FROM file_hashes")

            # Save nodes in batches
            node_batch = []
            for node_id, data in graph.nodes(data=True):
                params = data.get("parameters", "")
                if isinstance(params, (list, tuple)):
                    params = json.dumps(params)
                decorators = data.get("decorators", "")
                if isinstance(decorators, (list, tuple)):
                    decorators = json.dumps(decorators)

                # Collect any extra keys not in the standard columns
                standard_keys = {
                    "kind", "name", "file_path", "line_start", "line_end",
                    "signature", "docstring", "language", "is_exported",
                    "is_async", "parent", "parameters", "decorators",
                    "return_type", "line_count",
                }
                extra = {k: v for k, v in data.items() if k not in standard_keys}

                node_batch.append((
                    node_id,
                    data.get("kind", ""),
                    data.get("name", ""),
                    data.get("file_path", ""),
                    data.get("line_start", 0),
                    data.get("line_end", 0),
                    data.get("signature", ""),
                    data.get("docstring", "")[:200],
                    data.get("language", ""),
                    1 if data.get("is_exported") else 0,
                    1 if data.get("is_async") else 0,
                    data.get("parent", "") or "",
                    params,
                    decorators,
                    data.get("return_type", "") or "",
                    json.dumps(extra) if extra else "{}",
                ))

            conn.executemany(
                """INSERT INTO nodes (id, kind, name, file_path, line_start, line_end,
                   signature, docstring, language, is_exported, is_async, parent,
                   parameters, decorators, return_type, extra_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                node_batch,
            )

            # Save edges in batches
            edge_batch = []
            for u, v, data in graph.edges(data=True):
                edge_batch.append((u, v, data.get("relation", "")))
            conn.executemany(
                "INSERT OR IGNORE INTO edges (source_id, target_id, relation) VALUES (?, ?, ?)",
                edge_batch,
            )

            # Save file hashes
            hash_batch = [(fp, mt, sz, h) for fp, (mt, sz, h) in file_hashes.items()]
            conn.executemany(
                "INSERT INTO file_hashes (file_path, mtime, size, hash) VALUES (?, ?, ?, ?)",
                hash_batch,
            )

            # Update metadata
            _set_metadata(conn, "schema_version", str(SCHEMA_VERSION))
            _set_metadata(conn, "build_time", str(time.time()))
            _set_metadata(conn, "node_count", str(len(node_batch)))
            _set_metadata(conn, "edge_count", str(len(edge_batch)))
            _set_metadata(conn, "workspace_path", self._workspace_path)

            conn.commit()
            elapsed = time.perf_counter() - start
            logger.info(
                "Graph persisted: %d nodes, %d edges in %.2fs → %s",
                len(node_batch), len(edge_batch), elapsed, self._db_path,
            )

        except Exception:
            conn.rollback()
            raise

    # ──────────────────────────────────────────────────────────────────────────
    # LOAD
    # ──────────────────────────────────────────────────────────────────────────

    def load_graph(self) -> Optional[nx.DiGraph]:
        """
        Load the persisted graph from SQLite.

        Returns None if:
        - DB doesn't exist
        - Schema version mismatch
        - Workspace path mismatch
        """
        if not self._db_path.exists():
            return None

        conn = self._get_conn()

        # Validate metadata
        schema = _get_metadata(conn, "schema_version")
        if schema != str(SCHEMA_VERSION):
            logger.info("Graph DB schema mismatch (%s vs %s), will rebuild", schema, SCHEMA_VERSION)
            return None

        stored_path = _get_metadata(conn, "workspace_path")
        if stored_path != self._workspace_path:
            logger.info("Graph DB workspace mismatch, will rebuild")
            return None

        start = time.perf_counter()
        graph = nx.DiGraph()

        # Load nodes
        cursor = conn.execute("SELECT * FROM nodes")
        for row in cursor:
            node_id = row["id"]
            data = {
                "kind": row["kind"],
                "name": row["name"],
                "file_path": row["file_path"],
                "line_start": row["line_start"],
                "line_end": row["line_end"],
                "signature": row["signature"],
                "docstring": row["docstring"],
                "language": row["language"],
                "is_exported": bool(row["is_exported"]),
                "is_async": bool(row["is_async"]),
                "parent": row["parent"],
                "return_type": row["return_type"],
            }
            # Restore list fields
            params = row["parameters"]
            if params and params.startswith("["):
                data["parameters"] = json.loads(params)
            else:
                data["parameters"] = params

            decorators = row["decorators"]
            if decorators and decorators.startswith("["):
                data["decorators"] = json.loads(decorators)
            else:
                data["decorators"] = decorators

            # Restore extra fields
            extra_json = row["extra_json"]
            if extra_json and extra_json != "{}":
                data.update(json.loads(extra_json))

            graph.add_node(node_id, **data)

        # Load edges
        cursor = conn.execute("SELECT source_id, target_id, relation FROM edges")
        for row in cursor:
            graph.add_edge(row["source_id"], row["target_id"], relation=row["relation"])

        elapsed = time.perf_counter() - start
        logger.info(
            "Graph loaded from disk: %d nodes, %d edges in %.3fs",
            graph.number_of_nodes(), graph.number_of_edges(), elapsed,
        )
        return graph

    # ──────────────────────────────────────────────────────────────────────────
    # INCREMENTAL INVALIDATION
    # ──────────────────────────────────────────────────────────────────────────

    def get_changed_files(self, current_files: Dict[str, Tuple[float, int]]) -> Dict[str, str]:
        """
        Compare current file states against persisted hashes.

        Args:
            current_files: {file_path: (mtime, size)} for all workspace files.

        Returns:
            {file_path: change_type} where change_type is 'added', 'modified', or 'deleted'.
        """
        if not self._db_path.exists():
            return {fp: "added" for fp in current_files}

        conn = self._get_conn()
        changes: Dict[str, str] = {}

        # Load stored file state
        stored: Dict[str, Tuple[float, int]] = {}
        cursor = conn.execute("SELECT file_path, mtime, size FROM file_hashes")
        for row in cursor:
            stored[row["file_path"]] = (row["mtime"], row["size"])

        # Detect modifications and additions
        for fp, (mtime, size) in current_files.items():
            if fp not in stored:
                changes[fp] = "added"
            elif stored[fp] != (mtime, size):
                changes[fp] = "modified"

        # Detect deletions
        for fp in stored:
            if fp not in current_files:
                changes[fp] = "deleted"

        return changes

    def save_file_hash(self, file_path: str, mtime: float, size: int, content_hash: str) -> None:
        """Update a single file's hash record (for incremental updates)."""
        conn = self._get_conn()
        conn.execute(
            "INSERT OR REPLACE INTO file_hashes (file_path, mtime, size, hash) VALUES (?, ?, ?, ?)",
            (file_path, mtime, size, content_hash),
        )
        conn.commit()

    def remove_file_hash(self, file_path: str) -> None:
        """Remove a file's hash record (file was deleted)."""
        conn = self._get_conn()
        conn.execute("DELETE FROM file_hashes WHERE file_path = ?", (file_path,))
        conn.commit()

    def is_valid(self) -> bool:
        """Quick check if the persisted graph is usable (exists + correct schema)."""
        if not self._db_path.exists():
            return False
        conn = self._get_conn()
        schema = _get_metadata(conn, "schema_version")
        return schema == str(SCHEMA_VERSION)
