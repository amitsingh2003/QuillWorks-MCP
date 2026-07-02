"""
tests/test_rag_engine.py – Unit tests for the LocalRAGEngine.

Covers indexing, TF-IDF query, BM25 query, hybrid query, and cache
invalidation. No COM, no Office, no external dependencies.
"""

from __future__ import annotations

import pytest

from cache.rag_engine import LocalRAGEngine, chunk_text, _tokenize


# ── Tokenizer ─────────────────────────────────────────────────────────────────

class TestTokenize:
    def test_basic_tokenization(self):
        tokens = _tokenize("Hello World the quick brown fox")
        assert "hello" in tokens
        assert "world" in tokens

    def test_stop_words_removed(self):
        tokens = _tokenize("the and or for is are")
        assert tokens == []

    def test_short_tokens_filtered(self):
        tokens = _tokenize("a ab abc abcd")
        # "a" (len 1) and "ab" (len 2) filtered; "abc" (len 3) and "abcd" kept
        assert "a" not in tokens
        assert "ab" not in tokens
        assert "abc" in tokens

    def test_code_identifiers(self):
        tokens = _tokenize("scan_workspace_impl get_com_thread LocalRAGEngine")
        assert "scan_workspace_impl" in tokens
        assert "get_com_thread" in tokens


# ── chunk_text ────────────────────────────────────────────────────────────────

class TestChunkText:
    def test_short_text_is_single_chunk(self):
        chunks = chunk_text("Short text.", "f.py", "f.py")
        assert len(chunks) == 1
        assert chunks[0].text == "Short text."

    def test_long_text_split_into_chunks(self):
        long_text = "word " * 200  # ~1000 chars
        chunks = chunk_text(long_text, "f.py", "f.py")
        assert len(chunks) > 1

    def test_chunks_have_correct_metadata(self):
        chunks = chunk_text("Hello World", "path/to/file.py", "file.py")
        assert chunks[0].file_path == "path/to/file.py"
        assert chunks[0].file_name == "file.py"
        assert chunks[0].chunk_index == 0

    def test_binary_placeholder_skipped(self):
        chunks = chunk_text("[Binary or unreadable file]", "f.bin", "f.bin")
        assert chunks == []

    def test_empty_text_returns_no_chunks(self):
        assert chunk_text("", "f.py", "f.py") == []


# ── LocalRAGEngine indexing ───────────────────────────────────────────────────

class TestRAGEngineIndexing:
    @pytest.fixture()
    def engine(self) -> LocalRAGEngine:
        return LocalRAGEngine()

    @pytest.fixture()
    def indexed_engine(self) -> LocalRAGEngine:
        e = LocalRAGEngine()
        files = [
            {"path": "main.py", "name": "main.py",
             "content": "MCP server entry point. Registers 29 tools. Uses FastMCP."},
            {"path": "core/com_thread.py", "name": "com_thread.py",
             "content": "COMThread: dedicated STA thread for COM automation. Uses pythoncom."},
            {"path": "cache/rag_engine.py", "name": "rag_engine.py",
             "content": "LocalRAGEngine: TF-IDF vector index. BM25 retrieval. Hybrid query."},
        ]
        e.index_files(files, workspace_path="/workspace")
        return e

    def test_is_indexed_after_indexing(self, indexed_engine):
        assert indexed_engine.is_indexed is True

    def test_chunk_count_positive(self, indexed_engine):
        assert indexed_engine.chunk_count > 0

    def test_not_indexed_before_indexing(self, engine):
        assert engine.is_indexed is False

    def test_empty_files_list(self, engine):
        count = engine.index_files([])
        assert count == 0

    def test_files_with_no_content_skipped(self, engine):
        count = engine.index_files([{"path": "f.py", "name": "f.py", "content": None}])
        assert count == 0

    def test_workspace_change_triggers_reindex(self, indexed_engine):
        files2 = [{"path": "new.py", "name": "new.py", "content": "Brand new workspace content here."}]
        indexed_engine.index_files(files2, workspace_path="/other_workspace")
        # Should have re-indexed with only the new file's chunks
        results = indexed_engine.query("brand new workspace")
        assert len(results) > 0

    def test_invalidate_clears_index(self, indexed_engine):
        indexed_engine.invalidate()
        assert indexed_engine.is_indexed is False


# ── TF-IDF query ──────────────────────────────────────────────────────────────

class TestRAGEngineQuery:
    @pytest.fixture()
    def engine(self) -> LocalRAGEngine:
        e = LocalRAGEngine()
        e.index_files([
            {"path": "auth.py", "name": "auth.py",
             "content": "JWT authentication token validation. OAuth2 provider integration."},
            {"path": "db.py", "name": "db.py",
             "content": "SQLite database connection pool. WAL mode enabled."},
            {"path": "api.py", "name": "api.py",
             "content": "REST API endpoint definitions. FastAPI router handlers."},
        ])
        return e

    def test_query_returns_results(self, engine):
        results = engine.query("authentication JWT", top_k=5)
        assert len(results) > 0

    def test_most_relevant_chunk_first(self, engine):
        results = engine.query("JWT token authentication", top_k=3)
        assert results[0]["file_name"] == "auth.py"

    def test_query_score_between_0_and_1(self, engine):
        results = engine.query("database connection", top_k=3)
        for r in results:
            assert 0 < r["score"] <= 1.0

    def test_unrelated_query_returns_empty_or_low(self, engine):
        results = engine.query("zzzkjhkjhkjh_nonexistent_term")
        assert results == [] or all(r["score"] < 0.1 for r in results)

    def test_empty_index_returns_empty(self):
        e = LocalRAGEngine()
        assert e.query("anything") == []


# ── BM25 query ────────────────────────────────────────────────────────────────

class TestBM25Query:
    @pytest.fixture()
    def engine(self) -> LocalRAGEngine:
        e = LocalRAGEngine()
        e.index_files([
            {"path": "renderer.py", "name": "renderer.py",
             "content": "WordRenderer renders DocumentSpec to Word format using COM."},
            {"path": "models.py", "name": "models.py",
             "content": "DocumentSpec Pydantic model. PresentationSpec. SpreadsheetSpec."},
        ])
        return e

    def test_bm25_returns_results(self, engine):
        results = engine.query_with_bm25("DocumentSpec model", top_k=3)
        assert len(results) > 0

    def test_bm25_score_positive(self, engine):
        results = engine.query_with_bm25("WordRenderer COM", top_k=2)
        for r in results:
            assert r["score"] > 0


# ── Hybrid query ──────────────────────────────────────────────────────────────

class TestHybridQuery:
    @pytest.fixture()
    def engine(self) -> LocalRAGEngine:
        e = LocalRAGEngine()
        e.index_files([
            {"path": "a.py", "name": "a.py", "content": "FastMCP server registration tool decorator"},
            {"path": "b.py", "name": "b.py", "content": "COM automation pywin32 Office Excel"},
        ])
        return e

    def test_hybrid_returns_top_k(self, engine):
        results = engine.hybrid_query("FastMCP tool registration", top_k=2)
        assert 1 <= len(results) <= 2

    def test_hybrid_rrf_score_in_results(self, engine):
        results = engine.hybrid_query("COM automation")
        for r in results:
            assert "score" in r
            assert r["score"] > 0
