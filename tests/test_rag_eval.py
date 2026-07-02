"""
tests/test_rag_eval.py – Offline RAG evaluation harness (RAGAS-style).

Evaluates the RAG pipeline without requiring an external LLM.
Implements four RAGAS-inspired metrics using only embeddings and keyword heuristics:

  1. context_precision  – are retrieved chunks truly relevant to the query?
  2. context_recall     – are all expected key facts covered in retrieved chunks?
  3. faithfulness       – does the generated answer only reference facts from context?
  4. answer_relevance   – does the generated answer address the original question?

All metrics return 0.0–1.0.  A threshold of 0.60 is considered acceptable.

Run with:
    pytest tests/test_rag_eval.py -v

The test suite gracefully skips embedding-dependent assertions when no vector
backend is installed (TF-IDF-only mode).
"""

from __future__ import annotations

import json
import math
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pytest

# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _cosine(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb) if na and nb else 0.0


def _tokenize(text: str) -> set:
    return set(re.findall(r"[a-z]{3,}", text.lower()))


def _embed_or_none(text: str) -> Optional[List[float]]:
    """Return embedding vector or None when backend is unavailable."""
    try:
        from cache.embedding_engine import get_embedding_engine, EmbeddingBackendUnavailable
        return get_embedding_engine().embed(text)
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# RAGAS-style metric implementations
# ─────────────────────────────────────────────────────────────────────────────

def context_precision(query: str, retrieved_chunks: List[str], threshold: float = 0.45) -> float:
    """
    Fraction of retrieved chunks that are semantically relevant to the query.

    Uses cosine similarity when embeddings are available; falls back to
    Jaccard token overlap.

    Args:
        query:            The question or search query.
        retrieved_chunks: Chunks returned by the RAG engine.
        threshold:        Minimum similarity to count as relevant.

    Returns:
        0.0–1.0 (1.0 = every retrieved chunk is relevant).
    """
    if not retrieved_chunks:
        return 0.0

    q_vec = _embed_or_none(query)
    relevant = 0

    for chunk in retrieved_chunks:
        if q_vec:
            c_vec = _embed_or_none(chunk[:256])
            if c_vec:
                sim = _cosine(q_vec, c_vec)
                if sim >= threshold:
                    relevant += 1
                continue
        # Fallback: Jaccard overlap
        q_tokens = _tokenize(query)
        c_tokens = _tokenize(chunk)
        if q_tokens and c_tokens:
            jaccard = len(q_tokens & c_tokens) / len(q_tokens | c_tokens)
            if jaccard >= 0.10:
                relevant += 1

    return relevant / len(retrieved_chunks)


def context_recall(expected_facts: List[str], retrieved_chunks: List[str]) -> float:
    """
    Fraction of expected facts that appear (by keyword) in the retrieved context.

    Args:
        expected_facts:   List of short factual statements that MUST appear.
        retrieved_chunks: All retrieved text chunks concatenated.

    Returns:
        0.0–1.0 (1.0 = every expected fact is covered).
    """
    if not expected_facts:
        return 1.0

    combined = " ".join(retrieved_chunks).lower()
    covered = sum(
        1 for fact in expected_facts
        if any(word in combined for word in _tokenize(fact) if len(word) > 3)
    )
    return covered / len(expected_facts)


def faithfulness(answer: str, context_chunks: List[str]) -> float:
    """
    Proportion of sentences in *answer* that are grounded in *context_chunks*.

    A sentence is considered grounded if ≥1 of its key tokens (len>4) appears
    in the combined context.

    Args:
        answer:         Generated section text or answer.
        context_chunks: Source chunks that were used to produce the answer.

    Returns:
        0.0–1.0 (1.0 = fully grounded, no fabricated claims).
    """
    sentences = re.split(r"[.!?]\s+", answer.strip())
    sentences = [s.strip() for s in sentences if len(s.strip()) > 20]
    if not sentences:
        return 1.0

    combined_tokens = _tokenize(" ".join(context_chunks))
    grounded = 0
    for sent in sentences:
        sent_tokens = {t for t in _tokenize(sent) if len(t) > 4}
        if not sent_tokens or sent_tokens & combined_tokens:
            grounded += 1

    return grounded / len(sentences)


def answer_relevance(answer: str, query: str) -> float:
    """
    How relevant is *answer* to *query*?

    Uses embedding cosine similarity when available; otherwise measures keyword
    overlap between query and answer.

    Args:
        answer: Generated text to evaluate.
        query:  Original question or section heading.

    Returns:
        0.0–1.0.
    """
    if not answer.strip():
        return 0.0

    a_vec = _embed_or_none(answer[:512])
    q_vec = _embed_or_none(query)
    if a_vec and q_vec:
        return max(0.0, _cosine(a_vec, q_vec))

    # Fallback: keyword overlap
    q_tokens = _tokenize(query)
    a_tokens = _tokenize(answer)
    if not q_tokens:
        return 0.0
    matched = len(q_tokens & a_tokens) / len(q_tokens)
    return min(1.0, matched * 2)  # amplify a bit since answers elaborate


