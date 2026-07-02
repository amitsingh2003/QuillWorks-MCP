"""
tools/quarto_tools.py – Quarto-based cross-platform Office document generation.

Quarto compiles Markdown → .docx / .pptx via Pandoc without needing MS Office
or COM automation. Useful on Linux/Mac, CI runners, or hosts that don't have
Word/PowerPoint installed.

Two tools exposed:
  - create_quarto_document      → renders DocumentSpec to .docx via Quarto
  - create_quarto_presentation  → renders PresentationSpec to .pptx via Quarto
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import tempfile
import time
from pathlib import Path

from config import settings
from models.document_models import DocumentSpec
from models.presentation_models import PresentationSpec

logger = logging.getLogger(__name__)

_QUARTO_PREVIEW_DIR = Path(tempfile.gettempdir()) / "ms-word-mcp" / "previews-quarto"
_QUARTO_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)


# ── Document (.docx) ──────────────────────────────────────────────────────────

async def create_quarto_document_impl(
    content_json: str,
    output_filename: str = "document.docx",
) -> str:
    """
    Render a `DocumentSpec` to .docx via Quarto (cross-platform, no Office).

    Args:
        content_json:    JSON string matching the DocumentSpec schema.
        output_filename: Target filename (placed in outputs/ directory).

    Returns:
        JSON: {"success": true, "output_path": "...", "filename": "...",
               "file_size_kb": N, "backend": "quarto"}
    """
    logger.info("create_quarto_document: output=%s", output_filename)

    try:
        spec = DocumentSpec.model_validate_json(content_json)
    except Exception as exc:
        return json.dumps({"success": False, "error": f"Invalid document spec: {exc}"})

    from core.sandbox import sanitize_filename, validate_spec_size, validate_spec_limits
    output_filename = sanitize_filename(output_filename)
    if not output_filename.lower().endswith(".docx"):
        output_filename += ".docx"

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

    from renderers.quarto_renderer import render_spec_to_docx
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, render_spec_to_docx, spec, output_path)
    except RuntimeError as exc:
        return json.dumps({"success": False, "error": str(exc)})
    except Exception as exc:
        logger.error("quarto render crashed: %s", exc, exc_info=True)
        return json.dumps({"success": False, "error": f"unexpected error: {exc}"})

    size_kb = result.stat().st_size / 1024
    return json.dumps({
        "success": True,
        "backend": "quarto",
        "output_path": str(result.resolve()),
        "filename": result.name,
        "file_size_kb": round(size_kb, 1),
        "message": f"Document saved via Quarto: {result.name}",
    }, indent=2)


# ── Presentation (.pptx) ──────────────────────────────────────────────────────

async def create_quarto_presentation_impl(
    content_json: str,
    output_filename: str = "presentation.pptx",
) -> str:
    """
    Render a `PresentationSpec` to .pptx via Quarto (cross-platform, no Office).
    """
    logger.info("create_quarto_presentation: output=%s", output_filename)

    try:
        spec = PresentationSpec.model_validate_json(content_json)
    except Exception as exc:
        return json.dumps({"success": False, "error": f"Invalid presentation spec: {exc}"})

    from core.sandbox import sanitize_filename, validate_spec_size, validate_spec_limits
    output_filename = sanitize_filename(output_filename)
    if not output_filename.lower().endswith(".pptx"):
        output_filename += ".pptx"

    if (err := validate_spec_size(content_json)):
        return json.dumps({"success": False, "error": err})
    if (err := validate_spec_limits(spec.model_dump(), "ppt")):
        return json.dumps({"success": False, "error": err})

    output_path = settings.output_dir / output_filename
    output_path.parent.mkdir(parents=True, exist_ok=True)
    counter = 2
    base = output_path
    while output_path.exists():
        output_path = base.with_stem(f"{base.stem}_v{counter}")
        counter += 1

    from renderers.quarto_renderer import render_presentation_to_pptx
    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(None, render_presentation_to_pptx, spec, output_path)
    except RuntimeError as exc:
        return json.dumps({"success": False, "error": str(exc)})
    except Exception as exc:
        logger.error("quarto pptx render crashed: %s", exc, exc_info=True)
        return json.dumps({"success": False, "error": f"unexpected error: {exc}"})

    size_kb = result.stat().st_size / 1024
    return json.dumps({
        "success": True,
        "backend": "quarto",
        "output_path": str(result.resolve()),
        "filename": result.name,
        "file_size_kb": round(size_kb, 1),
        "message": f"Presentation saved via Quarto: {result.name}",
    }, indent=2)


# ── Status / diagnostics ──────────────────────────────────────────────────────

def quarto_renderer_status() -> dict:
    """Return Quarto availability for health_check / diagnostics."""
    from renderers.quarto_renderer import quarto_available
    return {
        "quarto_available": quarto_available(),
        "preview_dir": str(_QUARTO_PREVIEW_DIR),
        "supported_outputs": ["docx", "pptx"],
        "install_hint": (
            "Install Quarto from https://quarto.org/docs/get-started/ "
            "or `winget install --id Quarto.Quarto` (Windows)."
        ),
    }
