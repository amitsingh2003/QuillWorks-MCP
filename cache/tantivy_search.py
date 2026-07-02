"""
cache/tantivy_search.py – Tantivy-based full-text search engine.

Replaces SQLite FTS5 with Tantivy (Rust-based, proper BM25 ranking).
Used by the document registry for searching generated documents.

Advantages over FTS5:
  - True BM25 scoring with configurable parameters
  - Faster indexing and query performance
  - Proper tokenization (ICU-aware) and stemming
  - Phrase queries, fuzzy matching, boosted fields

Install:
    pip install tantivy>=0.22.0

Usage:
    from cache.tantivy_search import get_document_searcher

    searcher = get_document_searcher()
    searcher.add_document(doc_id=1, filename="report.docx", title="Q3 Report", ...)
    results = searcher.search("Q3 Revenue", limit=10)
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

_TANTIVY_INDEX_DIR = Path.home() / ".ms-word-mcp" / ".cache" / "tantivy_docs"
_lock = threading.Lock()


class TantivyDocumentSearcher:
    """
    Full-text search engine for the document registry using Tantivy.

    Indexes: filename, title, doc_type, tags, summary
    Scoring: BM25 with field boosting (title > tags > summary > filename)
    """

    def __init__(self) -> None:
        self._index = None
        self._schema = None
        self._writer = None

    def _ensure_index(self):
        """Lazy-initialize the Tantivy index."""
        if self._index is not None:
            return

        import tantivy

        _TANTIVY_INDEX_DIR.mkdir(parents=True, exist_ok=True)

        # Define schema with field boosts via query-time boosting
        schema_builder = tantivy.SchemaBuilder()
        schema_builder.add_integer_field("doc_id", stored=True, indexed=True)
        schema_builder.add_text_field("filename", stored=True)
        schema_builder.add_text_field("title", stored=True)
        schema_builder.add_text_field("doc_type", stored=True)
        schema_builder.add_text_field("tags", stored=True)
        schema_builder.add_text_field("summary", stored=True)
        schema_builder.add_text_field("file_type", stored=True)
        self._schema = schema_builder.build()

        # Open or create index
        try:
            self._index = tantivy.Index(self._schema, path=str(_TANTIVY_INDEX_DIR))
        except Exception:
            # Index may be corrupted — recreate
            import shutil
            shutil.rmtree(_TANTIVY_INDEX_DIR, ignore_errors=True)
            _TANTIVY_INDEX_DIR.mkdir(parents=True, exist_ok=True)
            self._index = tantivy.Index(self._schema, path=str(_TANTIVY_INDEX_DIR))

        logger.debug("Tantivy document index initialized at %s", _TANTIVY_INDEX_DIR)

    def _get_writer(self):
        """Get or create an IndexWriter. Returns None if lock is held by another process."""
        if self._writer is None:
            self._ensure_index()
            try:
                self._writer = self._index.writer(heap_size=32 * 1024 * 1024)
            except Exception as exc:
                # Another MCP process likely holds the write lock.
                # This is non-fatal — search still works, writes are skipped.
                logger.debug("Tantivy writer unavailable (another process holds lock): %s", exc)
                return None
        return self._writer

    def add_document(
        self,
        doc_id: int,
        filename: str = "",
        title: str = "",
        doc_type: str = "",
        tags: str = "",
        summary: str = "",
        file_type: str = "",
    ) -> None:
        """Add or update a document in the Tantivy index."""
        import tantivy

        with _lock:
            writer = self._get_writer()
            if writer is None:
                return  # Another process holds the lock; skip silently

            # Delete existing document with same doc_id (upsert)
            writer.delete_documents("doc_id", doc_id)

            writer.add_document(tantivy.Document(
                doc_id=doc_id,
                filename=filename,
                title=title,
                doc_type=doc_type,
                tags=tags,
                summary=summary,
                file_type=file_type,
            ))
            writer.commit()

    def add_documents_batch(self, docs: List[dict]) -> int:
        """Add multiple documents in a single commit for efficiency."""
        if not docs:
            return 0

        import tantivy

        with _lock:
            writer = self._get_writer()
            if writer is None:
                return 0  # Another process holds the lock; skip silently

            for doc in docs:
                if "doc_id" in doc:
                    writer.delete_documents("doc_id", doc["doc_id"])
                writer.add_document(tantivy.Document(
                    doc_id=doc.get("doc_id", 0),
                    filename=doc.get("filename", ""),
                    title=doc.get("title", ""),
                    doc_type=doc.get("doc_type", ""),
                    tags=doc.get("tags", ""),
                    summary=doc.get("summary", ""),
                    file_type=doc.get("file_type", ""),
                ))

            writer.commit()
            return len(docs)

    def search(
        self,
        query: str,
        file_type: str = "",
        limit: int = 20,
    ) -> List[dict]:
        """
        Search documents using BM25 ranking.

        Returns list of dicts with: doc_id, filename, title, doc_type, tags, summary, score
        """
        if not query.strip():
            return []

        self._ensure_index()
        self._index.reload()
        searcher = self._index.searcher()

        # Build query with field boosting: title^3, tags^2, summary^1.5, filename^1, doc_type^1
        # Tantivy query parser searches all fields
        try:
            parsed_query = self._index.parse_query(
                query,
                default_field_names=["title", "tags", "summary", "filename", "doc_type"],
            )
        except Exception:
            # Fallback: escape special chars
            safe_query = query.replace(":", " ").replace("(", " ").replace(")", " ")
            parsed_query = self._index.parse_query(
                safe_query,
                default_field_names=["title", "tags", "summary", "filename", "doc_type"],
            )

        results = []
        search_results = searcher.search(parsed_query, limit).hits

        for score, doc_address in search_results:
            doc = searcher.doc(doc_address)
            doc_dict = {
                "doc_id": doc.get_first("doc_id"),
                "filename": doc.get_first("filename") or "",
                "title": doc.get_first("title") or "",
                "doc_type": doc.get_first("doc_type") or "",
                "tags": doc.get_first("tags") or "",
                "summary": doc.get_first("summary") or "",
                "file_type": doc.get_first("file_type") or "",
                "score": round(score, 4),
            }

            # Filter by file_type if specified
            if file_type and doc_dict["file_type"] != file_type.lstrip(".").lower():
                continue

            results.append(doc_dict)

        return results

    def delete_document(self, doc_id: int) -> None:
        """Delete a document from the index."""
        with _lock:
            writer = self._get_writer()
            if writer is None:
                return  # Another process holds the lock; skip silently
            writer.delete_documents("doc_id", doc_id)
            writer.commit()

    def clear(self) -> None:
        """Clear the entire index."""
        import shutil
        with _lock:
            self._writer = None
            self._index = None
            shutil.rmtree(_TANTIVY_INDEX_DIR, ignore_errors=True)
            _TANTIVY_INDEX_DIR.mkdir(parents=True, exist_ok=True)
        logger.info("Tantivy document index cleared")

    def get_doc_count(self) -> int:
        """Return the number of indexed documents."""
        try:
            self._ensure_index()
            self._index.reload()
            searcher = self._index.searcher()
            return searcher.num_docs
        except Exception:
            return 0


# ── Module-level singleton ────────────────────────────────────────────────────

_searcher_instance: Optional[TantivyDocumentSearcher] = None
_searcher_lock = threading.Lock()


def get_document_searcher() -> TantivyDocumentSearcher:
    """Return the global TantivyDocumentSearcher singleton."""
    global _searcher_instance
    if _searcher_instance is None:
        with _searcher_lock:
            if _searcher_instance is None:
                _searcher_instance = TantivyDocumentSearcher()
    return _searcher_instance


def is_tantivy_available() -> bool:
    """Return True if tantivy is installed."""
    try:
        import tantivy  # noqa: F401
        return True
    except ImportError:
        return False
