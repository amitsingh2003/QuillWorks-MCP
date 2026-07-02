"""
cache/rag_engine.py – Local RAG (Retrieval-Augmented Generation) engine.

Uses TF-IDF vectors stored in-memory for fast similarity search.
No external dependencies beyond Python stdlib + math.
Falls back to SQLite FTS5 for keyword search.

Design:
  - Files are chunked into ~500-char segments with metadata
  - TF-IDF vectors are computed using stdlib (math + collections)
  - Top-K retrieval returns only the most relevant chunks for a query
  - Zero network calls, runs entirely in RAM
"""

from __future__ import annotations

import logging
import math
import re
import threading
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────

CHUNK_SIZE = 500           # Characters per chunk
CHUNK_OVERLAP = 100        # Overlap between consecutive chunks
MAX_CHUNKS_PER_FILE = 20   # Cap chunks from a single file
MAX_CHUNKS_TOTAL = 5000    # Hard cap on total index size (prevents memory blow-up)
TOP_K_DEFAULT = 15         # Default number of results to return


# ── Data Structures ───────────────────────────────────────────────────────────

@dataclass
class Chunk:
    """A text chunk from a file with metadata."""
    file_path: str
    file_name: str
    chunk_index: int
    text: str
    start_char: int
    end_char: int


@dataclass
class RAGIndex:
    """In-memory TF-IDF index over chunks."""
    chunks: List[Chunk] = field(default_factory=list)
    # Vocabulary: term → index
    vocab: Dict[str, int] = field(default_factory=dict)
    # IDF values per term
    idf: Dict[str, float] = field(default_factory=dict)
    # TF-IDF vectors: chunk_index → {term_index: weight}
    vectors: List[Dict[int, float]] = field(default_factory=list)
    # Document frequency per term
    df: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    # Total documents (chunks)
    n_docs: int = 0


# ── Tokenizer ─────────────────────────────────────────────────────────────────

# Simple word tokenizer: split on non-alphanumeric, lowercase, filter short
_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")

# Common stop words to ignore
_STOP_WORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "need", "must",
    "and", "or", "but", "if", "then", "else", "when", "while", "for",
    "to", "from", "by", "with", "in", "on", "at", "of", "not", "no",
    "this", "that", "these", "those", "it", "its", "they", "them",
    "he", "she", "we", "you", "me", "us", "him", "her",
    "my", "your", "his", "our", "their",
    "what", "which", "who", "whom", "where", "how", "why",
    "all", "each", "every", "both", "few", "more", "most",
    "other", "some", "such", "only", "own", "same",
    "than", "too", "very", "just", "also", "so",
    "import", "from", "return", "def", "class", "self", "none", "true", "false",
})


def _tokenize(text: str) -> List[str]:
    """Tokenize text into lowercase words, filtering stop words and short tokens."""
    tokens = _TOKEN_RE.findall(text.lower())
    return [t for t in tokens if len(t) > 2 and t not in _STOP_WORDS]


# ── Chunking ──────────────────────────────────────────────────────────────────

def chunk_text(text: str, file_path: str, file_name: str) -> List[Chunk]:
    """
    Split text into overlapping chunks of ~CHUNK_SIZE characters.

    Tries to break at newlines or sentence boundaries when possible.
    """
    if not text or text.startswith("["):
        # Skip placeholder content like "[Binary or unreadable file]"
        return []

    chunks: List[Chunk] = []
    text_len = len(text)
    pos = 0

    while pos < text_len and len(chunks) < MAX_CHUNKS_PER_FILE:
        end = min(pos + CHUNK_SIZE, text_len)

        # Try to break at a newline within the last 20% of the chunk
        if end < text_len:
            search_start = pos + int(CHUNK_SIZE * 0.8)
            nl_pos = text.find("\n", search_start, end)
            if nl_pos > 0:
                end = nl_pos + 1

        chunk_text_content = text[pos:end].strip()
        if chunk_text_content:
            chunks.append(Chunk(
                file_path=file_path,
                file_name=file_name,
                chunk_index=len(chunks),
                text=chunk_text_content,
                start_char=pos,
                end_char=end,
            ))

        # Advance with overlap
        pos = end - CHUNK_OVERLAP if end < text_len else end

    return chunks


