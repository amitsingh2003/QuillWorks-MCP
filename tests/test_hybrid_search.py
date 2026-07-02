"""
tests/test_hybrid_search.py – Tests for the enterprise hybrid search engine.

Covers:
  - BM25 tokenization and ranking
  - Reciprocal Rank Fusion merging
  - Content-hash change detection
  - IndexMetadataStore CRUD
  - HybridSearchEngine incremental indexing
  - Config plumbing
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Dict, List

import pytest


# ══════════════════════════════════════════════════════════════════════════════
# BM25 ENGINE TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestBM25Engine:
    """Tests for Okapi BM25 ranking."""

    def _make_engine(self):
        from cache.hybrid_search import BM25Engine
        return BM25Engine()

    def test_empty_index_returns_empty(self):
        engine = self._make_engine()
        assert engine.search("hello") == []

    def test_index_and_search_basic(self):
        engine = self._make_engine()
        docs = [
            {"text": "class AuthMiddleware handles authentication", "file_path": "auth.py", "file_name": "auth.py", "chunk_index": 0, "start_char": 0, "end_char": 42, "symbol_name": "AuthMiddleware"},
            {"text": "class DatabasePool manages connections", "file_path": "db.py", "file_name": "db.py", "chunk_index": 0, "start_char": 0, "end_char": 37, "symbol_name": "DatabasePool"},
            {"text": "function validate_token checks JWT tokens", "file_path": "auth.py", "file_name": "auth.py", "chunk_index": 1, "start_char": 43, "end_char": 84, "symbol_name": "validate_token"},
        ]
        count = engine.index(docs)
        assert count == 3

        results = engine.search("authentication token")
        assert len(results) >= 1
        # Auth-related docs should rank highest
        assert results[0]["file_path"] == "auth.py"

    def test_search_empty_query_returns_empty(self):
        engine = self._make_engine()
        docs = [{"text": "hello world", "file_path": "a.py", "file_name": "a.py", "chunk_index": 0, "start_char": 0, "end_char": 11, "symbol_name": ""}]
        engine.index(docs)
        assert engine.search("") == []

    def test_search_no_match_returns_empty(self):
        engine = self._make_engine()
        docs = [{"text": "hello world python code", "file_path": "a.py", "file_name": "a.py", "chunk_index": 0, "start_char": 0, "end_char": 23, "symbol_name": ""}]
        engine.index(docs)
        # "zzzzz" doesn't appear anywhere
        assert engine.search("zzzzz") == []

    def test_bm25_respects_top_k(self):
        engine = self._make_engine()
        docs = [
            {"text": f"item number {i} with word match", "file_path": f"f{i}.py", "file_name": f"f{i}.py", "chunk_index": 0, "start_char": 0, "end_char": 30, "symbol_name": ""}
            for i in range(20)
        ]
        engine.index(docs)
        results = engine.search("match", top_k=5)
        assert len(results) == 5


# ══════════════════════════════════════════════════════════════════════════════
# TOKENIZER TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestBM25Tokenizer:
    """Tests for BM25 tokenization including camelCase splitting."""

    def test_camel_case_split(self):
        from cache.hybrid_search import _bm25_tokenize
        tokens = _bm25_tokenize("AuthMiddleware")
        assert "auth" in tokens
        assert "middleware" in tokens

    def test_snake_case_split(self):
        from cache.hybrid_search import _bm25_tokenize
        tokens = _bm25_tokenize("validate_token")
        assert "validate" in tokens
        assert "token" in tokens

    def test_stop_words_removed(self):
        from cache.hybrid_search import _bm25_tokenize
        tokens = _bm25_tokenize("the function is called for you")
        assert "the" not in tokens
        assert "is" not in tokens
        assert "for" not in tokens
        assert "function" in tokens
        assert "called" in tokens


# ══════════════════════════════════════════════════════════════════════════════
# RECIPROCAL RANK FUSION TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestReciprocalRankFusion:
    """Tests for RRF merging of multiple result lists."""

    def test_single_list_preserves_order(self):
        from cache.hybrid_search import reciprocal_rank_fusion
        results = [
            {"file_path": "a.py", "file_name": "a.py", "chunk_index": 0, "text": "alpha", "symbol_name": "A", "score": 0.9},
            {"file_path": "b.py", "file_name": "b.py", "chunk_index": 0, "text": "beta", "symbol_name": "B", "score": 0.5},
        ]
        fused = reciprocal_rank_fusion(results, k=60, top_k=10)
        assert len(fused) == 2
        assert fused[0].file_path == "a.py"
        assert fused[1].file_path == "b.py"

    def test_multi_list_boosts_overlap(self):
        from cache.hybrid_search import reciprocal_rank_fusion
        list1 = [
            {"file_path": "a.py", "file_name": "a.py", "chunk_index": 0, "text": "alpha", "symbol_name": "A", "score": 1.0},
            {"file_path": "b.py", "file_name": "b.py", "chunk_index": 0, "text": "beta", "symbol_name": "B", "score": 0.8},
        ]
        list2 = [
            {"file_path": "b.py", "file_name": "b.py", "chunk_index": 0, "text": "beta", "symbol_name": "B", "score": 1.0},
            {"file_path": "c.py", "file_name": "c.py", "chunk_index": 0, "text": "gamma", "symbol_name": "C", "score": 0.5},
        ]
        fused = reciprocal_rank_fusion(list1, list2, k=60, top_k=10)
        # "b.py" appears in both lists → should get boosted
        b_result = next(r for r in fused if r.file_path == "b.py")
        a_result = next(r for r in fused if r.file_path == "a.py")
        assert b_result.score > a_result.score

    def test_rrf_sources_tracked(self):
        from cache.hybrid_search import reciprocal_rank_fusion
        list1 = [{"file_path": "x.py", "file_name": "x.py", "chunk_index": 0, "text": "x", "symbol_name": "X", "score": 1.0}]
        list2 = [{"file_path": "x.py", "file_name": "x.py", "chunk_index": 0, "text": "x", "symbol_name": "X", "score": 1.0}]
        fused = reciprocal_rank_fusion(list1, list2, k=60, top_k=10)
        assert "vector" in fused[0].sources
        assert "bm25" in fused[0].sources

    def test_rrf_top_k_limit(self):
        from cache.hybrid_search import reciprocal_rank_fusion
        big_list = [
            {"file_path": f"f{i}.py", "file_name": f"f{i}.py", "chunk_index": 0, "text": f"doc {i}", "symbol_name": f"S{i}", "score": 1.0}
            for i in range(50)
        ]
        fused = reciprocal_rank_fusion(big_list, k=60, top_k=5)
        assert len(fused) == 5


# ══════════════════════════════════════════════════════════════════════════════
# CONTENT HASH TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestContentHash:
    """Tests for content-hash change detection."""

    def test_same_content_same_hash(self):
        from cache.hybrid_search import _content_hash
        h1 = _content_hash("hello world")
        h2 = _content_hash("hello world")
        assert h1 == h2

    def test_different_content_different_hash(self):
        from cache.hybrid_search import _content_hash
        h1 = _content_hash("hello world")
        h2 = _content_hash("goodbye world")
        assert h1 != h2

    def test_hash_is_16_chars(self):
        from cache.hybrid_search import _content_hash
        h = _content_hash("test content")
        assert len(h) == 16


# ══════════════════════════════════════════════════════════════════════════════
# METADATA STORE TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestIndexMetadataStore:
    """Tests for SQLite metadata store."""

    @pytest.fixture
    def store(self, tmp_path):
        from cache.hybrid_search import IndexMetadataStore
        return IndexMetadataStore(tmp_path / "test_meta.db")

    def test_empty_store(self, store):
        assert store.total_files == 0
        assert store.total_chunks == 0

    def test_upsert_and_retrieve_file(self, store):
        from cache.hybrid_search import FileIndexEntry
        entry = FileIndexEntry(
            file_path="src/main.py",
            content_hash="abc123",
            mtime=time.time(),
            size=1000,
            chunk_count=5,
            symbol_count=3,
            indexed_at=time.time(),
        )
        store.upsert_file(entry)
        store.commit()
        assert store.get_file_hash("src/main.py") == "abc123"
        assert store.total_files == 1

    def test_upsert_updates_existing(self, store):
        from cache.hybrid_search import FileIndexEntry
        entry1 = FileIndexEntry(file_path="a.py", content_hash="old", mtime=0, size=100, chunk_count=1, symbol_count=0, indexed_at=0)
        entry2 = FileIndexEntry(file_path="a.py", content_hash="new", mtime=1, size=200, chunk_count=2, symbol_count=1, indexed_at=1)
        store.upsert_file(entry1)
        store.upsert_file(entry2)
        store.commit()
        assert store.get_file_hash("a.py") == "new"
        assert store.total_files == 1

    def test_store_and_get_chunks(self, store):
        from cache.hybrid_search import FileIndexEntry
        entry = FileIndexEntry(file_path="x.py", content_hash="h", mtime=0, size=50, chunk_count=2, symbol_count=0, indexed_at=0)
        store.upsert_file(entry)
        chunks = [
            {"chunk_index": 0, "text": "chunk zero", "start_char": 0, "end_char": 10, "symbol_name": "foo", "chunk_type": "function"},
            {"chunk_index": 1, "text": "chunk one", "start_char": 10, "end_char": 19, "symbol_name": "", "chunk_type": "generic"},
        ]
        store.store_chunks("x.py", chunks)
        store.commit()
        assert store.total_chunks == 2
        retrieved = store.get_chunks_for_file("x.py")
        assert len(retrieved) == 2
        assert retrieved[0]["symbol_name"] == "foo"

    def test_remove_file_removes_chunks(self, store):
        from cache.hybrid_search import FileIndexEntry
        entry = FileIndexEntry(file_path="y.py", content_hash="h", mtime=0, size=50, chunk_count=1, symbol_count=0, indexed_at=0)
        store.upsert_file(entry)
        store.store_chunks("y.py", [{"chunk_index": 0, "text": "data", "start_char": 0, "end_char": 4, "symbol_name": "", "chunk_type": "generic"}])
        store.commit()
        assert store.total_files == 1
        store.remove_file("y.py")
        store.commit()
        assert store.total_files == 0
        assert store.total_chunks == 0

    def test_meta_key_value(self, store):
        store.set_meta("version", "42")
        store.commit()
        assert store.get_meta("version") == "42"
        assert store.get_meta("nonexistent") is None

    def test_get_all_indexed_files(self, store):
        from cache.hybrid_search import FileIndexEntry
        store.upsert_file(FileIndexEntry(file_path="a.py", content_hash="h1", mtime=0, size=10, chunk_count=0, symbol_count=0, indexed_at=0))
        store.upsert_file(FileIndexEntry(file_path="b.py", content_hash="h2", mtime=0, size=20, chunk_count=0, symbol_count=0, indexed_at=0))
        store.commit()
        all_files = store.get_all_indexed_files()
        assert all_files == {"a.py": "h1", "b.py": "h2"}


# ══════════════════════════════════════════════════════════════════════════════
# HYBRID ENGINE INTEGRATION TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestHybridSearchEngine:
    """Integration tests for the full hybrid engine."""

    @pytest.fixture
    def workspace(self, tmp_path):
        """Create a minimal workspace with test files."""
        (tmp_path / "main.py").write_text(
            "def main():\n    '''Entry point.'''\n    app = create_app()\n    app.run()\n\n"
            "def create_app():\n    '''Factory.'''\n    return App()\n"
        )
        (tmp_path / "auth.py").write_text(
            "class AuthMiddleware:\n    '''Handles authentication.'''\n    def validate_token(self, token: str) -> bool:\n"
            "        '''Check JWT validity.'''\n        return decode(token) is not None\n"
        )
        (tmp_path / "models.py").write_text(
            "from dataclasses import dataclass\n\n@dataclass\nclass User:\n    name: str\n    email: str\n\n"
            "@dataclass\nclass Session:\n    user: User\n    token: str\n"
        )
        return tmp_path

    @pytest.fixture
    def engine(self, workspace, tmp_path, monkeypatch):
        """Create a hybrid engine for the test workspace."""
        from cache.hybrid_search import HybridSearchEngine, _INDEX_DATA_DIR
        # Redirect index storage to temp dir
        test_index_dir = tmp_path / "index"
        monkeypatch.setattr("cache.hybrid_search._INDEX_DATA_DIR", test_index_dir)
        return HybridSearchEngine(str(workspace))

    def test_index_workspace_produces_stats(self, engine, workspace):
        files = [
            {"path": str(f), "name": f.name, "content": f.read_text(), "extension": f.suffix, "size_bytes": f.stat().st_size}
            for f in workspace.glob("*.py")
        ]
        stats = engine.index_workspace(files)
        assert stats.total_files == 3
        assert stats.total_chunks > 0
        assert stats.index_version == 1

    def test_incremental_no_changes_is_fast(self, engine, workspace):
        files = [
            {"path": str(f), "name": f.name, "content": f.read_text(), "extension": f.suffix, "size_bytes": f.stat().st_size}
            for f in workspace.glob("*.py")
        ]
        # First index
        engine.index_workspace(files)
        # Second index — nothing changed
        t0 = time.perf_counter()
        stats = engine.index_workspace(files)
        elapsed = time.perf_counter() - t0
        # Should be fast (warm path)
        assert elapsed < 2.0  # generous for CI
        assert stats.total_files == 3

    def test_incremental_detects_changes(self, engine, workspace):
        files = [
            {"path": str(f), "name": f.name, "content": f.read_text(), "extension": f.suffix, "size_bytes": f.stat().st_size}
            for f in workspace.glob("*.py")
        ]
        stats1 = engine.index_workspace(files)

        # Modify a file
        (workspace / "main.py").write_text("def main():\n    '''Modified entry.'''\n    pass\n")
        files2 = [
            {"path": str(f), "name": f.name, "content": f.read_text(), "extension": f.suffix, "size_bytes": f.stat().st_size}
            for f in workspace.glob("*.py")
        ]
        stats2 = engine.index_workspace(files2)
        assert stats2.index_version == stats1.index_version + 1

    def test_search_returns_results_after_index(self, engine, workspace):
        files = [
            {"path": str(f), "name": f.name, "content": f.read_text(), "extension": f.suffix, "size_bytes": f.stat().st_size}
            for f in workspace.glob("*.py")
        ]
        engine.index_workspace(files)
        results = engine.search("authentication token validate")
        assert len(results) >= 1
        # Should find auth-related content
        auth_results = [r for r in results if "auth" in r.file_path.lower() or "auth" in r.text.lower()]
        assert len(auth_results) >= 1

    def test_search_before_index_returns_empty(self, engine):
        results = engine.search("anything")
        assert results == []

    def test_overlap_chunking_fallback(self, engine):
        """Test that overlap chunking works for non-AST files."""
        chunks = engine._overlap_chunk(
            "line one\nline two\nline three\n" * 100,
            "readme.md", "readme.md"
        )
        assert len(chunks) >= 1
        assert all(c["file_path"] == "readme.md" for c in chunks)


# ══════════════════════════════════════════════════════════════════════════════
# CONFIG PLUMBING TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestConfigPlumbing:
    """Verify config.py settings reach the hybrid modules."""

    def test_config_values_loaded(self):
        from cache.hybrid_search import RRF_K, INDEX_CHUNK_SIZE, MAX_CHUNKS_TOTAL
        from config import settings
        assert RRF_K == settings.hybrid_rrf_k
        assert INDEX_CHUNK_SIZE == settings.hybrid_index_chunk_size
        assert MAX_CHUNKS_TOTAL == settings.hybrid_max_chunks_total

    def test_interactive_retrieval_drilldowns_from_config(self):
        from cache.interactive_retrieval import MAX_DRILLDOWNS_PER_SECTION
        from config import settings
        assert MAX_DRILLDOWNS_PER_SECTION == settings.hybrid_max_drilldowns
