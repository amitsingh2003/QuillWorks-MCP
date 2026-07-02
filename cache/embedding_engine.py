"""
cache/embedding_engine.py – Optional semantic embedding backend for RAG.

Backend priority (auto-detected, first available wins):
  1. FastEmbed  (fastembed>=0.3.0)      – ONNX-based, 5x lighter than ST, no CUDA
  2. sentence-transformers (>=2.2.0)    – fallback if FastEmbed not installed
  3. TF-IDF (always available)          – final fallback via EmbeddingBackendUnavailable

Embedding Cache:
  Uses LanceDB (Arrow/Lance format) for persistent embedding storage.
  Falls back to per-file pickle cache if LanceDB is unavailable.

Install (optional, pick one):
    pip install fastembed>=0.3.0                  # recommended
    pip install sentence-transformers>=2.2.0      # alternative

Usage:
    from cache.embedding_engine import get_embedding_engine, EmbeddingBackendUnavailable

    try:
        engine = get_embedding_engine()
        engine.index_chunks(chunks)
        results = engine.query("JWT auth", top_k=10)
    except EmbeddingBackendUnavailable:
        # Fall back to TF-IDF
        ...
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from pathlib import Path
from typing import List, Optional

from cache.rag_engine import Chunk

# SHA-256 hex digest is exactly 64 lowercase hex characters.
# Used to validate cache keys before interpolating into LanceDB SQL expressions.
_CACHE_KEY_RE = re.compile(r'^[0-9a-f]{64}$')

logger = logging.getLogger(__name__)

# ── Embedding disk cache (LanceDB with pickle fallback) ───────────────────────
_EMBED_CACHE_DIR = Path.home() / ".ms-word-mcp" / ".cache" / "embeddings"
_EMBED_CACHE_LOCK = threading.Lock()

# LanceDB state (lazy-initialized)
_lance_db = None
_lance_table = None
_lance_available: Optional[bool] = None


def _get_lance_table():
    """Lazy-initialize LanceDB connection and table."""
    global _lance_db, _lance_table, _lance_available

    if _lance_available is False:
        return None

    if _lance_table is not None:
        return _lance_table

    try:
        import lancedb
        import pyarrow as pa

        db_path = str(Path.home() / ".ms-word-mcp" / ".cache" / "lance_embeddings")
        _lance_db = lancedb.connect(db_path)

        # Check if table exists
        if "embeddings" in _lance_db.table_names():
            _lance_table = _lance_db.open_table("embeddings")
        else:
            # Create table with initial schema
            schema = pa.schema([
                pa.field("key", pa.string()),
                pa.field("vector", pa.list_(pa.float32())),
            ])
            _lance_table = _lance_db.create_table("embeddings", schema=schema)

        _lance_available = True
        logger.debug("LanceDB embedding cache initialized at %s", db_path)
        return _lance_table
    except Exception as exc:
        _lance_available = False
        logger.debug("LanceDB unavailable, falling back to pickle cache: %s", exc)
        return None


def _cache_key(text: str, backend: str) -> str:
    """Stable cache key: sha256 of (backend + truncated text)."""
    payload = f"{backend}:{text[:512]}"
    return hashlib.sha256(payload.encode()).hexdigest()


def _load_cached_embedding(key: str) -> Optional[List[float]]:
    """Return cached vector or None if not cached."""
    # Try LanceDB first
    table = _get_lance_table()
    if table is not None:
        try:
            # Validate key is a SHA-256 hex digest before interpolating into SQL.
            # _cache_key() always produces a 64-char hex string; reject anything else
            # to prevent SQL injection if this function is ever called with
            # attacker-controlled input in the future.
            if not _CACHE_KEY_RE.fullmatch(key):
                logger.warning("Embedding cache: skipping lookup — invalid key format")
            else:
                results = table.search().where(f"key = '{key}'", prefilter=True).limit(1).to_list()
                if results:
                    return results[0]["vector"]
        except Exception:
            pass

    # Fallback: legacy pickle files
    import pickle
    path = _EMBED_CACHE_DIR / key[:2] / f"{key}.pkl"
    try:
        if path.exists():
            raw = path.read_bytes()
            return pickle.loads(raw)  # nosec B301 — only our own vectors
    except Exception:
        pass
    return None


def _save_cached_embedding(key: str, vector: List[float]) -> None:
    """Persist a vector to LanceDB (best-effort, never raises)."""
    # Try LanceDB first
    table = _get_lance_table()
    if table is not None:
        try:
            with _EMBED_CACHE_LOCK:
                table.add([{"key": key, "vector": vector}])
            return
        except Exception as exc:
            logger.debug("LanceDB write failed, falling back to pickle: %s", exc)

    # Fallback: pickle files
    import pickle
    try:
        path = _EMBED_CACHE_DIR / key[:2] / f"{key}.pkl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with _EMBED_CACHE_LOCK:
            path.write_bytes(pickle.dumps(vector, protocol=pickle.HIGHEST_PROTOCOL))
    except Exception as exc:
        logger.debug("Embedding cache write skipped: %s", exc)


# ── Exception ─────────────────────────────────────────────────────────────────

class EmbeddingBackendUnavailable(RuntimeError):
    """Raised when neither fastembed nor sentence-transformers is installed."""


# ── Embedding index ───────────────────────────────────────────────────────────

_FASTEMBED_MODEL      = "BAAI/bge-small-en-v1.5"    # 33 MB — default, best quality/size ratio
_FASTEMBED_MODEL_M3   = "BAAI/bge-m3"               # 570 MB — opt-in via EMBEDDING_MODEL=bge-m3
_ST_MODEL             = "all-MiniLM-L6-v2"           # fallback sentence-transformers model
_BATCH_SIZE      = 64
_MAX_CHUNK_CHARS = 512


def _truncate(text: str) -> str:
    return text[:_MAX_CHUNK_CHARS] if len(text) > _MAX_CHUNK_CHARS else text


# ── Backend probing ───────────────────────────────────────────────────────────

def _probe_backend() -> str:
    """Return 'fastembed_m3', 'fastembed', 'sentence_transformers', or 'none'.

    Priority:
      1. fastembed + BGE-M3   — if EMBEDDING_MODEL=bge-m3 env var is set
      2. fastembed + bge-small — default recommended path
      3. sentence-transformers — fallback
      4. none                  — TF-IDF only
    """
    import os
    want_m3 = os.environ.get("EMBEDDING_MODEL", "").lower() in ("bge-m3", "bge_m3", "m3")
    try:
        import fastembed  # noqa: F401
        return "fastembed_m3" if want_m3 else "fastembed"
    except ImportError:
        pass
    try:
        import sentence_transformers  # noqa: F401
        return "sentence_transformers"
    except ImportError:
        pass
    return "none"


class SemanticEmbeddingEngine:
    """
    Dense-vector RAG engine with automatic backend selection.

    Tries FastEmbed first (lighter, ONNX-based), falls back to
    sentence-transformers, raises EmbeddingBackendUnavailable if neither
    is installed.

    Thread-safe. Lazy-loads the model on first index_chunks() call.
    """

    def __init__(self) -> None:
        self._backend: Optional[str] = None   # resolved on first _load_model()
        self._model = None                     # fastembed.TextEmbedding or SentenceTransformer
        self._chunks: List[Chunk] = []
        self._embeddings = None                # numpy array shape (N, D)
        self._lock = threading.Lock()
        self._indexed = False

    # ── Private helpers ───────────────────────────────────────────────────────

    def _load_model(self) -> None:
        """Lazy-load the best available embedding model."""
        if self._model is not None:
            return

        backend = _probe_backend()
        if backend == "none":
            raise EmbeddingBackendUnavailable(
                "No embedding backend found. Install one:\n"
                "  pip install fastembed>=0.3.0          # recommended\n"
                "  pip install sentence-transformers>=2.2.0  # alternative"
            )

        if backend in ("fastembed", "fastembed_m3"):
            from fastembed import TextEmbedding
            model_name = _FASTEMBED_MODEL_M3 if backend == "fastembed_m3" else _FASTEMBED_MODEL
            logger.info("Loading FastEmbed model: %s …", model_name)
            self._model = TextEmbedding(model_name=model_name)
            self._backend = backend
            logger.info("FastEmbed model ready (ONNX backend, model=%s)", model_name)
        else:
            from sentence_transformers import SentenceTransformer
            logger.info("Loading sentence-transformers model: %s …", _ST_MODEL)
            self._model = SentenceTransformer(_ST_MODEL)
            self._backend = "sentence_transformers"
            logger.info("sentence-transformers model ready")

    def _encode(self, texts: List[str]):
        """Encode texts → numpy float32 array shape (N, D), L2-normalised."""
        import numpy as np

        if self._backend in ("fastembed", "fastembed_m3"):
            # FastEmbed returns a generator of numpy arrays
            embeddings = list(self._model.embed(texts, batch_size=_BATCH_SIZE))
            arr = np.vstack(embeddings).astype(np.float32)
            # FastEmbed already normalises; verify just in case
            norms = np.linalg.norm(arr, axis=1, keepdims=True)
            norms = np.where(norms == 0, 1.0, norms)
            return arr / norms
        else:
            # sentence-transformers path
            batches = []
            for i in range(0, len(texts), _BATCH_SIZE):
                batch = texts[i : i + _BATCH_SIZE]
                enc = self._model.encode(
                    batch,
                    batch_size=len(batch),
                    show_progress_bar=False,
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                )
                batches.append(enc)
            return np.vstack(batches).astype(np.float32) if len(batches) > 1 else batches[0]

    # ── Public API ────────────────────────────────────────────────────────────

    @property
    def is_indexed(self) -> bool:
        return self._indexed and self._embeddings is not None

    @property
    def chunk_count(self) -> int:
        return len(self._chunks)

    @property
    def backend_name(self) -> str:
        """Return the active backend name, or 'unloaded'."""
        return self._backend or "unloaded"

    def index_chunks(self, chunks: List[Chunk]) -> int:
        """
        Build a dense embedding index from a list of Chunk objects.

        Args:
            chunks: List of Chunk objects (from cache.rag_engine).

        Returns:
            Number of chunks indexed.

        Raises:
            EmbeddingBackendUnavailable: if neither backend is installed.
        """
        if not chunks:
            return 0

        with self._lock:
            self._load_model()
            texts = [_truncate(c.text) for c in chunks]
            logger.info(
                "Encoding %d chunks via %s…", len(texts), self._backend
            )
            self._embeddings = self._encode(texts)
            self._chunks = chunks
            self._indexed = True
            logger.info(
                "Semantic index built: %d chunks × %d dims (backend=%s)",
                len(chunks), self._embeddings.shape[1], self._backend,
            )
        return len(chunks)

    def embed(self, text: str) -> List[float]:
        """
        Encode a single text string to a normalised float vector.

        Results are persisted to a disk cache keyed by sha256(text) so
        unchanged content is never re-embedded across server restarts.

        Args:
            text: The text to encode (truncated to 512 chars automatically).

        Returns:
            List[float] — L2-normalised embedding vector.

        Raises:
            EmbeddingBackendUnavailable: if neither backend is installed.
        """
        with self._lock:
            self._load_model()

        key = _cache_key(text, self._backend or "")
        cached = _load_cached_embedding(key)
        if cached is not None:
            logger.debug("Embedding cache HIT (key=%s…)", key[:8])
            return cached

        arr = self._encode([_truncate(text[:512])])   # shape (1, D)
        vec = arr[0].tolist()
        _save_cached_embedding(key, vec)
        return vec

    def query(self, query_text: str, top_k: int = 15) -> List[dict]:
        """
        Retrieve the top-K most semantically relevant chunks.

        Args:
            query_text: Natural-language query.
            top_k: Number of results to return.

        Returns:
            List of dicts: {file_path, file_name, chunk_index, text, score}
            sorted by cosine similarity (highest first).

        Raises:
            EmbeddingBackendUnavailable: if neither backend is installed.
        """
        if not self.is_indexed:
            return []

        with self._lock:
            self._load_model()
            import numpy as np

            q_emb = self._encode([_truncate(query_text)])   # shape (1, D)
            # Cosine similarity: embeddings are L2-normalised → dot product = cosine
            scores = (self._embeddings @ q_emb.T).flatten()  # shape (N,)
            top_indices = np.argsort(scores)[::-1][:top_k]

        results = []
        for idx in top_indices:
            chunk = self._chunks[idx]
            score = float(scores[idx])
            if score <= 0:
                continue
            results.append({
                "file_path":   chunk.file_path,
                "file_name":   chunk.file_name,
                "chunk_index": chunk.chunk_index,
                "text":        chunk.text,
                "score":       round(score, 4),
                "start_char":  chunk.start_char,
                "end_char":    chunk.end_char,
            })

        return results

    def invalidate(self) -> None:
        """Clear the embedding index (forces re-encode on next index_chunks)."""
        with self._lock:
            self._chunks = []
            self._embeddings = None
            self._indexed = False
        logger.info("Semantic embedding index invalidated")


# ── Module-level singleton ────────────────────────────────────────────────────

_engine_instance: Optional[SemanticEmbeddingEngine] = None
_engine_lock = threading.Lock()


def get_embedding_engine() -> SemanticEmbeddingEngine:
    """
    Return the global SemanticEmbeddingEngine singleton.

    Backend is auto-selected: FastEmbed > sentence-transformers.
    Raises EmbeddingBackendUnavailable if neither is installed.
    """
    global _engine_instance
    if _engine_instance is None:
        with _engine_lock:
            if _engine_instance is None:
                if _probe_backend() == "none":
                    raise EmbeddingBackendUnavailable(
                        "No embedding backend found. Install one:\n"
                        "  pip install fastembed>=0.3.0          # recommended\n"
                        "  pip install sentence-transformers>=2.2.0  # alternative"
                    )
                _engine_instance = SemanticEmbeddingEngine()
    return _engine_instance


def is_semantic_search_available() -> bool:
    """Return True if FastEmbed or sentence-transformers is installed."""
    return _probe_backend() != "none"