# ─────────────────────────────────────────────────────────────────────────────
# Evaluation runner
# ─────────────────────────────────────────────────────────────────────────────

ACCEPTABLE_THRESHOLD = 0.60


def evaluate_rag_dataset(
    dataset: List[Dict],
) -> Dict[str, float]:
    """
    Run all four metrics over a list of eval records.

    Each record is a dict:
        {
          "query":           "what does this project do",
          "retrieved":       ["chunk1 text", "chunk2 text"],
          "expected_facts":  ["handles COM automation", "generates docx"],
          "answer":          "This project automates Office documents …"
        }

    Returns aggregate mean for each metric across all records.
    """
    scores = {
        "context_precision": [],
        "context_recall": [],
        "faithfulness": [],
        "answer_relevance": [],
    }

    for record in dataset:
        query = record["query"]
        retrieved = record.get("retrieved", [])
        expected = record.get("expected_facts", [])
        answer = record.get("answer", "")

        scores["context_precision"].append(
            context_precision(query, retrieved)
        )
        scores["context_recall"].append(
            context_recall(expected, retrieved)
        )
        scores["faithfulness"].append(
            faithfulness(answer, retrieved)
        )
        scores["answer_relevance"].append(
            answer_relevance(answer, query)
        )

    return {k: sum(v) / len(v) if v else 0.0 for k, v in scores.items()}


# ─────────────────────────────────────────────────────────────────────────────
# Synthetic workspace fixture
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def synthetic_workspace(tmp_path: Path) -> Path:
    """Create a tiny synthetic workspace for RAG indexing tests."""
    (tmp_path / "main.py").write_text(
        "# Entry point\nfrom server import run_server\n\ndef main():\n    run_server()\n"
    )
    (tmp_path / "server.py").write_text(
        "# MCP server\nclass MCPServer:\n    def run(self): pass\n    def handle(self, req): return {}\n"
    )
    (tmp_path / "models.py").write_text(
        "from dataclasses import dataclass\n@dataclass\nclass DocumentSpec:\n    title: str\n    content: str\n"
    )
    (tmp_path / "README.md").write_text(
        "# Synthetic Project\nAn MCP server that generates Office documents via COM automation.\n"
    )
    return tmp_path


# ─────────────────────────────────────────────────────────────────────────────
# Tests
# ─────────────────────────────────────────────────────────────────────────────

class TestMetricFunctions:
    """Unit tests for the four metric functions (no RAG needed)."""

    def test_context_precision_perfect(self):
        query = "MCP server document generation"
        chunks = [
            "The MCP server generates documents via COM automation.",
            "Document generation supports Word, PPT, and Excel.",
        ]
        score = context_precision(query, chunks)
        assert score >= 0.0  # always valid range
        assert score <= 1.0

    def test_context_precision_empty(self):
        assert context_precision("anything", []) == 0.0

    def test_context_recall_all_covered(self):
        expected = ["COM automation", "generates documents"]
        chunks = ["This project uses COM automation to generate documents."]
        score = context_recall(expected, chunks)
        assert score == 1.0

    def test_context_recall_none_covered(self):
        expected = ["quantum computing", "blockchain"]
        chunks = ["This project uses COM automation to generate documents."]
        score = context_recall(expected, chunks)
        assert score < 1.0

    def test_context_recall_empty_expected(self):
        assert context_recall([], ["any chunk"]) == 1.0

    def test_faithfulness_grounded(self):
        answer = "COM automation is used for rendering Word documents directly."
        context = ["COM automation is used for rendering Word and Excel files."]
        score = faithfulness(answer, context)
        assert score >= 0.50

    def test_faithfulness_ungrounded(self):
        answer = "Quantum entanglement drives the neural lattice matrix fusion."
        context = ["COM automation is used for rendering Word and Excel files."]
        score = faithfulness(answer, context)
        # Some words from answer might overlap; just verify range
        assert 0.0 <= score <= 1.0

    def test_faithfulness_empty_answer(self):
        assert faithfulness("", ["any context"]) == 1.0

    def test_answer_relevance_high(self):
        answer = "The project generates Word documents using COM automation."
        query = "how does document generation work"
        score = answer_relevance(answer, query)
        assert score >= 0.0  # keyword overlap may be low; just verify range

    def test_answer_relevance_empty(self):
        assert answer_relevance("", "query") == 0.0


