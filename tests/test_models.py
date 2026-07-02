"""
tests/test_models.py – Unit tests for Pydantic data models.

Covers DocumentSpec, PresentationSpec, SpreadsheetSpec validation,
defaults, and serialisation round-trips. No COM, no file I/O.
"""

from __future__ import annotations


import pytest
from pydantic import ValidationError

from models.document_models import DocumentSection, DocumentSpec, DocumentStyle
from models.presentation_models import PresentationSpec, SlideContent, SlideStyle
from models.spreadsheet_models import SheetData, SpreadsheetSpec, SpreadsheetStyle


# ── DocumentSpec ──────────────────────────────────────────────────────────────

class TestDocumentSpec:
    def test_minimal_valid(self):
        spec = DocumentSpec(title="Test Report")
        assert spec.title == "Test Report"
        assert spec.status == "Draft"
        assert spec.include_toc is True

    def test_defaults_populated(self):
        spec = DocumentSpec(title="X")
        assert spec.author  # non-empty default
        assert spec.date    # non-empty default
        assert isinstance(spec.style, DocumentStyle)

    def test_status_literal_final(self):
        spec = DocumentSpec(title="Final Doc", status="Final")
        assert spec.status == "Final"

    def test_invalid_status_raises(self):
        with pytest.raises(ValidationError):
            DocumentSpec(title="Bad", status="Pending")

    def test_confidentiality_options(self):
        for conf in ("Internal Use Only", "Confidential", "Restricted", "Public"):
            spec = DocumentSpec(title="T", confidentiality=conf)
            assert spec.confidentiality == conf

    def test_invalid_confidentiality_raises(self):
        with pytest.raises(ValidationError):
            DocumentSpec(title="T", confidentiality="Top Secret")

    def test_sections_empty_by_default(self):
        spec = DocumentSpec(title="T")
        assert spec.sections == []

    def test_sections_with_subsections(self):
        sub = DocumentSection(heading="Sub", level=2, content="sub content")
        sec = DocumentSection(heading="Main", level=1, content="main content", subsections=[sub])
        spec = DocumentSpec(title="T", sections=[sec])
        assert len(spec.sections) == 1
        assert spec.sections[0].subsections[0].heading == "Sub"

    def test_json_round_trip(self):
        spec = DocumentSpec(
            title="Round Trip",
            status="Final",
            sections=[DocumentSection(heading="S1", content="hello")],
        )
        dumped = spec.model_dump_json()
        reloaded = DocumentSpec.model_validate_json(dumped)
        assert reloaded.title == spec.title
        assert reloaded.sections[0].heading == "S1"

    def test_style_accent_color_default(self):
        spec = DocumentSpec(title="T")
        assert spec.style.accent_color.startswith("#")
        assert len(spec.style.accent_color) == 7

    def test_style_custom_color(self):
        spec = DocumentSpec(title="T", style=DocumentStyle(accent_color="#FF0000"))
        assert spec.style.accent_color == "#FF0000"

    def test_section_level_bounds(self):
        with pytest.raises(ValidationError):
            DocumentSection(heading="Bad", level=0)
        with pytest.raises(ValidationError):
            DocumentSection(heading="Bad", level=7)

    def test_empty_title_accepted(self):
        spec = DocumentSpec(title="")
        assert spec.title == ""


# ── PresentationSpec ──────────────────────────────────────────────────────────

class TestPresentationSpec:
    def test_minimal_valid(self):
        spec = PresentationSpec(title="My Deck")
        assert spec.title == "My Deck"
        assert spec.status == "Draft"

    def test_slides_empty_default(self):
        spec = PresentationSpec(title="T")
        assert spec.slides == []

    def test_slide_with_layout(self):
        slide = SlideContent(title="Intro", layout="title_slide")
        spec = PresentationSpec(title="T", slides=[slide])
        assert spec.slides[0].layout == "title_slide"

    def test_json_round_trip(self):
        spec = PresentationSpec(
            title="PPT RT",
            slides=[SlideContent(title="S1", layout="title_content", content="body text")],
        )
        reloaded = PresentationSpec.model_validate_json(spec.model_dump_json())
        assert reloaded.slides[0].title == "S1"

    def test_style_defaults(self):
        spec = PresentationSpec(title="T")
        assert isinstance(spec.style, SlideStyle)
        assert spec.style.accent_color.startswith("#")

    def test_invalid_status_raises(self):
        with pytest.raises(ValidationError):
            PresentationSpec(title="T", status="Archived")


# ── SpreadsheetSpec ───────────────────────────────────────────────────────────

class TestSpreadsheetSpec:
    def test_minimal_valid(self):
        spec = SpreadsheetSpec(title="My Sheet")
        assert spec.title == "My Sheet"

    def test_sheets_empty_default(self):
        spec = SpreadsheetSpec(title="T")
        assert spec.sheets == []

    def test_sheet_with_rows(self):
        sheet = SheetData(
            name="Data",
            columns=[],
            rows=[["A", "B"], ["1", "2"]],
        )
        spec = SpreadsheetSpec(title="T", sheets=[sheet])
        assert spec.sheets[0].rows[1] == ["1", "2"]

    def test_json_round_trip(self):
        spec = SpreadsheetSpec(
            title="XL RT",
            sheets=[SheetData(name="Sheet1", columns=[], rows=[["X"]])],
        )
        reloaded = SpreadsheetSpec.model_validate_json(spec.model_dump_json())
        assert reloaded.sheets[0].name == "Sheet1"

    def test_style_defaults(self):
        spec = SpreadsheetSpec(title="T")
        assert isinstance(spec.style, SpreadsheetStyle)
