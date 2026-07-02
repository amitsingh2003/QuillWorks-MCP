"""
tools/utility_tools.py – Utility tools for document management and UX.

Provides helper tools that improve the user experience:
  - export_as_pdf          – convert any .docx / .pptx / .xlsx → .pdf via COM
  - open_document          – open a saved file in its native Office application
  - list_recent_documents  – show pending previews + recently approved files
  - list_themes            – enumerate all available professional design themes
  - clear_cache            – delete the SQLite workspace cache + RAG pickle
  - cancel_preview         – discard a temp preview file and free disk space
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings
from core.constants import PREVIEW_DIR as _PREVIEW_DIR

logger = logging.getLogger(__name__)

# Cache directory — workspace_cache.py writes per-workspace files here as
# workspace_<hash>.duckdb. Lives under the user's home so it works on any
# machine and is independent of where the package is installed.
_CACHE_DIR = Path.home() / ".ms-word-mcp" / "cache"

# RAG state pickle (mirrors startup_cache.py)
_RAG_STATE_FILE = Path.home() / ".ms-word-mcp" / ".cache" / "state" / "rag_state.pkl"


# ── PDF export helpers (run in thread pool — COM is blocking) ─────────────────

def _export_word_to_pdf(src: Path, pdf_path: Path) -> Path:
    """Open a .docx via Word COM and export it as PDF."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        # DispatchEx → always a NEW, isolated instance. Plain Dispatch would
        # attach to the user's already-open Word and then quit it out from under
        # them (losing unsaved work) and fight over file handles.
        word = win32com.client.DispatchEx("Word.Application")
        word.Visible = False
        doc = word.Documents.Open(str(src.resolve()), ReadOnly=True)
        try:
            doc.ExportAsFixedFormat(
                OutputFileName=str(pdf_path.resolve()),
                ExportFormat=17,            # wdExportFormatPDF
                OpenAfterExport=False,
                OptimizeFor=0,              # wdExportOptimizeForPrint
                Range=0,                    # wdExportAllDocument
                IncludeDocProps=True,
                KeepIRM=True,
                CreateBookmarks=0,          # wdExportCreateNoBookmarks
                DocStructureTags=True,
                BitmapMissingFonts=True,
                UseISO19005_1=False,
            )
        finally:
            doc.Close(SaveChanges=False)
            word.Quit()
    finally:
        pythoncom.CoUninitialize()
    return pdf_path


