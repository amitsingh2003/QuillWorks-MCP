"""
renderers/mermaid/render_docx.py — Insert a Mermaid diagram into a python-docx
Document as a PNG with optional figure caption.
"""

from __future__ import annotations

from io import BytesIO
from typing import Optional

from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image

from .ir import Diagram, Palette
from .render_image import ImageBackend


# Letter portrait with 1" margins → 6.5" × 9" content area.
# Cap diagram height at 7.5" so a caption + spacing still fits.
MAX_HEIGHT_INCHES = 7.5


def render_to_docx(
    diagram: Diagram,
    doc,
    palette: Optional[Palette] = None,
    width_inches: float = 6.5,
    caption: Optional[str] = None,
    caption_prefix: str = "Figure",
    figure_number: Optional[int] = None,
    raw_code: Optional[str] = None,
) -> None:
    """Render `diagram` as a PNG and insert it into the python-docx Document
    inline at the current end-of-document position, with an optional caption.

    Tries Playwright first (uses real Mermaid.js — proper edge routing and font
    metrics, no text/arrow overlap). Falls back to the Pillow ImageBackend when
    Playwright is unavailable.

    The image is scaled down if its natural aspect ratio would push the
    rendered height past `MAX_HEIGHT_INCHES`, preventing tall diagrams from
    overflowing the page.
    """
    palette = palette or Palette()

    # Attempt 1: Playwright — pixel-perfect Mermaid.js rendering. Capture the
    # native SVG too, so we can embed a true vector (crisp at any zoom) with the
    # PNG as a universal fallback.
    buf = None
    svg_markup = None
    if raw_code:
        try:
            from .render_playwright import render_mermaid_assets
            # device_scale=3 → extra pixels so small text in dense / very wide
            # diagrams stays legible in the PNG fallback after page-fit scaling.
            assets = render_mermaid_assets(
                raw_code, theme="default", background="white", device_scale=3.0,
            )
            if assets and assets.get("png"):
                buf = BytesIO(assets["png"])
                svg_markup = assets.get("svg")
        except Exception:
            buf = None
            svg_markup = None

    # Attempt 2: Pillow ImageBackend fallback
    if buf is None:
        buf = ImageBackend(palette).render(diagram)

    # Inspect rendered PNG to compute aspect-aware width.
    buf.seek(0)
    with Image.open(buf) as img:
        img_w, img_h = img.size
    buf.seek(0)

    final_w = width_inches
    if img_w > 0 and img_h > 0:
        projected_h = width_inches * (img_h / img_w)
        if projected_h > MAX_HEIGHT_INCHES:
            final_w = MAX_HEIGHT_INCHES * (img_w / img_h)
            # Don't go absurdly narrow either — keep at least 3"
            final_w = max(final_w, 3.0)

    # Insert image — as a native SVG vector (with PNG fallback) when we captured
    # the Mermaid SVG, otherwise a plain PNG.
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p_img.add_run()
    buf.seek(0)
    if svg_markup:
        from renderers.svg_embed import add_svg_picture
        add_svg_picture(run, svg_markup.encode("utf-8"), buf, Inches(final_w))
    else:
        run.add_picture(buf, width=Inches(final_w))

    # Caption
    if caption:
        cap_para = doc.add_paragraph()
        cap_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        prefix_text = f"{caption_prefix} {figure_number}: " if figure_number else f"{caption_prefix}: "
        cap_run = cap_para.add_run(prefix_text)
        cap_run.bold = True
        cap_run.font.size = Pt(9)
        cap_run.font.color.rgb = RGBColor.from_string(palette.text_secondary.lstrip("#"))
        body_run = cap_para.add_run(caption)
        body_run.italic = True
        body_run.font.size = Pt(9)
        body_run.font.color.rgb = RGBColor.from_string(palette.text_secondary.lstrip("#"))
