"""
models/spreadsheet_models.py – Pydantic data models for Excel generation.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field


class SpreadsheetStyle(BaseModel):
    """Visual styling for the Excel workbook."""

    accent_color: str = Field(
        default="#1E3A5F",
        description='Header row background color as hex "#RRGGBB".',
    )
    header_font_color: str = Field(
        default="#FFFFFF",
        description="Header row font color",
    )
    body_font: str = Field(default="Calibri", description="Body text font")
    header_font: str = Field(default="Calibri", description="Header row font")
    body_size: int = Field(default=11, description="Body text size in points")
    header_size: int = Field(default=12, description="Header text size in points")
    alternating_row_color: str = Field(
        default="#F2F7FC",
        description="Alternating row shading color (empty string to disable)",
    )


class ConditionalFormattingRule(BaseModel):
    """Conditional formatting rule applied to a cell range."""

    range: str = Field(..., description='Cell range, e.g. "B2:B1000"')
    type: Literal["color_scale", "data_bar", "icon_set", "formula", "highlight"] = Field(
        default="color_scale",
        description=(
            "color_scale: gradient from min→mid→max color. "
            "data_bar: in-cell bar chart. "
            "icon_set: traffic lights / arrows. "
            "formula: FormulaRule — highlight cells where formula is true. "
            "highlight: alias for formula."
        ),
    )
    # color_scale
    min_color: str = Field(default="#F8696B", description="Color for minimum value (red)")
    mid_color: Optional[str] = Field(default="#FFEB84", description="Color for midpoint; None = two-color scale")
    max_color: str = Field(default="#63BE7B", description="Color for maximum value (green)")
    # data_bar
    bar_color: str = Field(default="#638EC6", description="Data bar fill color")
    # icon_set
    icon_style: str = Field(
        default="3TrafficLights1",
        description="Icon set name: 3TrafficLights1, 3Arrows, 4Rating, 5Rating, etc.",
    )
    # formula / highlight
    formula: Optional[str] = Field(
        default=None,
        description='Excel formula that returns TRUE to trigger, e.g. "=$B2>100"',
    )
    fill_color: Optional[str] = Field(default="#FFFF00", description="Highlight fill color for formula/highlight type")


class DataValidationRule(BaseModel):
    """Data validation rule applied to a cell range."""

    range: str = Field(..., description='Cell range, e.g. "C2:C1000"')
    type: Literal["list", "whole", "decimal", "date", "textLength", "custom"] = Field(
        default="list",
        description=(
            "list: dropdown from comma-separated values in formula1. "
            "whole / decimal: numeric range. "
            "date: date range. "
            "textLength: max string length. "
            "custom: arbitrary formula."
        ),
    )
    formula1: str = Field(
        default="",
        description=(
            "For list: comma-separated values, e.g. 'High,Medium,Low'. "
            "For numeric/date ranges: the minimum value."
        ),
    )
    formula2: Optional[str] = Field(default=None, description="Maximum value for 'between' operators")
    operator: Optional[str] = Field(
        default=None,
        description="between, notBetween, equal, notEqual, greaterThan, lessThan, greaterThanOrEqual, lessThanOrEqual",
    )
    error_message: Optional[str] = Field(default=None, description="Error alert body text")
    error_title: Optional[str] = Field(default="Invalid Input", description="Error alert title")
    prompt_message: Optional[str] = Field(default=None, description="Input message tooltip text")
    prompt_title: Optional[str] = Field(default=None, description="Input message tooltip title")


class ChartSpec(BaseModel):
    """An embedded chart placed in a worksheet."""

    chart_type: Literal["bar", "column", "line", "pie", "area", "scatter", "doughnut"] = Field(
        default="column",
        description="bar = horizontal bars, column = vertical bars",
    )
    title: str = Field(default="", description="Chart title")
    data_range: str = Field(
        ...,
        description='Source data range including header row, e.g. "A1:C10". Sheet-qualified "Sales!A1:C10" also accepted.',
    )
    anchor_cell: str = Field(default="E2", description="Top-left cell for chart placement")
    width: float = Field(default=15.0, description="Chart width in cm (openpyxl chart units)")
    height: float = Field(default=10.0, description="Chart height in cm")
    series_names_row: bool = Field(default=True, description="First row of data_range contains series names")
    categories_col: bool = Field(default=True, description="First column of data_range contains category labels")
    show_legend: bool = Field(default=True)
    show_data_labels: bool = Field(default=False)
    style: Optional[int] = Field(default=None, description="Excel built-in chart style 1–48")


class CellMerge(BaseModel):
    """Merge a rectangular range of cells (the top-left value is kept)."""

    range: str = Field(..., description='Cell range to merge, e.g. "A1:C1"')


class NamedRange(BaseModel):
    """A workbook-scoped named range."""

    name: str = Field(..., description="Name with no spaces, e.g. 'TotalRevenue'")
    range: str = Field(
        ...,
        description="Sheet-qualified range, e.g. \"'Sales'!$B$2:$B$100\"",
    )


class RowGroup(BaseModel):
    """Group rows for Excel outline (collapsible section)."""

    start_row: int = Field(..., description="First row to group (1-based)")
    end_row: int = Field(..., description="Last row to group (1-based)")
    collapsed: bool = Field(default=False, description="Start in collapsed state")


class CellNote(BaseModel):
    """A cell comment / note."""

    cell: str = Field(..., description='Cell address, e.g. "A1"')
    note: str = Field(..., description="Comment text")
    author: str = Field(default="", description="Comment author")


class HyperlinkCell(BaseModel):
    """A cell that renders as a clickable hyperlink."""

    cell: str = Field(..., description='Cell address, e.g. "A1"')
    url: str = Field(..., description="Target URL")
    display_text: Optional[str] = Field(default=None, description="Override cell text (default: keep existing value)")


class SheetColumn(BaseModel):
    """Definition of a column in a worksheet."""

    header: str = Field(..., description="Column header text")
    width: Optional[float] = Field(default=None, description="Column width (Excel units). Auto-fit if None.")
    number_format: Optional[str] = Field(
        default=None,
        description="Excel number format, e.g. '#,##0', '0.00%', 'yyyy-mm-dd', '$#,##0.00'",
    )
    formula_template: Optional[str] = Field(
        default=None,
        description=(
            "Formula applied to every data row in this column. "
            "Use {row} for the row number: e.g. '=B{row}*C{row}'. "
            "Overrides any value supplied for this column in rows[]."
        ),
    )


class SheetData(BaseModel):
    """A single worksheet in the workbook."""

    name: str = Field(..., description="Sheet / tab name (max 31 chars)")
    columns: List[SheetColumn] = Field(default_factory=list, description="Column definitions")
    rows: List[List[Any]] = Field(
        default_factory=list,
        description=(
            "Row data. Each row is a list of cell values (str, int, float, bool, None). "
            "String values starting with '=' are written as Excel formulas. "
            "Use formula_template on SheetColumn for column-wide formula fill-down."
        ),
    )
    include_filters: bool = Field(default=True, description="Add auto-filter to header row")
    freeze_header: bool = Field(default=True, description="Freeze the top header row (sets freeze_panes to A2)")
    include_totals: bool = Field(default=False, description="Add a SUM totals row for numeric columns")

    # ── New: sheet presentation ──────────────────────────────────────────────
    tab_color: Optional[str] = Field(
        default=None,
        description='Tab color as hex "#RRGGBB", e.g. "#2563EB"',
    )
    zoom_scale: int = Field(default=100, description="Sheet zoom level (10–400)")
    freeze_panes: Optional[str] = Field(
        default=None,
        description=(
            "Custom freeze panes cell, e.g. 'B2' freezes row 1 and column A. "
            "Overrides freeze_header when set."
        ),
    )

    # ── New: rules & validation ──────────────────────────────────────────────
    conditional_formatting: List[ConditionalFormattingRule] = Field(
        default_factory=list,
        description="Conditional formatting rules applied after data is written",
    )
    data_validations: List[DataValidationRule] = Field(
        default_factory=list,
        description="Data validation rules (dropdowns, numeric/date ranges, etc.)",
    )

    # ── New: charts ──────────────────────────────────────────────────────────
    charts: List[ChartSpec] = Field(
        default_factory=list,
        description="Embedded charts placed in this worksheet",
    )

    # ── New: structure ───────────────────────────────────────────────────────
    merges: List[CellMerge] = Field(
        default_factory=list,
        description="Cell merge ranges (top-left value is kept)",
    )
    row_groups: List[RowGroup] = Field(
        default_factory=list,
        description="Row grouping for Excel outline / collapsible sections",
    )

    # ── New: annotations ────────────────────────────────────────────────────
    notes: List[CellNote] = Field(
        default_factory=list,
        description="Cell comments / notes",
    )
    hyperlinks: List[HyperlinkCell] = Field(
        default_factory=list,
        description="Cells that render as clickable hyperlinks",
    )

    # ── New: protection ──────────────────────────────────────────────────────
    protected: bool = Field(default=False, description="Enable sheet protection (prevents edits)")
    protection_password: Optional[str] = Field(
        default=None,
        description="Password to unprotect (optional — protection without password still blocks UI edits)",
    )


class SpreadsheetSpec(BaseModel):
    """
    Full specification for an Excel workbook.

    Produced by the AI caller and consumed by XlsxRenderer.
    All new fields have defaults so existing specs remain valid.
    """

    title: str = Field(..., description="Workbook title (used in summary sheet header)")
    subtitle: str = Field(default="", description="Subtitle / description")
    author: str = Field(default="Automated Project Analysis", description="Author metadata")
    date: str = Field(
        default_factory=lambda: datetime.now().strftime("%B %d, %Y"),
        description="Date metadata",
    )

    doc_type: str = Field(default="Spreadsheet", description="Document type / purpose.")
    status: Literal["Draft", "Final"] = Field(
        default="Draft",
        description="'Draft' adds a DRAFT label to the summary sheet.",
    )
    confidentiality: Literal[
        "Internal Use Only", "Confidential", "Restricted", "Public"
    ] = Field(
        default="Internal Use Only",
        description="Sensitivity label on summary sheet.",
    )

    sheets: List[SheetData] = Field(default_factory=list, description="Worksheets")
    include_summary_sheet: bool = Field(
        default=True,
        description="Auto-generate a summary cover sheet with title, author, date, and stats.",
    )
    style: SpreadsheetStyle = Field(
        default_factory=SpreadsheetStyle,
        description="Visual style: colors, fonts, sizes.",
    )

    # ── New ──────────────────────────────────────────────────────────────────
    named_ranges: List[NamedRange] = Field(
        default_factory=list,
        description="Workbook-scoped named ranges (usable in formulas across sheets)",
    )
