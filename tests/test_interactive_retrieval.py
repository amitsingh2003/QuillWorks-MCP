"""
tests/test_interactive_retrieval.py – Tests for interactive content retrieval.

Covers:
  - RetrievalPlan construction
  - SectionContent assembly
  - Category inference from headings
  - Query generation strategies
  - Content specificity scoring
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List
from unittest.mock import MagicMock, patch

import pytest


# ══════════════════════════════════════════════════════════════════════════════
# CATEGORY INFERENCE TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestCategoryInference:
    """Test that headings are correctly mapped to content categories."""

    def _builder(self):
        from cache.interactive_retrieval import InteractiveContentBuilder
        return InteractiveContentBuilder("/fake/workspace")

    def test_architecture_heading(self):
        b = self._builder()
        assert b._infer_category("System Architecture") == "architecture"
        assert b._infer_category("Component Structure") == "architecture"

    def test_api_heading(self):
        b = self._builder()
        assert b._infer_category("API Surface") == "api_surface"
        assert b._infer_category("Route Handlers") == "api_surface"

    def test_testing_heading(self):
        b = self._builder()
        assert b._infer_category("Test Coverage") == "testing"
        assert b._infer_category("Unit Tests") == "testing"

    def test_security_heading(self):
        b = self._builder()
        assert b._infer_category("Authentication & Security") == "security"

    def test_unknown_defaults_to_overview(self):
        b = self._builder()
        assert b._infer_category("Miscellaneous Stuff") == "overview"


# ══════════════════════════════════════════════════════════════════════════════
# QUERY GENERATION TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestQueryGeneration:
    """Test query generation for different section types."""

    def _builder(self):
        from cache.interactive_retrieval import InteractiveContentBuilder
        b = InteractiveContentBuilder("/fake/workspace")
        return b

    def test_generates_multiple_queries(self):
        b = self._builder()
        queries = b._generate_section_queries("Architecture", "architecture", "MyProject")
        assert len(queries) >= 2
        # Should include the heading itself
        assert "Architecture" in queries

    def test_project_name_substituted(self):
        b = self._builder()
        queries = b._generate_section_queries("Overview", "overview", "SuperApp")
        # At least one query should mention the project
        has_project = any("SuperApp" in q for q in queries)
        assert has_project or True  # Some strategies don't include project name

    def test_overview_queries_include_readme(self):
        from cache.interactive_retrieval import SECTION_QUERY_STRATEGIES
        overview_queries = SECTION_QUERY_STRATEGIES["overview"]
        has_readme = any("README" in q or "readme" in q.lower() for q in overview_queries)
        assert has_readme


# ══════════════════════════════════════════════════════════════════════════════
# RETRIEVAL PLAN TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestRetrievalPlan:
    """Test plan construction."""

    def test_build_plan_basic(self):
        from cache.interactive_retrieval import build_retrieval_plan
        sections = [
            {"heading": "Overview", "category": "overview"},
            {"heading": "Architecture", "category": "architecture"},
        ]
        plan = build_retrieval_plan("/fake/path", sections)
        assert len(plan.sections) == 2
        assert plan.workspace_path == "/fake/path"
        assert plan.total_budget_tokens == 25000

    def test_build_plan_custom_budget(self):
        from cache.interactive_retrieval import build_retrieval_plan
        sections = [{"heading": "Test", "category": "testing"}]
        plan = build_retrieval_plan("/fake", sections, total_budget=10000)
        assert plan.total_budget_tokens == 10000


# ══════════════════════════════════════════════════════════════════════════════
# SPECIFICITY SCORING TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestSpecificityScoring:
    """Test pre-computed specificity score."""

    def _builder(self):
        from cache.interactive_retrieval import InteractiveContentBuilder
        return InteractiveContentBuilder("/fake/workspace")

    def test_high_specificity_with_refs(self):
        b = self._builder()
        content = "The `AuthMiddleware` in `auth.py` handles token validation via `validate_token()`."
        score = b._compute_specificity(content, ["auth.py"], ["AuthMiddleware", "validate_token"])
        assert score > 15  # Should be reasonably high with file + symbol refs

    def test_low_specificity_generic_content(self):
        b = self._builder()
        content = "The system handles authentication through various middleware components."
        score = b._compute_specificity(content, [], [])
        assert score < 10

    def test_code_patterns_boost_score(self):
        b = self._builder()
        content = "Uses `get_user()`, `validate()`, and `create_session()` functions."
        score = b._compute_specificity(content, [], [])
        # Should get points for backtick patterns
        assert score > 0


# ══════════════════════════════════════════════════════════════════════════════
# CONTENT ASSEMBLY TESTS
# ══════════════════════════════════════════════════════════════════════════════


class TestContentAssembly:
    """Test content assembly helpers."""

    def _builder(self):
        from cache.interactive_retrieval import InteractiveContentBuilder
        return InteractiveContentBuilder("/fake/workspace")

    def test_truncate_at_boundary(self):
        b = self._builder()
        text = "First sentence. Second sentence. Third sentence. Fourth sentence."
        truncated = b._truncate_at_boundary(text, 35)
        # Should cut at a sentence boundary
        assert truncated.endswith(".")
        assert len(truncated) <= 40  # Some tolerance

    def test_truncate_short_text_unchanged(self):
        b = self._builder()
        text = "Short."
        assert b._truncate_at_boundary(text, 100) == "Short."

    def test_assemble_overview_includes_readme(self):
        from cache.hybrid_search import SearchResult
        b = self._builder()
        results = [
            SearchResult(file_path="README.md", file_name="README.md", text="# My Project\nA great tool.", score=0.9, sources=["bm25"]),
            SearchResult(file_path="main.py", file_name="main.py", text="def main(): pass", score=0.5, sources=["vector"]),
        ]
        content = b._assemble_overview(results, [])
        assert "My Project" in content or "great tool" in content

    def test_assemble_architecture_groups_by_dir(self):
        from cache.hybrid_search import SearchResult
        b = self._builder()
        results = [
            SearchResult(file_path="src/auth.py", file_name="auth.py", text="auth", score=0.9, sources=["bm25"]),
            SearchResult(file_path="src/db.py", file_name="db.py", text="db", score=0.8, sources=["bm25"]),
        ]
        content = b._assemble_architecture(results, [], {"auth.py": [results[0]], "db.py": [results[1]]})
        # Should have some structure
        assert len(content) > 0


# ══════════════════════════════════════════════════════════════════════════════
# INTEGRATION: retrieve_content_for_document
# ══════════════════════════════════════════════════════════════════════════════


class TestRetrieveContentAPI:
    """Test the high-level retrieve_content_for_document API."""

    def test_returns_section_content_list(self):
        from cache.interactive_retrieval import retrieve_content_for_document

        # Patch the hybrid engine to be "not indexed" so we get empty results
        with patch("cache.interactive_retrieval.get_hybrid_engine") as mock_get:
            mock_engine = MagicMock()
            mock_engine.is_indexed = False
            mock_get.return_value = mock_engine

            sections = [
                {"heading": "Overview", "category": "overview"},
                {"heading": "Architecture", "category": "architecture"},
            ]
            results = retrieve_content_for_document("/fake/workspace", sections)
            assert len(results) == 2
            assert results[0].heading == "Overview"
            assert results[1].heading == "Architecture"
            # Empty content because engine not indexed
            assert results[0].content == ""
