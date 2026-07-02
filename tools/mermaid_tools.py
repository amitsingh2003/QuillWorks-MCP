"""
tools/mermaid_tools.py — MCP tools for Mermaid diagram operations.

Two public tools (wired in main.py):

  render_mermaid_preview(code, output_path=None, accent_color=...) -> JSON
      Parse + render to a standalone PNG (preview / smoke test).

  embed_mermaid_in_document(document_path, code, caption=..., ...) -> JSON
      Embed a Mermaid diagram into an existing .docx or .pptx file.
        - .docx → inserted as a PNG figure at the end
        - .pptx → adds a new "diagram" slide with native editable shapes

The rendering pipeline is 100% local & API-free:
    Mermaid text → MermaidParser → DiagramIR → Layout → Pillow/python-pptx
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# render_mermaid_preview
# ─────────────────────────────────────────────────────────────────────────────

async def render_mermaid_preview_impl(
    code: str,
    output_path: str = "",
    accent_color: str = "#2563EB",
    dpi: int = 200,
) -> str:
    """Render Mermaid → PNG file. Returns JSON with the saved path."""
    def _run() -> dict:
        from renderers.mermaid import parse, render_to_png
        from renderers.mermaid.ir import Palette

        diagram = parse(code)
        palette = Palette.from_hex(accent_color)

        if output_path:
            out = Path(output_path)
        else:
            import tempfile
            out = Path(tempfile.gettempdir()) / f"mermaid_{abs(hash(code)) % 10**8}.png"

        # Prefer real Mermaid.js via Playwright (accurate layout / edge routing),
        # offline through the vendored bundle. Fall back to the pure-Python
        # Pillow backend if Playwright/Chromium isn't available.
        backend = "pillow"
        try:
            from renderers.mermaid.render_playwright import render_mermaid_png
            png_bytes = render_mermaid_png(code, theme="default", background="white")
            if png_bytes:
                out.write_bytes(png_bytes)
                backend = "playwright"
        except Exception:
            png_bytes = None

        if backend != "playwright":
            render_to_png(diagram, output=out, palette=palette, dpi=dpi)

        size_kb = out.stat().st_size // 1024 if out.exists() else 0
        return {
            "success": True,
            "output_path": str(out.resolve()),
            "backend": backend,
            "size_kb": size_kb,
            "diagram_kind": diagram.kind.value,
            "node_count": len(diagram.nodes),
            "edge_count": len(diagram.edges),
            "warnings": diagram.warnings,
        }

    try:
        result = await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("render_mermaid_preview failed")
        result = {"success": False, "error": str(e)}
    return json.dumps(result, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# embed_mermaid_in_document
# ─────────────────────────────────────────────────────────────────────────────

async def embed_mermaid_in_document_impl(
    document_path: str,
    code: str,
    caption: str = "",
    accent_color: str = "#2563EB",
    width_inches: float = 6.5,
    slide_title: str = "Diagram",
    as_image: bool = False,
) -> str:
    """Embed Mermaid into an existing .docx or .pptx file (modifies in place).

    For .pptx, set as_image=True to insert a high-quality Mermaid.js-rendered PNG
    (accurate auto-layout) instead of the default native editable shapes.
    """

    def _run() -> dict:
        path = Path(document_path)
        if not path.exists():
            return {"success": False, "error": f"file not found: {document_path}"}
        ext = path.suffix.lower()
        if ext not in (".docx", ".pptx"):
            return {"success": False, "error": f"unsupported extension: {ext} (need .docx or .pptx)"}

        from renderers.mermaid import parse
        from renderers.mermaid.ir import Palette
        diagram = parse(code)
        palette = Palette.from_hex(accent_color)

        if ext == ".docx":
            from docx import Document
            from renderers.mermaid.render_docx import render_to_docx
            doc = Document(str(path))
            render_to_docx(
                diagram, doc, palette=palette,
                width_inches=width_inches,
                caption=caption or None,
                # Pass the raw source so the renderer renders with real
                # Mermaid.js via Playwright (proper layout / edge routing),
                # falling back to the Pillow backend only if that's unavailable.
                raw_code=code,
            )
            doc.save(str(path))
            return {
                "success": True, "target": str(path.resolve()),
                "type": "docx", "diagram_kind": diagram.kind.value,
            }

        # .pptx
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from pptx.enum.text import PP_ALIGN
        from pptx.dml.color import RGBColor
        from renderers.mermaid import render_to_pptx_shapes

        prs = Presentation(str(path))
        # blank layout
        layout = prs.slide_layouts[6] if len(prs.slide_layouts) > 6 else prs.slide_layouts[-1]
        slide = prs.slides.add_slide(layout)

        # Title at top
        title_tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.3),
                                            prs.slide_width - Inches(1.0), Inches(0.6))
        tf = title_tb.text_frame
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.LEFT
        r = p.add_run()
        r.text = slide_title
        r.font.size = Pt(24)
        r.font.bold = True
        r.font.color.rgb = RGBColor.from_string(accent_color.lstrip("#"))

        # Diagram body
        body_left = Inches(0.5)
        body_top = Inches(1.1)
        body_w = prs.slide_width - Inches(1.0)
        body_h = prs.slide_height - Inches(1.8) - (Inches(0.5) if caption else Inches(0.0))

        rendered_as = "shapes"
        png_bytes = None
        svg_markup = None
        if as_image:
            try:
                from renderers.mermaid.render_playwright import render_mermaid_assets
                _a = render_mermaid_assets(code, theme="default", background="white")
                if _a:
                    png_bytes = _a.get("png")
                    svg_markup = _a.get("svg")
            except Exception:
                png_bytes = None
                svg_markup = None

        if png_bytes:
            # Insert the rendered PNG, scaled to fit the body box (preserve aspect),
            # then attach a native SVG vector layer (PNG stays as the fallback).
            import io as _io
            from PIL import Image as _Image
            with _Image.open(_io.BytesIO(png_bytes)) as _im:
                iw, ih = _im.size
            scale = min(body_w / iw, body_h / ih) if iw and ih else 1.0
            pic_w = int(iw * scale)
            pic_h = int(ih * scale)
            pic_left = int(body_left + (body_w - pic_w) / 2)
            pic_top = int(body_top + (body_h - pic_h) / 2)
            _pic = slide.shapes.add_picture(_io.BytesIO(png_bytes), pic_left, pic_top,
                                            width=pic_w, height=pic_h)
            if svg_markup:
                from renderers.pptx_svg_embed import add_svg_to_picture
                add_svg_to_picture(_pic, svg_markup.encode("utf-8"), slide.part)
            rendered_as = "image"
        else:
            render_to_pptx_shapes(
                diagram, slide,
                int(body_left), int(body_top),
                int(body_w), int(body_h),
                palette=palette,
            )

        if caption:
            cap_tb = slide.shapes.add_textbox(body_left, body_top + body_h + Inches(0.05),
                                              body_w, Inches(0.4))
            tf = cap_tb.text_frame
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = caption
            r.font.size = Pt(10)
            r.font.italic = True

        prs.save(str(path))
        return {
            "success": True, "target": str(path.resolve()),
            "type": "pptx", "diagram_kind": diagram.kind.value,
            "rendered_as": rendered_as,
            "slide_added": len(prs.slides),
        }

    try:
        result = await asyncio.to_thread(_run)
    except Exception as e:
        logger.exception("embed_mermaid_in_document failed")
        result = {"success": False, "error": str(e)}
    return json.dumps(result, indent=2)
