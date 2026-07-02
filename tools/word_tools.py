"""
tools/word_tools.py – Word document creation tool.

Receives a DocumentSpec JSON string, validates it, then delegates
rendering to the WordRenderer (runs COM in a thread pool executor).
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from config import settings
from models.document_models import DocumentSpec

logger = logging.getLogger(__name__)


def _get_word_renderer():
    """Lazy import of WordDocxRenderer (fast python-docx based renderer)."""
    from renderers.word_renderer_docx import WordDocxRenderer
    return WordDocxRenderer()


def _preset_to_style_dict(preset) -> dict:
    """Map a doc_design_agent DocumentPreset onto DocumentStyle field names."""
    c = preset.colors
    d = {
        "accent_color": c.primary,
        "subheading_color": c.secondary,
        "body_text_color": c.body,
        "cover_subtitle_color": c.muted,
        "header_footer_color": c.muted,
    }
    typo = getattr(preset, "typography", None)
    if typo is not None:
        if getattr(typo, "heading_font", None):
            d["heading_font"] = typo.heading_font
            d["cover_font"] = typo.heading_font
        if getattr(typo, "body_font", None):
            d["body_font"] = typo.body_font
    return d


def _apply_preset(spec: DocumentSpec, content_json: str, preset: str) -> None:
    """Apply a named theme preset to spec.style; explicit caller style wins."""
    from agents.doc_design_agent import get_preset
    from models.document_models import DocumentStyle

    p = get_preset(preset)
    if p is None:
        logger.warning("Unknown preset '%s' — ignoring (using default/explicit style)", preset)
        return
    try:
        caller_style = (json.loads(content_json) or {}).get("style") or {}
    except (ValueError, TypeError):
        caller_style = {}
    merged = _preset_to_style_dict(p)
    merged.update(caller_style)  # any style fields the caller set explicitly win
    spec.style = DocumentStyle(**merged)


async def create_word_document_impl(
    content_json: str,
    output_filename: str = "document.docx",
    template_path: str = "",
    preset: str = "",
) -> str:
    """
    Create a professional Word document from a DocumentSpec JSON string.

    Runs the pywin32 COM renderer in a thread-pool executor so the
    event loop is never blocked.

    Args:
        content_json:    JSON string matching the DocumentSpec schema.
        output_filename: Target filename (placed in outputs/ directory).
        template_path:   Optional absolute path to a .dotx template.

    Returns:
        JSON string: {"success": true, "output_path": "…", "filename": "…"}
        or            {"success": false, "error": "…"}
    """
    logger.info("create_word_document: output=%s", output_filename)

    # ── Validate input ────────────────────────────────────────────────────────
    try:
        spec = DocumentSpec.model_validate_json(content_json)
    except Exception as exc:
        logger.error("Invalid DocumentSpec JSON: %s", exc)
        return json.dumps({"success": False, "error": f"Invalid document spec: {exc}"})

    # Apply a named theme preset (executive_blue, modern_dark, corporate_green,
    # elegant_purple, minimal_mono, warm_orange). Explicit style fields win.
    if preset:
        _apply_preset(spec, content_json, preset)

    # ── Security: sanitize filename + validate spec limits ────────────────────
    from core.sandbox import (
        sanitize_filename, validate_spec_size, validate_spec_limits,
        validate_template_path, SecurityError,
    )
    output_filename = sanitize_filename(output_filename)
    if not output_filename.endswith(".docx"):
        output_filename += ".docx"

    size_err = validate_spec_size(content_json)
    if size_err:
        return json.dumps({"success": False, "error": size_err})
    limits_err = validate_spec_limits(spec.model_dump(), "word")
    if limits_err:
        return json.dumps({"success": False, "error": limits_err})

    # ── Resolve paths ─────────────────────────────────────────────────────────
    output_path = settings.output_dir / output_filename
    output_path.parent.mkdir(parents=True, exist_ok=True)

    template: Path | None = None
    if template_path:
        try:
            template = validate_template_path(template_path)
        except SecurityError as sec_err:
            logger.warning("Template blocked: %s", sec_err)
            return json.dumps({"success": False, "error": str(sec_err)})

    # ── Render off the event loop via anyio's worker pool ─────────────────────
    # The server runs on anyio (FastMCP). asyncio's default executor
    # (loop.run_in_executor) is NOT serviced under the FastMCP stdio loop — the
    # submitted render sat undispatched for ~5 minutes, so the call hung and the
    # client timed out (the .docx was still produced, just far too late).
    # anyio.to_thread uses the loop's own managed worker pool and dispatches /
    # resumes correctly. Works under plain asyncio.run too (anyio detects it).
    import anyio
    renderer = _get_word_renderer()

    try:
        result_path: Path = await anyio.to_thread.run_sync(
            renderer.render, spec, output_path, template
        )
        abs_path = str(result_path.resolve())
        logger.info("Document created: %s", abs_path)
        return json.dumps(
            {"success": True, "output_path": abs_path, "filename": output_filename},
            indent=2,
        )
    except RuntimeError as exc:
        logger.error("Rendering failed: %s", exc)
        return json.dumps({"success": False, "error": str(exc)})
    except Exception as exc:
        logger.error("Unexpected rendering error: %s", exc, exc_info=True)
        return json.dumps({"success": False, "error": f"Unexpected error: {exc}"})
