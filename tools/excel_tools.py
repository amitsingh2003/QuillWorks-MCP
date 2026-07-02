"""
tools/excel_tools.py – Excel workbook creation and preview tools.

Provides the same approval workflow as Word tools:
  - create_excel_document    → direct render to Downloads
  - preview_excel_document   → render to temp for review
  - scan_and_preview_excel   → scan workspace + auto-build spec + preview

Integrations:
  - RAG engine: retrieves relevant content chunks for data enrichment
  - Code Intel: AST-extracted structure for code inventory sheets
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings
from core.hooks import get_hook_registry
from core.progress import emit, fail_job, finish_job, new_job
from models.spreadsheet_models import (
    ChartSpec,
    ConditionalFormattingRule,
    DataValidationRule,
    SheetColumn,
    SheetData,
    SpreadsheetSpec,
)
# ExcelRenderer imported lazily in _get_excel_renderer() to defer win32com load
from tools.workspace_tools import scan_workspace_impl

from core.constants import PREVIEW_DIR as _PREVIEW_DIR, SOURCE_EXTS as _SOURCE_EXTS, CONFIG_EXTS as _CONFIG_EXTS, DOC_EXTS as _DOC_EXTS

logger = logging.getLogger(__name__)


def _get_excel_renderer():
    """Return the Excel renderer.

    Defaults to the pure-Python openpyxl engine (`XlsxRenderer`) because COM
    Excel is fragile (hangs on stale instances, missing Normal.xltx, hidden
    dialogs).  Set env var MS_MCP_EXCEL_ENGINE=com to force the legacy COM
    renderer (still needed for advanced features like native chart insertion).
    """
    import os
    engine = os.environ.get("MS_MCP_EXCEL_ENGINE", "openpyxl").lower()
    if engine == "com":
        from renderers.excel_renderer import ExcelRenderer
        return ExcelRenderer()
    from renderers.excel_renderer_openpyxl import XlsxRenderer
    return XlsxRenderer()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _spec_to_preview_summary(spec: SpreadsheetSpec, file_path: Path) -> dict[str, Any]:
    """Build a human-readable preview summary dict."""
    return {
        "preview_ready": True,
        "temp_path": str(file_path),
        "file_size_kb": round(file_path.stat().st_size / 1024, 1),
        "file_type": "xlsx",
        "document": {
            "title": spec.title,
            "subtitle": spec.subtitle,
            "author": spec.author,
            "date": spec.date,
            "doc_type": spec.doc_type,
            "status": spec.status,
            "confidentiality": spec.confidentiality,
            "include_summary_sheet": spec.include_summary_sheet,
            "total_sheets": len(spec.sheets),
            "sheets": [
                {
                    "name": s.name,
                    "columns": len(s.columns),
                    "rows": len(s.rows),
                    "has_filters": s.include_filters,
                    "has_totals": s.include_totals,
                }
                for s in spec.sheets
            ],
        },
        "style": {
            "accent_color": spec.style.accent_color,
            "header_font": spec.style.header_font,
            "body_font": spec.style.body_font,
            "body_size_pt": spec.style.body_size,
        },
        "instructions": (
            "Review the details above. "
            "✓ To SAVE: call approve_document(temp_path, output_filename). "
            "✗ To CHANGE: modify the spec and call preview_excel_document again."
        ),
    }


async def _render_excel_to_temp(spec: SpreadsheetSpec) -> Path:
    """Render spec to a uniquely-named temp file and return its path."""
    _PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    # Pre-flight: ensure disk has enough space
    from core.sandbox import check_disk_space
    check_disk_space(_PREVIEW_DIR)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_path = _PREVIEW_DIR / f"preview_{ts}.xlsx"

    renderer = _get_excel_renderer()
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, lambda: renderer.render(spec, temp_path, None)
    )


def _apply_excel_style_hints(spec, style_hints: str) -> None:
    """Apply style_hints (color/font) to SpreadsheetSpec.style, matching PPT logic."""
    if not style_hints:
        return
    import re
    text = style_hints.lower().strip()

    _COLOR_NAMES = {
        "red": "#DC2626", "green": "#059669", "blue": "#2563EB",
        "purple": "#7C3AED", "orange": "#EA580C", "teal": "#0D9488",
        "pink": "#DB2777", "amber": "#D97706", "indigo": "#4F46E5",
        "cyan": "#06B6D4", "navy": "#1B365D",
    }

    # Hex color
    hex_match = re.search(r"#([0-9a-fA-F]{6})", style_hints)
    if hex_match:
        spec.style.accent_color = f"#{hex_match.group(1).upper()}"
    else:
        for name, hex_val in _COLOR_NAMES.items():
            if name in text:
                spec.style.accent_color = hex_val
                break

    # Font override
    _FONT_NAMES = ["arial", "segoe ui", "georgia", "times new roman", "consolas", "calibri"]
    for font in _FONT_NAMES:
        if font in text:
            proper = font.title()
            spec.style.header_font = proper
            spec.style.body_font = proper
            break


# ── doc_type → sheet template + audience scaling ─────────────────────────────
#
# Each value is the ordered list of sheet keys to include for that doc_type.
# Use "*" as a wildcard to include every key built. "profile" is always kept
# when available (provides project context regardless of audience).
_EXCEL_DOC_TYPE_TEMPLATES: dict[str, list[str]] = {
    "file / code inventory":            ["all_files", "file_stats", "source_files", "code_structure", "components", "dependencies", "profile"],
    "file inventory":                   ["all_files", "file_stats", "source_files", "code_structure", "components", "dependencies", "profile"],
    "test case summary":                ["all_files", "file_stats", "components", "profile"],
    "api endpoint catalog":             ["components", "dependencies", "code_structure", "profile"],
    "api catalog":                      ["components", "dependencies", "code_structure", "profile"],
    "dependency matrix":                ["dependencies", "code_structure", "file_stats", "profile"],
    "sprint metrics / burndown data":   ["file_stats", "components", "profile"],
    "sprint metrics":                   ["file_stats", "components", "profile"],
    "configuration audit":              ["file_stats", "dependencies", "profile"],
    "config audit":                     ["file_stats", "dependencies", "profile"],
}

# Per-audience row-count scaling. Executives get a condensed view; new hires
# get the full picture.
_AUDIENCE_ROW_SCALE: dict[str, float] = {
    "c-suite / leadership":        0.4,
    "c-suite":                     0.4,
    "leadership":                  0.4,
    "clients / external partners": 0.6,
    "clients":                     0.6,
    "cross-functional / mixed team": 0.85,
    "cross-functional":            0.85,
    "auditors / compliance":       1.0,
    "auditors":                    1.0,
    "development team":            1.0,
    "developers":                  1.0,
    "new team members / onboarding": 1.2,
    "onboarding":                  1.2,
}


def _resolve_excel_template(doc_type: str) -> list[str]:
    """Resolve a user-facing doc_type label to a list of sheet keys."""
    if not doc_type:
        return ["*"]
    key = doc_type.lower().strip()
    if key in _EXCEL_DOC_TYPE_TEMPLATES:
        return _EXCEL_DOC_TYPE_TEMPLATES[key]
    # Fuzzy prefix match — handles "API Endpoint Catalog (Excel)" etc.
    for tmpl_key, value in _EXCEL_DOC_TYPE_TEMPLATES.items():
        if key.startswith(tmpl_key) or tmpl_key.startswith(key):
            return value
    return ["*"]


def _audience_row_scale(audience: str) -> float:
    """Return a 0.4–1.2 row-cap scale for the given audience label."""
    if not audience:
        return 1.0
    key = audience.lower().strip()
    if key in _AUDIENCE_ROW_SCALE:
        return _AUDIENCE_ROW_SCALE[key]
    for aud_key, scale in _AUDIENCE_ROW_SCALE.items():
        if key.startswith(aud_key) or aud_key.startswith(key):
            return scale
    return 1.0


def _build_excel_spec_from_scan(
    workspace_data: dict,
    doc_type: str = "",
    audience: str = "",
) -> tuple:
    """
    Build a SpreadsheetSpec from workspace scan data.

    Uses hybrid search for intelligent content retrieval and
    professional templates for design.

    Args:
        workspace_data: Output of scan_workspace_impl.
        doc_type:       User-selected document type (e.g. "API Endpoint Catalog");
                        filters which sheets are built.
        audience:       Target audience label; scales per-sheet row caps.

    Returns (SpreadsheetSpec, profile) tuple.
    """
    project_name = workspace_data.get("project_name", "Unknown Project")
    files = workspace_data.get("files", [])
    row_scale = _audience_row_scale(audience)

    source_files = [f for f in files if f.get("extension", "").lower() in _SOURCE_EXTS]
    config_files = [f for f in files if f.get("extension", "").lower() in _CONFIG_EXTS]
    doc_files    = [f for f in files if f.get("extension", "").lower() in _DOC_EXTS]
    other_files  = [f for f in files
                    if f not in source_files and f not in config_files and f not in doc_files]

    # --- RAG + Code Intel integration (best-effort) ---
    # v2: Uses smart_content for project profiling + multi-query RAG
    code_intel_data: dict = {}
    profile = None
    try:
        from cache.smart_content import detect_project_profile
        from cache.code_intel import extract_workspace_intel
        file_dicts = [
            {"path": f.get("path", ""), "name": f.get("name", ""), "content": f.get("content", "")}
            for f in files if f.get("content")
        ]
        code_intel_data = extract_workspace_intel(file_dicts)
        profile = detect_project_profile(files, workspace_data)
    except Exception as exc:
        logger.debug("Code intel / profile enrichment failed (non-fatal): %s", exc)

    # ── Content retrieval via Hybrid Search Engine ─────────────────────────
    rag_components: list = []
    rag_dependencies: list = []
    workspace_path = workspace_data.get("workspace_path", ".")

    from cache.hybrid_search import get_hybrid_engine

    hybrid_engine = get_hybrid_engine(workspace_path)

    # Bounded wait for a background index build instead of a blocking rebuild —
    # a cold engine rebuild can take minutes on AV/cloud-synced disks and would
    # hang the client. Degrade to non-hybrid content if it isn't ready in time.
    if not hybrid_engine.is_indexed:
        import time as _t
        _wait_s = float(getattr(settings, "hybrid_index_wait_s", 30) or 30)
        if hybrid_engine.indexing_in_progress:
            _deadline = _t.monotonic() + _wait_s
            while not hybrid_engine.is_indexed and _t.monotonic() < _deadline:
                _t.sleep(0.5)
        if not hybrid_engine.is_indexed:
            logger.warning(
                "Hybrid index not ready after %.0fs — building from non-hybrid "
                "scan content (cold-start degrade).", _wait_s,
            )

    if hybrid_engine.is_indexed:
        comp_results = hybrid_engine.search(
            "class function handler service controller module export component",
            top_k=12,
        )
        for r in comp_results:
            snippet = r.text[:180].replace("\n", " ").strip()
            rag_components.append([
                r.file_name,
                r.file_path,
                snippet,
                round(r.score, 4),
            ])

        dep_results = hybrid_engine.search(
            "dependencies requirements packages imports version library",
            top_k=10,
        )
        for r in dep_results:
            snippet = r.text[:180].replace("\n", " ").strip()
            rag_dependencies.append([
                r.file_name,
                r.file_path,
                snippet,
                round(r.score, 4),
            ])

        logger.info(
            "Excel hybrid search: %d components, %d dependencies retrieved.",
            len(rag_components), len(rag_dependencies),
        )

    # Apply professional template
    try:
        from templates.professional_themes import get_excel_theme, apply_theme_to_excel_style
        from models.spreadsheet_models import SpreadsheetStyle
        theme = get_excel_theme("default")
        style_dict = apply_theme_to_excel_style(theme)
    except Exception:
        style_dict = {}

    sheets: list[SheetData] = []
    sheet_keys: list[str] = []

    # Row caps scale with audience (executives get a condensed view)
    _all_files_cap     = max(20, int(round(2000 * row_scale)))
    _source_files_cap  = max(15, int(round(500 * row_scale)))
    _code_struct_cap   = max(10, int(round(50 * row_scale)))
    _rag_cap           = max(5,  int(round(12 * row_scale)))

    # Sheet 1: All Files
    file_columns = [
        SheetColumn(header="File Path", width=45),
        SheetColumn(header="File Name", width=25),
        SheetColumn(header="Extension", width=12),
        SheetColumn(header="Size (bytes)", number_format="#,##0"),
        SheetColumn(header="Category"),
    ]
    file_rows = []
    for f in files[:_all_files_cap]:
        ext = f.get("extension", "").lower()
        if ext in _SOURCE_EXTS:
            cat = "Source"
        elif ext in _CONFIG_EXTS:
            cat = "Config"
        elif ext in _DOC_EXTS:
            cat = "Documentation"
        else:
            cat = "Other"
        file_rows.append([
            f.get("path", ""),
            f.get("name", ""),
            f.get("extension", ""),
            f.get("size_bytes", 0),
            cat,
        ])

    _file_last_row = max(2, len(file_rows) + 1)
    sheets.append(SheetData(
        name="All Files",
        columns=file_columns,
        rows=file_rows,
        include_filters=True,
        freeze_header=True,
        include_totals=False,
        tab_color="#1E3A5F",
        conditional_formatting=[
            # Data bar on Size column (D) so large files stand out immediately
            ConditionalFormattingRule(
                range=f"D2:D{_file_last_row}",
                type="data_bar",
                bar_color="#638EC6",
            ),
        ],
        data_validations=[
            # Dropdown on Category column keeps data clean when users edit
            DataValidationRule(
                range=f"E2:E{_file_last_row}",
                type="list",
                formula1="Source,Config,Documentation,Other",
                prompt_title="File Category",
                prompt_message="Select the correct file category",
            ),
        ],
    ))
    sheet_keys.append("all_files")

    # Sheet 2: File Statistics
    stat_columns = [
        SheetColumn(header="Category", width=20),
        SheetColumn(header="Count", number_format="#,##0"),
        SheetColumn(header="Total Size (bytes)", number_format="#,##0"),
    ]
    categories = [
        ("Source Files", source_files),
        ("Config Files", config_files),
        ("Documentation", doc_files),
        ("Other", other_files),
    ]
    stat_rows = []
    for cat_name, cat_files in categories:
        total_size = sum(f.get("size_bytes", 0) for f in cat_files)
        stat_rows.append([cat_name, len(cat_files), total_size])

    _stat_last_row = len(stat_rows) + 1  # header + data rows
    sheets.append(SheetData(
        name="File Statistics",
        columns=stat_columns,
        rows=stat_rows,
        include_filters=False,
        freeze_header=True,
        include_totals=True,
        tab_color="#059669",
        conditional_formatting=[
            # Red→green color scale on Count so at-a-glance distribution is clear
            ConditionalFormattingRule(
                range=f"B2:B{_stat_last_row}",
                type="color_scale",
                min_color="#FFFFFF",
                mid_color=None,
                max_color="#2563EB",
            ),
            # Same for Total Size
            ConditionalFormattingRule(
                range=f"C2:C{_stat_last_row}",
                type="color_scale",
                min_color="#FFFFFF",
                mid_color=None,
                max_color="#059669",
            ),
        ],
        charts=[
            # Column chart: file count by category — placed to the right of data
            ChartSpec(
                chart_type="column",
                title="Files by Category",
                data_range=f"A1:B{_stat_last_row}",
                anchor_cell="E1",
                width=14,
                height=9,
                show_data_labels=True,
                style=10,
            ),
        ],
    ))
    sheet_keys.append("file_stats")

    # Sheet 3: Source File Details (if any)
    if source_files:
        src_columns = [
            SheetColumn(header="Path", width=45),
            SheetColumn(header="Name", width=25),
            SheetColumn(header="Extension", width=12),
            SheetColumn(header="Size (bytes)", number_format="#,##0"),
        ]
        src_rows = [
            [f.get("path", ""), f.get("name", ""), f.get("extension", ""), f.get("size_bytes", 0)]
            for f in source_files[:_source_files_cap]
        ]
        _src_last_row = max(2, len(src_rows) + 1)
        sheets.append(SheetData(
            name="Source Files",
            columns=src_columns,
            rows=src_rows,
            include_filters=True,
            include_totals=False,
            tab_color="#0D9488",
            conditional_formatting=[
                ConditionalFormattingRule(
                    range=f"D2:D{_src_last_row}",
                    type="data_bar",
                    bar_color="#0D9488",
                ),
            ],
        ))
        sheet_keys.append("source_files")

    # Sheet 4: Code Structure (from Code Intel, if available)
    if code_intel_data:
        intel_columns = [
            SheetColumn(header="File", width=35),
            SheetColumn(header="Classes", width=12),
            SheetColumn(header="Functions", width=12),
            SheetColumn(header="Imports", width=12),
            SheetColumn(header="Top-Level Items", width=40),
        ]
        intel_rows = []
        for path, structure in list(code_intel_data.items())[:_code_struct_cap]:
            class_names = ", ".join(c.name for c in structure.classes[:5])
            func_names = ", ".join(fn.name for fn in structure.functions[:5])
            top_items = class_names or func_names
            if len(top_items) > 80:
                top_items = top_items[:77] + "..."
            intel_rows.append([
                structure.file_name,
                len(structure.classes),
                len(structure.functions),
                len(structure.imports),
                top_items,
            ])
        if intel_rows:
            _intel_last_row = max(2, len(intel_rows) + 1)
            sheets.append(SheetData(
                name="Code Structure",
                columns=intel_columns,
                rows=intel_rows,
                include_filters=True,
                freeze_header=True,
                include_totals=False,
                tab_color="#7C3AED",
                conditional_formatting=[
                    # Color scale on Classes and Functions columns
                    ConditionalFormattingRule(
                        range=f"B2:C{_intel_last_row}",
                        type="color_scale",
                        min_color="#FFFFFF",
                        mid_color="#FFEB84",
                        max_color="#F8696B",
                    ),
                ],
            ))
            sheet_keys.append("code_structure")

    # Sheet 5: Key Components (RAG-powered)
    if rag_components:
        comp_columns = [
            SheetColumn(header="File", width=25),
            SheetColumn(header="Path", width=40),
            SheetColumn(header="Description", width=60),
            SheetColumn(header="Relevance", number_format="0.000"),
        ]
        _comp_last_row = max(2, len(rag_components[:_rag_cap]) + 1)
        sheets.append(SheetData(
            name="Key Components",
            columns=comp_columns,
            rows=rag_components[:_rag_cap],
            include_filters=True,
            freeze_header=True,
            include_totals=False,
            tab_color="#EA580C",
            conditional_formatting=[
                ConditionalFormattingRule(
                    range=f"D2:D{_comp_last_row}",
                    type="data_bar",
                    bar_color="#EA580C",
                ),
            ],
        ))
        sheet_keys.append("components")

    # Sheet 6: Dependencies & Config (RAG-powered)
    if rag_dependencies:
        dep_columns = [
            SheetColumn(header="File", width=25),
            SheetColumn(header="Path", width=40),
            SheetColumn(header="Details", width=60),
            SheetColumn(header="Relevance", number_format="0.000"),
        ]
        _dep_last_row = max(2, len(rag_dependencies[:_rag_cap]) + 1)
        sheets.append(SheetData(
            name="Dependencies",
            columns=dep_columns,
            rows=rag_dependencies[:_rag_cap],
            include_filters=True,
            freeze_header=True,
            include_totals=False,
            tab_color="#DC2626",
            conditional_formatting=[
                ConditionalFormattingRule(
                    range=f"D2:D{_dep_last_row}",
                    type="data_bar",
                    bar_color="#DC2626",
                ),
            ],
        ))
        sheet_keys.append("dependencies")

    # Sheet 7: Project Profile (from smart_content detection)
    if profile:
        profile_columns = [
            SheetColumn(header="Property", width=25),
            SheetColumn(header="Value", width=60),
        ]
        profile_rows = [
            ["Project Type", profile.project_type.replace("_", " ").title()],
            ["Languages", ", ".join(profile.languages) if profile.languages else "Not detected"],
            ["Frameworks", ", ".join(profile.frameworks) if profile.frameworks else "Not detected"],
            ["Has Tests", "Yes" if profile.has_tests else "No"],
            ["Has CI/CD", "Yes" if profile.has_ci_cd else "No"],
            ["Has Docker", "Yes" if profile.has_docker else "No"],
            ["Has API", "Yes" if profile.has_api else "No"],
            ["Has Database", "Yes" if profile.has_database else "No"],
            ["Entry Points", ", ".join(profile.entry_points) if profile.entry_points else "Not detected"],
            ["Purpose", profile.primary_purpose[:200] if profile.primary_purpose else "Not detected"],
        ]
        sheets.append(SheetData(
            name="Project Profile",
            columns=profile_columns,
            rows=profile_rows,
            include_filters=False,
            freeze_header=True,
            include_totals=False,
        ))
        sheet_keys.append("profile")

    # ── Filter sheets by doc_type template ────────────────────────────────────
    wanted = _resolve_excel_template(doc_type)
    if wanted != ["*"]:
        # Always keep "profile" if available — it provides project context
        if "profile" in sheet_keys and "profile" not in wanted:
            wanted = list(wanted) + ["profile"]
        by_key: dict[str, list[SheetData]] = {}
        for k, sh in zip(sheet_keys, sheets):
            by_key.setdefault(k, []).append(sh)
        filtered: list[SheetData] = []
        for k in wanted:
            for sh in by_key.get(k, []):
                if sh not in filtered:
                    filtered.append(sh)
        if filtered:
            logger.info(
                "Excel template '%s' selected %d/%d sheets (keys=%s)",
                doc_type or "<default>", len(filtered), len(sheets), wanted,
            )
            sheets = filtered
        else:
            logger.warning(
                "Excel template '%s' matched no sheets, falling back to all (built=%s)",
                doc_type, sheet_keys,
            )

    subtitle = f"For {audience}" if audience else "File & Code Inventory"
    spec = SpreadsheetSpec(
        title=f"{project_name} \u2014 {doc_type or 'Workspace Analysis'}",
        subtitle=subtitle,
        author="Automated Project Analysis",
        date=datetime.now().strftime("%B %d, %Y"),
        sheets=sheets,
        include_summary_sheet=True,
    )

    # Apply professional theme style
    if style_dict:
        from models.spreadsheet_models import SpreadsheetStyle
        spec.style = SpreadsheetStyle(**style_dict)

    return spec, profile


# ── Public implementations ────────────────────────────────────────────────────

async def create_excel_document_impl(
    content_json: str,
    output_filename: str = "spreadsheet.xlsx",
    template_path: str = "",
) -> str:
    """
    Create an Excel file from a SpreadsheetSpec JSON string.

    Saves directly to the Downloads folder (skips approval).
    """
    logger.info("create_excel_document: output=%s", output_filename)

    try:
        spec = SpreadsheetSpec.model_validate_json(content_json)
    except Exception as exc:
        logger.error("Invalid SpreadsheetSpec JSON: %s", exc)
        return json.dumps({"success": False, "error": f"Invalid spec: {exc}"})

    # Security: sanitize filename + validate spec limits
    from core.sandbox import (
        sanitize_filename, validate_spec_size, validate_spec_limits,
        validate_template_path, SecurityError,
    )
    output_filename = sanitize_filename(output_filename)
    if not output_filename.endswith(".xlsx"):
        output_filename += ".xlsx"

    size_err = validate_spec_size(content_json)
    if size_err:
        return json.dumps({"success": False, "error": size_err})
    limits_err = validate_spec_limits(spec.model_dump(), "excel")
    if limits_err:
        return json.dumps({"success": False, "error": limits_err})

    output_path = settings.output_dir / output_filename
    output_path.parent.mkdir(parents=True, exist_ok=True)

    template: Path | None = None
    if template_path:
        try:
            template = validate_template_path(template_path)
        except SecurityError as sec_err:
            logger.warning("Template blocked: %s", sec_err)
            return json.dumps({"success": False, "error": str(sec_err)})

    renderer = _get_excel_renderer()
    loop = asyncio.get_running_loop()

    try:
        result_path = await loop.run_in_executor(
            None, lambda: renderer.render(spec, output_path, template)
        )
        return json.dumps(
            {"success": True, "output_path": str(result_path), "filename": output_filename},
            indent=2,
        )
    except RuntimeError as exc:
        return json.dumps({"success": False, "error": str(exc)})


# Last spec cache for diff tracking
_last_excel_spec: dict | None = None
_excel_spec_lock = __import__('threading').Lock()


def _log_excel_diff(new_spec_dict: dict) -> None:
    """Log diff between previous and current Excel spec (non-fatal)."""
    try:
        if _last_excel_spec is None:
            logger.debug("First Excel preview — no diff available")
            return
        from renderers.diff_renderer import compute_spec_diff
        diff = compute_spec_diff(_last_excel_spec, new_spec_dict, "sheets")
        if diff.is_no_change:
            logger.info("Excel re-render: no changes detected")
        else:
            logger.info("Excel re-render: %s", diff.change_summary)
    except Exception as exc:
        logger.debug("Excel diff logging failed (non-fatal): %s", exc)


async def preview_excel_document_impl(content_json: str) -> str:
    """Render a SpreadsheetSpec to a temp file for user review."""
    global _last_excel_spec
    logger.info("preview_excel_document: rendering to temp…")

    # Security: validate spec size before parsing
    from core.sandbox import validate_spec_size, validate_spec_limits
    size_err = validate_spec_size(content_json)
    if size_err:
        return json.dumps({"error": size_err})

    try:
        spec = SpreadsheetSpec.model_validate_json(content_json)
    except Exception as exc:
        return json.dumps({"error": f"Invalid SpreadsheetSpec JSON: {exc}"})

    # Security: validate structural limits
    limits_err = validate_spec_limits(spec.model_dump(), "excel")
    if limits_err:
        return json.dumps({"error": limits_err})

    # Diff tracking (thread-safe)
    new_spec_dict = spec.model_dump()
    with _excel_spec_lock:
        old_excel_spec = _last_excel_spec
    _log_excel_diff(new_spec_dict)

    # Emit revision hook if this is a re-render
    if old_excel_spec is not None:
        try:
            from renderers.diff_renderer import compute_spec_diff
            diff = compute_spec_diff(old_excel_spec, new_spec_dict, "sheets")
            hooks = get_hook_registry()
            await hooks.emit(
                "on_preview_revised",
                old_spec=old_excel_spec,
                new_spec=new_spec_dict,
                diff=diff,
                doc_type="xlsx",
            )
        except Exception as exc:
            logger.debug("Excel revision hook failed (non-fatal): %s", exc)

    with _excel_spec_lock:
        _last_excel_spec = new_spec_dict

    try:
        result_path = await _render_excel_to_temp(spec)
    except RuntimeError as exc:
        return json.dumps({"error": str(exc)})

    summary = _spec_to_preview_summary(spec, result_path)

    # Emit lifecycle hook
    hooks = get_hook_registry()
    await hooks.emit("on_preview_created", spec=spec, temp_path=result_path, doc_type="xlsx")

    logger.info("Excel Preview ready: %s  (%.1f KB)", result_path.name, summary["file_size_kb"])
    return json.dumps(summary, indent=2)


async def scan_and_preview_excel_impl(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "File / Code Inventory",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "None",
) -> str:
    """Scan workspace → auto-build SpreadsheetSpec → quality gate → render preview."""
    logger.info("scan_and_preview_excel: workspace=%s doc_type=%s", workspace_path, doc_type)

    job_id = new_job("scan_and_preview_excel", workspace_path)
    emit(job_id, "init", "Starting Excel preview…", 5)

    try:
        emit(job_id, "scan", "Scanning workspace files…", 10)
        scan_json = await scan_workspace_impl(workspace_path, _internal=True)
        workspace_data = json.loads(scan_json)
        if "error" in workspace_data:
            fail_job(job_id, workspace_data["error"])
            return json.dumps({"error": workspace_data["error"]})

        emit(job_id, "scan", f"Found {len(workspace_data.get('files', []))} files", 20)
        spec, profile = _build_excel_spec_from_scan(
            workspace_data, doc_type=doc_type, audience=audience,
        )

        # Apply user's selections from Step 0 questions
        project_name = workspace_data.get("project_name", "Project")
        spec.title = f"{project_name} — {doc_type}"
        if hasattr(spec, 'status'):
            spec.status = status
        if hasattr(spec, 'confidentiality'):
            spec.confidentiality = confidentiality
        if hasattr(spec, 'doc_type'):
            spec.doc_type = doc_type

        # ── Apply style_hints (color/font overrides) ──────────────────────────
        if style_hints:
            _apply_excel_style_hints(spec, style_hints)

        # diagrams param is accepted for API consistency but Excel doesn't
        # embed Mermaid diagrams — log if user explicitly requested them
        if diagrams and diagrams.lower() not in ("none", ""):
            logger.debug("Excel: diagrams param '%s' noted (not applicable to spreadsheets)", diagrams)

        emit(job_id, "build", f"Built spec: {len(spec.sheets)} sheets", 35)

        # ── Quality gate for Excel sheet content (with retries) ───────────────
        quality_report = None
        try:
            from cache.quality_gate import run_quality_gate, build_project_context, generate_md_preview

            emit(job_id, "quality", "Running quality gate…", 50)
            files = workspace_data.get("files", [])
            project_context = build_project_context(files, profile)

            # Convert sheets to sections for quality check
            sheet_sections = []
            for sheet in spec.sheets:
                content_parts = [f"Columns: {', '.join(c.header for c in sheet.columns)}"]
                content_parts.append(f"Rows: {len(sheet.rows)}")
                if sheet.rows:
                    content_parts.append("Sample: " + str(sheet.rows[0][:5]))
                sheet_sections.append({
                    "heading": sheet.name,
                    "content": "\n".join(content_parts),
                })

            # Rebuild function for Excel retries
            def _rebuild_excel_sections(retry_params: dict, current_sections: list[dict], **kwargs):
                """Rebuild Excel by regenerating the full spec."""
                nonlocal spec
                spec, _ = _build_excel_spec_from_scan(
                    workspace_data, doc_type=doc_type, audience=audience,
                )
                new_sections = []
                for sheet in spec.sheets:
                    content_parts = [f"Columns: {', '.join(c.header for c in sheet.columns)}"]
                    content_parts.append(f"Rows: {len(sheet.rows)}")
                    if sheet.rows:
                        content_parts.append("Sample: " + str(sheet.rows[0][:5]))
                    new_sections.append({
                        "heading": sheet.name,
                        "content": "\n".join(content_parts),
                    })
                return new_sections

            # Run quality gate with retries
            _, quality_report = run_quality_gate(
                sections=sheet_sections,
                project_context=project_context,
                doc_type="excel",
                rebuild_fn=_rebuild_excel_sections,
            )
            logger.info("Excel quality gate: %.0f/100 (attempt %d)", quality_report.overall_score, quality_report.attempt)
            emit(job_id, "quality", f"Quality gate: {quality_report.overall_score:.0f}/100", 65)
        except Exception as exc:
            logger.debug("Excel quality gate skipped (non-fatal): %s", exc)
            emit(job_id, "quality", "Quality gate skipped (non-fatal)", 65)

        emit(job_id, "render", "Rendering workbook to temp file…", 75)
        try:
            result_path = await _render_excel_to_temp(spec)
        except RuntimeError as exc:
            fail_job(job_id, str(exc))
            return json.dumps({"error": str(exc)})

        summary = _spec_to_preview_summary(spec, result_path)
        summary["spec_json"] = spec.model_dump_json()
        summary["job_id"] = job_id

        # Emit lifecycle hook
        hooks = get_hook_registry()
        await hooks.emit("on_preview_created", spec=spec, temp_path=result_path, doc_type="xlsx")

        # Add quality info and .md preview
        if quality_report:
            summary["quality_score"] = round(quality_report.overall_score, 1)
            summary["quality_passed"] = quality_report.passed
            summary["quality_summary"] = quality_report.summary

            # Generate .md preview for Excel
            emit(job_id, "preview", "Generating markdown preview…", 88)
            try:
                md_sections = []
                for sheet in spec.sheets:
                    # Build markdown table representation
                    headers = [c.header for c in sheet.columns]
                    md_lines = [f"| {' | '.join(headers)} |"]
                    md_lines.append(f"| {' | '.join('---' for _ in headers)} |")
                    for row in sheet.rows[:10]:
                        md_lines.append(f"| {' | '.join(str(v) for v in row[:len(headers)])} |")
                    if len(sheet.rows) > 10:
                        md_lines.append(f"*... and {len(sheet.rows) - 10} more rows*")
                    md_sections.append({
                        "heading": f"Sheet: {sheet.name}",
                        "content": "\n".join(md_lines),
                        "level": 1,
                    })

                import tempfile as _tf
                from pathlib import Path as _P
                md_dir = _P(_tf.gettempdir()) / "ms-word-mcp" / "md-previews"
                md_dir.mkdir(parents=True, exist_ok=True)
                from datetime import datetime as _dt
                ts = _dt.now().strftime("%Y%m%d_%H%M%S")
                md_path = md_dir / f"preview_excel_{ts}.md"
                md_content = generate_md_preview(
                    sections=md_sections,
                    title=spec.title,
                    subtitle=f"{len(spec.sheets)} sheets",
                    quality_report=quality_report,
                    doc_type="excel",
                    metadata={"status": spec.status, "doc_type": "Excel Workbook"},
                )
                md_path.write_text(md_content, encoding="utf-8")
                summary["md_preview_path"] = str(md_path)
            except Exception as exc:
                logger.debug("Excel .md preview generation failed (non-fatal): %s", exc)

        finish_job(job_id, f"Preview ready: {result_path.name}")
        emit(job_id, "done", "Preview ready", 100)
        logger.info("scan_and_preview_excel ready: %s", result_path.name)
        return json.dumps(summary, indent=2)

    except Exception as _outer_exc:
        fail_job(job_id, str(_outer_exc))
        raise
