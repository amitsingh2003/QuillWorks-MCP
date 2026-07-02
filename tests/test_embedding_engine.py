"""
tests/test_embedding_engine.py – Unit tests for cache/embedding_engine.py.

Strategy:
  - Tests for the "unavailable" path run without any mocking (sentence-transformers
    is unlikely to be installed in CI without the optional dep).
  - Tests for the "available" path mock sentence_transformers.SentenceTransformer
    so they run on any machine regardless of the optional dependency.
  - numpy IS a required dependency (requirements.txt), so it's always present.
"""

from __future__ import annotations

import sys
import threading
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from cache.embedding_engine import (
    EmbeddingBackendUnavailable,
    SemanticEmbeddingEngine,
    _truncate,
    _MAX_CHUNK_CHARS,
    is_semantic_search_available,
)
from cache.rag_engine import Chunk


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_chunk(text: str, idx: int = 0) -> Chunk:
    return Chunk(
        file_path=f"/workspace/file{idx}.py",
        file_name=f"file{idx}.py",
        chunk_index=idx,
        text=text,
        start_char=0,
        end_char=len(text),
    )


def _make_mock_model(dims: int = 384) -> MagicMock:
    """Return a mock SentenceTransformer that produces deterministic embeddings."""
    model = MagicMock()

    def _encode(texts, **kwargs):
        # Return unit-length rows so cosine similarity = dot product works
        n = len(texts)
        rng = np.random.default_rng(seed=42)
        raw = rng.standard_normal((n, dims)).astype(np.float32)
        norms = np.linalg.norm(raw, axis=1, keepdims=True)
        return (raw / norms).astype(np.float32)

    model.encode.side_effect = _encode
    return model


# ── _truncate helper ──────────────────────────────────────────────────────────

class TestTruncate:
    def test_short_text_unchanged(self):
        text = "short text"
        assert _truncate(text) == text

    def test_long_text_truncated(self):
        text = "x" * (_MAX_CHUNK_CHARS + 100)
        result = _truncate(text)
        assert len(result) == _MAX_CHUNK_CHARS

    def test_exactly_at_limit_unchanged(self):
        text = "y" * _MAX_CHUNK_CHARS
        assert _truncate(text) == text


# ── is_semantic_search_available ─────────────────────────────────────────────

class TestIsSemanticSearchAvailable:
    def test_returns_false_when_not_installed(self):
        # Block both fastembed and sentence_transformers to simulate no backend
        with patch.dict(sys.modules, {"fastembed": None, "sentence_transformers": None}):
            result = is_semantic_search_available()
        assert result is False

    def test_returns_true_when_installed(self):
        fake_st = MagicMock()
        with patch.dict(sys.modules, {"sentence_transformers": fake_st}):
            result = is_semantic_search_available()
        assert result is True


# ── EmbeddingBackendUnavailable ───────────────────────────────────────────────

class TestEmbeddingBackendUnavailable:
    def test_is_runtime_error_subclass(self):
        assert issubclass(EmbeddingBackendUnavailable, RuntimeError)

    def test_message_preserved(self):
        exc = EmbeddingBackendUnavailable("not installed")
        assert "not installed" in str(exc)


# ── SemanticEmbeddingEngine — unavailable path ────────────────────────────────

class TestSemanticEmbeddingEngineUnavailable:
    """Tests for behaviour when sentence-transformers is not installed."""

    def test_index_chunks_raises_when_unavailable(self):
        engine = SemanticEmbeddingEngine()
        with patch.dict(sys.modules, {"fastembed": None, "sentence_transformers": None}):
            with pytest.raises(EmbeddingBackendUnavailable):
                engine.index_chunks([_make_chunk("hello world")])

    def test_query_returns_empty_when_not_indexed(self):
        engine = SemanticEmbeddingEngine()
        # Not indexed → query returns [] without raising
        results = engine.query("anything")
        assert results == []

    def test_is_indexed_false_initially(self):
        engine = SemanticEmbeddingEngine()
        assert engine.is_indexed is False

    def test_chunk_count_zero_initially(self):
        engine = SemanticEmbeddingEngine()
        assert engine.chunk_count == 0


