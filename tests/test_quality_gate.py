"""
tests/test_quality_gate.py – Unit tests for the quality scoring system.

Tests scoring functions, per-section pass/fail, and the retry logic.
No COM, no file I/O, no workspace scan required.
"""

from __future__ import annotations



# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_section(heading: str, content: str, level: int = 1) -> dict:
    return {"heading": heading, "content": content, "level": level, "subsections": []}


def _make_context(languages=None, frameworks=None, key_files=None) -> dict:
    return {
        "languages": languages or ["Python"],
        "frameworks": frameworks or [],
        "key_files": key_files or ["main.py", "config.py"],
    }


# ── Individual scoring functions ──────────────────────────────────────────────

class TestScoringFunctions:
    def test_score_relevance_high_for_matching_content(self):
        from cache.quality_gate import _score_relevance

        content = "The system uses FastMCP server architecture."
        heading = "Architecture Overview"
        ctx = _make_context(frameworks=["FastMCP"])
        score = _score_relevance(content, heading, ctx)
        assert score >= 50

    def test_score_relevance_low_for_filler_content(self):
        from cache.quality_gate import _score_relevance

        content = "Lorem ipsum dolor sit amet, consectetur adipiscing elit."
        heading = "Section"
        score = _score_relevance(content, heading, _make_context())
        assert score < 50

    def test_score_depth_rewards_long_content(self):
        from cache.quality_gate import _score_depth

        short_content = "Short."
        long_content = "- Item 1\n- Item 2\n- Item 3\n" + "x" * 600
        assert _score_depth(long_content, "S", "word") > _score_depth(short_content, "S", "word")

    def test_score_specificity_rewards_file_references(self):
        from cache.quality_gate import _score_specificity

        vague = "The system handles requests and responses."
        specific = "The main.py calls scan_workspace_impl() in tools/workspace_tools.py."
        assert _score_specificity(specific, _make_context()) > _score_specificity(vague, _make_context())

    def test_score_coherence_penalizes_truncation(self):
        from cache.quality_gate import _score_coherence

        complete = "This is a complete sentence about the system design."
        truncated = "This sentence is cut off in the midd"
        assert _score_coherence(complete) >= _score_coherence(truncated)

    def test_score_uniqueness_penalizes_duplicate_content(self):
        from cache.quality_gate import _score_uniqueness

        content = "The authentication module handles JWT tokens and OAuth flows."
        all_contents = [content, content]

        score_0 = _score_uniqueness(content, all_contents, 0)
        score_1 = _score_uniqueness(content, all_contents, 1)
        # Both should be penalized for duplication (below max of 100)
        assert score_0 < 100.0
        assert score_1 < 100.0


# ── SectionScore ─────────────────────────────────────────────────────────────

class TestSectionScore:
    def test_compute_overall_weighted_sum(self):
        from cache.quality_gate import SectionScore

        s = SectionScore(
            heading="Test",
            relevance=80,
            depth=60,
            specificity=70,
            coherence=90,
            uniqueness=100,
        )
        s.compute_overall()
        assert s.overall > 0

    def test_passed_above_threshold(self):
        from cache.quality_gate import SectionScore

        s = SectionScore(
            heading="Good",
            relevance=90, depth=80, specificity=80, coherence=90, uniqueness=90,
        )
        s.compute_overall()
        assert s.overall >= 60
        assert s.passed is True

    def test_failed_below_threshold(self):
        from cache.quality_gate import SectionScore

        s = SectionScore(
            heading="Bad",
            relevance=10, depth=20, specificity=10, coherence=30, uniqueness=50,
        )
        s.compute_overall()
        assert s.overall < 60
        assert s.passed is False


# ── QualityReport ─────────────────────────────────────────────────────────────

class TestQualityReport:
    def test_overall_average(self):
        from cache.quality_gate import QualityReport, SectionScore

        s1 = SectionScore("S1", relevance=90, depth=80, specificity=90, coherence=90, uniqueness=100)
        s2 = SectionScore("S2", relevance=70, depth=60, specificity=60, coherence=80, uniqueness=80)
        s1.compute_overall()
        s2.compute_overall()
        report = QualityReport(section_scores=[s1, s2])
        report.compute_overall()
        assert 0 < report.overall_score <= 100

    def test_empty_report_overall_zero(self):
        from cache.quality_gate import QualityReport

        report = QualityReport(section_scores=[])
        report.compute_overall()
        assert report.overall_score == 0


# ── check_quality (parallel scoring) ─────────────────────────────────────────

class TestCheckQuality:
    def test_high_quality_sections_pass(self):
        from cache.quality_gate import check_quality

        sections = [
            _make_section(
                "System Architecture",
                "The ms-office-automation MCP server uses FastMCP stdio transport. "
                "core/com_thread.py provides a dedicated STA thread for win32com COM calls. "
                "renderers/word_renderer.py, renderers/ppt_renderer.py, "
                "renderers/excel_renderer.py each call COMThread.execute(). "
                "The DocumentSpec model validates all inputs via Pydantic. "
                "- main.py registers 29 @mcp.tool() decorators\n"
                "- tools/preview_tools.py handles scan_and_preview_impl\n"
                "- cache/rag_engine.py provides LocalRAGEngine with TF-IDF + BM25 hybrid queries",
            ),
        ]
        ctx = _make_context(
            frameworks=["FastMCP", "pywin32"],
            key_files=["main.py", "core/com_thread.py", "renderers/word_renderer.py"],
        )
        report = check_quality(sections, ctx)
        assert report.section_scores[0].passed is True

    def test_garbage_sections_fail(self):
        from cache.quality_gate import check_quality

        sections = [_make_section("Section", "blah blah blah")]
        report = check_quality(sections, _make_context())
        assert report.section_scores[0].passed is False


# ── get_retry_params ──────────────────────────────────────────────────────────

class TestGetRetryParams:
    def test_attempt1_widens_search(self):
        from cache.quality_gate import get_retry_params

        failed = ["S1"]
        params = get_retry_params(1, failed, None)
        assert params["strategy"] == "widen"
        assert "failed_sections" in params

    def test_attempt2_uses_rewrite_strategy(self):
        from cache.quality_gate import QualityReport, SectionScore, get_retry_params

        s = SectionScore("S1", 10, 10, 10, 10, 10)
        s.compute_overall()
        report = QualityReport(section_scores=[s])
        report.compute_overall()
        failed = ["S1"]
        params = get_retry_params(2, failed, report)
        assert params.get("swap_weak_sections") is True