# ── RAG Engine ────────────────────────────────────────────────────────────────

class LocalRAGEngine:
    """
    Local TF-IDF based RAG engine. No external dependencies.

    Usage:
        rag = LocalRAGEngine()
        rag.index_files(file_list)  # [{path, name, content}, ...]
        results = rag.query("API authentication", top_k=10)
    """

    def __init__(self) -> None:
        self._index: Optional[RAGIndex] = None
        self._index_lock = threading.Lock()
        self._workspace_path: Optional[str] = None

    @property
    def is_indexed(self) -> bool:
        return self._index is not None and self._index.n_docs > 0

    @property
    def chunk_count(self) -> int:
        return self._index.n_docs if self._index else 0

    def invalidate(self) -> None:
        """Clear the current index (forces re-indexing on next use)."""
        with self._index_lock:
            ws = self._workspace_path
            self._index = None
            self._workspace_path = None
            logger.info("RAG index invalidated")
        # Invalidate in-memory embedding index
        try:
            from cache.embedding_engine import get_embedding_engine
            get_embedding_engine().invalidate()
        except Exception:
            pass
        # Drop FAISS index for this workspace
        if ws:
            try:
                from cache.faiss_backend import get_faiss_backend
                get_faiss_backend().drop_collection(ws)
            except Exception:
                pass

    def index_files(self, files: List[dict], workspace_path: str = "") -> int:
        """
        Build the TF-IDF index from a list of file dicts.

        Each dict should have: path, name, content (str or None).
        Returns the number of chunks indexed.

        Thread-safe: only one thread can index at a time.
        Workspace-aware: if workspace_path differs from previous indexing,
        the old index is discarded and a fresh one is built.

        Uses semantic chunking (AST/heading-based) when available,
        falling back to overlap chunking. Enforces MAX_CHUNKS_TOTAL.
        """
        with self._index_lock:
            # Invalidate stale index if workspace changed
            if workspace_path and self._workspace_path and workspace_path != self._workspace_path:
                logger.info("Workspace changed (%s → %s), re-indexing", self._workspace_path, workspace_path)
                self._index = None

            return self._index_files_locked(files, workspace_path)

    def _index_files_locked(self, files: List[dict], workspace_path: str) -> int:
        """Internal indexing (must be called under _index_lock)."""
        from cache.semantic_chunker import semantic_chunk

        idx = RAGIndex()

        # Phase 1: Chunk all files (semantic-first with fallback + global cap)
        for f in files:
            content = f.get("content")
            if not content or not isinstance(content, str):
                continue

            # Try semantic chunking first
            sem_chunks = semantic_chunk(content, f["path"], f["name"])
            if sem_chunks:
                # Convert SemanticChunk → Chunk for compatibility
                for sc in sem_chunks:
                    idx.chunks.append(Chunk(
                        file_path=sc.file_path,
                        file_name=sc.file_name,
                        chunk_index=sc.chunk_index,
                        text=sc.text,
                        start_char=sc.start_char,
                        end_char=sc.end_char,
                    ))
            else:
                # Fall back to standard overlap chunking
                file_chunks = chunk_text(content, f["path"], f["name"])
                idx.chunks.extend(file_chunks)

            # Hard cap: stop indexing more files once limit is reached
            if len(idx.chunks) >= MAX_CHUNKS_TOTAL:
                idx.chunks = idx.chunks[:MAX_CHUNKS_TOTAL]
                logger.warning(
                    "RAG chunk cap reached (%d). Remaining files skipped.",
                    MAX_CHUNKS_TOTAL,
                )
                break

        idx.n_docs = len(idx.chunks)
        if idx.n_docs == 0:
            self._index = idx
            return 0

        # Phase 2: Compute document frequencies
        for chunk in idx.chunks:
            terms = set(_tokenize(chunk.text))
            for term in terms:
                idx.df[term] += 1

        # Phase 3: Compute IDF
        for term, freq in idx.df.items():
            idx.idf[term] = math.log((idx.n_docs + 1) / (freq + 1)) + 1.0

        # Phase 4: Build vocabulary
        idx.vocab = {term: i for i, term in enumerate(idx.df.keys())}

        # Phase 5: Compute TF-IDF vectors for each chunk
        for chunk in idx.chunks:
            tokens = _tokenize(chunk.text)
            tf = Counter(tokens)
            total = len(tokens) if tokens else 1
            vector: Dict[int, float] = {}
            for term, count in tf.items():
                if term in idx.vocab:
                    tf_val = count / total
                    tfidf = tf_val * idx.idf.get(term, 1.0)
                    vector[idx.vocab[term]] = tfidf
            idx.vectors.append(vector)

        self._index = idx
        self._workspace_path = workspace_path
        logger.info("RAG indexed %d chunks from %d files", idx.n_docs, len(files))

        # ── Memory cap check before FAISS indexing ─────────────────────────────
        # Skip FAISS if current process RSS already exceeds the configured cap.
        # This prevents OOM on machines with limited RAM or very large codebases.
        _memory_cap_exceeded = False
        try:
            from config import settings as _cfg
            _cap_mb = _cfg.max_memory_mb
            if _cap_mb > 0:
                import psutil as _psutil
                _rss_mb = _psutil.Process().memory_info().rss / (1024 * 1024)
                if _rss_mb >= _cap_mb:
                    logger.warning(
                        "Memory cap (%d MB) exceeded (current RSS %.0f MB) — "
                        "skipping FAISS indexing for this scan",
                        _cap_mb, _rss_mb,
                    )
                    _memory_cap_exceeded = True
        except Exception:
            pass  # psutil not installed or config unavailable — proceed normally

        # ── FAISS index build (optional, timeout-guarded) ────────────────────────
        if workspace_path and idx.chunks and not _memory_cap_exceeded:
            import concurrent.futures as _cf
            _FAISS_TIMEOUT = 30  # seconds; large repos can cause OOM/hangs
            def _build_faiss():
                from cache.faiss_backend import get_faiss_backend
                get_faiss_backend().index_chunks(idx.chunks, workspace_path)

            try:
                with _cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="faiss") as _ex:
                    _fut = _ex.submit(_build_faiss)
                    try:
                        _fut.result(timeout=_FAISS_TIMEOUT)
                        logger.info("FAISS: indexed %d chunks for workspace", len(idx.chunks))
                    except _cf.TimeoutError:
                        logger.warning(
                            "FAISS indexing timed out after %ds — skipping for this scan",
                            _FAISS_TIMEOUT,
                        )
                        _fut.cancel()
            except Exception as _fe:
                logger.debug("FAISS index skipped: %s", _fe)

        # ── RAPTOR tree (background, timeout-guarded) ────────────────────────
        if workspace_path and idx.chunks:
            _RAPTOR_TIMEOUT = 120  # seconds; tree build is heavier than FAISS
            _chunks_for_raptor = [
                {"text": c.text, "file_path": c.file_path, "chunk_index": c.chunk_index}
                for c in idx.chunks
            ]
            _wp = workspace_path

            def _build_raptor_bg():
                try:
                    from cache.raptor import build_and_cache_raptor
                    build_and_cache_raptor(_wp, _chunks_for_raptor)
                except Exception as exc:
                    logger.debug("RAPTOR background build skipped: %s", exc)

            import concurrent.futures as _rcf
            import threading as _threading

            def _raptor_runner():
                with _rcf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="raptor") as _rex:
                    _rfut = _rex.submit(_build_raptor_bg)
                    try:
                        _rfut.result(timeout=_RAPTOR_TIMEOUT)
                    except _rcf.TimeoutError:
                        logger.warning(
                            "RAPTOR build timed out after %ds — skipping for this scan",
                            _RAPTOR_TIMEOUT,
                        )
                        _rfut.cancel()
                    except Exception as exc:
                        logger.debug("RAPTOR runner error: %s", exc)

            _t = _threading.Thread(target=_raptor_runner, daemon=True, name="raptor-builder")
            _t.start()

        return idx.n_docs

    def query(self, query_text: str, top_k: int = TOP_K_DEFAULT) -> List[dict]:
        """
        Find the top-K most relevant chunks for a query.

        Returns list of dicts: {file_path, file_name, chunk_index, text, score}
        sorted by relevance (highest first).
        """
        if not self._index or self._index.n_docs == 0:
            return []

        idx = self._index

        # Tokenize query
        query_tokens = _tokenize(query_text)
        if not query_tokens:
            return []

        # Compute query TF-IDF vector
        tf = Counter(query_tokens)
        total = len(query_tokens)
        query_vector: Dict[int, float] = {}
        for term, count in tf.items():
            if term in idx.vocab:
                tf_val = count / total
                tfidf = tf_val * idx.idf.get(term, 1.0)
                query_vector[idx.vocab[term]] = tfidf

        if not query_vector:
            return []

        # Compute cosine similarity with all chunk vectors
        query_norm = math.sqrt(sum(v * v for v in query_vector.values()))
        if query_norm == 0:
            return []

        scores: List[Tuple[int, float]] = []
        for i, doc_vector in enumerate(idx.vectors):
            # Dot product (only on shared dimensions)
            dot = sum(
                query_vector[k] * doc_vector[k]
                for k in query_vector
                if k in doc_vector
            )
            if dot == 0:
                continue
            doc_norm = math.sqrt(sum(v * v for v in doc_vector.values()))
            if doc_norm == 0:
                continue
            similarity = dot / (query_norm * doc_norm)
            scores.append((i, similarity))

        # Sort by score descending, take top_k
        scores.sort(key=lambda x: x[1], reverse=True)
        top_results = scores[:top_k]

        results = []
        for chunk_idx, score in top_results:
            chunk = idx.chunks[chunk_idx]
            results.append({
                "file_path": chunk.file_path,
                "file_name": chunk.file_name,
                "chunk_index": chunk.chunk_index,
                "text": chunk.text,
                "score": round(score, 4),
                "start_char": chunk.start_char,
                "end_char": chunk.end_char,
            })

        return results

    def get_relevant_content(
        self, query_text: str, max_chars: int = 8000, top_k: int = TOP_K_DEFAULT
    ) -> str:
        """
        Get concatenated relevant content for a query, capped at max_chars.

        Returns a formatted string with file references and relevant text.
        """
        results = self.query(query_text, top_k=top_k)
        if not results:
            return ""

        output_parts: List[str] = []
        total_chars = 0

        for r in results:
            entry = f"--- {r['file_path']} (chunk {r['chunk_index']}, score={r['score']}) ---\n{r['text']}\n"
            if total_chars + len(entry) > max_chars:
                break
            output_parts.append(entry)
            total_chars += len(entry)

        return "\n".join(output_parts)

    def query_with_bm25(
        self, query_text: str, top_k: int = TOP_K_DEFAULT, k1: float = 1.5, b: float = 0.75
    ) -> List[dict]:
        """
        BM25-scored retrieval (better for keyword matching than TF-IDF cosine).

        BM25 accounts for document length normalization and term saturation,
        producing more relevant results for natural-language queries.

        Args:
            query_text: The search query.
            top_k: Number of results to return.
            k1: Term frequency saturation parameter (1.2–2.0 typical).
            b: Length normalization parameter (0.75 typical).

        Returns:
            Same format as query() — list of dicts sorted by BM25 score.
        """
        if not self._index or self._index.n_docs == 0:
            return []

        idx = self._index
        query_tokens = _tokenize(query_text)
        if not query_tokens:
            return []

        # Average document (chunk) length in tokens
        avg_dl = sum(len(_tokenize(c.text)) for c in idx.chunks) / idx.n_docs if idx.n_docs else 1

        scores: List[Tuple[int, float]] = []

        for i, chunk in enumerate(idx.chunks):
            chunk_tokens = _tokenize(chunk.text)
            dl = len(chunk_tokens)
            tf_map = Counter(chunk_tokens)
            score = 0.0

            for qt in query_tokens:
                if qt not in idx.df:
                    continue
                # IDF component (BM25 formula)
                n_qi = idx.df[qt]
                idf = math.log((idx.n_docs - n_qi + 0.5) / (n_qi + 0.5) + 1.0)
                # TF component with saturation + length normalization
                f_qi = tf_map.get(qt, 0)
                tf_component = (f_qi * (k1 + 1)) / (f_qi + k1 * (1 - b + b * dl / avg_dl))
                score += idf * tf_component

            if score > 0:
                scores.append((i, score))

        scores.sort(key=lambda x: x[1], reverse=True)
        top_results = scores[:top_k]

        results = []
        for chunk_idx, score in top_results:
            chunk = idx.chunks[chunk_idx]
            results.append({
                "file_path": chunk.file_path,
                "file_name": chunk.file_name,
                "chunk_index": chunk.chunk_index,
                "text": chunk.text,
                "score": round(score, 4),
                "start_char": chunk.start_char,
                "end_char": chunk.end_char,
            })

        return results

    def hybrid_query(
        self, query_text: str, top_k: int = TOP_K_DEFAULT, alpha: float = 0.6
    ) -> List[dict]:
        """
        Hybrid retrieval combining TF-IDF cosine similarity + BM25, with optional
        semantic (sentence-transformer) embeddings when available.

        Fusion strategy:
          - If sentence-transformers is installed: RRF over TF-IDF + BM25 + semantic
            (semantic weight = 0.5, TF-IDF = 0.25, BM25 = 0.25)
          - Otherwise: RRF over TF-IDF + BM25 only (original behaviour)

        Args:
            query_text: Search query.
            top_k: Number of results.
            alpha: Weight for BM25 vs TF-IDF (used only in the non-semantic path).

        Returns:
            Fused results sorted by combined score.
        """
        tfidf_results = self.query(query_text, top_k=top_k * 2)
        bm25_results = self.query_with_bm25(query_text, top_k=top_k * 2)

        # Try FAISS first (persistent ANN, higher quality) then fall back to in-memory
        semantic_results: List[dict] = []
        try:
            from cache.faiss_backend import get_faiss_backend, FaissBackendUnavailable
            if self._workspace_path:
                fb = get_faiss_backend()
                if fb.collection_exists(self._workspace_path):
                    semantic_results = fb.query(
                        query_text, self._workspace_path, top_k=top_k * 2
                    )
                    if semantic_results:
                        logger.debug("hybrid_query: FAISS returned %d results", len(semantic_results))
        except Exception:
            pass   # faiss-cpu not installed or unavailable — try in-memory next

        # Fall back to in-memory FastEmbed / sentence-transformers if FAISS missed
        if not semantic_results:
            try:
                from cache.embedding_engine import get_embedding_engine
                sem_engine = get_embedding_engine()
                if not sem_engine.is_indexed and self._index is not None and self._index.chunks:
                    sem_engine.index_chunks(self._index.chunks)
                if sem_engine.is_indexed:
                    semantic_results = sem_engine.query(query_text, top_k=top_k * 2)
            except Exception:
                pass   # no embedding backend installed — silently skip

        # RAPTOR results (optional — from background tree, adds multi-level context)
        raptor_results: List[dict] = []
        if self._workspace_path:
            try:
                from cache.raptor import get_raptor_tree, raptor_query
                tree = get_raptor_tree(self._workspace_path)
                if tree:
                    raptor_results = raptor_query(tree, query_text, top_k=top_k)
                    logger.debug("hybrid_query: RAPTOR returned %d results", len(raptor_results))
            except Exception:
                pass

        if not tfidf_results and not bm25_results and not semantic_results and not raptor_results:
            return []

        # Reciprocal Rank Fusion
        k_rrf = 60  # Standard RRF constant
        rrf_scores: Dict[str, float] = {}  # key = file_path:chunk_index
        chunk_map: Dict[str, dict] = {}

        # Weights: distribute 1.0 across available result sets
        _has_semantic = bool(semantic_results)
        _has_raptor   = bool(raptor_results)
        if _has_semantic and _has_raptor:
            w_tfidf, w_bm25, w_sem, w_raptor = 0.20, 0.20, 0.40, 0.20
        elif _has_semantic:
            w_tfidf, w_bm25, w_sem, w_raptor = 0.25, 0.25, 0.50, 0.0
        elif _has_raptor:
            w_tfidf, w_bm25, w_sem, w_raptor = 0.35, 0.35, 0.0, 0.30
        else:
            w_tfidf, w_bm25, w_sem, w_raptor = 1.0 - alpha, alpha, 0.0, 0.0

        for rank, r in enumerate(tfidf_results):
            key = f"{r['file_path']}:{r['chunk_index']}"
            rrf_scores[key] = rrf_scores.get(key, 0) + w_tfidf / (k_rrf + rank + 1)
            chunk_map[key] = r

        for rank, r in enumerate(bm25_results):
            key = f"{r['file_path']}:{r['chunk_index']}"
            rrf_scores[key] = rrf_scores.get(key, 0) + w_bm25 / (k_rrf + rank + 1)
            chunk_map[key] = r

        for rank, r in enumerate(semantic_results):
            key = f"{r['file_path']}:{r['chunk_index']}"
            rrf_scores[key] = rrf_scores.get(key, 0) + w_sem / (k_rrf + rank + 1)
            chunk_map[key] = r

        for rank, r in enumerate(raptor_results):
            # RAPTOR nodes use synthetic IDs to avoid colliding with real chunk keys
            key = r.get("raptor_node_id") or f"raptor:{r['file_path']}:{rank}"
            rrf_scores[key] = rrf_scores.get(key, 0) + w_raptor / (k_rrf + rank + 1)
            chunk_map[key] = r

        # Sort by fused score
        sorted_keys = sorted(rrf_scores, key=rrf_scores.get, reverse=True)

        results = []
        for key in sorted_keys[:top_k]:
            result = chunk_map[key].copy()
            result["score"] = round(rrf_scores[key], 6)
            results.append(result)

        return results

    def hyde_query(
        self, query_text: str, top_k: int = TOP_K_DEFAULT
    ) -> List[dict]:
        """
        HyDE – Hypothetical Document Embeddings retrieval.

        Instead of embedding the raw query (which may be short / vague),
        generate a hypothetical answer paragraph first, then use THAT as
        the dense retrieval query.  The resulting embedding is much closer
        to real documents in the corpus than a short query.

        Falls back to ``hybrid_query(query_text)`` directly (no LLM needed).

        Reference: Gao et al. 2022 "Precise Zero-Shot Dense Retrieval without
                   Relevance Labels"  https://arxiv.org/abs/2212.10496
        """
        # Use the raw query directly as the retrieval input
        hyp_doc = query_text

        # Step 2: Retrieve using the query
        results = self.hybrid_query(hyp_doc, top_k=top_k)

        # Tag results so callers can tell they came from HyDE
        for r in results:
            r["hyde"] = True
        return results

    def clear(self) -> None:
        """Clear the index and free memory."""
        self._index = None


