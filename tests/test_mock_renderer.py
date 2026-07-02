"""
tests/test_mock_renderer.py – Integration tests using MockCOMRenderer.

These tests verify the full preview/approval workflow using the mock,
so they run on any OS without Office installed.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from models.document_models import DocumentSection, DocumentSpec
from models.presentation_models import PresentationSpec, SlideContent
from models.spreadsheet_models import SheetData, SpreadsheetSpec
from tests.conftest import COMRenderError, MockCOMRenderer


# ── Word render via MockCOMRenderer ───────────────────────────────────────────

class TestMockWordRenderer:
    def test_render_creates_stub_file(self, mock_renderer, tmp_path):
        spec = DocumentSpec(
            title="Mock Test",
            sections=[DocumentSection(heading="Intro", content="Hello world")],
        )
        out = tmp_path / "output.docx"
        mock_renderer.render(spec, out)
        assert out.exists()
        assert out.read_bytes() == b"MOCK_OFFICE_DOCUMENT"

    def test_render_records_call(self, mock_renderer, tmp_path):
        spec = DocumentSpec(title="Test")
        out = tmp_path / "test.docx"
        mock_renderer.render(spec, out)
        assert mock_renderer.call_count == 1
        assert mock_renderer.calls[0].spec.title == "Test"
        assert mock_renderer.calls[0].output_path == out

    def test_render_with_template(self, mock_renderer, tmp_path):
        spec = DocumentSpec(title="Templated")
        out = tmp_path / "templated.docx"
        template = tmp_path / "template.dotx"
        template.write_bytes(b"TEMPLATE")
        mock_renderer.render(spec, out, template=template)
        assert mock_renderer.calls[0].template == template

    def test_failing_renderer_raises(self, failing_renderer, tmp_path):
        spec = DocumentSpec(title="Fail")
        out = tmp_path / "fail.docx"
        with pytest.raises(COMRenderError):
            failing_renderer.render(spec, out)
        assert not out.exists()

    def test_reset_clears_calls(self, mock_renderer, tmp_path):
        spec = DocumentSpec(title="R")
        mock_renderer.render(spec, tmp_path / "r.docx")
        mock_renderer.reset()
        assert mock_renderer.call_count == 0

    def test_multiple_renders_recorded(self, mock_renderer, tmp_path):
        for i in range(3):
            spec = DocumentSpec(title=f"Doc {i}")
            mock_renderer.render(spec, tmp_path / f"doc{i}.docx")
        assert mock_renderer.call_count == 3

    def test_creates_parent_directory(self, mock_renderer, tmp_path):
        spec = DocumentSpec(title="Nested")
        out = tmp_path / "subdir" / "nested.docx"
        mock_renderer.render(spec, out)
        assert out.exists()


# ── PPT render via MockCOMRenderer ────────────────────────────────────────────

class TestMockPptRenderer:
    def test_render_ppt_spec(self, mock_renderer, tmp_path):
        spec = PresentationSpec(
            title="Mock Deck",
            slides=[SlideContent(title="Slide 1", layout="title_content", content="Body text")],
        )
        out = tmp_path / "deck.pptx"
        mock_renderer.render(spec, out)
        assert out.exists()
        assert mock_renderer.calls[0].spec.title == "Mock Deck"


# ── Excel render via MockCOMRenderer ─────────────────────────────────────────

class TestMockExcelRenderer:
    def test_render_excel_spec(self, mock_renderer, tmp_path):
        spec = SpreadsheetSpec(
            title="Mock Spreadsheet",
            sheets=[SheetData(name="Data", columns=[], rows=[["A", "B"]])],
        )
        out = tmp_path / "data.xlsx"
        mock_renderer.render(spec, out)
        assert out.exists()
        assert mock_renderer.calls[0].spec.title == "Mock Spreadsheet"


# ── Patched create_word_document_impl ────────────────────────────────────────

class TestCreateWordDocumentImplMocked:
    """
    Test create_word_document_impl with the COM renderer replaced by MockCOMRenderer,
    without requiring pywin32 or Office.
    """

    @pytest.mark.asyncio
    async def test_create_word_document_success(self, tmp_path):
        renderer = MockCOMRenderer()
        spec = DocumentSpec(title="Integration Test Doc")
        spec_json = spec.model_dump_json()

        with patch("tools.word_tools._get_word_renderer", return_value=renderer):
            with patch("config.settings") as mock_settings:
                mock_settings.output_dir = tmp_path
                from tools.word_tools import create_word_document_impl
                result = json.loads(
                    await create_word_document_impl(spec_json, "test_output.docx", "")
                )

        assert result["success"] is True
        assert renderer.call_count == 1

    @pytest.mark.asyncio
    async def test_create_word_document_com_failure(self, tmp_path):
        renderer = MockCOMRenderer(should_fail=True)
        spec = DocumentSpec(title="Will Fail")

        with patch("tools.word_tools._get_word_renderer", return_value=renderer):
            with patch("config.settings") as mock_settings:
                mock_settings.output_dir = tmp_path
                from tools.word_tools import create_word_document_impl
                result = json.loads(
                    await create_word_document_impl(spec.model_dump_json(), "fail.docx", "")
                )

        assert result["success"] is False
        assert "error" in result

    @pytest.mark.asyncio
    async def test_invalid_spec_json_returns_error(self, tmp_path):
        with patch("config.settings") as mock_settings:
            mock_settings.output_dir = tmp_path
            from tools.word_tools import create_word_document_impl
            result = json.loads(
                await create_word_document_impl('{"not_a_valid_spec": true}', "bad.docx", "")
            )
        assert result["success"] is False
