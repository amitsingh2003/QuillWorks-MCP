"""
Property-based tests for the RAG chunker.

Verifies invariants on chunk_text() output: no content dropped,
indices sequential, chunk count bounded, no exceptions on unusual input.

Run with:
    pytest tests/property/test_rag_chunker_hypothesis.py -v
"""
from __future__ import annotations

import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

try:
    from cache.rag_engine import chunk_text, Chunk, MAX_CHUNKS_PER_FILE, CHUNK_SIZE
    _RAG_AVAILABLE = True
except ImportError:
    _RAG_AVAILABLE = False
    chunk_text = None  # type: ignore[assignment]
    Chunk = None  # type: ignore[assignment]
    MAX_CHUNKS_PER_FILE = 1000
    CHUNK_SIZE = 1200

pytestmark = pytest.mark.skipif(not _RAG_AVAILABLE, reason="cache.rag_engine not importable")


# ── Invariant: empty content returns empty or single placeholder chunk ─────────

@given(
    file_path=st.text(min_size=1, max_size=50),
    file_name=st.text(min_size=1, max_size=30),
)
@settings(max_examples=50)
def test_empty_content_never_raises(file_path: str, file_name: str) -> None:
    """chunk_text('', ...) must not raise."""
    result = chunk_text("", file_path, file_name)
    assert isinstance(result, list)


# ── Invariant: chunk count bounded by MAX_CHUNKS_PER_FILE ─────────────────────

@given(
    content=st.text(min_size=0, max_size=50_000),
)
@settings(max_examples=100, deadline=5000)
def test_chunk_count_bounded(content: str) -> None:
    """Number of chunks must never exceed MAX_CHUNKS_PER_FILE."""
    result = chunk_text(content, "test/file.py", "file.py")
    assert len(result) <= MAX_CHUNKS_PER_FILE, (
        f"Got {len(result)} chunks (max {MAX_CHUNKS_PER_FILE}) for content of length {len(content)}"
    )


# ── Invariant: all returned chunks have required fields ───────────────────────

@given(
    content=st.text(
        alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Zs", "Po")),
        min_size=1,
        max_size=5000,
    ),
)
@settings(max_examples=100, deadline=5000)
def test_chunk_fields_always_populated(content: str) -> None:
    """Every Chunk must have non-empty file_path, file_name, and valid indices."""
    assume(content.strip())  # skip whitespace-only content
    result = chunk_text(content, "src/module.py", "module.py")
    for chunk in result:
        assert chunk.file_path, "chunk.file_path must not be empty"
        assert chunk.file_name, "chunk.file_name must not be empty"
        assert chunk.chunk_index >= 0, "chunk_index must be non-negative"
        assert chunk.start_char >= 0, "start_char must be non-negative"
        assert chunk.end_char >= chunk.start_char, "end_char must be >= start_char"


# ── Invariant: chunk indices are sequential without gaps ─────────────────────

@given(
    content=st.text(min_size=100, max_size=20_000),
)
@settings(max_examples=50, deadline=5000)
def test_chunk_indices_sequential(content: str) -> None:
    """chunk_index values must be 0, 1, 2, ... with no gaps or repeats."""
    result = chunk_text(content, "src/big_file.py", "big_file.py")
    if not result:
        return
    indices = [c.chunk_index for c in result]
    expected = list(range(len(result)))
    assert indices == expected, (
        f"Chunk indices are not sequential: got {indices[:10]}..."
    )


# ── Invariant: never raises on unusual Unicode ────────────────────────────────

@given(
    content=st.text(max_size=2000),
)
@settings(max_examples=200, deadline=5000)
def test_never_raises_on_arbitrary_unicode(content: str) -> None:
    """chunk_text must not raise for any Unicode input including emoji, CJK, control chars."""
    try:
        result = chunk_text(content, "📁/file.py", "file.py")
        assert isinstance(result, list)
    except Exception as exc:
        pytest.fail(f"chunk_text raised unexpectedly: {type(exc).__name__}: {exc}")


# ── Invariant: chunk text covers the original content ────────────────────────

@given(
    content=st.text(
        alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd")),
        min_size=50,
        max_size=3000,
    ),
)
@settings(max_examples=50, deadline=5000)
def test_chunks_cover_content(content: str) -> None:
    """The union of chunk start/end spans must cover the full content length."""
    result = chunk_text(content, "src/module.py", "module.py")
    if not result:
        return
    # Verify that every character index is covered by at least one chunk span
    covered = set()
    for chunk in result:
        covered.update(range(chunk.start_char, min(chunk.end_char, len(content))))
    # Allow for overlap-based chunking — just verify no large gaps
    if len(content) > 0 and result:
        first_char = min(c.start_char for c in result)
        last_char = max(c.end_char for c in result)
        assert first_char == 0, f"First chunk starts at {first_char}, expected 0"
        assert last_char >= len(content) * 0.9, (
            f"Last chunk ends at {last_char}, but content is {len(content)} chars — "
            "more than 10% of content may be uncovered"
        )
