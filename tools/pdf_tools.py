"""
tools/pdf_tools.py – Native PDF generation via Typst (no Office required).

Mirrors the create_word_document / preview_document workflow but emits
a polished PDF directly. Useful when:
  - The user just wants a PDF (skip the .docx → COM-export-to-PDF dance)
  - The host has no Microsoft Office installed (CI runners, Linux/Mac)
  - The document doesn't need editable Office source
"""

from __future__ import annotations

import asyncio
import json
import logging
import tempfile
from pathlib import Path

from config import settings
from models.document_models import DocumentSpec

logger = logging.getLogger(__name__)

_PDF_PREVIEW_DIR = Path(tempfile.gettempdir()) / "ms-word-mcp" / "previews-pdf"
_PDF_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)


def _render(spec: DocumentSpec, out_path: Path) -> Path:
    from renderers.pdf_renderer_typst import render_spec_to_pdf
    return render_spec_to_pdf(spec, out_path)


async def create_pdf_document_impl(
    content_json: str,
    output_filename: str = "document.pdf",
) -> str:
    """
    Render a `DocumentSpec` JSON to a PDF (saved straight to Downloads).

    Args:
        content_json:    JSON string matching the DocumentSpec schema.
        output_filename: Target filename (placed in outputs/ directory).

    Returns:
        JSON: {"success": true, "output_path": "...", "filename": "...", "file_size_kb": N}
        or    {"success": false, "error": "..."}
    """
    logger.info("create_pdf_document: output=%s", output_filename)

    try:
        spec = DocumentSpec.model_validate_json(content_json)
    except Exception as exc:
        return json.dumps({"success": False, "error": f"Invalid document spec: {exc}"})

    from core.sandbox import sanitize_filename, validate_spec_size, validate_spec_limits
    output_filename = sanitize_filename(output_filename)
    if not output_filename.lower().endswith(".pdf"):
        output_filename += ".pdf"

    if (err := validate_spec_size(content_json)):
        return json.dumps({"success": False, "error": err})
    if (err := validate_spec_limits(spec.model_dump(), "word")):
        return json.dumps({"success": False, "error": err})

    output_path = settings.output_dir / output_filename
    output_path.parent.mkdir(parents=True, exist_ok=True)

    counter = 2
    base = output_path
    while output_path.exists():
        output_path = base.with_stem(f"{base.stem}_v{counter}")
        counter += 1

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, _render, spec, output_path)
    except RuntimeError as exc:
        logger.error("PDF render failed: %s", exc)
        return json.dumps({"success": False, "error": str(exc)})
    except Exception as exc:
        logger.error("PDF render crashed: %s", exc, exc_info=True)
        return json.dumps({"success": False, "error": f"unexpected error: {exc}"})

    size_kb = result.stat().st_size / 1024
    logger.info("PDF rendered: %s (%.1f KB)", result, size_kb)
    return json.dumps({
        "success": True,
        "output_path": str(result.resolve()),
        "filename": result.name,
        "file_size_kb": round(size_kb, 1),
        "message": f"PDF saved: {result.name}",
    }, indent=2)


async def preview_pdf_document_impl(content_json: str) -> str:
    """
    Render a DocumentSpec to a PDF in the system TEMP dir (no Downloads write).

    Returns:
        JSON: {"success": true, "temp_path": "...", "file_size_kb": N,
               "summary": {...}}
    """
    try:
        spec = DocumentSpec.model_validate_json(content_json)
    except Exception as exc:
        return json.dumps({"success": False, "error": f"Invalid document spec: {exc}"})

    from core.sandbox import validate_spec_size, validate_spec_limits
    if (err := validate_spec_size(content_json)):
        return json.dumps({"success": False, "error": err})
    if (err := validate_spec_limits(spec.model_dump(), "word")):
        return json.dumps({"success": False, "error": err})

    import hashlib, time
    tag = hashlib.sha1(f"{spec.title}:{time.time()}".encode()).hexdigest()[:10]
    temp_path = _PDF_PREVIEW_DIR / f"preview_{tag}.pdf"

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, _render, spec, temp_path)
    except RuntimeError as exc:
        return json.dumps({"success": False, "error": str(exc)})

    size_kb = result.stat().st_size / 1024
    summary = {
        "title": spec.title,
        "subtitle": spec.subtitle,
        "status": spec.status,
        "confidentiality": spec.confidentiality,
        "doc_type": spec.doc_type,
        "section_count": len(spec.sections or []),
        "has_toc": spec.include_toc,
    }
    return json.dumps({
        "success": True,
        "temp_path": str(result.resolve()),
        "file_size_kb": round(size_kb, 1),
        "summary": summary,
        "message": "Preview ready. NOT saved. Approve to save to Downloads.",
    }, indent=2)


async def scan_and_preview_pdf_impl(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "Project Report",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "Auto",
) -> str:
    """
    Scan workspace → auto-build DocumentSpec → quality gate → .pdf preview.

    Reuses the full Word pipeline (`scan_and_preview_with_quality_impl`):
    hybrid RAG, audience adaptation, quality gate, Mermaid diagrams. Renders
    the temp output to PDF via Typst instead of .docx via python-docx.

    Returns:
        JSON with temp_path (.pdf), md_preview_path, quality_score, spec_json.
    """
    logger.info("scan_and_preview_pdf: workspace=%s doc_type=%s", workspace_path, doc_type)

    # Defer import to avoid a circular dependency at module load time
    from tools.preview_tools import scan_and_preview_with_quality_impl

    return await scan_and_preview_with_quality_impl(
        workspace_path=workspace_path,
        style_hints=style_hints,
        doc_type="pdf",
        user_doc_type=doc_type,
        user_status=status,
        user_confidentiality=confidentiality,
        user_audience=audience,
        user_diagrams=diagrams,
    )


def pdf_renderer_status() -> dict:
    """Return Typst availability for health_check / diagnostics."""
    from renderers.pdf_renderer_typst import typst_available
    return {
        "typst_available": typst_available(),
        "preview_dir": str(_PDF_PREVIEW_DIR),
        "install_hint": (
            "Install Typst from https://github.com/typst/typst/releases "
            "or `winget install --id Typst.Typst` (Windows)."
        ),
    }