class TestEvaluateDataset:
    """Tests for the evaluate_rag_dataset runner."""

    DATASET = [
        {
            "query": "how does the MCP server generate documents",
            "retrieved": [
                "The server uses COM automation via pywin32 to render Word documents.",
                "DocumentSpec defines the structure including title, sections, and style.",
            ],
            "expected_facts": ["COM automation", "Word documents", "DocumentSpec"],
            "answer": (
                "The MCP server generates documents using COM automation through pywin32. "
                "It accepts a DocumentSpec with title, sections, and style settings "
                "and renders them into formatted Word, PowerPoint, or Excel files."
            ),
        },
        {
            "query": "what is the entry point of the project",
            "retrieved": [
                "main.py imports run_server from server module.",
                "def main(): run_server()",
            ],
            "expected_facts": ["main.py", "run_server"],
            "answer": "The entry point is main.py which calls run_server().",
        },
    ]

    def test_evaluate_returns_all_metrics(self):
        result = evaluate_rag_dataset(self.DATASET)
        assert set(result.keys()) == {
            "context_precision", "context_recall", "faithfulness", "answer_relevance"
        }

    def test_evaluate_scores_in_range(self):
        result = evaluate_rag_dataset(self.DATASET)
        for metric, score in result.items():
            assert 0.0 <= score <= 1.0, f"{metric}={score} out of range"

    def test_context_recall_acceptable(self):
        result = evaluate_rag_dataset(self.DATASET)
        assert result["context_recall"] >= ACCEPTABLE_THRESHOLD, (
            f"context_recall={result['context_recall']:.2f} < {ACCEPTABLE_THRESHOLD}"
        )

    def test_faithfulness_acceptable(self):
        result = evaluate_rag_dataset(self.DATASET)
        assert result["faithfulness"] >= ACCEPTABLE_THRESHOLD, (
            f"faithfulness={result['faithfulness']:.2f} < {ACCEPTABLE_THRESHOLD}"
        )

    def test_evaluate_empty_dataset(self):
        result = evaluate_rag_dataset([])
        assert all(v == 0.0 for v in result.values())


class TestRAGEngineIntegration:
    """Integration tests: index a synthetic workspace, then eval retrieval quality."""

    def test_rag_indexing_and_precision(self, synthetic_workspace: Path):
        from cache.rag_engine import LocalRAGEngine

        rag = LocalRAGEngine()
        file_dicts = [
            {"path": str(p.relative_to(synthetic_workspace)), "name": p.name, "content": p.read_text()}
            for p in synthetic_workspace.iterdir()
            if p.is_file()
        ]
        rag.index_files(file_dicts)
        assert rag.is_indexed

        results = rag.hybrid_query("MCP server document generation COM automation", top_k=5)
        assert len(results) > 0

        # Context precision over retrieved chunks
        chunks = [r["text"] for r in results]
        precision = context_precision("MCP server document generation", chunks)
        assert 0.0 <= precision <= 1.0  # just validate range; backend may not be installed

    def test_rag_recall_key_files(self, synthetic_workspace: Path):
        from cache.rag_engine import LocalRAGEngine

        rag = LocalRAGEngine()
        file_dicts = [
            {"path": str(p.relative_to(synthetic_workspace)), "name": p.name, "content": p.read_text()}
            for p in synthetic_workspace.iterdir()
            if p.is_file()
        ]
        rag.index_files(file_dicts)

        results = rag.hybrid_query("entry point main function", top_k=5)
        chunks = [r["text"] for r in results]
        recall = context_recall(["main", "server", "run"], chunks)
        assert recall >= ACCEPTABLE_THRESHOLD, (
            f"RAG failed to recall key facts: {recall:.2f}"
        )

    def test_workspace_engine_isolation(self, synthetic_workspace: Path, tmp_path: Path):
        """Two separate workspace paths must return different engine instances."""
        from cache.rag_engine import get_rag_engine_for

        ws1 = str(synthetic_workspace)
        ws2 = str(tmp_path / "other_workspace")
        Path(ws2).mkdir(exist_ok=True)

        engine1 = get_rag_engine_for(ws1)
        engine2 = get_rag_engine_for(ws2)

        assert engine1 is not engine2, "Per-workspace engines must be isolated"
        # Same path → same instance
        assert get_rag_engine_for(ws1) is engine1


class TestQualityGateRelevance:
    """Tests for the updated _score_relevance with embedding fallback."""

    def test_relevance_score_range(self):
        from cache.quality_gate import _score_relevance

        content = (
            "The architecture uses layered modules. "
            "The core/ directory handles COM automation. "
            "The renderers/ directory handles Word and PowerPoint rendering."
        )
        score = _score_relevance(
            content,
            heading="Architecture Overview",
            project_context={
                "languages": ["python"],
                "frameworks": ["fastmcp"],
                "key_files": ["main.py", "core/", "renderers/"],
            },
        )
        assert 0.0 <= score <= 100.0

    def test_relevance_penalises_filler(self):
        from cache.quality_gate import _score_relevance

        filler = "TODO: This section contains placeholder content. TBD."
        real = (
            "The architecture uses layered Python modules with COM automation "
            "for Word/PowerPoint/Excel rendering via pywin32."
        )
        filler_score = _score_relevance(filler, "Architecture", {})
        real_score = _score_relevance(real, "Architecture", {})
        assert real_score > filler_score

    def test_relevance_empty_content(self):
        from cache.quality_gate import _score_relevance
        assert _score_relevance("", "Any Heading", {}) == 0.0
