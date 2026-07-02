"""
renderers/pdf_raster.py — Rasterize a PDF into per-page PNG images (PyMuPDF).

This is the "see-it" half of the render → rasterize → inspect loop. An exported
PDF is the ground truth of what a document actually looks like — page breaks,
table widths, font fallback, figure placement. Turning each page back into an
image lets the caller *visually* verify the result and catch layout bugs
(overflow, clipped tables, tofu glyphs) that are invisible at the spec level.

Pure-local, no network. Requires PyMuPDF (``pip install pymupdf``).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

# Rendering hundreds of pages at high DPI can blow up memory and time, so cap by
# default and let callers opt into more explicitly.
_DEFAULT_MAX_PAGES = 50
_MIN_DPI = 36
_MAX_DPI = 400


def _parse_page_spec(spec: Optional[str], total: int) -> List[int]:
    """Turn a 1-based page spec into sorted, de-duplicated 0-based indices.

    Accepts ``"1-5"``, ``"3"``, ``"1,3,7"``, ``"2-"`` (open-ended) and any
    combination. ``None``/empty selects every page. Out-of-range pages are
    silently dropped so a generous spec never errors.
    """
    if not spec or not spec.strip():
        return list(range(total))

    pages: set = set()
    for chunk in spec.replace(" ", "").split(","):
        if not chunk:
            continue
        if "-" in chunk:
            lo, _, hi = chunk.partition("-")
            start = int(lo) if lo else 1
            end = int(hi) if hi else total
        else:
            start = end = int(chunk)
        for p in range(start, end + 1):
            if 1 <= p <= total:
                pages.add(p - 1)
    return sorted(pages)


def rasterize_pdf(
    pdf_path: str,
    output_dir: Optional[str] = None,
    dpi: int = 150,
    pages: Optional[str] = None,
    max_pages: int = _DEFAULT_MAX_PAGES,
) -> dict:
    """Render PDF pages to PNG files on disk.

    Args:
        pdf_path:   Absolute path to a ``.pdf`` file.
        output_dir: Folder for the PNGs. Defaults to ``<pdf_stem>_pages/`` next
                    to the source PDF.
        dpi:        Output resolution (clamped to 36–400). 150 ≈ screen, 300 print.
        pages:      1-based page spec (e.g. ``"1-3"``); ``None`` renders all.
        max_pages:  Safety cap on how many pages to render in one call.

    Returns:
        dict: ``{success, pdf_path, page_count, rendered, dpi, output_dir,
                 images:[{page, path, width_px, height_px}], truncated, warnings}``
    """
    src = Path(pdf_path)
    if not src.exists():
        return {"success": False, "error": f"file not found: {pdf_path}"}
    if src.suffix.lower() != ".pdf":
        return {"success": False, "error": f"not a PDF: {src.suffix or '<none>'}"}

    try:
        import fitz  # PyMuPDF
    except ImportError:
        return {
            "success": False,
            "error": "PyMuPDF not installed. Run: pip install pymupdf",
        }

    dpi = max(_MIN_DPI, min(_MAX_DPI, int(dpi)))

    out_dir = Path(output_dir) if output_dir else src.parent / f"{src.stem}_pages"
    out_dir.mkdir(parents=True, exist_ok=True)

    warnings: List[str] = []
    images: List[dict] = []
    truncated = False

    doc = fitz.open(str(src))
    try:
        total = doc.page_count
        selected = _parse_page_spec(pages, total)
        if len(selected) > max_pages:
            warnings.append(
                f"selected {len(selected)} pages; rendered the first {max_pages} "
                f"(raise max_pages to render more)"
            )
            selected = selected[:max_pages]
            truncated = True

        zoom = dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        for idx in selected:
            page = doc.load_page(idx)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            png_path = out_dir / f"{src.stem}_p{idx + 1:03d}.png"
            pix.save(str(png_path))
            images.append({
                "page": idx + 1,
                "path": str(png_path.resolve()),
                "width_px": pix.width,
                "height_px": pix.height,
            })
    finally:
        doc.close()

    logger.info(
        "rasterize_pdf: %s → %d/%d page(s) @ %d dpi", src.name, len(images),
        total, dpi,
    )
    return {
        "success": True,
        "pdf_path": str(src.resolve()),
        "page_count": total,
        "rendered": len(images),
        "dpi": dpi,
        "output_dir": str(out_dir.resolve()),
        "images": images,
        "truncated": truncated,
        "warnings": warnings,
    }
