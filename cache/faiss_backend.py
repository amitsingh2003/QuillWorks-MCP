"""
cache/faiss_backend.py – FAISS-based ANN vector store backend for RAG.

Replaces Qdrant with a local FAISS index for approximate nearest-neighbor
search. Provides persistent vector search as a drop-in complement to the
in-memory TF-IDF engine.

Advantages over Qdrant:
  - No external server or complex dependency (just faiss-cpu)
  - Faster retrieval for typical MCP workloads (< 10k chunks)
  - Disk persistence via faiss.write_index / read_index
  - Same FastEmbed embeddings as before

Install:
    pip install faiss-cpu>=1.7.0 fastembed>=0.3.0

Usage:
    from cache.faiss_backend import get_faiss_backend, FaissBackendUnavailable

    try:
        backend = get_faiss_backend()
        backend.index_chunks(chunks, workspace_path)
        results = backend.query("JWT authentication", workspace_path, top_k=10)
    except FaissBackendUnavailable:
        pass  # fall back to brute-force numpy search
"""

from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path
from typing import Dict, List, Optional

from cache.rag_engine import Chunk

logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────

_FAISS_DATA_DIR = Path.home() / ".ms-word-mcp" / ".cache" / "faiss"
_EMBED_MODEL = "BAAI/bge-small-en-v1.5"    # same as embedding_engine.py
_VECTOR_SIZE = 384                           # bge-small-en-v1.5 output dim


# ── Exception ─────────────────────────────────────────────────────────────────

class FaissBackendUnavailable(RuntimeError):
    """Raised when faiss-cpu is not installed."""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _workspace_index_path(workspace_path: str) -> Path:
    """Derive a stable index filename from the workspace path."""
    digest = hashlib.md5(workspace_path.encode()).hexdigest()[:12]
    safe = Path(workspace_path).name.replace(" ", "_").replace("\\", "_")[:20]
    return _FAISS_DATA_DIR / f"{safe}_{digest}"


# ── Backend ───────────────────────────────────────────────────────────────────