def _export_ppt_to_pdf(src: Path, pdf_path: Path) -> Path:
    """Open a .pptx via PowerPoint COM and export it as PDF."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        ppt = win32com.client.DispatchEx("PowerPoint.Application")  # isolated instance
        prs = ppt.Presentations.Open(
            str(src.resolve()),
            ReadOnly=True,
            Untitled=False,
            WithWindow=False,
        )
        try:
            # SaveAs(FileName, ppSaveAsPDF=32) is the simplest, most version-robust
            # PPT→PDF path. The old ExportAsFixedFormat keyword form passed names
            # PowerPoint rejects (IncludeHiddenSlides / PDFErrorsAsWarnings), so
            # every PPT→PDF export raised "unexpected keyword argument".
            prs.SaveAs(str(pdf_path.resolve()), 32)
        finally:
            prs.Close()
            ppt.Quit()
    finally:
        pythoncom.CoUninitialize()
    return pdf_path


def _export_excel_to_pdf(src: Path, pdf_path: Path) -> Path:
    """Open a .xlsx via Excel COM and export it as PDF."""
    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        excel = win32com.client.DispatchEx("Excel.Application")  # isolated instance
        excel.Visible = False
        excel.DisplayAlerts = False
        wb = excel.Workbooks.Open(str(src.resolve()), ReadOnly=True)
        try:
            wb.ExportAsFixedFormat(
                Type=0,                     # xlTypePDF
                Filename=str(pdf_path.resolve()),
                Quality=0,                  # xlQualityStandard
                IncludeDocProperties=True,
                IgnorePrintAreas=False,
                OpenAfterPublish=False,
            )
        finally:
            wb.Close(SaveChanges=False)
            excel.Quit()
    finally:
        pythoncom.CoUninitialize()
    return pdf_path


# ── Public implementations ────────────────────────────────────────────────────

async def export_as_pdf_impl(
    source_path: str,
    output_filename: str = "",
) -> str:
    """
    Export an Office document (.docx / .pptx / .xlsx) to PDF.

    Opens the file via the appropriate COM application, exports to PDF,
    and saves the result to the same directory as the source file (or
    to ~/Downloads if the source is a temp preview).

    Args:
        source_path:     Absolute path to the .docx, .pptx, or .xlsx file.
                         This is the temp_path from a preview, or the
                         output_path from approve_document.
        output_filename: Optional PDF filename override.  Defaults to the
                         source filename with a .pdf extension.

    Returns:
        JSON: {"success": true, "pdf_path": "…", "filename": "…"}
        or    {"success": false, "error": "…"}
    """
    src = Path(source_path)
    if not src.exists():
        return json.dumps({
            "success": False,
            "error": f"File not found: {source_path}",
        })

    suffix = src.suffix.lower()
    if suffix not in {".docx", ".pptx", ".xlsx"}:
        return json.dumps({
            "success": False,
            "error": f"Unsupported file type '{suffix}'. Must be .docx, .pptx, or .xlsx.",
        })

    # COM-only path: bail clearly on non-Windows / MS_MCP_NO_COM instead of
    # raising a cryptic pywin32 ImportError. (Converting an *existing* Office
    # file to PDF needs Word/Excel/PowerPoint; for a COM-free PDF, build it from
    # a spec with create_pdf_document, which uses Typst.)
    from core.com_guard import com_available
    if not com_available():
        return json.dumps({
            "success": False,
            "com_available": False,
            "error": (
                "PDF export via Office COM is unavailable here (non-Windows or "
                "MS_MCP_NO_COM is set). Generate a PDF directly from a DocumentSpec "
                "with create_pdf_document (Typst, cross-platform) instead."
            ),
        }, indent=2)

    # Security: validate source is in allowed directories
    from core.sandbox import validate_output_path, sanitize_filename, SecurityError
    try:
        validate_output_path(src)
    except SecurityError as sec_err:
        logger.warning("export_as_pdf blocked: %s", sec_err)
        return json.dumps({"success": False, "error": str(sec_err)})

    # Determine output directory and filename
    if output_filename:
        pdf_name = sanitize_filename(output_filename)
        if not pdf_name.endswith(".pdf"):
            pdf_name += ".pdf"
    else:
        pdf_name = src.stem + ".pdf"

    # Temp files go to Downloads; already-saved files stay alongside their source
    try:
        src.relative_to(_PREVIEW_DIR)
        output_dir = settings.output_dir
    except ValueError:
        output_dir = src.parent

    output_dir.mkdir(parents=True, exist_ok=True)

    # Resolve versioned path to avoid overwriting
    pdf_path = output_dir / pdf_name
    counter = 2
    while pdf_path.exists():
        pdf_path = output_dir / f"{src.stem}_v{counter}.pdf"
        counter += 1

    # Dispatch to the right COM exporter
    loop = asyncio.get_running_loop()
    try:
        if suffix == ".docx":
            result = await loop.run_in_executor(None, _export_word_to_pdf, src, pdf_path)
        elif suffix == ".pptx":
            result = await loop.run_in_executor(None, _export_ppt_to_pdf, src, pdf_path)
        else:  # .xlsx
            result = await loop.run_in_executor(None, _export_excel_to_pdf, src, pdf_path)
    except Exception as exc:
        logger.error("PDF export failed for %s: %s", source_path, exc)
        return json.dumps({"success": False, "error": str(exc)})

    logger.info("PDF exported: %s  (%.1f KB)", result, result.stat().st_size / 1024)

    payload = {
        "success": True,
        "pdf_path": str(result.resolve()),
        "filename": result.name,
        "file_size_kb": round(result.stat().st_size / 1024, 1),
        "message": f"✓ PDF saved: {result.name}",
    }
    # Page count — cheap signal for "is this 2 pages or 40?" before rasterizing.
    try:
        from pypdf import PdfReader
        payload["page_count"] = len(PdfReader(str(result)).pages)
        payload["message"] += f" ({payload['page_count']} pages)"
    except Exception as exc:  # pragma: no cover - count is best-effort
        logger.warning("page count failed for %s: %s", result.name, exc)

    return json.dumps(payload, indent=2)


async def open_document_impl(file_path: str) -> str:
    """
    Open a document in its native application (Word / PowerPoint / Excel / PDF viewer).

    Uses the Windows shell's default application association —
    the same as double-clicking the file in Explorer.

    Args:
        file_path: Absolute path to a .docx, .pptx, .xlsx, or .pdf file.

    Returns:
        JSON: {"success": true, "message": "…"}
        or    {"success": false, "error": "…"}
    """
    path = Path(file_path)
    if not path.exists():
        return json.dumps({
            "success": False,
            "error": f"File not found: {file_path}",
        })

    # Security: only allow opening known document types
    from core.sandbox import validate_startfile_target, SecurityError
    try:
        validated = validate_startfile_target(path)
    except SecurityError as sec_err:
        logger.warning("open_document blocked: %s", sec_err)
        return json.dumps({"success": False, "error": str(sec_err)})

    try:
        import sys
        import subprocess
        target = str(validated)
        if sys.platform == "win32":
            os.startfile(target)  # noqa: F821 — Windows-only; guarded above
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:  # Linux / other POSIX
            subprocess.Popen(["xdg-open", target])
        logger.info("Opened document: %s", path.name)
        return json.dumps({
            "success": True,
            "message": f"✓ Opened {path.name} in its default application.",
        })
    except Exception as exc:
        logger.error("Failed to open %s: %s", file_path, exc)
        return json.dumps({"success": False, "error": str(exc)})


async def list_recent_documents_impl() -> str:
    """
    List recently generated documents in two categories:

    1. **Pending previews** — temp files in %TEMP%/ms-word-mcp/previews/
       (created by scan_and_preview / preview_* tools, not yet approved)
    2. **Saved documents** — files in ~/Downloads created by this server

    Returns:
        JSON with two arrays: "pending_previews" and "saved_documents",
        each entry containing name, path, size_kb, modified, and type.
    """

    def _describe(p: Path, status: str) -> dict[str, Any]:
        try:
            stat = p.stat()
            size_kb = round(stat.st_size / 1024, 1)
            modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
        except OSError:
            size_kb = 0
            modified = "unknown"
        return {
            "name": p.name,
            "path": str(p.resolve()),
            "type": p.suffix.lstrip(".").upper() or "UNKNOWN",
            "size_kb": size_kb,
            "modified": modified,
            "status": status,
        }

    # Pending previews
    previews: list[dict] = []
    if _PREVIEW_DIR.exists():
        for f in sorted(_PREVIEW_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if f.suffix.lower() in {".docx", ".pptx", ".xlsx"}:
                previews.append(_describe(f, "pending_approval"))

    # Saved / approved documents (filter to Office file types only)
    saved: list[dict] = []
    output_dir = settings.output_dir
    if output_dir.exists():
        for f in sorted(output_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:50]:
            if f.suffix.lower() in {".docx", ".pptx", ".xlsx", ".pdf"}:
                saved.append(_describe(f, "saved"))

    return json.dumps({
        "pending_previews": previews,
        "saved_documents": saved,
        "summary": {
            "pending_count": len(previews),
            "saved_count": len(saved),
            "preview_dir": str(_PREVIEW_DIR),
            "output_dir": str(output_dir),
        },
    }, indent=2)


async def list_themes_impl() -> str:
    """
    List all available professional design themes.

    Returns the full palette catalogue (colors + typography) organised by:
    - **Color palettes** — Executive, Client, Modern, Corporate, Minimal, Warm
    - **Audience profiles** — pre-built combos of palette + typography tuned
      for a specific reader (executive, client, development, cross-functional,
      auditors, onboarding)

    Use theme names as the value for style_hints in scan_and_preview* calls,
    e.g.: style_hints="executive theme" or style_hints="use warm palette".

    Returns:
        JSON with "color_palettes", "typography_stacks", and "audience_profiles".
    """
    from templates.professional_themes import (
        AUDIENCE_PROFILES,
        PALETTE_CORPORATE,
        PALETTE_EXECUTIVE,
        PALETTE_CLIENT,
        PALETTE_MINIMAL,
        PALETTE_MODERN,
        PALETTE_WARM,
        TYPOGRAPHY_CLASSIC,
        TYPOGRAPHY_CLIENT,
        TYPOGRAPHY_EXECUTIVE,
        TYPOGRAPHY_MODERN,
        TYPOGRAPHY_TECHNICAL,
    )

    color_palettes = {
        "executive": {
            "description": "Deep navy — McKinsey / Deloitte-inspired; authoritative and formal",
            "primary": PALETTE_EXECUTIVE.primary,
            "secondary": PALETTE_EXECUTIVE.secondary,
            "tertiary": PALETTE_EXECUTIVE.tertiary,
            "surface": PALETTE_EXECUTIVE.surface,
            "best_for": ["C-Suite", "Board presentations", "Compliance reports"],
        },
        "client": {
            "description": "Professional teal-blue — trust-inspiring; outcome-focused",
            "primary": PALETTE_CLIENT.primary,
            "secondary": PALETTE_CLIENT.secondary,
            "tertiary": PALETTE_CLIENT.tertiary,
            "surface": PALETTE_CLIENT.surface,
            "best_for": ["Client deliverables", "External proposals", "Handover docs"],
        },
        "modern": {
            "description": "Vibrant blue-purple — modern tech aesthetic; energetic",
            "primary": PALETTE_MODERN.primary,
            "secondary": PALETTE_MODERN.secondary,
            "tertiary": PALETTE_MODERN.tertiary,
            "surface": PALETTE_MODERN.surface,
            "best_for": ["Developer team", "Onboarding", "Sprint reviews"],
        },
        "corporate": {
            "description": "Microsoft corporate blue — familiar, widely accepted in enterprises",
            "primary": PALETTE_CORPORATE.primary,
            "secondary": PALETTE_CORPORATE.secondary,
            "tertiary": PALETTE_CORPORATE.tertiary,
            "surface": PALETTE_CORPORATE.surface,
            "best_for": ["Cross-functional teams", "Status reports", "Architecture docs"],
        },
        "minimal": {
            "description": "Near-black / clean grayscale — distraction-free; lets data speak",
            "primary": PALETTE_MINIMAL.primary,
            "secondary": PALETTE_MINIMAL.secondary,
            "tertiary": PALETTE_MINIMAL.tertiary,
            "surface": PALETTE_MINIMAL.surface,
            "best_for": ["Audit reports", "Technical specifications", "Data-heavy docs"],
        },
        "warm": {
            "description": "Amber / warm brown — approachable, creative, energetic",
            "primary": PALETTE_WARM.primary,
            "secondary": PALETTE_WARM.secondary,
            "tertiary": PALETTE_WARM.tertiary,
            "surface": PALETTE_WARM.surface,
            "best_for": ["Training material", "Creative decks", "Internal announcements"],
        },
    }

    typography_stacks = {
        "executive": {
            "heading_font": TYPOGRAPHY_EXECUTIVE.heading_font,
            "body_font": TYPOGRAPHY_EXECUTIVE.body_font,
            "h1_size_pt": TYPOGRAPHY_EXECUTIVE.h1_size,
            "body_size_pt": TYPOGRAPHY_EXECUTIVE.body_size,
            "line_spacing": TYPOGRAPHY_EXECUTIVE.line_spacing,
            "description": "Calibri Light — clean, modern; Microsoft default for formal docs",
        },
        "client": {
            "heading_font": TYPOGRAPHY_CLIENT.heading_font,
            "body_font": TYPOGRAPHY_CLIENT.body_font,
            "h1_size_pt": TYPOGRAPHY_CLIENT.h1_size,
            "body_size_pt": TYPOGRAPHY_CLIENT.body_size,
            "description": "Segoe UI — polished, readable; feels premium to external audiences",
        },
        "modern": {
            "heading_font": TYPOGRAPHY_MODERN.heading_font,
            "body_font": TYPOGRAPHY_MODERN.body_font,
            "h1_size_pt": TYPOGRAPHY_MODERN.h1_size,
            "body_size_pt": TYPOGRAPHY_MODERN.body_size,
            "description": "Segoe UI Semibold — contemporary, bold headings",
        },
        "technical": {
            "heading_font": TYPOGRAPHY_TECHNICAL.heading_font,
            "body_font": TYPOGRAPHY_TECHNICAL.body_font,
            "mono_font": TYPOGRAPHY_TECHNICAL.mono_font,
            "body_size_pt": TYPOGRAPHY_TECHNICAL.body_size,
            "description": "Consolas headings + Cascadia Code — developer-friendly monospaced look",
        },
        "classic": {
            "heading_font": TYPOGRAPHY_CLASSIC.heading_font,
            "body_font": TYPOGRAPHY_CLASSIC.body_font,
            "h1_size_pt": TYPOGRAPHY_CLASSIC.h1_size,
            "body_size_pt": TYPOGRAPHY_CLASSIC.body_size,
            "line_spacing": TYPOGRAPHY_CLASSIC.line_spacing,
            "description": "Georgia / Garamond — traditional, editorial; good for long-form reports",
        },
    }

    audience_profiles = {}
    for name, profile in AUDIENCE_PROFILES.items():
        audience_profiles[name] = {
            "use_executive_language": profile.use_executive_language,
            "minimize_technical_detail": profile.minimize_technical_detail,
            "emphasize_outcomes": profile.emphasize_outcomes,
            "formal_tone": profile.formal_tone,
            "use_tables_for_data": profile.use_tables_for_data,
        }

    return json.dumps({
        "color_palettes": color_palettes,
        "typography_stacks": typography_stacks,
        "audience_profiles": audience_profiles,
        "usage_hint": (
            "Pass the palette or audience name in style_hints when calling "
            "scan_and_preview / scan_and_preview_ppt / scan_and_preview_excel. "
            "Example: style_hints='executive theme' or 'use minimal palette, technical typography'."
        ),
    }, indent=2)


async def clear_cache_impl() -> str:
    """
    Delete the SQLite workspace cache and the RAG state pickle.

    Safe to call at any time — the server will rebuild the cache
    automatically on the next scan request (cold start).  Useful when:
    - The cache seems stale after a large refactor
    - The DB is corrupted and scan_and_preview keeps failing
    - You want to force a clean re-index of the workspace

    Returns:
        JSON summary of what was deleted and total space freed.
    """
    deleted: list[dict] = []
    errors: list[str] = []
    total_freed_kb = 0.0

    # Collect every per-workspace DuckDB plus the RAG state pickle. Globbing
    # the cache dir keeps this portable across machines and tenants — we do
    # not assume any single hardcoded filename.
    targets: list[Path] = []
    if _CACHE_DIR.exists():
        targets.extend(sorted(_CACHE_DIR.glob("workspace_*.duckdb")))
    targets.append(_RAG_STATE_FILE)

    for target in targets:
        if target.exists():
            try:
                size_kb = round(target.stat().st_size / 1024, 1)
                target.unlink()
                deleted.append({"file": str(target), "freed_kb": size_kb})
                total_freed_kb += size_kb
                logger.info("Cache cleared: %s (%.1f KB freed)", target, size_kb)
            except OSError as exc:
                errors.append(f"{target}: {exc}")
                logger.warning("Could not delete cache file %s: %s", target, exc)

    if not deleted and not errors:
        return json.dumps({
            "success": True,
            "message": "Cache was already empty — nothing to delete.",
            "deleted": [],
            "total_freed_kb": 0,
        })

    return json.dumps({
        "success": len(errors) == 0,
        "message": (
            f"✓ Cache cleared — {total_freed_kb:.1f} KB freed. "
            f"Next scan will rebuild from scratch."
        ) if not errors else f"Partial success — {len(errors)} file(s) could not be deleted.",
        "deleted": deleted,
        "errors": errors,
        "total_freed_kb": round(total_freed_kb, 1),
    }, indent=2)


async def cancel_preview_impl(temp_path: str) -> str:
    """
    Discard a pending preview file and free the disk space.

    Call this when the user decides to abandon a document workflow
    without approving it.  Only files inside the preview temp directory
    can be cancelled — this prevents accidental deletion of other files.

    Args:
        temp_path: The temp_path value returned by scan_and_preview /
                   preview_document / scan_and_preview_ppt, etc.

    Returns:
        JSON: {"success": true, "message": "…", "freed_kb": …}
        or    {"success": false, "error": "…"}
    """
    path = Path(temp_path)

    # Security: only allow deletion of files inside the known preview directory
    try:
        path.resolve().relative_to(_PREVIEW_DIR.resolve())
    except ValueError:
        return json.dumps({
            "success": False,
            "error": (
                f"Path is not inside the preview directory and cannot be deleted via this tool. "
                f"Expected a path under: {_PREVIEW_DIR}"
            ),
        })

    if not path.exists():
        return json.dumps({
            "success": True,
            "message": "Preview file was already removed — nothing to do.",
            "freed_kb": 0,
        })

    try:
        size_kb = round(path.stat().st_size / 1024, 1)
        path.unlink()
        logger.info("Preview cancelled and deleted: %s (%.1f KB freed)", path.name, size_kb)
        return json.dumps({
            "success": True,
            "message": f"✓ Preview '{path.name}' discarded. {size_kb} KB freed.",
            "freed_kb": size_kb,
        })
    except OSError as exc:
        logger.error("Failed to delete preview %s: %s", temp_path, exc)
        return json.dumps({"success": False, "error": str(exc)})
