"""
renderers/excel_renderer_openpyxl.py – Industry-grade Excel renderer.

Uses openpyxl so it works headless, never hangs on missing add-ins,
requires no Office install, and is roughly 10× faster than COM.

Supported features:
    - Cover / summary sheet with brand styling
    - Per-sheet styled headers, freeze panes, auto-filter, alternating rows
    - Per-column number formats and explicit / auto widths
    - SUM totals row for numeric columns
    - Formula cells (any value starting with '=')
    - Column formula fill-down via formula_template
    - Conditional formatting: color scale, data bar, icon set, formula/highlight
    - Data validation: list dropdowns, numeric / date / text-length ranges
    - Embedded charts: bar, column, line, pie, area, doughnut, scatter
    - Cell merges
    - Row grouping / outline (collapsible sections)
    - Cell comments / notes
    - Hyperlinks
    - Sheet tab color, zoom scale, custom freeze panes
    - Sheet protection (with optional password)
    - Workbook-level named ranges
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from models.spreadsheet_models import (
    ChartSpec,
    CellMerge,
    CellNote,
    ConditionalFormattingRule,
    DataValidationRule,
    HyperlinkCell,
    NamedRange,
    RowGroup,
    SheetData,
    SpreadsheetSpec,
    SpreadsheetStyle,
)

logger = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hex(color: str) -> str:
    """Normalise '#RRGGBB' or 'RRGGBB' → 'RRGGBB' (openpyxl wants no '#')."""
    return color.lstrip("#").upper() or "000000"


def _is_numeric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_range(rng: str) -> tuple[int, int, int, int]:
    """Parse 'A1:C10' or 'Sheet1!A1:C10' → (min_col, min_row, max_col, max_row)."""
    clean = rng.split("!")[-1].replace("$", "").upper().strip()
    m = re.match(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", clean)
    if not m:
        raise ValueError(f"Cannot parse range: {rng!r}")
    return (
        column_index_from_string(m.group(1)),
        int(m.group(2)),
        column_index_from_string(m.group(3)),
        int(m.group(4)),
    )


# ── Conditional Formatting ────────────────────────────────────────────────────

def _apply_conditional_formatting(ws: Worksheet, rules: List[ConditionalFormattingRule]) -> None:
    if not rules:
        return
    try:
        from openpyxl.formatting.rule import (
            ColorScaleRule, DataBarRule, IconSetRule, FormulaRule,
        )
    except ImportError:
        logger.warning("openpyxl formatting rules unavailable — skipping CF")
        return

    for rule in rules:
        try:
            if rule.type == "color_scale":
                if rule.mid_color:
                    cf = ColorScaleRule(
                        start_type="min",        start_color=_hex(rule.min_color),
                        mid_type="percentile",   mid_value=50,  mid_color=_hex(rule.mid_color),
                        end_type="max",          end_color=_hex(rule.max_color),
                    )
                else:
                    cf = ColorScaleRule(
                        start_type="min", start_color=_hex(rule.min_color),
                        end_type="max",   end_color=_hex(rule.max_color),
                    )
                ws.conditional_formatting.add(rule.range, cf)

            elif rule.type == "data_bar":
                cf = DataBarRule(
                    start_type="min", start_value=0,
                    end_type="max",   end_value=100,
                    color=_hex(rule.bar_color),
                )
                ws.conditional_formatting.add(rule.range, cf)

            elif rule.type == "icon_set":
                cf = IconSetRule(
                    icon_style=rule.icon_style,
                    type="percent",
                    values=[0, 33, 67],
                )
                ws.conditional_formatting.add(rule.range, cf)

            elif rule.type in ("formula", "highlight"):
                if not rule.formula:
                    continue
                fill = PatternFill("solid", fgColor=_hex(rule.fill_color or "#FFFF00"))
                cf = FormulaRule(formula=[rule.formula], fill=fill)
                ws.conditional_formatting.add(rule.range, cf)

        except Exception as exc:
            logger.debug("CF rule on %s failed (non-fatal): %s", rule.range, exc)


# ── Data Validation ───────────────────────────────────────────────────────────

def _apply_data_validations(ws: Worksheet, rules: List[DataValidationRule]) -> None:
    if not rules:
        return
    try:
        from openpyxl.worksheet.datavalidation import DataValidation
    except ImportError:
        logger.warning("openpyxl DataValidation unavailable — skipping")
        return

    for dv_rule in rules:
        try:
            if dv_rule.type == "list":
                formula = f'"{dv_rule.formula1}"'
                dv = DataValidation(type="list", formula1=formula, allow_blank=True)
            elif dv_rule.type in ("whole", "decimal"):
                dv = DataValidation(
                    type=dv_rule.type,
                    operator=dv_rule.operator or "between",
                    formula1=dv_rule.formula1 or "0",
                    formula2=dv_rule.formula2,
                    allow_blank=True,
                )
            elif dv_rule.type == "date":
                dv = DataValidation(
                    type="date",
                    operator=dv_rule.operator or "between",
                    formula1=dv_rule.formula1,
                    formula2=dv_rule.formula2,
                    allow_blank=True,
                )
            elif dv_rule.type == "textLength":
                dv = DataValidation(
                    type="textLength",
                    operator=dv_rule.operator or "lessThan",
                    formula1=dv_rule.formula1 or "255",
                    allow_blank=True,
                )
            elif dv_rule.type == "custom":
                dv = DataValidation(type="custom", formula1=dv_rule.formula1, allow_blank=True)
            else:
                continue

            if dv_rule.error_message:
                dv.error = dv_rule.error_message
                dv.errorTitle = dv_rule.error_title or "Invalid Input"
                dv.showErrorMessage = True
            if dv_rule.prompt_message:
                dv.prompt = dv_rule.prompt_message
                dv.promptTitle = dv_rule.prompt_title or ""
                dv.showInputMessage = True

            dv.sqref = dv_rule.range
            ws.add_data_validation(dv)

        except Exception as exc:
            logger.debug("Data validation on %s failed (non-fatal): %s", dv_rule.range, exc)


# ── Charts ────────────────────────────────────────────────────────────────────

def _add_charts(ws: Worksheet, charts: List[ChartSpec]) -> None:
    if not charts:
        return
    try:
        from openpyxl.chart import (
            AreaChart, BarChart, DoughnutChart, LineChart,
            PieChart, Reference, ScatterChart,
        )
    except ImportError:
        logger.warning("openpyxl chart module unavailable — skipping charts")
        return

    for spec in charts:
        try:
            min_col, min_row, max_col, max_row = _parse_range(spec.data_range)

            if spec.chart_type == "column":
                chart = BarChart()
                chart.type = "col"
                chart.grouping = "clustered"
            elif spec.chart_type == "bar":
                chart = BarChart()
                chart.type = "bar"
                chart.grouping = "clustered"
            elif spec.chart_type == "line":
                chart = LineChart()
            elif spec.chart_type == "pie":
                chart = PieChart()
            elif spec.chart_type == "area":
                chart = AreaChart()
                chart.grouping = "standard"
            elif spec.chart_type == "doughnut":
                chart = DoughnutChart()
            elif spec.chart_type == "scatter":
                chart = ScatterChart()
            else:
                chart = BarChart()
                chart.type = "col"

            chart.title = spec.title or None

            if spec.style:
                chart.style = spec.style

            if not spec.show_legend:
                chart.legend = None

            if spec.chart_type == "scatter":
                from openpyxl.chart import Series
                x_ref = Reference(ws, min_col=min_col, min_row=min_row + 1, max_row=max_row)
                for col in range(min_col + 1, max_col + 1):
                    y_ref = Reference(ws, min_col=col, min_row=min_row, max_row=max_row)
                    series = Series(y_ref, x_ref, title_from_data=spec.series_names_row)
                    chart.series.append(series)
            else:
                data_ref = Reference(
                    ws,
                    min_col=min_col, min_row=min_row,
                    max_col=max_col, max_row=max_row,
                )
                chart.add_data(data_ref, titles_from_data=spec.series_names_row)

                if spec.chart_type in ("pie", "doughnut"):
                    cat_start = min_row + (1 if spec.series_names_row else 0)
                    cats = Reference(ws, min_col=min_col, min_row=cat_start, max_row=max_row)
                    chart.set_categories(cats)
                elif spec.categories_col:
                    cat_start = min_row + (1 if spec.series_names_row else 0)
                    cats = Reference(ws, min_col=min_col, min_row=cat_start, max_row=max_row)
                    chart.set_categories(cats)

            if spec.show_data_labels:
                try:
                    from openpyxl.chart.label import DataLabel
                    chart.dataLabels = DataLabel(showVal=True)
                except Exception:
                    pass

            chart.width  = spec.width
            chart.height = spec.height
            ws.add_chart(chart, spec.anchor_cell)

        except Exception as exc:
            logger.debug("Chart '%s' failed (non-fatal): %s", spec.title, exc)


# ── Other sheet-level helpers ─────────────────────────────────────────────────

def _apply_merges(ws: Worksheet, merges: List[CellMerge]) -> None:
    for m in merges:
        try:
            ws.merge_cells(m.range)
        except Exception as exc:
            logger.debug("Merge %s failed (non-fatal): %s", m.range, exc)


def _apply_row_groups(ws: Worksheet, groups: List[RowGroup]) -> None:
    if not groups:
        return
    ws.sheet_properties.outlinePr.summaryBelow = False
    for g in groups:
        for row in range(g.start_row, g.end_row + 1):
            ws.row_dimensions[row].outline_level = 1
            if g.collapsed:
                ws.row_dimensions[row].hidden = True


def _add_notes(ws: Worksheet, notes: List[CellNote]) -> None:
    if not notes:
        return
    try:
        from openpyxl.comments import Comment
    except ImportError:
        return
    for n in notes:
        try:
            comment = Comment(n.note, n.author or "MCP")
            ws[n.cell].comment = comment
        except Exception as exc:
            logger.debug("Note on %s failed (non-fatal): %s", n.cell, exc)


def _add_hyperlinks(ws: Worksheet, hyperlinks: List[HyperlinkCell]) -> None:
    for h in hyperlinks:
        try:
            cell = ws[h.cell]
            if h.display_text is not None:
                cell.value = h.display_text
            cell.hyperlink = h.url
            cell.style = "Hyperlink"
        except Exception as exc:
            logger.debug("Hyperlink on %s failed (non-fatal): %s", h.cell, exc)


def _apply_named_ranges(wb: Workbook, named_ranges: list) -> None:
    if not named_ranges:
        return
    try:
        from openpyxl.workbook.defined_name import DefinedName
        for nr in named_ranges:
            try:
                defn = DefinedName(name=nr.name, attr_text=nr.range)
                wb.defined_names.add(defn)
            except Exception as exc:
                logger.debug("Named range '%s' failed (non-fatal): %s", nr.name, exc)
    except ImportError:
        logger.debug("DefinedName unavailable in this openpyxl version — skipping named ranges")


# ── Main renderer ─────────────────────────────────────────────────────────────

class XlsxRenderer:
    """Industry-grade pure-Python Excel renderer."""

    def __init__(self) -> None:
        self._style: SpreadsheetStyle = SpreadsheetStyle()

    # ── Public API ────────────────────────────────────────────────────────────

    def render(
        self,
        spec: SpreadsheetSpec,
        output_path: Path,
        template_path: Optional[Path] = None,
    ) -> Path:
        from core.hooks import get_hook_registry
        hooks = get_hook_registry()

        if not spec.sheets:
            raise RuntimeError("SpreadsheetSpec has no sheets")

        output_path = Path(output_path)
        self._style = spec.style

        hooks.emit_sync("before_render", spec=spec, app_type="excel", output_path=output_path)
        logger.info("XlsxRenderer: starting → %s", output_path.name)

        try:
            if template_path and Path(template_path).exists():
                wb = load_workbook(str(template_path))
                for name in list(wb.sheetnames):
                    del wb[name]
            else:
                wb = Workbook()
                if "Sheet" in wb.sheetnames:
                    del wb["Sheet"]

            if spec.include_summary_sheet:
                self._add_summary_sheet(wb, spec)

            for sheet_data in spec.sheets:
                self._add_data_sheet(wb, sheet_data)

            _apply_named_ranges(wb, spec.named_ranges)

            output_path.parent.mkdir(parents=True, exist_ok=True)
            wb.save(str(output_path))
            result = output_path.resolve()
            logger.info("XlsxRenderer: saved → %s", result)
            hooks.emit_sync(
                "after_render", spec=spec, app_type="excel",
                output_path=output_path, result_path=result,
            )
            return result

        except Exception as exc:
            logger.error("XlsxRenderer failed: %s", exc, exc_info=True)
            hooks.emit_sync(
                "on_render_error", spec=spec, app_type="excel",
                output_path=output_path, error=exc,
            )
            raise RuntimeError(f"Excel workbook creation failed: {exc}") from exc

    # ── Summary sheet ─────────────────────────────────────────────────────────

    def _add_summary_sheet(self, wb: Workbook, spec: SpreadsheetSpec) -> None:
        ws = wb.create_sheet("Summary", 0)
        style = self._style

        accent = _hex(style.accent_color)
        header_color = _hex(style.header_font_color)

        title_font   = Font(name=style.header_font, size=24, bold=True,  color=header_color)
        sub_font     = Font(name=style.body_font,   size=12, italic=True, color=header_color)
        section_font = Font(name=style.header_font, size=13, bold=True,  color=accent)
        label_font   = Font(name=style.body_font,   size=11, bold=True)
        value_font   = Font(name=style.body_font,   size=11)
        meta_font    = Font(name=style.body_font,   size=9,  color="666666")

        accent_fill = PatternFill("solid", fgColor=accent)
        light_fill  = PatternFill("solid", fgColor=_hex(style.alternating_row_color or "F2F7FC"))

        # Title row
        ws.merge_cells(start_row=2, start_column=2, end_row=2, end_column=6)
        ws.row_dimensions[2].height = 50
        c = ws.cell(row=2, column=2, value=spec.title)
        c.font      = title_font
        c.fill      = accent_fill
        c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        for col in range(3, 7):
            ws.cell(row=2, column=col).fill = accent_fill

        # Subtitle
        if spec.subtitle:
            ws.merge_cells(start_row=3, start_column=2, end_row=3, end_column=6)
            ws.row_dimensions[3].height = 28
            c = ws.cell(row=3, column=2, value=spec.subtitle)
            c.font      = sub_font
            c.fill      = accent_fill
            c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
            for col in range(3, 7):
                ws.cell(row=3, column=col).fill = accent_fill

        # Status badge
        row = 5
        if spec.status == "Draft":
            ws.cell(row=row, column=2, value="DRAFT").font = Font(
                name=style.header_font, size=12, bold=True, color="FFFFFF"
            )
            ws.cell(row=row, column=2).fill      = PatternFill("solid", fgColor="C0392B")
            ws.cell(row=row, column=2).alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[row].height = 22
            row += 1

        ws.cell(row=row, column=2, value=f"Confidentiality: {spec.confidentiality}").font = meta_font
        row += 2

        # Document information block
        info_header = ws.cell(row=row, column=2, value="Document Information")
        info_header.font = section_font
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=6)
        row += 1

        info_rows = [
            ("Type",         spec.doc_type),
            ("Author",       spec.author),
            ("Date",         spec.date),
            ("Total Sheets", str(len(spec.sheets))),
        ]
        for label, value in info_rows:
            lcell = ws.cell(row=row, column=2, value=label)
            lcell.font = label_font
            lcell.fill = light_fill
            vcell = ws.cell(row=row, column=3, value=value)
            vcell.font = value_font
            ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=6)
            row += 1

        # Sheets overview
        row += 1
        ws.cell(row=row, column=2, value="Sheets in This Workbook").font = section_font
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=6)
        row += 1

        col_headers = ["Sheet", "Rows", "Columns", "Filters", "Features"]
        for i, h in enumerate(col_headers, start=2):
            c = ws.cell(row=row, column=i, value=h)
            c.font      = Font(name=style.header_font, size=11, bold=True, color=header_color)
            c.fill      = accent_fill
            c.alignment = Alignment(horizontal="center", vertical="center")
        row += 1

        for i, sheet in enumerate(spec.sheets):
            features = []
            if sheet.include_totals:         features.append("Totals")
            if sheet.conditional_formatting: features.append(f"{len(sheet.conditional_formatting)} CF rules")
            if sheet.data_validations:       features.append(f"{len(sheet.data_validations)} validations")
            if sheet.charts:                 features.append(f"{len(sheet.charts)} charts")
            if sheet.protected:              features.append("Protected")

            ws.cell(row=row, column=2, value=sheet.name).font        = value_font
            ws.cell(row=row, column=3, value=len(sheet.rows)).font   = value_font
            ws.cell(row=row, column=4, value=len(sheet.columns)).font = value_font
            ws.cell(row=row, column=5, value="Yes" if sheet.include_filters else "No").font = value_font
            ws.cell(row=row, column=6, value=", ".join(features) or "—").font = value_font
            for col in range(2, 7):
                ws.cell(row=row, column=col).alignment = Alignment(
                    horizontal="center" if col > 2 else "left"
                )
                if i % 2 == 0 and style.alternating_row_color:
                    ws.cell(row=row, column=col).fill = light_fill
            row += 1

        ws.column_dimensions["A"].width = 2
        ws.column_dimensions["B"].width = 28
        for letter in ("C", "D", "E", "F"):
            ws.column_dimensions[letter].width = 16

        ws.sheet_view.showGridLines = False
        ws.sheet_view.zoomScale = 110

    # ── Data sheet ────────────────────────────────────────────────────────────

    def _add_data_sheet(self, wb: Workbook, sheet: SheetData) -> None:
        # Sanitise tab name (Excel: max 31 chars, no \ / ? * [ ] :)
        safe_name = sheet.name[:31]
        for bad in "\\/?*[]:":
            safe_name = safe_name.replace(bad, "_")
        base = safe_name
        n = 2
        while safe_name in wb.sheetnames:
            suffix = f"_{n}"
            safe_name = base[: 31 - len(suffix)] + suffix
            n += 1

        ws = wb.create_sheet(safe_name)
        style = self._style

        accent = _hex(style.accent_color)
        header_color = _hex(style.header_font_color)
        header_font = Font(name=style.header_font, size=style.header_size, bold=True, color=header_color)
        body_font   = Font(name=style.body_font,   size=style.body_size)
        totals_font = Font(name=style.body_font,   size=style.body_size, bold=True)

        header_fill = PatternFill("solid", fgColor=accent)
        alt_fill = (
            PatternFill("solid", fgColor=_hex(style.alternating_row_color))
            if style.alternating_row_color else None
        )
        thin        = Side(style="thin", color="DDDDDD")
        cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)

        # Tab color
        if sheet.tab_color:
            ws.sheet_properties.tabColor = _hex(sheet.tab_color)

        # Header row
        if sheet.columns:
            headers = [col.header for col in sheet.columns]
        elif sheet.rows:
            headers = [f"Column {i + 1}" for i in range(len(sheet.rows[0]))]
        else:
            headers = []

        for col_idx, header in enumerate(headers, start=1):
            c = ws.cell(row=1, column=col_idx, value=header)
            c.font      = header_font
            c.fill      = header_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border    = cell_border
        ws.row_dimensions[1].height = 24

        # Data rows
        num_cols = max(len(sheet.columns), len(sheet.rows[0]) if sheet.rows else 0)
        for r_offset, row_values in enumerate(sheet.rows):
            row_idx = r_offset + 2
            for c_offset in range(max(len(row_values), len(headers))):
                col_idx = c_offset + 1
                col_def = sheet.columns[c_offset] if c_offset < len(sheet.columns) else None

                # formula_template takes priority over row data
                if col_def and col_def.formula_template:
                    value = col_def.formula_template.replace("{row}", str(row_idx))
                elif c_offset < len(row_values):
                    value = row_values[c_offset]
                else:
                    value = None

                cell        = ws.cell(row=row_idx, column=col_idx, value=value)
                cell.font   = body_font
                cell.border = cell_border
                if alt_fill is not None and r_offset % 2 == 1:
                    cell.fill = alt_fill

                if col_def and col_def.number_format:
                    cell.number_format = col_def.number_format

                if _is_numeric(value):
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")

        last_data_row = 1 + len(sheet.rows)

        # Totals row
        if sheet.include_totals and sheet.rows and headers:
            tot_row = last_data_row + 1
            for col_idx in range(1, len(headers) + 1):
                values_in_col  = [r[col_idx - 1] for r in sheet.rows if col_idx - 1 < len(r)]
                numeric_count  = sum(1 for v in values_in_col if _is_numeric(v))
                cell           = ws.cell(row=tot_row, column=col_idx)
                cell.font      = totals_font
                cell.border    = Border(top=Side(style="medium", color=accent), bottom=thin)
                if col_idx == 1:
                    cell.value     = "Total"
                    cell.alignment = Alignment(horizontal="left", vertical="center")
                elif numeric_count > 0:
                    col_letter = get_column_letter(col_idx)
                    cell.value     = f"=SUM({col_letter}2:{col_letter}{last_data_row})"
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                    if col_idx - 1 < len(sheet.columns) and sheet.columns[col_idx - 1].number_format:
                        cell.number_format = sheet.columns[col_idx - 1].number_format
            last_data_row = tot_row

        # Auto-filter
        if sheet.include_filters and headers:
            last_col_letter = get_column_letter(len(headers))
            ws.auto_filter.ref = f"A1:{last_col_letter}{max(1, last_data_row)}"

        # Freeze panes (custom overrides freeze_header)
        if sheet.freeze_panes:
            ws.freeze_panes = sheet.freeze_panes
        elif sheet.freeze_header and headers:
            ws.freeze_panes = "A2"

        # Column widths (explicit or auto-fit by max content length)
        for c_idx, col in enumerate(sheet.columns, start=1):
            letter = get_column_letter(c_idx)
            if col.width is not None:
                ws.column_dimensions[letter].width = col.width
                continue
            max_len = len(col.header) if col.header else 8
            for r in sheet.rows[:200]:
                if c_idx - 1 < len(r):
                    v = r[c_idx - 1]
                    if v is None:
                        continue
                    text_len = len(f"{v}")
                    if text_len > max_len:
                        max_len = text_len
            ws.column_dimensions[letter].width = min(max(max_len + 2, 10), 60)

        # Zoom
        ws.sheet_view.zoomScale = max(10, min(400, sheet.zoom_scale))

        # ── Apply advanced features ──────────────────────────────────────────
        _apply_merges(ws, sheet.merges)
        _apply_row_groups(ws, sheet.row_groups)
        _apply_conditional_formatting(ws, sheet.conditional_formatting)
        _apply_data_validations(ws, sheet.data_validations)
        _add_charts(ws, sheet.charts)
        _add_notes(ws, sheet.notes)
        _add_hyperlinks(ws, sheet.hyperlinks)

        # Sheet protection
        if sheet.protected:
            ws.protection.sheet = True
            if sheet.protection_password:
                ws.protection.password = sheet.protection_password
