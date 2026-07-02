"""
tests/test_sandbox.py – Unit tests for sandbox security layer.

Ensures path traversal, spec size, and spec limit validations work
correctly. No COM, no file I/O beyond temp dirs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core.sandbox import (
    SecurityError,
    sanitize_filename,
    validate_output_path,
    validate_path,
    validate_spec_size,
    validate_spec_limits,
)


# ── validate_path ─────────────────────────────────────────────────────────────

class TestValidatePath:
    def test_valid_path_inside_root(self, tmp_path: Path):
        p = tmp_path / "sub" / "file.docx"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch()
        assert validate_path(str(p), tmp_path) == p.resolve()

    def test_traversal_raises(self, tmp_path: Path):
        evil = tmp_path / ".." / ".." / "etc" / "passwd"
        with pytest.raises(SecurityError):
            validate_path(str(evil), tmp_path)

    def test_absolute_outside_root_raises(self, tmp_path: Path):
        with pytest.raises(SecurityError):
            validate_path("C:/Windows/System32/evil.docx", tmp_path)

    def test_output_path_clean_filename(self, tmp_path: Path):
        import tempfile
        p = Path(tempfile.gettempdir()) / "my_report.docx"
        result = validate_output_path(str(p))
        assert result.name == "my_report.docx"

    def test_output_path_rejects_traversal(self):
        with pytest.raises(SecurityError):
            validate_output_path("../../evil.docx")


# ── sanitize_filename ─────────────────────────────────────────────────────────

class TestSanitizeFilename:
    def test_strips_illegal_chars(self):
        result = sanitize_filename('report<>:"/\\|?*.docx')
        assert "<" not in result
        assert ">" not in result
        assert ":" not in result
        assert result.endswith(".docx")

    def test_strips_dotdot(self):
        result = sanitize_filename("../../hack.docx")
        assert ".." not in result

    def test_plain_name_unchanged(self):
        result = sanitize_filename("quarterly_report_2026.docx")
        assert result == "quarterly_report_2026.docx"


# ── validate_spec_size ────────────────────────────────────────────────────────

class TestValidateSpecSize:
    def test_small_spec_passes(self):
        assert validate_spec_size('{"title": "Test"}') is None

    def test_oversized_spec_returns_error(self):
        huge = "x" * (5 * 1024 * 1024 + 1)
        result = validate_spec_size(huge)
        assert result is not None


# ── validate_spec_limits ──────────────────────────────────────────────────────

class TestValidateSpecLimits:
    def _word_spec(self, n_sections: int = 1, nesting: int = 0) -> dict:
        def make_sec(depth):
            sec = {"heading": f"H{depth}", "content": "x", "level": depth, "subsections": []}
            if depth < nesting:
                sec["subsections"] = [make_sec(depth + 1)]
            return sec

        return {
            "title": "T",
            "sections": [make_sec(0) for _ in range(n_sections)],
        }

    def test_normal_spec_passes(self):
        assert validate_spec_limits(self._word_spec(5), "word") is None

    def test_too_many_sections_returns_error(self):
        result = validate_spec_limits(self._word_spec(101), "word")
        assert result is not None

    def test_deep_nesting_returns_error(self):
        result = validate_spec_limits(self._word_spec(1, nesting=11), "word")
        assert result is not None

    def test_too_many_slides_returns_error(self):
        spec = {"title": "T", "slides": [{"title": "S"} for _ in range(201)]}
        result = validate_spec_limits(spec, "ppt")
        assert result is not None

    def test_too_many_rows_returns_error(self):
        spec = {
            "title": "T",
            "sheets": [{"name": "S", "rows": [["x"] for _ in range(10001)]}],
        }
        result = validate_spec_limits(spec, "excel")
        assert result is not None