# ── SemanticEmbeddingEngine — available path (mocked) ────────────────────────

class TestSemanticEmbeddingEngineAvailable:
    """Tests with sentence_transformers mocked out."""

    @pytest.fixture()
    def engine_with_mock(self):
        """Fresh engine with a mocked SentenceTransformer model."""
        engine = SemanticEmbeddingEngine()
        mock_model = _make_mock_model(dims=384)
        fake_st_module = MagicMock()
        fake_st_module.SentenceTransformer.return_value = mock_model
        with patch.dict(sys.modules, {"fastembed": None, "sentence_transformers": fake_st_module}):
            yield engine, mock_model

    def test_index_chunks_returns_count(self, engine_with_mock):
        engine, _ = engine_with_mock
        chunks = [_make_chunk(f"chunk text {i}", i) for i in range(5)]
        count = engine.index_chunks(chunks)
        assert count == 5

    def test_is_indexed_true_after_indexing(self, engine_with_mock):
        engine, _ = engine_with_mock
        chunks = [_make_chunk("hello")]
        engine.index_chunks(chunks)
        assert engine.is_indexed is True

    def test_chunk_count_after_indexing(self, engine_with_mock):
        engine, _ = engine_with_mock
        chunks = [_make_chunk(f"text {i}", i) for i in range(7)]
        engine.index_chunks(chunks)
        assert engine.chunk_count == 7

    def test_index_empty_chunks_returns_zero(self, engine_with_mock):
        engine, _ = engine_with_mock
        count = engine.index_chunks([])
        assert count == 0
        assert engine.is_indexed is False

    def test_query_returns_list_of_dicts(self, engine_with_mock):
        engine, _ = engine_with_mock
        chunks = [_make_chunk(f"chunk {i}", i) for i in range(5)]
        engine.index_chunks(chunks)
        results = engine.query("search query", top_k=3)
        assert isinstance(results, list)
        assert len(results) <= 3

    def test_query_result_has_required_keys(self, engine_with_mock):
        engine, _ = engine_with_mock
        chunks = [_make_chunk("some content about authentication", 0)]
        engine.index_chunks(chunks)
        results = engine.query("authentication")
        if results:
            required = {"file_path", "file_name", "chunk_index", "text", "score"}
            assert required.issubset(results[0].keys())

    def test_query_score_is_float(self, engine_with_mock):
        engine, _ = engine_with_mock
        chunks = [_make_chunk("content", 0)]
        engine.index_chunks(chunks)
        results = engine.query("content")
        for r in results:
            assert isinstance(r["score"], float)

    def test_query_respects_top_k(self, engine_with_mock):
        engine, _ = engine_with_mock
        chunks = [_make_chunk(f"chunk {i}", i) for i in range(20)]
        engine.index_chunks(chunks)
        results = engine.query("query", top_k=5)
        assert len(results) <= 5

    def test_query_returns_empty_before_indexing(self, engine_with_mock):
        engine, _ = engine_with_mock
        # query before index_chunks
        results = engine.query("anything")
        assert results == []

    def test_re_index_replaces_old_index(self, engine_with_mock):
        engine, _ = engine_with_mock
        first_batch = [_make_chunk("first batch", 0)]
        second_batch = [_make_chunk(f"second {i}", i) for i in range(3)]
        engine.index_chunks(first_batch)
        engine.index_chunks(second_batch)
        assert engine.chunk_count == 3


# ── invalidate ────────────────────────────────────────────────────────────────

