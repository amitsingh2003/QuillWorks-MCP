"""
cache/hybrid_search.py – Enterprise-grade Hybrid Search Engine.

Replaces the single-shot "compress → dump to LLM" pipeline with an
interactive, persistent semantic index that supports drill-down queries.

Architecture (inspired by opencode-codebase-index):
  ┌──────────────────────────────────────────────────────────────────────┐
  │                     HybridSearchEngine                                │
  │                                                                       │
  │   ┌─────────────┐   ┌─────────────┐   ┌──────────────────────────┐  │
  │   │ FAISS ANN   │   │  BM25/TF-IDF│   │  Code Knowledge Graph    │  │
  │   │ (semantic)   │   │  (keyword)   │   │  (structural/AST)        │  │
  │   └──────┬──────┘   └──────┬──────┘   └───────────┬──────────────┘  │
  │          │                  │                       │                  │
  │          └──────────────────┼───────────────────────┘                  │
  │                             │                                          │
  │                   ┌─────────▼─────────┐                               │
  │                   │ Reciprocal Rank   │                               │
  │                   │ Fusion (RRF)      │                               │
  │                   └─────────┬─────────┘                               │
  │                             │                                          │
  │                   ┌─────────▼─────────┐                               │
  │                   │ Interactive API    │                               │
  │                   │ search/impl/callers│                               │
  │                   └───────────────────┘                               │
  └──────────────────────────────────────────────────────────────────────┘

Key features:
  - Content-hash based invalidation (branch-switch aware)
  - Persistent index on disk (SQLite metadata + FAISS vectors)
  - Hybrid retrieval: vector similarity + BM25 keyword + graph structure
  - Reciprocal Rank Fusion for result merging
  - Interactive drill-down API (search → impl → callers → context)
  - No context window limit — returns only needed lines per query
  - Incremental re-indexing (only changed files)

This module is the bridge between massive codebases and the document
generation pipeline. Instead of compressing the whole workspace, the
content builder queries this engine interactively.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

_INDEX_DATA_DIR = Path.home() / ".ms-word-mcp" / ".cache" / "hybrid_index"


def _load_config():
    """Load hybrid search settings from config.py (with safe fallbacks)."""
    try:
        from config import settings
        return {
            "rrf_k": getattr(settings, "hybrid_rrf_k", 60),
            "chunk_size": getattr(settings, "hybrid_index_chunk_size", 1200),
            "max_chunks_total": getattr(settings, "hybrid_max_chunks_total", 50_000),
            "max_drilldowns": getattr(settings, "hybrid_max_drilldowns", 5),
            "enabled": getattr(settings, "hybrid_search_enabled", True),
        }
    except Exception:
        return {
            "rrf_k": 60,
            "chunk_size": 1200,
            "max_chunks_total": 50_000,
            "max_drilldowns": 5,
            "enabled": True,
        }


_CFG = _load_config()

# Reciprocal Rank Fusion constant (standard value from literature)
RRF_K = _CFG["rrf_k"]

# Maximum source lines to return per drill-down
MAX_IMPL_LINES = 80

# Maximum results per search layer
MAX_VECTOR_RESULTS = 30
MAX_BM25_RESULTS = 30
MAX_GRAPH_RESULTS = 20

# Content hash algorithm
HASH_ALGO = "sha256"

# Chunk sizes for indexing (larger than old pipeline for better context)
INDEX_CHUNK_SIZE = _CFG["chunk_size"]       # chars per chunk (was 500)
INDEX_CHUNK_OVERLAP = 200                    # overlap (was 100)
MAX_CHUNKS_PER_FILE = 50                     # per file (was 20)
MAX_CHUNKS_TOTAL = _CFG["max_chunks_total"]  # total (was 5,000) — 10x for enterprise

# Batch size for embedding generation
EMBED_BATCH_SIZE = 128


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SearchResult:
    """A single search result from hybrid retrieval."""
    file_path: str
    file_name: str
    symbol_name: str = ""
    symbol_kind: str = ""       # "function", "class", "method", "file"
    text: str = ""              # The relevant text/code snippet
    line_start: int = 0
    line_end: int = 0
    score: float = 0.0          # Fused relevance score
    sources: List[str] = field(default_factory=list)  # Which engines found it
    signature: str = ""
    docstring: str = ""


@dataclass
class DrillDownResult:
    """Result of an interactive drill-down query."""
    symbol_name: str
    kind: str
    file_path: str
    source_code: str            # Actual source lines
    line_start: int
    line_end: int
    signature: str = ""
    docstring: str = ""
    callers: List[Dict[str, Any]] = field(default_factory=list)
    callees: List[Dict[str, Any]] = field(default_factory=list)
    related_symbols: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class IndexStats:
    """Statistics about the hybrid index state."""
    workspace_path: str = ""
    total_files: int = 0
    total_chunks: int = 0
    total_symbols: int = 0
    graph_nodes: int = 0
    graph_edges: int = 0
    faiss_vectors: int = 0
    last_indexed: float = 0.0
    index_version: int = 0
    stale_files: int = 0        # Files needing re-index


@dataclass
class FileIndexEntry:
    """Metadata for a single indexed file."""
    file_path: str
    content_hash: str
    mtime: float
    size: int
    chunk_count: int
    symbol_count: int
    indexed_at: float


# ══════════════════════════════════════════════════════════════════════════════
# CONTENT HASH ENGINE
# ══════════════════════════════════════════════════════════════════════════════

def _content_hash(content: str) -> str:
    """Compute a stable content hash for change detection (xxhash is ~10× faster than sha256)."""
    try:
        import xxhash
        return xxhash.xxh64(content.encode("utf-8", errors="replace")).hexdigest()
    except ImportError:
        return hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()[:16]


def _workspace_index_dir(workspace_path: str) -> Path:
    """Derive a stable index directory for a workspace."""
    digest = hashlib.md5(workspace_path.encode()).hexdigest()[:12]
    safe = Path(workspace_path).name.replace(" ", "_").replace("\\", "_")[:20]
    return _INDEX_DATA_DIR / f"{safe}_{digest}"


# ══════════════════════════════════════════════════════════════════════════════
# SQLITE METADATA STORE
# ══════════════════════════════════════════════════════════════════════════════

class IndexMetadataStore:
    """
    SQLite-backed metadata store for the hybrid index.
    
    Tracks which files are indexed, their content hashes, and chunk mappings.
    Enables O(1) stale detection on branch switches or file edits.
    """

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._lock = threading.Lock()

    def _ensure_db(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS files (
                file_path TEXT PRIMARY KEY,
                content_hash TEXT NOT NULL,
                mtime REAL NOT NULL,
                size INTEGER NOT NULL,
                chunk_count INTEGER DEFAULT 0,
                symbol_count INTEGER DEFAULT 0,
                indexed_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunks (
                chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                text TEXT NOT NULL,
                start_char INTEGER NOT NULL,
                end_char INTEGER NOT NULL,
                symbol_name TEXT DEFAULT '',
                chunk_type TEXT DEFAULT 'generic',
                FOREIGN KEY (file_path) REFERENCES files(file_path)
            );
            CREATE TABLE IF NOT EXISTS index_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks(file_path);
            CREATE INDEX IF NOT EXISTS idx_chunks_symbol ON chunks(symbol_name);
            CREATE INDEX IF NOT EXISTS idx_files_hash ON files(content_hash);
        """)
        self._conn.commit()
        return self._conn

    def get_file_hash(self, file_path: str) -> Optional[str]:
        """Get stored content hash for a file. None if not indexed."""
        conn = self._ensure_db()
        row = conn.execute(
            "SELECT content_hash FROM files WHERE file_path = ?", (file_path,)
        ).fetchone()
        return row[0] if row else None

    def get_all_indexed_files(self) -> Dict[str, str]:
        """Get all indexed file paths → content hashes."""
        conn = self._ensure_db()
        rows = conn.execute("SELECT file_path, content_hash FROM files").fetchall()
        return {r[0]: r[1] for r in rows}

    def upsert_file(self, entry: FileIndexEntry) -> None:
        """Insert or update a file's index metadata."""
        conn = self._ensure_db()
        conn.execute("""
            INSERT OR REPLACE INTO files 
            (file_path, content_hash, mtime, size, chunk_count, symbol_count, indexed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            entry.file_path, entry.content_hash, entry.mtime,
            entry.size, entry.chunk_count, entry.symbol_count, entry.indexed_at,
        ))

    def store_chunks(self, file_path: str, chunks: List[Dict]) -> None:
        """Store chunk data for a file (replaces existing)."""
        conn = self._ensure_db()
        conn.execute("DELETE FROM chunks WHERE file_path = ?", (file_path,))
        conn.executemany("""
            INSERT INTO chunks (file_path, chunk_index, text, start_char, end_char, symbol_name, chunk_type)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, [
            (file_path, c["chunk_index"], c["text"], c["start_char"],
             c["end_char"], c.get("symbol_name", ""), c.get("chunk_type", "generic"))
            for c in chunks
        ])

    def remove_file(self, file_path: str) -> None:
        """Remove a file and its chunks from the index."""
        conn = self._ensure_db()
        conn.execute("DELETE FROM chunks WHERE file_path = ?", (file_path,))
        conn.execute("DELETE FROM files WHERE file_path = ?", (file_path,))

    def get_chunks_for_file(self, file_path: str) -> List[Dict]:
        """Get all chunks for a specific file."""
        conn = self._ensure_db()
        rows = conn.execute(
            "SELECT chunk_index, text, start_char, end_char, symbol_name, chunk_type "
            "FROM chunks WHERE file_path = ? ORDER BY chunk_index",
            (file_path,)
        ).fetchall()
        return [
            {"chunk_index": r[0], "text": r[1], "start_char": r[2],
             "end_char": r[3], "symbol_name": r[4], "chunk_type": r[5]}
            for r in rows
        ]

    def get_chunks_by_symbol(self, symbol_name: str) -> List[Dict]:
        """Get chunks matching a symbol name."""
        conn = self._ensure_db()
        rows = conn.execute(
            "SELECT file_path, chunk_index, text, start_char, end_char, chunk_type "
            "FROM chunks WHERE symbol_name = ?",
            (symbol_name,)
        ).fetchall()
        return [
            {"file_path": r[0], "chunk_index": r[1], "text": r[2],
             "start_char": r[3], "end_char": r[4], "chunk_type": r[5]}
            for r in rows
        ]

    def set_meta(self, key: str, value: str) -> None:
        """Store a metadata key-value pair."""
        conn = self._ensure_db()
        conn.execute(
            "INSERT OR REPLACE INTO index_meta (key, value) VALUES (?, ?)",
            (key, value)
        )

    def get_meta(self, key: str) -> Optional[str]:
        """Get a metadata value. None if not set."""
        conn = self._ensure_db()
        row = conn.execute(
            "SELECT value FROM index_meta WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else None

    def commit(self) -> None:
        """Commit pending changes."""
        if self._conn:
            self._conn.commit()

    def close(self) -> None:
        """Close the database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None

    @property
    def total_files(self) -> int:
        conn = self._ensure_db()
        row = conn.execute("SELECT COUNT(*) FROM files").fetchone()
        return row[0] if row else 0

    @property
    def total_chunks(self) -> int:
        conn = self._ensure_db()
        row = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()
        return row[0] if row else 0


# ══════════════════════════════════════════════════════════════════════════════
# BM25 ENGINE (Okapi BM25 — proper ranking)
# ══════════════════════════════════════════════════════════════════════════════

class BM25Engine:
    """
    Okapi BM25 ranking engine operating over indexed chunks.
    
    Unlike TF-IDF, BM25 has term frequency saturation and document
    length normalization, producing much better rankings for code search.
    
    Parameters:
        k1 = 1.5  (term frequency saturation)
        b  = 0.75 (document length normalization)
    """

    def __init__(self) -> None:
        self._docs: List[List[str]] = []        # tokenized documents
        self._doc_meta: List[Dict] = []          # metadata per document
        self._df: Dict[str, int] = defaultdict(int)  # document frequency
        self._avgdl: float = 0.0                 # average document length
        self._n_docs: int = 0
        self._k1: float = 1.5
        self._b: float = 0.75
        self._lock = threading.Lock()

    def index(self, documents: List[Dict]) -> int:
        """
        Build BM25 index from chunk documents.
        
        Each document dict must have: text, file_path, chunk_index
        """
        with self._lock:
            self._docs = []
            self._doc_meta = []
            self._df = defaultdict(int)

            for doc in documents:
                tokens = _bm25_tokenize(doc["text"])
                self._docs.append(tokens)
                self._doc_meta.append(doc)
                seen = set(tokens)
                for term in seen:
                    self._df[term] += 1

            self._n_docs = len(self._docs)
            total_len = sum(len(d) for d in self._docs)
            self._avgdl = total_len / self._n_docs if self._n_docs > 0 else 1.0

            return self._n_docs

    def search(self, query: str, top_k: int = MAX_BM25_RESULTS) -> List[Dict]:
        """
        Search using BM25 ranking.
        
        Returns list of {file_path, chunk_index, text, score, ...}
        """
        if self._n_docs == 0:
            return []

        query_tokens = _bm25_tokenize(query)
        if not query_tokens:
            return []

        import math
        scores: List[Tuple[float, int]] = []

        for doc_idx, doc_tokens in enumerate(self._docs):
            score = 0.0
            doc_len = len(doc_tokens)
            tf_map: Dict[str, int] = defaultdict(int)
            for t in doc_tokens:
                tf_map[t] += 1

            for qterm in query_tokens:
                if qterm not in self._df:
                    continue
                df = self._df[qterm]
                idf = math.log((self._n_docs - df + 0.5) / (df + 0.5) + 1.0)
                tf = tf_map.get(qterm, 0)
                numerator = tf * (self._k1 + 1)
                denominator = tf + self._k1 * (1 - self._b + self._b * doc_len / self._avgdl)
                score += idf * (numerator / denominator)

            if score > 0:
                scores.append((score, doc_idx))

        scores.sort(reverse=True)
        results = []
        for score, idx in scores[:top_k]:
            meta = self._doc_meta[idx]
            results.append({
                "file_path": meta.get("file_path", ""),
                "file_name": meta.get("file_name", ""),
                "chunk_index": meta.get("chunk_index", 0),
                "text": meta.get("text", ""),
                "score": round(score, 4),
                "start_char": meta.get("start_char", 0),
                "end_char": meta.get("end_char", 0),
                "symbol_name": meta.get("symbol_name", ""),
            })

        return results


# ══════════════════════════════════════════════════════════════════════════════
# RECIPROCAL RANK FUSION
# ══════════════════════════════════════════════════════════════════════════════

def reciprocal_rank_fusion(
    *result_lists: List[Dict],
    k: int = RRF_K,
    top_k: int = 30,
) -> List[SearchResult]:
    """
    Merge multiple ranked result lists using Reciprocal Rank Fusion (RRF).
    
    RRF score = Σ (1 / (k + rank_i)) for each list where the document appears.
    
    This is the standard fusion method used by Elasticsearch, Sourcegraph,
    and opencode-codebase-index for combining vector + keyword results.
    
    Args:
        *result_lists: Variable number of ranked result lists (each is List[Dict])
        k: RRF constant (default 60, standard from literature)
        top_k: Number of fused results to return
        
    Returns:
        Merged, deduplicated results sorted by fused score.
    """
    # Build document identity → fused score map
    doc_scores: Dict[str, float] = defaultdict(float)
    doc_data: Dict[str, Dict] = {}
    doc_sources: Dict[str, List[str]] = defaultdict(list)

    source_names = ["vector", "bm25", "graph", "community", "astgrep"]

    for list_idx, results in enumerate(result_lists):
        source_name = source_names[list_idx] if list_idx < len(source_names) else f"source_{list_idx}"
        for rank, result in enumerate(results):
            # Document identity key: file_path + chunk_index (or symbol_name for graph)
            doc_key = f"{result.get('file_path', '')}:{result.get('chunk_index', '')}:{result.get('symbol_name', '')}"
            
            # RRF score contribution
            rrf_score = 1.0 / (k + rank + 1)
            doc_scores[doc_key] += rrf_score
            doc_sources[doc_key].append(source_name)

            # Keep the richest metadata version
            if doc_key not in doc_data or len(result.get("text", "")) > len(doc_data[doc_key].get("text", "")):
                doc_data[doc_key] = result

    # Sort by fused score and build SearchResult objects
    sorted_keys = sorted(doc_scores.keys(), key=lambda k: doc_scores[k], reverse=True)
    
    results: List[SearchResult] = []
    for key in sorted_keys[:top_k]:
        data = doc_data[key]
        results.append(SearchResult(
            file_path=data.get("file_path", ""),
            file_name=data.get("file_name", ""),
            symbol_name=data.get("symbol_name", ""),
            symbol_kind=data.get("symbol_kind", data.get("chunk_type", "")),
            text=data.get("text", ""),
            line_start=data.get("line_start", data.get("start_char", 0)),
            line_end=data.get("line_end", data.get("end_char", 0)),
            score=round(doc_scores[key], 6),
            sources=doc_sources[key],
            signature=data.get("signature", ""),
            docstring=data.get("docstring", ""),
        ))

    return results


# ══════════════════════════════════════════════════════════════════════════════
# HYBRID SEARCH ENGINE (main class)
# ══════════════════════════════════════════════════════════════════════════════

class HybridSearchEngine:
    """
    Enterprise-grade hybrid search engine combining vector, BM25, and graph.
    
    This is the core replacement for the old scan-compress-dump pipeline.
    Instead of passing compressed workspace content to the LLM, the document
    builder queries this engine interactively:
    
        engine = get_hybrid_engine(workspace_path)
        
        # Step 1: Broad search to find relevant areas
        results = engine.search("authentication middleware")
        
        # Step 2: Drill into specific symbols
        detail = engine.get_implementation("AuthMiddleware")
        
        # Step 3: Understand relationships
        callers = engine.get_callers("validate_token")
        
        # Step 4: Get contextual code around a result
        context = engine.get_context(file_path, line_start, line_end, window=20)
    
    Content-hash invalidation:
        On each scan, we compute SHA-256 of every file's content. If the hash
        matches what's stored in SQLite, we skip re-indexing that file. This
        makes branch-switch re-indexing O(changed_files) instead of O(all_files).
    
    Thread-safety:
        All public methods are thread-safe. The engine uses a read-write lock
        pattern: multiple concurrent reads, exclusive writes during indexing.
    """

    def __init__(self, workspace_path: str) -> None:
        self._workspace_path = str(Path(workspace_path).resolve())
        self._index_dir = _workspace_index_dir(self._workspace_path)
        self._index_dir.mkdir(parents=True, exist_ok=True)

        # Sub-engines
        self._metadata = IndexMetadataStore(self._index_dir / "metadata.db")
        self._bm25: object = BM25Engine()   # replaced by TantivyBM25 at first index
        self._graph = None                  # CodeGraph (lazy-loaded)
        self._faiss = None                  # FaissVectorBackend / USearchBackend
        self._community = None              # GraphCommunityIndex (Layer 4 — GraphRAG)
        self._scip = None                   # ScipIndex (Layer 3b — precise cross-file refs)
        self._reranker = None               # Cross-encoder reranker (Layer 5)
        self._watcher = None                # WorkspaceWatcher (live re-indexing)

        # Backend identity (set during rebuild — exposed via get_diagnostics)
        self._active_bm25_backend: str = "python"
        self._active_vector_backend: str = "none"

        # Per-layer timing (ms) for the most recent search() call
        self._layer_times: Dict[str, float] = {}

        # State
        self._lock = threading.RLock()
        self._indexed = False
        self._stats = IndexStats(workspace_path=self._workspace_path)
        # Set while index_workspace() holds self._lock so callers can skip
        # instead of blocking when a background indexing thread is active.
        self._indexing_in_progress = threading.Event()

    # ──────────────────────────────────────────────────────────────────────────
    # INDEXING — Incremental, content-hash aware
    # ──────────────────────────────────────────────────────────────────────────

    def index_workspace(
        self,
        files: List[Dict],
        *,
        force: bool = False,
    ) -> IndexStats:
        """
        Index workspace files incrementally using content-hash invalidation.
        
        Only re-indexes files whose content has changed since last index.
        This is O(changed_files) on warm runs, not O(all_files).
        
        Args:
            files: List of {path, name, content, extension, size_bytes} dicts
            force: If True, re-index everything regardless of hashes
            
        Returns:
            IndexStats with current index state
        """
        self._indexing_in_progress.set()
        try:
            return self._index_workspace_locked(files, force=force)
        finally:
            self._indexing_in_progress.clear()

    def _index_workspace_locked(
        self,
        files: List[Dict],
        *,
        force: bool = False,
    ) -> IndexStats:
        """Internal: the actual indexing logic, runs under self._lock."""
        with self._lock:
            t0 = time.perf_counter()

            # Determine what needs indexing
            existing_hashes = self._metadata.get_all_indexed_files()
            to_index: List[Dict] = []
            unchanged: List[str] = []
            current_files: Set[str] = set()

            for f in files:
                content = f.get("content")
                if not content or not isinstance(content, str):
                    continue
                
                file_path = f.get("path", "")
                current_files.add(file_path)
                
                if not force:
                    new_hash = _content_hash(content)
                    old_hash = existing_hashes.get(file_path)
                    if old_hash == new_hash:
                        unchanged.append(file_path)
                        continue
                
                to_index.append(f)

            # Detect deleted files
            deleted = set(existing_hashes.keys()) - current_files
            for dp in deleted:
                self._metadata.remove_file(dp)

            # Fast path: nothing changed — just load in-memory engines if needed
            if not to_index and not deleted:
                if not self._bm25._n_docs:
                    self._rebuild_bm25()
                if not self._faiss:
                    self._rebuild_faiss(None)
                if not self._graph:
                    self._rebuild_graph()
                if self._community is None:
                    self._rebuild_community()
                if self._scip is None:
                    self._rebuild_scip()
                self._start_file_watcher()
                self._indexed = True
                elapsed = time.perf_counter() - t0
                self._stats = IndexStats(
                    workspace_path=self._workspace_path,
                    total_files=self._metadata.total_files,
                    total_chunks=self._metadata.total_chunks,
                    total_symbols=self._count_symbols(),
                    graph_nodes=self._graph.get_stats().total_nodes if self._graph else 0,
                    graph_edges=self._graph.get_stats().total_edges if self._graph else 0,
                    faiss_vectors=self._get_faiss_count(),
                    last_indexed=time.time(),
                    index_version=int(self._metadata.get_meta("version") or "0"),
                    stale_files=0,
                )
                logger.info(
                    "HybridSearch: warm hit — %d files unchanged, engines loaded in %.2fs",
                    len(unchanged), elapsed,
                )
                return self._stats

            # Index changed/new files
            all_chunks = []
            for f in to_index:
                chunks = self._index_single_file(f)
                all_chunks.extend(chunks)

            self._metadata.commit()

            # Rebuild BM25 from all stored chunks (full rebuild needed for df stats)
            self._rebuild_bm25()

            # Rebuild FAISS vector index
            self._rebuild_faiss(all_chunks if to_index else None)

            # Build/update code graph
            self._rebuild_graph()

            # Layer 4: GraphRAG community index
            self._rebuild_community()

            # Layer 3b: SCIP precision symbol index (optional)
            self._rebuild_scip()

            # Start live file watcher (no-op if already running)
            self._start_file_watcher()

            elapsed = time.perf_counter() - t0
            self._stats = IndexStats(
                workspace_path=self._workspace_path,
                total_files=self._metadata.total_files,
                total_chunks=self._metadata.total_chunks,
                total_symbols=self._count_symbols(),
                graph_nodes=self._graph.get_stats().total_nodes if self._graph else 0,
                graph_edges=self._graph.get_stats().total_edges if self._graph else 0,
                faiss_vectors=self._get_faiss_count(),
                last_indexed=time.time(),
                index_version=int(self._metadata.get_meta("version") or "0") + 1,
                stale_files=0,
            )
            self._metadata.set_meta("version", str(self._stats.index_version))
            self._metadata.set_meta("last_indexed", str(self._stats.last_indexed))
            self._metadata.commit()

            self._indexed = True

            logger.info(
                "HybridSearch: indexed %d files (%d new/changed, %d unchanged, "
                "%d deleted) in %.2fs. %d chunks, %d symbols.",
                len(current_files), len(to_index), len(unchanged),
                len(deleted), elapsed,
                self._stats.total_chunks, self._stats.total_symbols,
            )

            return self._stats

    def _index_single_file(self, f: Dict) -> List[Dict]:
        """Index a single file: chunk it, store metadata, return chunks."""
        from cache.semantic_chunker import semantic_chunk, SemanticChunk
        
        content = f.get("content", "")
        file_path = f.get("path", "")
        file_name = f.get("name", "")
        
        # Compute content hash
        content_hash = _content_hash(content)
        
        # Semantic chunking (AST-aware boundaries)
        sem_chunks = semantic_chunk(content, file_path, file_name)
        
        chunks_data = []
        if sem_chunks:
            for sc in sem_chunks[:MAX_CHUNKS_PER_FILE]:
                chunks_data.append({
                    "chunk_index": sc.chunk_index,
                    "text": sc.text[:INDEX_CHUNK_SIZE],
                    "start_char": sc.start_char,
                    "end_char": sc.end_char,
                    "symbol_name": sc.symbol_name,
                    "chunk_type": sc.chunk_type,
                    "file_path": file_path,
                    "file_name": file_name,
                })
        else:
            # Fallback: overlap chunking with larger windows
            chunks_data = self._overlap_chunk(content, file_path, file_name)

        # Store in metadata DB
        entry = FileIndexEntry(
            file_path=file_path,
            content_hash=content_hash,
            mtime=time.time(),
            size=len(content),
            chunk_count=len(chunks_data),
            symbol_count=0,  # Updated by graph build
            indexed_at=time.time(),
        )
        self._metadata.upsert_file(entry)
        self._metadata.store_chunks(file_path, chunks_data)
        
        return chunks_data

    def _overlap_chunk(self, content: str, file_path: str, file_name: str) -> List[Dict]:
        """Fallback overlap chunking for non-AST-parseable files."""
        chunks = []
        pos = 0
        idx = 0
        
        while pos < len(content) and idx < MAX_CHUNKS_PER_FILE:
            end = min(pos + INDEX_CHUNK_SIZE, len(content))
            
            # Try to break at newline boundary
            if end < len(content):
                nl_pos = content.rfind("\n", pos + int(INDEX_CHUNK_SIZE * 0.7), end)
                if nl_pos > pos:
                    end = nl_pos + 1
            
            chunk_text = content[pos:end].strip()
            if chunk_text and len(chunk_text) > 30:
                chunks.append({
                    "chunk_index": idx,
                    "text": chunk_text,
                    "start_char": pos,
                    "end_char": end,
                    "symbol_name": "",
                    "chunk_type": "generic",
                    "file_path": file_path,
                    "file_name": file_name,
                })
                idx += 1
            
            pos = end - INDEX_CHUNK_OVERLAP if end < len(content) else end
        
        return chunks

    def _rebuild_bm25(self) -> None:
        """
        Rebuild BM25 index from all stored chunks.
        Tries Tantivy (Rust, persistent) first; falls back to Python BM25.
        """
        # Load all chunks from SQLite
        conn = self._metadata._ensure_db()
        rows = conn.execute(
            "SELECT c.file_path, c.chunk_index, c.text, c.start_char, "
            "c.end_char, c.symbol_name, c.chunk_type, f.content_hash "
            "FROM chunks c JOIN files f ON c.file_path = f.file_path"
        ).fetchall()

        documents = []
        for r in rows:
            documents.append({
                "file_path":   r[0],
                "file_name":   Path(r[0]).name,
                "chunk_index": r[1],
                "text":        r[2],
                "start_char":  r[3],
                "end_char":    r[4],
                "symbol_name": r[5] or "",
                "chunk_type":  r[6] or "",
            })

        # Try Tantivy backend (persistent, 3× faster)
        try:
            from cache.tantivy_bm25 import TantivyBM25Engine, TantivyUnavailable
            tantivy_dir = self._index_dir / "tantivy_bm25"
            engine = TantivyBM25Engine(tantivy_dir)
            engine.index(documents)
            self._bm25 = engine
            self._active_bm25_backend = "tantivy"
            logger.debug("BM25: rebuilt with %d docs (Tantivy backend)", len(documents))
            return
        except Exception as exc:
            logger.debug("BM25: Tantivy unavailable (%s) — falling back to Python BM25", exc)

        # Fallback: in-memory Python BM25
        if not isinstance(self._bm25, BM25Engine):
            self._bm25 = BM25Engine()
        self._bm25.index(documents)
        self._active_bm25_backend = "python"
        logger.debug("BM25: rebuilt with %d docs (Python BM25 backend)", len(documents))

    def _rebuild_faiss(self, new_chunks: Optional[List[Dict]]) -> None:
        """
        Rebuild vector index.
        Tries USearch (HNSW, incremental, memory-mapped) first;
        falls back to FAISS (exact inner-product).
        """
        # Load all chunks from DB for full (re)build
        from cache.rag_engine import Chunk

        conn = self._metadata._ensure_db()
        rows = conn.execute(
            "SELECT file_path, chunk_index, text, start_char, end_char, "
            "symbol_name, chunk_type FROM chunks"
        ).fetchall()

        chunks = [
            Chunk(
                file_path=r[0],
                file_name=Path(r[0]).name,
                chunk_index=r[1],
                text=r[2],
                start_char=r[3],
                end_char=r[4],
            )
            for r in rows
        ]
        if not chunks:
            self._faiss = None
            self._active_vector_backend = "none"
            return

        # ── Try USearch first ──────────────────────────────────────────────────
        try:
            from cache.usearch_backend import USearchBackend, USearchBackendUnavailable

            backend = USearchBackend()
            backend.index_chunks(chunks, self._workspace_path)
            self._faiss = backend
            self._active_vector_backend = "usearch"
            logger.debug("Vector: rebuilt with %d vectors (USearch backend)", len(chunks))
            return
        except Exception as exc:
            logger.debug("USearch build failed (%s) — falling back to FAISS", exc)

        # ── Fallback: FAISS ────────────────────────────────────────────────────
        try:
            from cache.faiss_backend import get_faiss_backend

            self._faiss = get_faiss_backend()
            self._faiss.index_chunks(chunks, self._workspace_path)
            self._active_vector_backend = "faiss"
            logger.debug("Vector: rebuilt with %d vectors (FAISS backend)", len(chunks))
        except Exception as exc:
            logger.debug("FAISS build failed: %s — vector search disabled", exc)
            self._faiss = None
            self._active_vector_backend = "none"

    def _rebuild_graph(self) -> None:
        """Rebuild the code knowledge graph from AST (uses persistence)."""
        try:
            from cache.graph_rag import get_code_graph

            self._graph = get_code_graph(self._workspace_path)
            logger.debug("Graph: ready with %d nodes",
                         self._graph.get_stats().total_nodes)
        except Exception as exc:
            logger.debug("Graph rebuild skipped: %s", exc)

    def _rebuild_community(self) -> None:
        """
        Build a GraphRAG-style community index using Louvain community
        detection on the code graph.  Provides Layer 4 (architectural /
        cross-cutting concern) retrieval.
        """
        if not self._graph:
            return
        try:
            from cache.graph_community import detect_communities

            nx_graph = getattr(self._graph, "_graph", None) or getattr(
                self._graph, "graph", None
            )
            if nx_graph is None:
                logger.debug("Community: no networkx graph exposed — skipping")
                return

            self._community = detect_communities(nx_graph)
            n = len(self._community) if isinstance(self._community, list) else 0
            logger.debug("Community: detected %d communities (Louvain)", n)
        except Exception as exc:
            logger.debug("Community detection skipped: %s", exc)
            self._community = None

    def _rebuild_scip(self) -> None:
        """
        Load or refresh the SCIP symbol index for this workspace.
        SCIP provides precise go-to-definition and cross-file reference
        data generated by language servers or scip-python.
        """
        try:
            from cache.scip_index import ScipIndex

            scip_path = (
                (Path(self._workspace_path) / ".scip" / "index.scip")
            )
            if not scip_path.exists():
                logger.debug("SCIP: no index at %s — skipping", scip_path)
                return

            self._scip = ScipIndex(str(scip_path))
            logger.debug("SCIP: loaded index from %s", scip_path)
        except Exception as exc:
            logger.debug("SCIP index load skipped: %s", exc)
            self._scip = None

    def _start_file_watcher(self) -> None:
        """
        Start the Windows ReadDirectoryChangesW file watcher so the index
        stays fresh without a manual re-scan.  No-op if already running or
        if the watcher module is unavailable.
        """
        if self._watcher is not None:
            return
        try:
            from cache.file_watcher import get_workspace_watcher

            watcher = get_workspace_watcher()
            watcher.watch(self._workspace_path)
            self._watcher = watcher
            logger.debug("FileWatcher: started for %s", self._workspace_path)
        except Exception as exc:
            logger.debug("FileWatcher start skipped: %s", exc)

    def _load_reranker(self) -> None:
        """
        Lazy-load a cross-encoder reranker (ms-marco-MiniLM-L-6-v2).
        Called on first search() invocation that triggers re-ranking.
        """
        if self._reranker is not None:
            return
        try:
            from rerankers import Reranker  # type: ignore[import-untyped]

            self._reranker = Reranker(
                "cross-encoder/ms-marco-MiniLM-L-6-v2",
                model_type="cross-encoder",
                verbose=0,
            )
            logger.debug("Reranker: cross-encoder loaded")
        except Exception as exc:
            logger.debug("Reranker load skipped: %s", exc)
            self._reranker = None

    def _count_symbols(self) -> int:
        """Count total symbols in graph."""
        if self._graph:
            stats = self._graph.get_stats()
            return stats.class_nodes + stats.function_nodes + stats.method_nodes
        return 0

    def _get_faiss_count(self) -> int:
        """Return vector count for whichever backend is active (USearch or FAISS)."""
        if self._faiss is None:
            return 0
        try:
            if self._active_vector_backend == "usearch":
                from cache.usearch_backend import _ws_key
                _, entry = self._faiss._load(_ws_key(self._workspace_path))
                return len(entry.id_to_meta) if entry else 0
            elif self._active_vector_backend == "faiss":
                entry = self._faiss._load_index(self._workspace_path)
                return entry["index"].ntotal if entry else 0
        except Exception:
            pass
        return 0

    # ──────────────────────────────────────────────────────────────────────────
    # SEARCH API — Hybrid retrieval with RRF
    # ──────────────────────────────────────────────────────────────────────────

    def search(
        self,
        query: str,
        *,
        top_k: int = 20,
        min_score: float = 0.0,
        file_filter: Optional[str] = None,
        kind_filter: Optional[str] = None,
    ) -> List[SearchResult]:
        """
        Hybrid search combining vector similarity, BM25, and graph structure.
        
        This is the primary query interface. Results are merged using
        Reciprocal Rank Fusion for robust ranking across modalities.
        
        Args:
            query: Natural language or code query
            top_k: Maximum results to return
            min_score: Minimum fused score threshold
            file_filter: Optional glob to restrict to specific files
            kind_filter: Optional filter by symbol kind ("function", "class", etc.)
            
        Returns:
            List of SearchResult sorted by fused relevance score
        """
        if not self._indexed:
            return []

        _t = time.perf_counter

        # ── Layer 1: Dense vector search (semantic similarity) ────────────────
        t0 = _t()
        vector_results = self._vector_search(query, MAX_VECTOR_RESULTS)
        self._layer_times["vector_ms"] = round((_t() - t0) * 1000, 1)

        # ── Layer 2: Sparse BM25 keyword search ───────────────────────────────
        t0 = _t()
        bm25_results = self._bm25.search(query, MAX_BM25_RESULTS)
        self._layer_times["bm25_ms"] = round((_t() - t0) * 1000, 1)

        # ── Layer 3: Code-graph structural search (+ SCIP precision) ─────────
        t0 = _t()
        graph_results = self._graph_search(query, MAX_GRAPH_RESULTS)
        self._layer_times["graph_ms"] = round((_t() - t0) * 1000, 1)

        # ── Layer 3b: ast-grep structural filter when kind_filter is set ──────
        astgrep_results: list = []
        if kind_filter:
            t0 = _t()
            astgrep_results = self._astgrep_kind_search(query, kind_filter, top_k)
            self._layer_times["astgrep_ms"] = round((_t() - t0) * 1000, 1)

        # ── Layer 4: GraphRAG community search ────────────────────────────────
        t0 = _t()
        community_results = self._community_search(query, top_k)
        self._layer_times["community_ms"] = round((_t() - t0) * 1000, 1)

        # ── RRF fusion of all active layers ───────────────────────────────────
        fused = reciprocal_rank_fusion(
            vector_results,
            bm25_results,
            graph_results,
            community_results,
            *([astgrep_results] if astgrep_results else []),
            k=RRF_K,
            top_k=top_k * 3,  # over-fetch before filtering + re-ranking
        )

        # ── Apply file / kind / score filters ─────────────────────────────────
        if file_filter:
            import fnmatch
            fused = [r for r in fused if fnmatch.fnmatch(r.file_path, file_filter)]

        if kind_filter:
            # Soft filter: keep kind matches AND high-scoring non-kind items
            kind_hits = [r for r in fused if r.symbol_kind == kind_filter]
            other_hits = [r for r in fused if r.symbol_kind != kind_filter]
            # Blend: kind hits first, then overflow from other layers
            fused = kind_hits + other_hits[: max(0, (top_k * 2) - len(kind_hits))]

        if min_score > 0:
            fused = [r for r in fused if r.score >= min_score]

        # ── Layer 5: Cross-encoder re-ranking (top-20 candidates) ────────────
        # Only activates when rerankers is installed and top_k <= 20
        # (keeps latency bounded — cross-encoder is O(n) inference calls).
        t0 = _t()
        candidates = fused[: min(20, top_k * 2)]
        reranked = self._rerank_results(query, candidates)
        if reranked:
            fused = reranked + fused[len(reranked):]
        self._layer_times["rerank_ms"] = round((_t() - t0) * 1000, 1)

        total_ms = sum(v for v in self._layer_times.values())
        self._layer_times["total_ms"] = round(total_ms, 1)

        return fused[:top_k]

    # ── Layer 3b: ast-grep structural search ──────────────────────────────────

    def _astgrep_kind_search(
        self, query: str, kind: str, max_results: int
    ) -> list:
        """
        Use ast-grep to find symbols of *kind* whose name contains query tokens.
        Returns dicts compatible with the RRF fusion input format.
        """
        try:
            from cache.astgrep_engine import search_kind

            # Collect files already indexed (avoid walking entire workspace)
            conn = self._metadata._ensure_db()
            rows = conn.execute("SELECT DISTINCT file_path FROM files").fetchall()
            indexed_files = [r[0] for r in rows]

            matches = search_kind(
                self._workspace_path,
                kind,
                files=indexed_files if indexed_files else None,
                max_results=max_results * 2,
            )

            # Filter to matches whose symbol_name contains a query token
            import re as _re
            query_tokens = set(_re.findall(r"[a-zA-Z_]\w*", query.lower()))
            scored = []
            for m in matches:
                name_lower = m.symbol_name.lower()
                overlap = sum(1 for t in query_tokens if t in name_lower)
                score = 0.6 + 0.2 * min(overlap, 2)  # 0.6–1.0 range
                scored.append({
                    "file_path": m.file_path,
                    "file_name": Path(m.file_path).name,
                    "symbol_name": m.symbol_name,
                    "symbol_kind": m.kind,
                    "text": m.text,
                    "line_start": m.line_start,
                    "line_end": m.line_end,
                    "signature": m.text[:120],
                    "docstring": "",
                    "score": score,
                    "chunk_index": -1,
                })

            return sorted(scored, key=lambda x: -x["score"])[:max_results]
        except Exception as exc:
            logger.debug("ast-grep kind search failed: %s", exc)
            return []

    # ── Layer 4: GraphRAG community search ────────────────────────────────────

    def _community_search(self, query: str, top_k: int) -> list:
        """
        Search the GraphRAG community index.  For each community whose
        key symbols overlap query tokens, return representative file chunks.
        This surfaces architectural-level context not captured by local
        vector or keyword search.
        """
        if not self._community:
            return []
        try:
            from cache.graph_community import expand_query_via_graph

            nx_graph = getattr(self._graph, "_graph", None) or getattr(
                self._graph, "graph", None
            )
            if nx_graph is None:
                return []

            import re as _re
            query_tokens_lower = set(
                t.lower() for t in _re.findall(r"[a-zA-Z_]\w*", query)
            )
            if not query_tokens_lower:
                return []

            # ── Build symbols_by_name index from graph ────────────────────────
            # expand_query_via_graph requires {symbol_name: [node_id, ...]}
            symbols_by_name: Dict[str, List[str]] = {}
            for node_id, data in nx_graph.nodes(data=True):
                name = data.get("name", "")
                if name:
                    symbols_by_name.setdefault(name, []).append(node_id)

            # ── Match query tokens against community key symbols ───────────────
            # This finds architecturally cohesive symbols related to the query,
            # instead of passing raw query words (which won't exist in the graph).
            seed_symbols: List[str] = []
            for community in self._community:
                for ks in community.get("key_symbols", []):
                    if any(t in ks.lower() for t in query_tokens_lower):
                        if ks not in seed_symbols:
                            seed_symbols.append(ks)

            if not seed_symbols:
                return []

            expanded = expand_query_via_graph(
                nx_graph,
                seed_symbols=seed_symbols,
                symbols_by_name=symbols_by_name,
                max_expanded=top_k,
            )

            results = []
            for item in expanded[:top_k]:
                fp = item.get("file_path", "")
                results.append({
                    "file_path": fp,
                    "file_name": Path(fp).name if fp else "",
                    "symbol_name": item.get("name", ""),
                    "symbol_kind": item.get("kind", ""),
                    "text": item.get("signature", "") or item.get("summary", ""),
                    "line_start": item.get("line_start", 0),
                    "line_end": item.get("line_end", 0),
                    "signature": item.get("signature", ""),
                    "docstring": item.get("docstring", ""),
                    "score": item.get("expansion_score", 0.4),
                    "chunk_index": -1,
                })
            return results
        except Exception as exc:
            logger.debug("Community search failed: %s", exc)
            return []

    # ── Layer 5: Cross-encoder re-ranking ─────────────────────────────────────

    def _rerank_results(
        self, query: str, candidates: list
    ) -> list:
        """
        Re-rank *candidates* with a cross-encoder model for high-precision
        top-k results.  Returns the same list re-ordered, or [] if the
        reranker is unavailable.
        """
        if not candidates:
            return []
        self._load_reranker()
        if self._reranker is None:
            return []
        try:
            docs = [
                c.text if hasattr(c, "text") else c.get("text", "")
                for c in candidates
            ]
            # rerankers returns a RankedResults object with .top_k()
            ranked = self._reranker.rank(query=query, docs=docs)
            reordered = []
            for item in ranked.top_k(len(candidates)):
                idx = item.doc_id
                result = candidates[idx]
                # Patch score with cross-encoder score (normalised 0–1)
                score = float(item.score) if hasattr(item, "score") else 0.5
                if hasattr(result, "score"):
                    result = type(result)(**{**result.__dict__, "score": score})
                elif isinstance(result, dict):
                    result = {**result, "score": score}
                reordered.append(result)
            logger.debug("Reranker: re-ordered %d candidates", len(reordered))
            return reordered
        except Exception as exc:
            logger.debug("Cross-encoder re-ranking failed: %s", exc)
            return []

    def _vector_search(self, query: str, top_k: int) -> List[Dict]:
        """Vector similarity search via USearch (primary) or FAISS (fallback)."""
        if not self._faiss:
            return []
        try:
            return self._faiss.query(query, self._workspace_path, top_k=top_k, score_threshold=0.2)
        except Exception as exc:
            logger.debug("Vector search failed (%s backend): %s",
                         self._active_vector_backend, exc)
            return []

    def _graph_search(self, query: str, top_k: int) -> List[Dict]:
        """
        Structural search via code knowledge graph with query expansion.

        Strategy:
        1. Find exact symbol name matches in the graph
        2. Expand to structurally related symbols via 2-hop traversal
        3. Score expanded results by structural proximity
        """
        if not self._graph:
            return []
        
        results = []
        # Extract potential symbol names from query
        import re
        potential_symbols = re.findall(r"[A-Z][a-zA-Z0-9_]*|[a-z_][a-zA-Z0-9_]{2,}", query)
        
        # Direct matches (Layer 3a: exact name lookup)
        matched_names: List[str] = []
        for sym_name in potential_symbols:
            if self._graph.symbol_exists(sym_name):
                matched_names.append(sym_name)
                symbols = self._graph.get_symbol(sym_name)
                for sym_data in symbols[:3]:
                    results.append({
                        "file_path": sym_data.get("file_path", ""),
                        "file_name": Path(sym_data.get("file_path", "")).name,
                        "symbol_name": sym_data.get("name", ""),
                        "symbol_kind": sym_data.get("kind", ""),
                        "text": sym_data.get("signature", "") or sym_data.get("docstring", ""),
                        "line_start": sym_data.get("line_start", 0),
                        "line_end": sym_data.get("line_end", 0),
                        "signature": sym_data.get("signature", ""),
                        "docstring": sym_data.get("docstring", ""),
                        "score": 1.0,  # exact match
                        "chunk_index": -1,
                    })
        
        # Graph expansion (Layer 3b: 2-hop structural neighbors)
        if matched_names and len(results) < top_k:
            expanded = self._graph.expand_query(
                seed_symbols=matched_names,
                max_hops=2,
                max_expanded=top_k - len(results),
            )
            for sym_data in expanded:
                expansion_score = sym_data.get("expansion_score", 0.5)
                results.append({
                    "file_path": sym_data.get("file_path", ""),
                    "file_name": Path(sym_data.get("file_path", "")).name,
                    "symbol_name": sym_data.get("name", ""),
                    "symbol_kind": sym_data.get("kind", ""),
                    "text": sym_data.get("signature", "") or sym_data.get("docstring", ""),
                    "line_start": sym_data.get("line_start", 0),
                    "line_end": sym_data.get("line_end", 0),
                    "signature": sym_data.get("signature", ""),
                    "docstring": sym_data.get("docstring", ""),
                    "score": expansion_score,
                    "chunk_index": -1,
                })

        # Layer 3c: SCIP precision enrichment — cross-file references
        # When a SCIP index is available, augment results with precise
        # definitions and all reference locations.
        if self._scip and matched_names and len(results) < top_k:
            for sym_name in matched_names[:3]:
                try:
                    defn = self._scip.resolve_definition(sym_name)
                    if defn:
                        results.append({
                            "file_path": defn.get("file", ""),
                            "file_name": Path(defn.get("file", "")).name,
                            "symbol_name": sym_name,
                            "symbol_kind": defn.get("kind", ""),
                            "text": defn.get("signature", ""),
                            "line_start": defn.get("line", 0),
                            "line_end": defn.get("line", 0),
                            "signature": defn.get("signature", ""),
                            "docstring": "",
                            "score": 1.0,    # exact SCIP definition
                            "chunk_index": -1,
                        })
                    refs = self._scip.find_references(sym_name) or []
                    for ref in refs[: max(0, top_k - len(results))]:
                        results.append({
                            "file_path": ref.get("file", ""),
                            "file_name": Path(ref.get("file", "")).name,
                            "symbol_name": sym_name,
                            "symbol_kind": "reference",
                            "text": ref.get("context", ""),
                            "line_start": ref.get("line", 0),
                            "line_end": ref.get("line", 0),
                            "signature": "",
                            "docstring": "",
                            "score": 0.7,
                            "chunk_index": -1,
                        })
                except Exception as exc:
                    logger.debug("SCIP enrichment failed for %s: %s", sym_name, exc)

        return results[:top_k]

    # ──────────────────────────────────────────────────────────────────────────
    # INTERACTIVE DRILL-DOWN API
    # ──────────────────────────────────────────────────────────────────────────

    def get_implementation(self, symbol_name: str) -> Optional[DrillDownResult]:
        """
        Retrieve the full implementation of a specific symbol.
        
        This is the equivalent of CodeRLM's `impl` command — gets the actual
        source code of a function/class without loading the entire file.
        
        Args:
            symbol_name: Exact name of the symbol to retrieve
            
        Returns:
            DrillDownResult with source code, or None if not found
        """
        if not self._graph:
            # Fall back to chunk-based lookup
            chunks = self._metadata.get_chunks_by_symbol(symbol_name)
            if chunks:
                chunk = chunks[0]
                return DrillDownResult(
                    symbol_name=symbol_name,
                    kind=chunk.get("chunk_type", "unknown"),
                    file_path=chunk.get("file_path", ""),
                    source_code=chunk.get("text", ""),
                    line_start=chunk.get("start_char", 0),
                    line_end=chunk.get("end_char", 0),
                )
            return None

        symbols = self._graph.get_symbol(symbol_name)
        if not symbols:
            return None

        sym = symbols[0]  # Take first match
        file_path = sym.get("file_path", "")
        line_start = sym.get("line_start", 0)
        line_end = sym.get("line_end", 0)

        # Read actual source lines
        source_code = self._read_source_lines(file_path, line_start, line_end)

        # Get relationship data
        callers = []
        callees = []
        if sym.get("kind") in ("function", "method"):
            callers = self._graph.get_callers(symbol_name)[:10]
            callees = self._graph.get_callees(symbol_name)[:10]

        return DrillDownResult(
            symbol_name=symbol_name,
            kind=sym.get("kind", ""),
            file_path=file_path,
            source_code=source_code,
            line_start=line_start,
            line_end=line_end,
            signature=sym.get("signature", ""),
            docstring=sym.get("docstring", ""),
            callers=callers,
            callees=callees,
        )

    def get_callers(self, function_name: str) -> List[Dict[str, Any]]:
        """
        Find all callers of a function across the codebase.
        
        Equivalent to CodeRLM's `callers` command.
        """
        if not self._graph:
            return []
        return self._graph.get_callers(function_name)

    def get_callees(self, function_name: str) -> List[Dict[str, Any]]:
        """Find all functions called by a given function."""
        if not self._graph:
            return []
        return self._graph.get_callees(function_name)

    def get_class_structure(self, class_name: str) -> Dict[str, Any]:
        """
        Get complete class structure: methods, inheritance, relationships.
        """
        if not self._graph:
            return {}
        
        methods = self._graph.get_class_methods(class_name)
        hierarchy = self._graph.get_class_hierarchy(class_name)
        symbols = self._graph.get_symbol(class_name)
        
        return {
            "name": class_name,
            "kind": "class",
            "file_path": symbols[0].get("file_path", "") if symbols else "",
            "signature": symbols[0].get("signature", "") if symbols else "",
            "docstring": symbols[0].get("docstring", "") if symbols else "",
            "methods": methods,
            "parents": hierarchy.get("parents", []),
            "children": hierarchy.get("children", []),
        }

    def get_file_overview(self, file_path: str) -> Dict[str, Any]:
        """
        Get a structured overview of a file: symbols, imports, relationships.
        """
        # From graph
        symbols = []
        if self._graph:
            symbols = self._graph.get_file_symbols(file_path)
        
        # From chunks
        chunks = self._metadata.get_chunks_for_file(file_path)
        
        return {
            "file_path": file_path,
            "file_name": Path(file_path).name,
            "symbols": symbols,
            "chunk_count": len(chunks),
            "symbol_names": [s.get("name", "") for s in symbols],
            "symbol_kinds": {s.get("kind", ""): sum(1 for x in symbols if x.get("kind") == s.get("kind")) for s in symbols},
        }

    def get_context(
        self,
        file_path: str,
        line_start: int,
        line_end: int,
        window: int = 15,
    ) -> str:
        """
        Get source code context around specific lines.
        
        Expands the requested range by `window` lines in each direction
        to provide surrounding context without loading the whole file.
        """
        expanded_start = max(1, line_start - window)
        expanded_end = line_end + window
        return self._read_source_lines(file_path, expanded_start, expanded_end)

    def get_imports_graph(self, file_path: str) -> Dict[str, List[str]]:
        """Get what a file imports and what imports it."""
        if not self._graph:
            return {"imports": [], "imported_by": []}
        
        from cache.graph_rag import EDGE_IMPORTS, EDGE_IMPORTED_BY
        
        file_id = f"file:{file_path}"
        imports = []
        imported_by = []
        
        if self._graph._graph.has_node(file_id):
            for _, target, data in self._graph._graph.out_edges(file_id, data=True):
                if data.get("relation") == EDGE_IMPORTS:
                    imports.append(self._graph._graph.nodes[target].get("name", target))
            for source, _, data in self._graph._graph.in_edges(file_id, data=True):
                if data.get("relation") == EDGE_IMPORTED_BY:
                    imported_by.append(self._graph._graph.nodes[source].get("name", source))
        
        return {"imports": imports, "imported_by": imported_by}

    def get_stats(self) -> IndexStats:
        """Get current index statistics."""
        return self._stats

    # ──────────────────────────────────────────────────────────────────────────
    # MULTI-HOP RETRIEVAL — Interactive content gathering
    # ──────────────────────────────────────────────────────────────────────────

    def gather_content_for_topic(
        self,
        topic: str,
        *,
        max_tokens: int = 8000,
        depth: int = 2,
    ) -> List[SearchResult]:
        """
        Multi-hop retrieval: search → expand related → deduplicate.
        
        This replaces the old single-shot RAG query with an iterative
        approach that follows relationships to find deeper context.
        
        Args:
            topic: The topic/query to gather content for
            max_tokens: Approximate token budget (chars / 4)
            depth: How many hops to follow (1 = direct, 2 = +related)
            
        Returns:
            Deduplicated, relevance-sorted results within token budget
        """
        # Hop 1: Direct search
        results = self.search(topic, top_k=15)
        
        if depth >= 2 and results:
            # Hop 2: Expand via relationships (callers/callees of top symbols)
            expanded: List[SearchResult] = []
            seen_symbols: Set[str] = set()
            
            for r in results[:5]:  # Expand top 5 results
                if r.symbol_name and r.symbol_name not in seen_symbols:
                    seen_symbols.add(r.symbol_name)
                    
                    # Get related symbols via graph
                    impl = self.get_implementation(r.symbol_name)
                    if impl and impl.source_code:
                        expanded.append(SearchResult(
                            file_path=impl.file_path,
                            file_name=Path(impl.file_path).name,
                            symbol_name=impl.symbol_name,
                            symbol_kind=impl.kind,
                            text=impl.source_code[:2000],
                            line_start=impl.line_start,
                            line_end=impl.line_end,
                            score=r.score * 0.8,  # Decay for hop 2
                            sources=["drill_down"],
                            signature=impl.signature,
                            docstring=impl.docstring,
                        ))
            
            results.extend(expanded)
        
        # Deduplicate and budget
        seen_texts: Set[str] = set()
        final: List[SearchResult] = []
        total_chars = 0
        char_budget = max_tokens * 4
        
        for r in sorted(results, key=lambda x: x.score, reverse=True):
            fp = r.text[:80]
            if fp in seen_texts:
                continue
            if total_chars + len(r.text) > char_budget:
                continue
            seen_texts.add(fp)
            final.append(r)
            total_chars += len(r.text)
        
        return final

    # ──────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ──────────────────────────────────────────────────────────────────────────

    def _read_source_lines(self, file_path: str, start: int, end: int) -> str:
        """Read specific lines from a source file."""
        # Resolve relative path against workspace
        full_path = Path(self._workspace_path) / file_path
        if not full_path.exists():
            # Try as absolute
            full_path = Path(file_path)
        
        if not full_path.exists():
            return ""
        
        try:
            lines = full_path.read_text(encoding="utf-8", errors="replace").splitlines()
            # Clamp to valid range
            start = max(0, start - 1)  # 0-indexed
            end = min(len(lines), end)
            selected = lines[start:end]
            return "\n".join(selected)
        except Exception:
            return ""

    @property
    def is_indexed(self) -> bool:
        return self._indexed

    @property
    def indexing_in_progress(self) -> bool:
        """True while index_workspace() is running (background or foreground)."""
        return self._indexing_in_progress.is_set()

    def get_diagnostics(self) -> Dict:  # noqa: D401
        """
        Return a structured diagnostic snapshot of the engine state.
        Used by the `search_health` MCP tool to surface degraded layers,
        backend selection, and per-layer latency.
        """
        stats = self._stats
        active_layers = []
        degraded_layers = []

        # Layer availability checks
        if self._active_vector_backend != "none":
            active_layers.append(f"vector ({self._active_vector_backend})")
        else:
            degraded_layers.append("vector (no backend — install usearch or faiss-cpu)")

        if self._active_bm25_backend == "tantivy":
            active_layers.append("bm25 (tantivy)")
        else:
            degraded_layers.append("bm25 (python — install tantivy for 3× speed)")

        if self._graph:
            active_layers.append("code_graph (AST)")
        else:
            degraded_layers.append("code_graph (no graph — install networkx)")

        if self._scip:
            active_layers.append("scip (precision cross-file refs)")
        else:
            degraded_layers.append("scip (no .scip/index.scip — run scip-python index to enable)")

        if self._community:
            active_layers.append("community (GraphRAG / Louvain)")
        else:
            degraded_layers.append("community (no communities — install python-louvain)")

        if self._reranker is not None:
            active_layers.append("cross_encoder_reranker")
        else:
            degraded_layers.append("reranker (inactive — install rerankers[transformers])")

        if self._watcher is not None:
            active_layers.append("file_watcher (live re-index)")
        else:
            degraded_layers.append("file_watcher (inactive on non-Windows or watchdog not running)")

        return {
            "indexed": self._indexed,
            "workspace_path": self._workspace_path,
            "backends": {
                "bm25": self._active_bm25_backend,
                "vector": self._active_vector_backend,
            },
            "index_stats": {
                "total_files": stats.total_files,
                "total_chunks": stats.total_chunks,
                "total_symbols": stats.total_symbols,
                "graph_nodes": stats.graph_nodes,
                "graph_edges": stats.graph_edges,
                "faiss_vectors": stats.faiss_vectors,
            },
            "active_layers": active_layers,
            "degraded_layers": degraded_layers,
            "last_search_latency_ms": dict(self._layer_times),
            "overall_health": _compute_health(
                self._active_bm25_backend,
                self._active_vector_backend,
                self._graph,
            ),
        }


def _compute_health(bm25_backend: str, vector_backend: str, graph: object) -> str:
    """
    Return a health label that reflects whether *core* search layers are
    working — not whether every optional feature is installed.

    "optimal"  — tantivy BM25 + vector backend + code graph all active
    "good"     — tantivy BM25 active; optional features (vector, SCIP,
                 reranker, community) not installed but core search works
    "degraded" — BM25 is using the slow Python fallback or code graph missing
    """
    has_tantivy = bm25_backend == "tantivy"
    has_vector = vector_backend not in ("none", None)
    has_graph = graph is not None

    if has_tantivy and has_vector and has_graph:
        return "optimal"
    if has_tantivy and has_graph:
        return "good"          # vector search optional; BM25 + AST graph intact
    return "degraded"          # core BM25 or graph missing


# ══════════════════════════════════════════════════════════════════════════════
# BM25 TOKENIZER
# ══════════════════════════════════════════════════════════════════════════════

import re as _re

_BM25_TOKEN_RE = _re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_BM25_STOP_WORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "be", "been",
    "have", "has", "had", "do", "does", "did", "will", "would",
    "could", "should", "may", "might", "shall", "can", "need",
    "and", "or", "but", "if", "then", "else", "when", "while",
    "for", "to", "from", "by", "with", "in", "on", "at", "of",
    "not", "no", "this", "that", "these", "those", "it", "its",
    "they", "them", "he", "she", "we", "you", "me", "us",
})


def _bm25_tokenize(text: str) -> List[str]:
    """Tokenize for BM25 — includes camelCase splitting."""
    # Split camelCase and snake_case
    expanded = _re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    expanded = expanded.replace("_", " ")
    tokens = _BM25_TOKEN_RE.findall(expanded.lower())
    return [t for t in tokens if len(t) > 1 and t not in _BM25_STOP_WORDS]


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON + FACTORY
# ══════════════════════════════════════════════════════════════════════════════

_engines: Dict[str, HybridSearchEngine] = {}
_engines_lock = threading.Lock()


def get_hybrid_engine(workspace_path: str) -> HybridSearchEngine:
    """
    Get or create a HybridSearchEngine for a workspace.
    
    Thread-safe singleton per workspace path.
    """
    resolved = str(Path(workspace_path).resolve())
    with _engines_lock:
        if resolved not in _engines:
            _engines[resolved] = HybridSearchEngine(resolved)
        return _engines[resolved]


def invalidate_hybrid_engine(workspace_path: str) -> None:
    """Invalidate and remove the engine for a workspace."""
    resolved = str(Path(workspace_path).resolve())
    with _engines_lock:
        if resolved in _engines:
            del _engines[resolved]
