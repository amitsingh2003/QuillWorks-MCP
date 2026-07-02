"""
tools/raster_tools.py — MCP tool: rasterize a PDF into PNG page images.

The "see-it" half of the render → rasterize → inspect verification loop. Pair it
with ``export_as_pdf`` (Office → PDF), then open the returned PNG paths to
visually confirm the final layout — page breaks, table widths, figure placement,
font fallback — instead of trusting that the spec rendered correctly.

100% local, API-free. Backed by PyMuPDF.
"""

from __future__ import annotations

import asyncio
import json
import logging

logger = logging.getLogger(__name__)


async def rasterize_pdf_impl(
    pdf_path: str,
    output_dir: str = "",
    dpi: int = 150,
    pages: str = "",
    max_pages: int = 50,
) -> str:
    """Render PDF pages to PNGs. Returns JSON with page_count and image paths."""

    def _run() -> dict:
        from renderers.pdf_raster import rasterize_pdf
        return rasterize_pdf(
            pdf_path=pdf_path,
            output_dir=output_dir or None,
            dpi=dpi,
            pages=pages or None,
            max_pages=max_pages,
        )

    try:
        result = await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("rasterize_pdf failed")
        result = {"success": False, "error": str(e)}
    return json.dumps(result, indent=2)