class TestInvalidate:
    def test_invalidate_clears_indexed_flag(self, tmp_path):
        engine = SemanticEmbeddingEngine()
        mock_model = _make_mock_model()
        fake_st = MagicMock()
        fake_st.SentenceTransformer.return_value = mock_model
        with patch.dict(sys.modules, {"sentence_transformers": fake_st}):
            engine.index_chunks([_make_chunk("hello")])
            assert engine.is_indexed is True
            engine.invalidate()
            assert engine.is_indexed is False

    def test_invalidate_clears_chunk_count(self, tmp_path):
        engine = SemanticEmbeddingEngine()
        mock_model = _make_mock_model()
        fake_st = MagicMock()
        fake_st.SentenceTransformer.return_value = mock_model
        with patch.dict(sys.modules, {"sentence_transformers": fake_st}):
            engine.index_chunks([_make_chunk("a"), _make_chunk("b", 1)])
            engine.invalidate()
            assert engine.chunk_count == 0

    def test_invalidate_on_fresh_engine_noop(self):
        engine = SemanticEmbeddingEngine()
        engine.invalidate()  # must not raise
        assert engine.is_indexed is False

    def test_query_returns_empty_after_invalidate(self):
        engine = SemanticEmbeddingEngine()
        mock_model = _make_mock_model()
        fake_st = MagicMock()
        fake_st.SentenceTransformer.return_value = mock_model
        with patch.dict(sys.modules, {"sentence_transformers": fake_st}):
            engine.index_chunks([_make_chunk("hello")])
            engine.invalidate()
        results = engine.query("hello")
        assert results == []


# ── Thread safety ─────────────────────────────────────────────────────────────

class TestThreadSafety:
    def test_concurrent_index_and_query(self):
        """Index from one thread while querying from another — no crash."""
        engine = SemanticEmbeddingEngine()
        mock_model = _make_mock_model()
        fake_st = MagicMock()
        fake_st.SentenceTransformer.return_value = mock_model
        errors: list = []

        def _index() -> None:
            try:
                with patch.dict(sys.modules, {"sentence_transformers": fake_st}):
                    chunks = [_make_chunk(f"chunk {i}", i) for i in range(10)]
                    engine.index_chunks(chunks)
            except Exception as exc:
                errors.append(exc)

        def _query() -> None:
            try:
                engine.query("test query", top_k=5)
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=_index)
        t2 = threading.Thread(target=_query)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert not errors


# ── get_embedding_engine singleton ───────────────────────────────────────────

class TestGetEmbeddingEngine:
    def test_raises_when_not_installed(self):
        from cache.embedding_engine import get_embedding_engine
        import cache.embedding_engine as _ee_mod
        original = _ee_mod._engine_instance
        _ee_mod._engine_instance = None  # reset singleton for this test
        try:
            with patch.dict(sys.modules, {"fastembed": None, "sentence_transformers": None}):
                with pytest.raises(EmbeddingBackendUnavailable):
                    get_embedding_engine()
        finally:
            _ee_mod._engine_instance = original  # restore

    def test_returns_engine_when_installed(self):
        from cache.embedding_engine import get_embedding_engine
        import cache.embedding_engine as _ee_mod
        original = _ee_mod._engine_instance
        _ee_mod._engine_instance = None
        fake_st = MagicMock()
        try:
            with patch.dict(sys.modules, {"sentence_transformers": fake_st}):
                engine = get_embedding_engine()
                assert isinstance(engine, SemanticEmbeddingEngine)
        finally:
            _ee_mod._engine_instance = original

    def test_singleton_returns_same_instance(self):
        from cache.embedding_engine import get_embedding_engine
        import cache.embedding_engine as _ee_mod
        if _ee_mod._engine_instance is None:
            fake_st = MagicMock()
            with patch.dict(sys.modules, {"sentence_transformers": fake_st}):
                e1 = get_embedding_engine()
                e2 = get_embedding_engine()
            assert e1 is e2
        else:
            # Already initialised — same reference
            assert get_embedding_engine() is get_embedding_engine()
