"""
renderers/pptx_svg_embed.py — Attach a native SVG vector layer (with the existing
PNG as fallback) to a python-pptx picture, via the Office "svgBlip" extension.

Same idea as renderers/svg_embed.py for Word: modern PowerPoint (2016+/M365)
renders the SVG; older viewers show the PNG. Safety contract: the caller must have
already added the PNG picture; this only *augments* that picture's blip and never
raises — a failure leaves the PNG-only picture untouched.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# Office "SVG blip" extension GUID (office/drawing/2016/SVG).
_SVG_EXT_URI = "{96DAC541-7B7A-43D3-8B79-37D633B846F1}"


def add_svg_to_picture(pic, svg_bytes: bytes, slide_part) -> bool:
    """Augment an already-added python-pptx Picture with an SVG vector layer.

    Args:
        pic:        the Picture shape returned by ``shapes.add_picture(...)``.
        svg_bytes:  the SVG markup as bytes.
        slide_part: the owning slide's part (``slide.part``).

    Returns True if the SVG layer was attached, else False (PNG-only). Never raises.
    """
    if not svg_bytes:
        return False
    try:
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT
        from pptx.opc.package import Part
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import qn

        blip = pic._element.find(".//" + qn("a:blip"))
        if blip is None:
            return False

        pkg = slide_part.package
        partname = pkg.next_partname("/ppt/media/image%d.svg")
        # python-pptx Part signature: (partname, content_type, package, blob)
        svg_part = Part(partname, "image/svg+xml", pkg, svg_bytes)
        r_id = slide_part.relate_to(svg_part, RT.IMAGE)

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
    except Exception as e:  # PNG already present — degrade to raster, never raise
        logger.warning("PPTX SVG vector layer not attached (using PNG only): %s", e)
        return False