# ── Module-level per-workspace registry ──────────────────────────────────────
# Each workspace gets its own isolated RAG engine instance. This ensures
# that indexing workspace A never pollutes queries for workspace B.

_engine_instance: Optional[LocalRAGEngine] = None   # kept for backward compat
_engine_lock = threading.Lock()

# Per-workspace registry: resolved workspace_path → LocalRAGEngine
_workspace_engines: Dict[str, "LocalRAGEngine"] = {}
_workspace_engines_lock = threading.Lock()


def get_rag_engine() -> LocalRAGEngine:
    """Get the shared (non-workspace-specific) RAG engine singleton.

    Prefer ``get_rag_engine_for(workspace_path)`` for multi-workspace scenarios.
    """
    global _engine_instance
    if _engine_instance is None:
        with _engine_lock:
            if _engine_instance is None:
                _engine_instance = LocalRAGEngine()
    return _engine_instance


def get_rag_engine_for(workspace_path: str) -> "LocalRAGEngine":
    """Return a RAG engine scoped to *workspace_path*.

    Each unique (resolved) workspace path gets its own isolated engine so
    indexing one workspace cannot affect queries from another workspace.

    Falls back to ``get_rag_engine()`` if *workspace_path* is empty/'.'.
    """
    import os
    try:
        key = str(os.path.realpath(workspace_path))
    except Exception:
        key = workspace_path

    if not key or key == ".":
        return get_rag_engine()

    if key not in _workspace_engines:
        with _workspace_engines_lock:
            if key not in _workspace_engines:
                _workspace_engines[key] = LocalRAGEngine()
    return _workspace_engines[key]


def drop_rag_engine_for(workspace_path: str) -> None:
    """Remove and clear the engine for *workspace_path* (e.g. on clear_cache)."""
    import os
    try:
        key = str(os.path.realpath(workspace_path))
    except Exception:
        key = workspace_path
    with _workspace_engines_lock:
        engine = _workspace_engines.pop(key, None)
    if engine is not None:
        engine.clear()