class FaissVectorBackend:
    """
    Persistent FAISS vector store for RAG chunks.

    Embeddings are generated via FastEmbed and stored in a FAISS IndexFlatIP
    (inner-product on L2-normalized vectors = cosine similarity).
    Each workspace gets its own index directory with:
      - index.faiss       — the FAISS index file
      - metadata.pkl      — chunk metadata (file_path, text, etc.)

    Thread-safe singleton.
    """

    def __init__(self) -> None:
        self._embedder = None
        self._lock = threading.Lock()
        # Per-workspace: {workspace_path: {"index": faiss.Index, "metadata": [...]}}
        self._indices: Dict[str, dict] = {}

    # ── Setup ─────────────────────────────────────────────────────────────────

    def _ensure_embedder(self) -> None:
        """Lazy-init FastEmbed TextEmbedding model."""
        if self._embedder is not None:
            return
        try:
            from fastembed import TextEmbedding
            self._embedder = TextEmbedding(model_name=_EMBED_MODEL)
            logger.info("FAISS: FastEmbed embedder ready (%s)", _EMBED_MODEL)
        except ImportError:
            raise FaissBackendUnavailable(
                "fastembed not installed (needed by FAISS backend). "
                "Run: pip install fastembed>=0.3.0"
            )

    def _load_index(self, workspace_path: str) -> Optional[dict]:
        """Load a persisted FAISS index + metadata from disk."""
        if workspace_path in self._indices:
            return self._indices[workspace_path]

        import pickle
        try:
            import faiss
        except ImportError:
            raise FaissBackendUnavailable("faiss-cpu not installed. Run: pip install faiss-cpu")

        idx_dir = _workspace_index_path(workspace_path)
        index_file = idx_dir / "index.faiss"
        meta_file = idx_dir / "metadata.pkl"

        if not index_file.exists() or not meta_file.exists():
            return None

        try:
            index = faiss.read_index(str(index_file))
            metadata = pickle.loads(meta_file.read_bytes())  # nosec B301
            entry = {"index": index, "metadata": metadata}
            self._indices[workspace_path] = entry
            logger.debug("FAISS: loaded index for '%s' (%d vectors)", workspace_path, index.ntotal)
            return entry
        except Exception as exc:
            logger.warning("FAISS: failed to load index: %s", exc)
            return None

    def _save_index(self, workspace_path: str, entry: dict) -> None:
        """Persist FAISS index + metadata to disk."""
        import pickle
        try:
            import faiss
        except ImportError:
            return

        idx_dir = _workspace_index_path(workspace_path)
        idx_dir.mkdir(parents=True, exist_ok=True)

        faiss.write_index(entry["index"], str(idx_dir / "index.faiss"))
        (idx_dir / "metadata.pkl").write_bytes(
            pickle.dumps(entry["metadata"], protocol=pickle.HIGHEST_PROTOCOL)
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def index_chunks(self, chunks: List[Chunk], workspace_path: str) -> int:
        """
        Build and persist a FAISS index from chunks for this workspace.

        Replaces any existing index for the workspace.
        Returns the number of chunks indexed.
        """
        if not chunks:
            return 0

        try:
            import faiss
            import numpy as np
        except ImportError:
            raise FaissBackendUnavailable("faiss-cpu not installed. Run: pip install faiss-cpu")

        with self._lock:
            self._ensure_embedder()

            texts = [c.text[:512] for c in chunks]
            embeddings = list(self._embedder.embed(texts, batch_size=64))
            vectors = np.vstack(embeddings).astype(np.float32)

            # L2-normalize for cosine similarity via inner product
            faiss.normalize_L2(vectors)

            # Build IndexFlatIP (exact inner product — fast for < 50k vectors)
            index = faiss.IndexFlatIP(_VECTOR_SIZE)
            index.add(vectors)

            # Store metadata for result reconstruction
            metadata = []
            for chunk in chunks:
                metadata.append({
                    "file_path":   chunk.file_path,
                    "file_name":   chunk.file_name,
                    "chunk_index": chunk.chunk_index,
                    "text":        chunk.text,
                    "start_char":  chunk.start_char,
                    "end_char":    chunk.end_char,
                })

            entry = {"index": index, "metadata": metadata}
            self._indices[workspace_path] = entry
            self._save_index(workspace_path, entry)

            logger.info(
                "FAISS: indexed %d chunks for workspace '%s'",
                len(chunks), Path(workspace_path).name,
            )
            return len(chunks)

    def query(
        self,
        query_text: str,
        workspace_path: str,
        top_k: int = 15,
        score_threshold: float = 0.3,
    ) -> List[dict]:
        """
        ANN search over FAISS index for this workspace.

        Returns list of dicts: {file_path, file_name, chunk_index, text, score}
        """
        try:
            import faiss  # noqa: F401
            import numpy as np
        except ImportError:
            raise FaissBackendUnavailable("faiss-cpu not installed")

        with self._lock:
            self._ensure_embedder()

            entry = self._load_index(workspace_path)
            if entry is None:
                return []

            index = entry["index"]
            metadata = entry["metadata"]

            # Embed query
            q_vec = np.array(list(self._embedder.embed([query_text[:512]]))).astype(np.float32)
            faiss.normalize_L2(q_vec)

            # Search
            k = min(top_k, index.ntotal)
            if k == 0:
                return []

            scores, indices = index.search(q_vec, k)

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or score < score_threshold:
                continue
            meta = metadata[idx]
            results.append({
                "file_path":   meta["file_path"],
                "file_name":   meta["file_name"],
                "chunk_index": meta["chunk_index"],
                "text":        meta["text"],
                "score":       round(float(score), 4),
                "start_char":  meta["start_char"],
                "end_char":    meta["end_char"],
            })
        return results

    def collection_exists(self, workspace_path: str) -> bool:
        """Return True if a FAISS index exists for this workspace."""
        if workspace_path in self._indices:
            return True
        idx_dir = _workspace_index_path(workspace_path)
        return (idx_dir / "index.faiss").exists()

    def drop_collection(self, workspace_path: str) -> bool:
        """Delete the FAISS index for this workspace."""
        import shutil
        try:
            self._indices.pop(workspace_path, None)
            idx_dir = _workspace_index_path(workspace_path)
            if idx_dir.exists():
                shutil.rmtree(idx_dir)
            logger.info("FAISS: dropped index for '%s'", workspace_path)
            return True
        except Exception as exc:
            logger.warning("FAISS: failed to drop index: %s", exc)
            return False


# ── Module-level singleton ────────────────────────────────────────────────────

_faiss_instance: Optional[FaissVectorBackend] = None
_faiss_lock = threading.Lock()


def get_faiss_backend() -> FaissVectorBackend:
    """
    Return the global FaissVectorBackend singleton.
    Raises FaissBackendUnavailable if faiss-cpu is not installed.
    """
    global _faiss_instance
    if _faiss_instance is None:
        with _faiss_lock:
            if _faiss_instance is None:
                try:
                    import faiss  # noqa: F401
                except ImportError:
                    raise FaissBackendUnavailable(
                        "faiss-cpu is not installed. "
                        "Run: pip install faiss-cpu>=1.7.0 fastembed>=0.3.0"
                    )
                _faiss_instance = FaissVectorBackend()
    return _faiss_instance


def is_faiss_available() -> bool:
    """Return True if faiss-cpu is installed."""
    try:
        import faiss  # noqa: F401
        return True
    except ImportError:
        return False
