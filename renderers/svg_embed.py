"""
renderers/svg_embed.py — Embed a true vector SVG (with a PNG fallback) into a
python-docx run via the Office "svgBlip" extension.

Modern Word / PowerPoint (2016+ / Microsoft 365) render SVG natively; the PNG is
the fallback shown by older viewers (Word 2013, Google Docs, Quick Look, older
LibreOffice). The result is a crisp, zoom-independent diagram with universal
graceful degradation — and needs no external binary (no Inkscape / Cairo),
because callers already have the SVG markup in hand.

Safety contract: the PNG is inserted first and unconditionally; the SVG vector
layer is attached in a try/except. A failure degrades to PNG-only and never
raises, so a malformed SVG can never corrupt the document.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Office "SVG blip" extension GUID (office/drawing/2016/SVG).
_SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"


def add_svg_picture(run, svg_bytes: bytes, png_fallback, width) -> bool:
    """Insert a picture into *run*: a PNG raster plus a native SVG vector layer.

    Args:
        run:          a python-docx Run.
        svg_bytes:    the SVG markup as bytes (self-contained).
        png_fallback: path or file-like PNG used as the visible fallback raster.
        width:        docx width (e.g. ``Inches(6.5)``).

    Returns:
        True if the SVG vector layer was attached; False if it degraded to
        PNG-only. The picture is inserted in both cases — this never raises.
    """
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn

    # 1) Insert the PNG normally — the fallback raster, and it gives us a blip.
    run.add_picture(png_fallback, width=width)

    if not svg_bytes:
        return False

    try:
        drawings = run._r.findall(qn("w:drawing"))
        if not drawings:
            return False
        blip = drawings[-1].find(".//" + qn("a:blip"))
        if blip is None:
            return False

        # 2) Register the SVG as an image part related to the owning part.
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        from docx.opc.part import Part

        owner = run.part
        partname = owner.package.next_partname("/word/media/image%d.svg")
        svg_part = Part(partname, "image/svg+xml", svg_bytes, owner.package)
        r_id = owner.relate_to(svg_part, RT.IMAGE)

        # 3) Attach the svgBlip extension pointing at the SVG relationship.
        ext = parse_xml(
            '<a:extLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            f'<a:ext uri="{_SVG_EXT_URI}">'
            '<asvg:svgBlip '
            'xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            f'r:embed="{r_id}"/>'
            "</a:ext></a:extLst>"
        )
        blip.append(ext)
        return True
    except Exception as e:  # PNG already inserted — degrade to raster, never raise
        logger.warning("SVG vector layer not attached (using PNG only): %s", e)
        return False
