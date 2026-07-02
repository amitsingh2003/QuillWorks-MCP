"""
renderers/excel_renderer.py – Professional Excel workbook renderer.

Uses Microsoft Excel COM automation (pywin32) to create fully formatted
.xlsx files from a SpreadsheetSpec object.

Threading note:
    COM must be initialised on the calling thread.  ExcelRenderer.render()
    calls pythoncom.CoInitialize() / CoUninitialize() itself, so it is
    safe to call from a ThreadPoolExecutor worker thread.

Requirements:
    - Microsoft Excel installed (any recent version)
    - pywin32 package installed
    - Windows OS
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import pythoncom
import win32com.client

from models.spreadsheet_models import SheetData, SpreadsheetSpec, SpreadsheetStyle

logger = logging.getLogger(__name__)


# ── Color helper ──────────────────────────────────────────────────────────────

from core.constants import hex_to_office_color as _hex_to_rgb_int, COM_TIMEOUT


# ── Excel COM constants ──────────────────────────────────────────────────────
XL_FORMAT_XLSX = 51              # xlOpenXMLWorkbook
XL_HALIGN_CENTER = -4108         # xlCenter
XL_HALIGN_LEFT = -4131           # xlLeft
XL_HALIGN_RIGHT = -4152          # xlRight
XL_VALIGN_CENTER = -4108         # xlVAlignCenter
XL_BORDER_BOTTOM = 9             # xlEdgeBottom
XL_BORDER_TOP = 8                # xlEdgeTop
XL_BORDER_LEFT = 7               # xlEdgeLeft
XL_BORDER_RIGHT = 10             # xlEdgeRight
XL_BORDER_INSIDE_HORIZ = 12     # xlInsideHorizontal
XL_BORDER_INSIDE_VERT = 11      # xlInsideVertical
XL_CONTINUOUS = 1                # xlContinuous
XL_THIN = 2                     # xlThin
XL_HAIRLINE = 1                 # xlHairline
XL_DO_NOT_SAVE = 2              # xlDoNotSaveChanges
XL_ALERTS_FALSE = False


class ExcelRenderer:
    """
    Renders a SpreadsheetSpec to a professional .xlsx file.

    Lifecycle (one instance per render call):
        renderer = ExcelRenderer()
        path = renderer.render(spec, output_path)

    Uses COM pool for warm-start optimization when available.
    Falls back to fresh COM instance if pool acquisition fails.
    """

    # Maximum time (seconds) to wait for COM operations before aborting
    _COM_TIMEOUT = COM_TIMEOUT

    def __init__(self) -> None:
        self._app: Optional[object] = None
        self._wb: Optional[object] = None
        self._style: SpreadsheetStyle = SpreadsheetStyle()
        self._using_pool = False

    # ── Public API ────────────────────────────────────────────────────────────

    def render(
        self,
        spec: SpreadsheetSpec,
        output_path: Path,
        template_path: Optional[Path] = None,
    ) -> Path:
        """
        Render *spec* to *output_path* (.xlsx).

        Routes ALL COM operations through the dedicated STA thread.

        Args:
            spec:          Validated SpreadsheetSpec.
            output_path:   Destination .xlsx path.
            template_path: Optional .xltx template.

        Returns:
            Resolved absolute Path to the saved file.
        """
        from core.com_thread import get_com_thread
        com_thread = get_com_thread("excel")
        return com_thread.execute(self._render_on_sta, spec, output_path, template_path)

    def _render_on_sta(
        self,
        spec: SpreadsheetSpec,
        output_path: Path,
        template_path: Optional[Path] = None,
    ) -> Path:
        """Internal render logic — runs on the dedicated COM STA thread."""
        from core.hooks import get_hook_registry
        hooks = get_hook_registry()

        pythoncom.CoInitialize()
        try:
            if not spec.sheets:
                raise RuntimeError("SpreadsheetSpec has no sheets")

            hooks.emit_sync("before_render", spec=spec, app_type="excel", output_path=output_path)

            logger.info("ExcelRenderer: starting  →  %s", output_path.name)
            self._style = spec.style
            self._start_excel()
            self._open_workbook(template_path)

            # Remove default sheets (we'll add our own)
            self._remove_default_sheets()

            # Summary sheet first
            if spec.include_summary_sheet:
                self._add_summary_sheet(spec)

            # Data sheets
            for sheet_data in spec.sheets:
                self._add_data_sheet(sheet_data)

            self._save(output_path)
            result_path = output_path.resolve()
            logger.info("ExcelRenderer: saved  →  %s", result_path)

            hooks.emit_sync("after_render", spec=spec, app_type="excel", output_path=output_path, result_path=result_path)

            return result_path
        except Exception as exc:
            logger.error("ExcelRenderer failed: %s", exc, exc_info=True)
            hooks.emit_sync("on_render_error", spec=spec, app_type="excel", output_path=output_path, error=exc)
            raise RuntimeError(f"Excel workbook creation failed: {exc}") from exc
        finally:
            self._teardown()
            pythoncom.CoUninitialize()

    # ── Excel lifecycle ───────────────────────────────────────────────────────

    def _start_excel(self) -> None:
        # Try COM pool first for warm-start optimization
        try:
            from renderers.com_pool import get_com_pool
            pool = get_com_pool()
            self._app = pool._get_or_create("Excel")
            self._using_pool = True
            logger.debug("ExcelRenderer: using pooled Excel instance")
        except Exception as exc:
            logger.debug("ExcelRenderer: pool unavailable (%s), fresh instance", exc)
            self._using_pool = False
            # DispatchEx forces a brand-new Excel process instead of attaching
            # to a possibly-wedged existing one (root cause of -2146827284 hangs).
            self._app = win32com.client.DispatchEx("Excel.Application")
            self._app.Visible = False
            self._app.DisplayAlerts = XL_ALERTS_FALSE

        # Security: disable macro execution (msoAutomationSecurityForceDisable = 3)
        try:
            self._app.AutomationSecurity = 3
        except Exception:
            logger.debug("ExcelRenderer: could not set AutomationSecurity (non-fatal)")

    def _open_workbook(self, template_path: Optional[Path]) -> None:
        if template_path and template_path.exists():
            self._wb = self._app.Workbooks.Open(str(template_path.resolve()))
            logger.info("Using template: %s", template_path.name)
        else:
            # xlWBATWorksheet = -4167 — create a blank workbook WITHOUT loading
            # Normal.xltx, which can hang Excel for 60+ s if the user's template
            # or XLSTART add-ins are slow / broken.
            self._wb = self._app.Workbooks.Add(-4167)

    def _remove_default_sheets(self) -> None:
        """Remove all default sheets except one (Excel requires at least 1)."""
        while self._wb.Sheets.Count > 1:
            self._wb.Sheets(self._wb.Sheets.Count).Delete()

    def _teardown(self) -> None:
        if self._wb is not None:
            try:
                self._wb.Close(False)
            except Exception:
                pass
            self._wb = None

        if self._using_pool:
            # Release back to pool (don't quit the app)
            try:
                from renderers.com_pool import get_com_pool
                get_com_pool()._release("Excel")
            except Exception:
                pass
            self._app = None
            return

        if self._app is not None:
            try:
                self._app.Quit()
            except Exception:
                pass
            self._app = None

    # ── Summary sheet ─────────────────────────────────────────────────────────

    def _add_summary_sheet(self, spec: SpreadsheetSpec) -> None:
        """Create a premium cover/summary sheet with professional design."""
        # Reuse the first remaining default sheet or add new
        if self._wb.Sheets.Count == 1 and self._wb.Sheets(1).Name in ("Sheet1", "Sheet"):
            ws = self._wb.Sheets(1)
            ws.Name = "Summary"
        else:
            ws = self._wb.Sheets.Add(After=self._wb.Sheets(self._wb.Sheets.Count))
            ws.Name = "Summary"

        accent = _hex_to_rgb_int(self._style.accent_color)
        header_fc = _hex_to_rgb_int(self._style.header_font_color)
        text_primary = _hex_to_rgb_int("#1F2937")
        text_secondary = _hex_to_rgb_int("#4B5563")
        text_muted = _hex_to_rgb_int("#6B7280")
        surface_color = _hex_to_rgb_int("#F8FAFC")

        row = 1

        # ── Title row (merged, accent background, large text) ─────────────────
        ws.Range(ws.Cells(row, 1), ws.Cells(row, 5)).Merge()
        cell = ws.Cells(row, 1)
        cell.Value = spec.title
        cell.Font.Name = self._style.header_font
        cell.Font.Size = 20
        cell.Font.Bold = True
        cell.Font.Color = header_fc
        cell.Interior.Color = accent
        cell.HorizontalAlignment = XL_HALIGN_LEFT
        cell.VerticalAlignment = XL_VALIGN_CENTER
        # Add left padding via indent
        try:
            cell.IndentLevel = 1
        except Exception:
            pass
        ws.Rows(row).RowHeight = 50
        row += 1

        # Subtitle row (if present)
        if spec.subtitle:
            ws.Range(ws.Cells(row, 1), ws.Cells(row, 5)).Merge()
            cell = ws.Cells(row, 1)
            cell.Value = spec.subtitle
            cell.Font.Name = self._style.body_font
            cell.Font.Size = 12
            cell.Font.Italic = True
            cell.Font.Color = text_secondary
            try:
                cell.IndentLevel = 1
            except Exception:
                pass
            ws.Rows(row).RowHeight = 25
            row += 1

        # Status badge row
        if spec.status == "Draft":
            ws.Range(ws.Cells(row, 1), ws.Cells(row, 5)).Merge()
            cell = ws.Cells(row, 1)
            cell.Value = "DRAFT \u2014 FOR REVIEW ONLY"
            cell.Font.Bold = True
            cell.Font.Size = 10
            cell.Font.Color = _hex_to_rgb_int("#B91C1C")
            cell.Interior.Color = _hex_to_rgb_int("#FEF2F2")
            try:
                cell.IndentLevel = 1
            except Exception:
                pass
            ws.Rows(row).RowHeight = 22
            row += 1

        row += 1  # spacer

        # ── Document Information section ──────────────────────────────────────
        ws.Cells(row, 1).Value = "Document Information"
        ws.Cells(row, 1).Font.Bold = True
        ws.Cells(row, 1).Font.Size = 13
        ws.Cells(row, 1).Font.Color = accent
        ws.Cells(row, 1).Font.Name = self._style.header_font
        row += 1

        # Metadata in a clean two-column layout
        meta = [
            ("Document Type", spec.doc_type),
            ("Author", spec.author),
            ("Date", spec.date),
            ("Confidentiality", spec.confidentiality),
            ("Total Sheets", str(len(spec.sheets))),
        ]
        for label, value in meta:
            ws.Cells(row, 1).Value = label
            ws.Cells(row, 1).Font.Bold = True
            ws.Cells(row, 1).Font.Name = self._style.body_font
            ws.Cells(row, 1).Font.Size = 10
            ws.Cells(row, 1).Font.Color = text_secondary
            ws.Cells(row, 2).Value = value
            ws.Cells(row, 2).Font.Name = self._style.body_font
            ws.Cells(row, 2).Font.Size = 11
            ws.Cells(row, 2).Font.Color = text_primary
            # Subtle row background alternation
            if meta.index((label, value)) % 2 == 0:
                try:
                    ws.Range(ws.Cells(row, 1), ws.Cells(row, 5)).Interior.Color = surface_color
                except Exception:
                    pass
            ws.Rows(row).RowHeight = 22
            row += 1

        row += 2  # spacer

        # ── Sheet Index section ───────────────────────────────────────────────
        ws.Cells(row, 1).Value = "Contents"
        ws.Cells(row, 1).Font.Bold = True
        ws.Cells(row, 1).Font.Size = 13
        ws.Cells(row, 1).Font.Color = accent
        ws.Cells(row, 1).Font.Name = self._style.header_font
        row += 1

        # Table headers for sheet index
        index_headers = ["#", "Sheet Name", "Rows", "Columns", "Features"]
        for c, header in enumerate(index_headers, 1):
            cell = ws.Cells(row, c)
            cell.Value = header
            cell.Font.Bold = True
            cell.Font.Size = 10
            cell.Font.Name = self._style.header_font
            cell.Font.Color = text_secondary
            # Bottom border on header
            try:
                cell.Borders(XL_BORDER_BOTTOM).LineStyle = XL_CONTINUOUS
                cell.Borders(XL_BORDER_BOTTOM).Weight = XL_THIN
                cell.Borders(XL_BORDER_BOTTOM).Color = accent
            except Exception:
                pass
        ws.Rows(row).RowHeight = 22
        row += 1

        for i, sheet in enumerate(spec.sheets, 1):
            ws.Cells(row, 1).Value = i
            ws.Cells(row, 1).Font.Color = text_muted
            ws.Cells(row, 2).Value = sheet.name
            ws.Cells(row, 2).Font.Bold = True
            ws.Cells(row, 2).Font.Color = text_primary
            ws.Cells(row, 3).Value = len(sheet.rows)
            ws.Cells(row, 3).Font.Color = text_secondary
            ws.Cells(row, 4).Value = len(sheet.columns)
            ws.Cells(row, 4).Font.Color = text_secondary
            # Features column
            features = []
            if sheet.include_filters:
                features.append("Filters")
            if sheet.include_totals:
                features.append("Totals")
            if sheet.freeze_header:
                features.append("Freeze")
            ws.Cells(row, 5).Value = ", ".join(features) if features else "\u2014"
            ws.Cells(row, 5).Font.Color = text_muted
            ws.Cells(row, 5).Font.Size = 10

            # Alternating background
            if i % 2 == 0:
                try:
                    ws.Range(ws.Cells(row, 1), ws.Cells(row, 5)).Interior.Color = surface_color
                except Exception:
                    pass
            ws.Rows(row).RowHeight = 20
            row += 1

        # ── Auto-fit columns ─────────────────────────────────────────────────
        try:
            ws.Columns("A:E").AutoFit()
            # Add padding to columns
            for c in range(1, 6):
                try:
                    current_width = ws.Columns(c).ColumnWidth
                    ws.Columns(c).ColumnWidth = current_width + 3
                except Exception:
                    pass
        except Exception:
            pass

        # Remove gridlines for cleaner look
        try:
            self._app.ActiveWindow.DisplayGridlines = False
        except Exception:
            pass

    # ── Data sheets ───────────────────────────────────────────────────────────

    def _add_data_sheet(self, sheet_data: SheetData) -> None:
        """Add a professionally formatted data worksheet."""
        # Truncate sheet name to 31 chars (Excel limit)
        name = sheet_data.name[:31]
        ws = self._wb.Sheets.Add(After=self._wb.Sheets(self._wb.Sheets.Count))
        ws.Name = name

        accent = _hex_to_rgb_int(self._style.accent_color)
        header_fc = _hex_to_rgb_int(self._style.header_font_color)
        text_primary = _hex_to_rgb_int("#1F2937")
        border_color = _hex_to_rgb_int("#E5E7EB")
        alt_color = (
            _hex_to_rgb_int(self._style.alternating_row_color)
            if self._style.alternating_row_color
            else None
        )

        col_count = len(sheet_data.columns) if sheet_data.columns else (
            len(sheet_data.rows[0]) if sheet_data.rows else 0
        )

        # ── Header row (professional styling) ────────────────────────────────
        if sheet_data.columns:
            for c, col_def in enumerate(sheet_data.columns, 1):
                cell = ws.Cells(1, c)
                cell.Value = col_def.header
                cell.Font.Name = self._style.header_font
                cell.Font.Size = self._style.header_size
                cell.Font.Bold = True
                cell.Font.Color = header_fc
                cell.Interior.Color = accent
                cell.HorizontalAlignment = XL_HALIGN_CENTER
                cell.VerticalAlignment = XL_VALIGN_CENTER

                if col_def.width:
                    ws.Columns(c).ColumnWidth = col_def.width

            # Set header row height for visual breathing room
            ws.Rows(1).RowHeight = 28

            # Add bottom border to header row (accent-colored)
            try:
                header_range = ws.Range(ws.Cells(1, 1), ws.Cells(1, col_count))
                header_range.Borders(XL_BORDER_BOTTOM).LineStyle = XL_CONTINUOUS
                header_range.Borders(XL_BORDER_BOTTOM).Weight = XL_THIN
                header_range.Borders(XL_BORDER_BOTTOM).Color = accent
            except Exception:
                pass

        # ── Data rows (with proper styling) ──────────────────────────────────
        for r, row_data in enumerate(sheet_data.rows, 2):  # start at row 2
            for c, value in enumerate(row_data, 1):
                cell = ws.Cells(r, c)
                cell.Value = value
                cell.Font.Name = self._style.body_font
                cell.Font.Size = self._style.body_size
                cell.Font.Color = text_primary
                cell.VerticalAlignment = XL_VALIGN_CENTER

            # Alternating row shading (subtle, professional)
            if alt_color is not None and r % 2 == 0:
                try:
                    ws.Range(
                        ws.Cells(r, 1), ws.Cells(r, max(col_count, 1))
                    ).Interior.Color = alt_color
                except Exception:
                    pass

            # Set consistent row height
            try:
                ws.Rows(r).RowHeight = 20
            except Exception:
                pass

        # ── Subtle grid lines between rows ───────────────────────────────────
        if sheet_data.rows and col_count > 0:
            try:
                last_row = len(sheet_data.rows) + 1
                data_range = ws.Range(ws.Cells(2, 1), ws.Cells(last_row, col_count))
                # Subtle horizontal borders
                data_range.Borders(XL_BORDER_INSIDE_HORIZ).LineStyle = XL_CONTINUOUS
                data_range.Borders(XL_BORDER_INSIDE_HORIZ).Weight = XL_HAIRLINE
                data_range.Borders(XL_BORDER_INSIDE_HORIZ).Color = border_color
            except Exception:
                pass

        # ── Number formats ───────────────────────────────────────────────────
        if sheet_data.columns:
            for c, col_def in enumerate(sheet_data.columns, 1):
                if col_def.number_format:
                    last_row = len(sheet_data.rows) + 1
                    try:
                        ws.Range(
                            ws.Cells(2, c), ws.Cells(last_row, c)
                        ).NumberFormat = col_def.number_format
                    except Exception as exc:
                        logger.debug("Number format: %s", exc)

        # ── Totals row (professional styling) ────────────────────────────────
        if sheet_data.include_totals and sheet_data.rows:
            totals_row = len(sheet_data.rows) + 2
            ws.Cells(totals_row, 1).Value = "Total"
            ws.Cells(totals_row, 1).Font.Bold = True
            ws.Cells(totals_row, 1).Font.Color = accent

            for c in range(1, col_count + 1):
                # Check if the column is numeric by inspecting first data row
                if sheet_data.rows and c <= len(sheet_data.rows[0]):
                    sample = sheet_data.rows[0][c - 1]
                    if isinstance(sample, (int, float)):
                        col_letter = _col_letter(c)
                        formula = f"=SUM({col_letter}2:{col_letter}{len(sheet_data.rows) + 1})"
                        ws.Cells(totals_row, c).Formula = formula
                        ws.Cells(totals_row, c).Font.Bold = True
                        ws.Cells(totals_row, c).Font.Color = text_primary

            # Top border on totals row (accent-colored, professional)
            try:
                rng = ws.Range(
                    ws.Cells(totals_row, 1), ws.Cells(totals_row, col_count)
                )
                rng.Borders(XL_BORDER_TOP).LineStyle = XL_CONTINUOUS
                rng.Borders(XL_BORDER_TOP).Weight = XL_THIN
                rng.Borders(XL_BORDER_TOP).Color = accent
                rng.Borders(XL_BORDER_BOTTOM).LineStyle = XL_CONTINUOUS
                rng.Borders(XL_BORDER_BOTTOM).Weight = XL_THIN
                rng.Borders(XL_BORDER_BOTTOM).Color = accent
                ws.Rows(totals_row).RowHeight = 24
            except Exception:
                pass

        # ── Auto-filter & freeze ─────────────────────────────────────────────
        if sheet_data.include_filters and col_count > 0:
            try:
                header_range = ws.Range(ws.Cells(1, 1), ws.Cells(1, col_count))
                header_range.AutoFilter()
            except Exception as exc:
                logger.debug("AutoFilter: %s", exc)

        if sheet_data.freeze_header:
            try:
                ws.Activate()
                self._app.ActiveWindow.SplitRow = 1
                self._app.ActiveWindow.FreezePanes = True
            except Exception as exc:
                logger.debug("FreezePanes: %s", exc)

        # Auto-fit columns with padding for professional spacing
        if sheet_data.columns:
            for c, col_def in enumerate(sheet_data.columns, 1):
                if not col_def.width:
                    try:
                        ws.Columns(c).AutoFit()
                        # Add padding for readability
                        current_width = ws.Columns(c).ColumnWidth
                        ws.Columns(c).ColumnWidth = current_width + 3
                    except Exception:
                        pass
        else:
            try:
                ws.UsedRange.Columns.AutoFit()
                # Add padding
                for c in range(1, col_count + 1):
                    try:
                        current_width = ws.Columns(c).ColumnWidth
                        ws.Columns(c).ColumnWidth = current_width + 2
                    except Exception:
                        pass
            except Exception:
                pass

    # ── Save ──────────────────────────────────────────────────────────────────

    def _save(self, output_path: Path) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        self._wb.SaveAs(str(output_path.resolve()), XL_FORMAT_XLSX)


# ── Utility ───────────────────────────────────────────────────────────────────

def _col_letter(col_num: int) -> str:
    """Convert 1-based column number to Excel letter(s): 1→A, 27→AA."""
    result = ""
    while col_num > 0:
        col_num, remainder = divmod(col_num - 1, 26)
        result = chr(65 + remainder) + result
    return result
