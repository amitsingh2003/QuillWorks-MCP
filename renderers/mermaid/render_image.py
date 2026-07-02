"""
renderers/mermaid/render_image.py — Pillow-based PNG renderer for Mermaid IR.

Used to embed diagrams into Word, Excel, and as standalone PNG previews.
For PowerPoint we have a separate `render_pptx.py` that emits native shapes
for full editability.

All drawing uses the project's Pillow font helper (Segoe UI / Calibri).
Output is anti-aliased: we render at 2x then downsample for crisp output.
"""

from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Optional, Tuple, Union

from PIL import Image, ImageDraw, ImageFont

from ..diagram_gen import _get_font, _hex_to_rgb  # reuse existing helpers
from .ir import (
    Diagram,
    DiagramKind,
    Edge,
    EdgeStyle,
    Node,
    NodeShape,
    Palette,
    SequenceMessage,
)
from .layout import layout as compute_layout, SEQ_LANE_H_HEAD, SEQ_TOP_PAD, SEQ_MSG_GAP


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def render_to_png(
    diagram: Diagram,
    output: Union[str, Path, io.BytesIO, None] = None,
    palette: Optional[Palette] = None,
    dpi: int = 200,
    max_width_px: int = 2400,
) -> Union[Path, io.BytesIO]:
    """Render `diagram` to a PNG. If `output` is None, returns a BytesIO.
    Otherwise writes to the given file path / buffer and returns it.
    """
    palette = palette or Palette()
    buf_or_path = ImageBackend(palette).render(diagram, dpi=dpi, max_width_px=max_width_px)

    if output is None:
        return buf_or_path

    if isinstance(output, io.BytesIO):
        output.write(buf_or_path.getvalue())
        output.seek(0)
        return output

    p = Path(output)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(buf_or_path.getvalue())
    return p


class ImageBackend:
    """Pillow PNG backend for the Mermaid IR.

    Renders at 2x then downsamples for crisper output (super-sampling AA).
    """

    SUPER = 2  # super-sampling multiplier

    def __init__(self, palette: Palette):
        self.p = palette

    # ── entry ─────────────────────────────────────────────────────────────
    def render(self, d: Diagram, dpi: int = 200, max_width_px: int = 2400) -> io.BytesIO:
        cw, ch = compute_layout(d)
        # Apply super-sampling
        S = self.SUPER
        cw_s, ch_s = max(cw * S, 200), max(ch * S, 200)

        # If too wide, scale down the super-sample so we don't blow up memory
        if cw_s > max_width_px * S:
            scale = (max_width_px * S) / cw_s
            cw_s = int(cw_s * scale)
            ch_s = int(ch_s * scale)
            self._global_scale = scale  # type: ignore[attr-defined]
        else:
            self._global_scale = 1.0  # type: ignore[attr-defined]

        img = Image.new("RGB", (cw_s, ch_s), _hex_to_rgb(self.p.surface))
        draw = ImageDraw.Draw(img)
        self._draw = draw
        self._S = S * self._global_scale  # type: ignore[attr-defined]

        # Title
        title_h = 0
        if d.title:
            title_h = self._draw_title(d.title, cw_s)

        # Dispatch by kind
        if d.kind in (DiagramKind.FLOWCHART, DiagramKind.STATE):
            self._draw_flowchart(d, y_offset=title_h)
        elif d.kind == DiagramKind.SEQUENCE:
            self._draw_sequence(d, y_offset=title_h)
        elif d.kind == DiagramKind.CLASS:
            self._draw_class(d, y_offset=title_h)
        elif d.kind == DiagramKind.ER:
            self._draw_er(d, y_offset=title_h)
        elif d.kind == DiagramKind.PIE:
            self._draw_pie(d, cw_s, ch_s, y_offset=title_h)
        elif d.kind == DiagramKind.JOURNEY:
            self._draw_journey(d, y_offset=title_h)
        elif d.kind == DiagramKind.MINDMAP:
            self._draw_mindmap(d, cw_s, ch_s, y_offset=title_h)
        else:
            self._draw_fallback(d, cw_s, ch_s)

        # Downsample for AA
        if self._global_scale != 1.0 or S > 1:
            final_w = int(cw_s / S)
            final_h = int(ch_s / S)
            img = img.resize((max(final_w, 200), max(final_h, 200)), Image.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="PNG", dpi=(dpi, dpi))
        buf.seek(0)
        return buf

    # ── primitives ────────────────────────────────────────────────────────
    def _sc(self, v: float) -> int:
        """Scale geometry to super-sampled canvas."""
        return int(round(v * self._S))

    def _font(self, size_pt: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        # Convert pt-equiv to super-sampled px (rough: 1pt ≈ 1.333px at 96dpi)
        px = max(8, int(size_pt * 1.33 * self._S))
        return _get_font(px, bold=bold)

    def _text_size(self, text: str, font) -> Tuple[int, int]:
        try:
            l, t, r, b = self._draw.textbbox((0, 0), text, font=font)
            return r - l, b - t
        except Exception:
            return font.getsize(text) if hasattr(font, "getsize") else (8 * len(text), 14)

    def _draw_title(self, title: str, canvas_w: int) -> int:
        font = self._font(14, bold=True)
        w, h = self._text_size(title, font)
        x = (canvas_w - w) // 2
        y = self._sc(16)
        self._draw.text((x, y), title, font=font, fill=_hex_to_rgb(self.p.text_primary))
        return y + h + self._sc(12)

    # ─────────────────────────────────────────────────────────────────
    # FLOWCHART / STATE
    # ─────────────────────────────────────────────────────────────────
    def _draw_flowchart(self, d: Diagram, y_offset: int = 0) -> None:
        # Pass 1: edge lines + arrowheads (under nodes)
        for e in d.edges:
            self._draw_edge(d, e, y_offset, draw_label=False)
        # Pass 2: nodes (on top of edges)
        for n in d.nodes:
            self._draw_node(n, y_offset)
        # Pass 3: edge labels on top of everything so they're never buried
        for e in d.edges:
            if e.label and e.style != EdgeStyle.INVISIBLE:
                src = d.node_by_id(e.source)
                tgt = d.node_by_id(e.target)
                if src and tgt:
                    sx, sy = self._face_point(src, tgt, y_offset)
                    tx, ty = self._face_point(tgt, src, y_offset)
                    mid_pts = self._route_manhattan((sx, sy), (tx, ty))
                    self._draw_edge_label(e.label, mid_pts)

    def _draw_node(self, n: Node, y_offset: int = 0) -> None:
        x = self._sc(n.x)
        y = self._sc(n.y) + y_offset
        w = self._sc(n.width)
        h = self._sc(n.height)
        radius = self._sc(8)
        fill_hex, stroke_hex = self.p.shape_colors(n.shape)
        fill = _hex_to_rgb(fill_hex)
        stroke = _hex_to_rgb(stroke_hex)
        text_color = _hex_to_rgb(self.p.text_primary)
        line_w = max(2, self._sc(1.8))

        shape = n.shape
        if shape == NodeShape.DIAMOND:
            cx, cy = x + w // 2, y + h // 2
            pts = [(cx, y), (x + w, cy), (cx, y + h), (x, cy)]
            self._draw.polygon(pts, fill=fill, outline=stroke)
            # Pillow's polygon outline is thin; draw a polyline for thicker stroke
            self._draw.line(pts + [pts[0]], fill=stroke, width=line_w)
        elif shape in (NodeShape.CIRCLE, NodeShape.DOUBLE_CIRCLE):
            self._draw.ellipse((x, y, x + w, y + h), fill=fill, outline=stroke, width=line_w)
            if shape == NodeShape.DOUBLE_CIRCLE:
                pad = self._sc(5)
                self._draw.ellipse((x + pad, y + pad, x + w - pad, y + h - pad),
                                   outline=stroke, width=line_w)
        elif shape == NodeShape.STADIUM:
            self._rounded_rect(x, y, x + w, y + h, h // 2, fill, stroke, line_w)
        elif shape == NodeShape.ROUND:
            self._rounded_rect(x, y, x + w, y + h, radius * 2, fill, stroke, line_w)
        elif shape == NodeShape.CYLINDER:
            self._draw_cylinder(x, y, w, h, fill, stroke, line_w)
        elif shape == NodeShape.HEX:
            self._draw_hex(x, y, w, h, fill, stroke, line_w)
        elif shape == NodeShape.PARALLELOGRAM:
            sk = self._sc(14)
            pts = [(x + sk, y), (x + w, y), (x + w - sk, y + h), (x, y + h)]
            self._draw.polygon(pts, fill=fill, outline=stroke)
            self._draw.line(pts + [pts[0]], fill=stroke, width=line_w)
        elif shape == NodeShape.SUBROUTINE:
            self._rounded_rect(x, y, x + w, y + h, radius, fill, stroke, line_w)
            inset = self._sc(6)
            self._draw.line([(x + inset, y), (x + inset, y + h)], fill=stroke, width=line_w)
            self._draw.line([(x + w - inset, y), (x + w - inset, y + h)], fill=stroke, width=line_w)
        else:  # RECT
            self._rounded_rect(x, y, x + w, y + h, radius, fill, stroke, line_w)

        # Label
        self._draw_centered_text(n.label, x, y, w, h, text_color, bold=False)

    def _draw_edge(self, d: Diagram, e: Edge, y_offset: int = 0, draw_label: bool = True) -> None:
        src = d.node_by_id(e.source)
        tgt = d.node_by_id(e.target)
        if not src or not tgt or e.style == EdgeStyle.INVISIBLE:
            return
        # Source/target edge points (closest face)
        sx, sy = self._face_point(src, tgt, y_offset)
        tx, ty = self._face_point(tgt, src, y_offset)
        color = _hex_to_rgb(self.p.arrow)
        width = max(1, self._sc(2 if e.style == EdgeStyle.THICK else 1.4))

        # Manhattan routing for vertical/horizontal main axis
        mid_pts = self._route_manhattan((sx, sy), (tx, ty))

        if e.style == EdgeStyle.DOTTED:
            self._draw_dotted_polyline(mid_pts, color, width)
        else:
            for i in range(len(mid_pts) - 1):
                self._draw.line([mid_pts[i], mid_pts[i + 1]], fill=color, width=width)

        # Arrowheads
        if e.arrow_target:
            self._draw_arrowhead(mid_pts[-2], mid_pts[-1], color)
        if e.arrow_source:
            self._draw_arrowhead(mid_pts[1], mid_pts[0], color)

        # Label drawn in a separate pass by _draw_flowchart so it sits above nodes
        if draw_label and e.label:
            self._draw_edge_label(e.label, mid_pts)

    def _face_point(self, src: Node, tgt: Node, y_offset: int) -> Tuple[int, int]:
        """Return the connection point on `src` facing `tgt`."""
        scx = self._sc(src.x + src.width / 2)
        scy = self._sc(src.y + src.height / 2) + y_offset
        tcx = self._sc(tgt.x + tgt.width / 2)
        tcy = self._sc(tgt.y + tgt.height / 2) + y_offset
        dx, dy = tcx - scx, tcy - scy
        if abs(dx) >= abs(dy):
            # exit horizontally
            x = self._sc(src.x + src.width) if dx > 0 else self._sc(src.x)
            return x, scy
        else:
            y = self._sc(src.y + src.height) + y_offset if dy > 0 else self._sc(src.y) + y_offset
            return scx, y

    def _route_manhattan(self, a: Tuple[int, int], b: Tuple[int, int]) -> list:
        ax, ay = a
        bx, by = b
        # Choose midpoint based on dominant axis
        if abs(bx - ax) >= abs(by - ay):
            # horizontal-dominant: a → mx,ay → mx,by → b
            mx = (ax + bx) // 2
            return [(ax, ay), (mx, ay), (mx, by), (bx, by)]
        else:
            my = (ay + by) // 2
            return [(ax, ay), (ax, my), (bx, my), (bx, by)]

    def _draw_arrowhead(self, p_from: Tuple[int, int], p_to: Tuple[int, int],
                        color: Tuple[int, int, int]) -> None:
        x1, y1 = p_from
        x2, y2 = p_to
        ang = math.atan2(y2 - y1, x2 - x1)
        size = self._sc(9)
        wing = 0.45  # radians
        p1 = (x2 - size * math.cos(ang - wing), y2 - size * math.sin(ang - wing))
        p2 = (x2 - size * math.cos(ang + wing), y2 - size * math.sin(ang + wing))
        self._draw.polygon([(x2, y2), p1, p2], fill=color)

    def _draw_dotted_polyline(self, pts: list, color, width: int) -> None:
        # Render with dashed segments along each leg
        dash = self._sc(6)
        gap = self._sc(4)
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            length = math.hypot(x2 - x1, y2 - y1)
            if length < 1:
                continue
            steps = int(length // (dash + gap))
            ux, uy = (x2 - x1) / length, (y2 - y1) / length
            d = 0.0
            for _ in range(steps + 1):
                sx, sy = x1 + ux * d, y1 + uy * d
                ex, ey = x1 + ux * min(d + dash, length), y1 + uy * min(d + dash, length)
                self._draw.line([(sx, sy), (ex, ey)], fill=color, width=width)
                d += dash + gap

    def _draw_edge_label(self, label: str, pts: list) -> None:
        # Place at the midpoint segment of the polyline
        mid_i = len(pts) // 2
        x1, y1 = pts[max(0, mid_i - 1)]
        x2, y2 = pts[mid_i]
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        font = self._font(9)
        w, h = self._text_size(label, font)
        pad = self._sc(3)
        # White background for legibility
        self._draw.rectangle(
            (cx - w // 2 - pad, cy - h // 2 - pad, cx + w // 2 + pad, cy + h // 2 + pad),
            fill=_hex_to_rgb(self.p.surface),
        )
        self._draw.text(
            (cx - w // 2, cy - h // 2), label, font=font,
            fill=_hex_to_rgb(self.p.text_secondary),
        )

    def _rounded_rect(self, x1, y1, x2, y2, radius, fill, stroke, line_w):
        try:
            self._draw.rounded_rectangle((x1, y1, x2, y2), radius=radius,
                                         fill=fill, outline=stroke, width=line_w)
        except AttributeError:
            self._draw.rectangle((x1, y1, x2, y2), fill=fill, outline=stroke, width=line_w)

    def _draw_cylinder(self, x, y, w, h, fill, stroke, line_w):
        ellipse_h = self._sc(14)
        # body
        self._draw.rectangle((x, y + ellipse_h // 2, x + w, y + h - ellipse_h // 2),
                             fill=fill, outline=None)
        # top + bottom ellipses
        self._draw.ellipse((x, y, x + w, y + ellipse_h), fill=fill, outline=stroke, width=line_w)
        self._draw.ellipse((x, y + h - ellipse_h, x + w, y + h), fill=fill, outline=stroke, width=line_w)
        # sides
        self._draw.line([(x, y + ellipse_h // 2), (x, y + h - ellipse_h // 2)], fill=stroke, width=line_w)
        self._draw.line([(x + w, y + ellipse_h // 2), (x + w, y + h - ellipse_h // 2)], fill=stroke, width=line_w)

    def _draw_hex(self, x, y, w, h, fill, stroke, line_w):
        s = self._sc(12)
        pts = [(x + s, y), (x + w - s, y), (x + w, y + h // 2),
               (x + w - s, y + h), (x + s, y + h), (x, y + h // 2)]
        self._draw.polygon(pts, fill=fill, outline=stroke)
        self._draw.line(pts + [pts[0]], fill=stroke, width=line_w)

    def _draw_centered_text(self, text: str, x: int, y: int, w: int, h: int,
                            color: Tuple[int, int, int], bold: bool = False) -> None:
        if not text:
            return
        font = self._font(10, bold=bold)
        lines = text.split("\n")
        line_h = self._text_size("Ag", font)[1]
        total_h = line_h * len(lines)
        y_cur = y + (h - total_h) // 2
        for line in lines:
            tw, _ = self._text_size(line, font)
            self._draw.text((x + (w - tw) // 2, y_cur), line, font=font, fill=color)
            y_cur += line_h

    # ─────────────────────────────────────────────────────────────────
    # SEQUENCE DIAGRAM
    # ─────────────────────────────────────────────────────────────────
    def _draw_sequence(self, d: Diagram, y_offset: int = 0) -> None:
        if not d.actors:
            return
        # Actor heads (top) + lifelines down to bottom
        head_color = _hex_to_rgb(self.p.accent_soft)
        head_stroke = _hex_to_rgb(self.p.accent)
        text_color = _hex_to_rgb(self.p.text_primary)
        lifeline_color = _hex_to_rgb(self.p.border)
        line_w = max(1, self._sc(1.4))

        msg_count = max(1, len(d.messages))
        bottom_y = self._sc(SEQ_TOP_PAD + SEQ_LANE_H_HEAD + 20 + msg_count * SEQ_MSG_GAP + 20) + y_offset

        for a in d.actors:
            x = self._sc(a.x); y = self._sc(a.y) + y_offset
            w = self._sc(a.width); h = self._sc(a.height)
            self._rounded_rect(x, y, x + w, y + h, self._sc(6), head_color, head_stroke, line_w)
            self._draw_centered_text(a.label, x, y, w, h, text_color, bold=True)
            # Lifeline (dotted vertical)
            cx = x + w // 2
            self._draw_dotted_polyline([(cx, y + h), (cx, bottom_y)], lifeline_color, line_w)
            # Bottom actor head copy (Mermaid convention)
            self._rounded_rect(x, bottom_y, x + w, bottom_y + h, self._sc(6),
                               head_color, head_stroke, line_w)
            self._draw_centered_text(a.label, x, bottom_y, w, h, text_color, bold=True)

        # Messages
        msg_y_start = self._sc(SEQ_TOP_PAD + SEQ_LANE_H_HEAD + 30) + y_offset
        actor_cx = {a.id: self._sc(a.x + a.width / 2) for a in d.actors}
        arrow_color = _hex_to_rgb(self.p.arrow)
        for i, m in enumerate(d.messages):
            y = msg_y_start + i * self._sc(SEQ_MSG_GAP)
            if m.source not in actor_cx or m.target not in actor_cx:
                continue
            sx = actor_cx[m.source]; tx = actor_cx[m.target]
            if m.is_self:
                # self-call loop
                loop_w = self._sc(40)
                pts = [(sx, y), (sx + loop_w, y), (sx + loop_w, y + self._sc(20)), (sx, y + self._sc(20))]
                if m.style == EdgeStyle.DOTTED:
                    self._draw_dotted_polyline(pts, arrow_color, line_w)
                else:
                    for j in range(len(pts) - 1):
                        self._draw.line([pts[j], pts[j + 1]], fill=arrow_color, width=line_w)
                self._draw_arrowhead(pts[-2], pts[-1], arrow_color)
                if m.label:
                    font = self._font(9)
                    self._draw.text((sx + loop_w + self._sc(8), y - self._sc(2)),
                                    m.label, font=font, fill=_hex_to_rgb(self.p.text_secondary))
            else:
                # horizontal arrow
                if m.style == EdgeStyle.DOTTED:
                    self._draw_dotted_polyline([(sx, y), (tx, y)], arrow_color, line_w)
                else:
                    self._draw.line([(sx, y), (tx, y)], fill=arrow_color, width=line_w)
                self._draw_arrowhead((sx, y), (tx, y), arrow_color)
                if m.label:
                    font = self._font(9, bold=False)
                    label_w, label_h = self._text_size(m.label, font)
                    cx = (sx + tx) // 2
                    pad = self._sc(3)
                    self._draw.rectangle(
                        (cx - label_w // 2 - pad, y - label_h - pad - self._sc(2),
                         cx + label_w // 2 + pad, y - self._sc(2)),
                        fill=_hex_to_rgb(self.p.surface),
                    )
                    self._draw.text(
                        (cx - label_w // 2, y - label_h - self._sc(4)),
                        m.label, font=font, fill=_hex_to_rgb(self.p.text_secondary),
                    )

    # ─────────────────────────────────────────────────────────────────
    # CLASS DIAGRAM
    # ─────────────────────────────────────────────────────────────────
    def _draw_class(self, d: Diagram, y_offset: int = 0) -> None:
        # Edges first
        for e in d.edges:
            self._draw_edge(d, e, y_offset)
        # Boxes with header + member rows
        stroke = _hex_to_rgb(self.p.accent)
        header_fill = _hex_to_rgb(self.p.accent_soft)
        body_fill = _hex_to_rgb(self.p.surface)
        text_color = _hex_to_rgb(self.p.text_primary)
        member_color = _hex_to_rgb(self.p.text_secondary)
        line_w = max(1, self._sc(1.4))

        from .layout import CLASS_HEADER_H, CLASS_ROW_H
        for n in d.nodes:
            x = self._sc(n.x); y = self._sc(n.y) + y_offset
            w = self._sc(n.width); h = self._sc(n.height)
            # Body fill
            self._rounded_rect(x, y, x + w, y + h, self._sc(4), body_fill, stroke, line_w)
            # Header band
            hdr_h = self._sc(CLASS_HEADER_H)
            self._draw.rectangle((x + line_w, y + line_w, x + w - line_w, y + hdr_h),
                                 fill=header_fill)
            # Title
            font = self._font(11, bold=True)
            tw, _ = self._text_size(n.label, font)
            self._draw.text((x + (w - tw) // 2, y + self._sc(8)),
                            n.label, font=font, fill=text_color)
            # Separator
            self._draw.line([(x + line_w, y + hdr_h), (x + w - line_w, y + hdr_h)],
                            fill=stroke, width=line_w)
            # Members
            members = d.class_members.get(n.id, [])
            mf = self._font(9)
            mx = x + self._sc(10)
            my = y + hdr_h + self._sc(6)
            for m in members:
                txt = f"{m.visibility} {m.signature or m.name}"
                self._draw.text((mx, my), txt, font=mf, fill=member_color)
                my += self._sc(CLASS_ROW_H)

    # ─────────────────────────────────────────────────────────────────
    # ER DIAGRAM
    # ─────────────────────────────────────────────────────────────────
    def _draw_er(self, d: Diagram, y_offset: int = 0) -> None:
        # Edges first
        for e in d.edges:
            self._draw_edge(d, e, y_offset)
        # Boxes
        stroke = _hex_to_rgb(self.p.accent)
        header_fill = _hex_to_rgb(self.p.accent_soft)
        body_fill = _hex_to_rgb(self.p.surface)
        text_color = _hex_to_rgb(self.p.text_primary)
        attr_color = _hex_to_rgb(self.p.text_secondary)
        line_w = max(1, self._sc(1.4))

        from .layout import ER_HEADER_H, ER_ATTR_H
        ent_by_name = {e.name: e for e in d.er_entities}
        for n in d.nodes:
            x = self._sc(n.x); y = self._sc(n.y) + y_offset
            w = self._sc(n.width); h = self._sc(n.height)
            self._rounded_rect(x, y, x + w, y + h, self._sc(4), body_fill, stroke, line_w)
            hdr_h = self._sc(ER_HEADER_H)
            self._draw.rectangle((x + line_w, y + line_w, x + w - line_w, y + hdr_h),
                                 fill=header_fill)
            font = self._font(11, bold=True)
            tw, _ = self._text_size(n.label, font)
            self._draw.text((x + (w - tw) // 2, y + self._sc(8)), n.label, font=font, fill=text_color)
            self._draw.line([(x + line_w, y + hdr_h), (x + w - line_w, y + hdr_h)],
                            fill=stroke, width=line_w)
            ent = ent_by_name.get(n.id)
            if not ent:
                continue
            af = self._font(9)
            ax = x + self._sc(10); ay = y + hdr_h + self._sc(6)
            for (typ, name) in ent.attributes:
                self._draw.text((ax, ay), f"{typ}  {name}", font=af, fill=attr_color)
                ay += self._sc(ER_ATTR_H)

        # Draw cardinality labels just outside the entity edge
        for rel in d.er_relations:
            src = d.node_by_id(rel.source); tgt = d.node_by_id(rel.target)
            if not src or not tgt:
                continue
            sp = self._face_point(src, tgt, y_offset)
            tp = self._face_point(tgt, src, y_offset)
            font = self._font(8, bold=True)
            # Offset each label outward away from its node center, toward the peer
            for (node, pt, peer_pt, card) in (
                (src, sp, tp, rel.source_cardinality),
                (tgt, tp, sp, rel.target_cardinality),
            ):
                if not card:
                    continue
                dx = 1 if peer_pt[0] > pt[0] else -1 if peer_pt[0] < pt[0] else 0
                dy = 1 if peer_pt[1] > pt[1] else -1 if peer_pt[1] < pt[1] else 0
                lx = pt[0] + dx * self._sc(8) - (self._sc(10) if dx < 0 else 0)
                ly = pt[1] + dy * self._sc(6) - (self._sc(12) if dy < 0 else 0)
                self._draw.text((lx, ly), card, font=font,
                                fill=_hex_to_rgb(self.p.accent))

    # ─────────────────────────────────────────────────────────────────
    # PIE
    # ─────────────────────────────────────────────────────────────────
    def _draw_pie(self, d: Diagram, canvas_w: int, canvas_h: int, y_offset: int = 0) -> None:
        if not d.pie_slices:
            return
        total = sum(s.value for s in d.pie_slices) or 1.0
        # Pie on left half, legend on right
        size = min(canvas_w // 2 - self._sc(60), canvas_h - y_offset - self._sc(60))
        size = max(size, self._sc(160))
        cx = self._sc(40) + size // 2
        cy = y_offset + (canvas_h - y_offset) // 2
        bbox = (cx - size // 2, cy - size // 2, cx + size // 2, cy + size // 2)

        start_deg = -90.0
        cats = self.p.categorical
        for i, s in enumerate(d.pie_slices):
            sweep = (s.value / total) * 360.0
            color = _hex_to_rgb(cats[i % len(cats)])
            self._draw.pieslice(bbox, start=start_deg, end=start_deg + sweep,
                                fill=color, outline=_hex_to_rgb(self.p.surface),
                                width=max(1, self._sc(2)))
            start_deg += sweep

        # Legend
        lx = cx + size // 2 + self._sc(30)
        ly = y_offset + self._sc(20)
        font = self._font(10)
        for i, s in enumerate(d.pie_slices):
            color = _hex_to_rgb(cats[i % len(cats)])
            sw = self._sc(14)
            self._draw.rectangle((lx, ly, lx + sw, ly + sw), fill=color)
            pct = (s.value / total) * 100
            label = f"{s.label}  —  {s.value:g}  ({pct:.1f}%)"
            self._draw.text((lx + sw + self._sc(8), ly), label, font=font,
                            fill=_hex_to_rgb(self.p.text_primary))
            ly += self._sc(26)

    # ─────────────────────────────────────────────────────────────────
    # JOURNEY
    # ─────────────────────────────────────────────────────────────────
    def _draw_journey(self, d: Diagram, y_offset: int = 0) -> None:
        if not d.journey_tasks:
            return
        # Horizontal strip of tasks; color by score (1=warm/cold, 5=success)
        x = self._sc(40)
        y = y_offset + self._sc(40)
        col_w = self._sc(150)
        box_h = self._sc(80)
        font = self._font(10, bold=True)
        sub_font = self._font(9)
        prev_section = None
        for t in d.journey_tasks:
            # Section divider
            if t.section != prev_section:
                if prev_section is not None:
                    x += self._sc(16)
                self._draw.text((x, y - self._sc(28)), t.section, font=font,
                                fill=_hex_to_rgb(self.p.text_secondary))
                prev_section = t.section
            # Pick color: low score → warm, high → success
            if t.score >= 4:
                fill = _hex_to_rgb(self.p.accent_success)
            elif t.score >= 3:
                fill = _hex_to_rgb(self.p.accent)
            else:
                fill = _hex_to_rgb(self.p.accent_warm)
            text_fill = _hex_to_rgb(self.p.text_on_accent)
            self._rounded_rect(x, y, x + col_w - self._sc(10), y + box_h,
                               self._sc(8), fill, fill, 1)
            # Title + score
            self._draw_centered_text(t.title, x, y, col_w - self._sc(10), box_h // 2,
                                     text_fill, bold=True)
            star = "★" * t.score + "☆" * (5 - t.score)
            self._draw_centered_text(star, x, y + box_h // 2,
                                     col_w - self._sc(10), box_h // 2, text_fill, bold=False)
            # Actors below
            if t.actors:
                self._draw.text((x + self._sc(6), y + box_h + self._sc(6)),
                                ", ".join(t.actors), font=sub_font,
                                fill=_hex_to_rgb(self.p.text_secondary))
            x += col_w

    # ─────────────────────────────────────────────────────────────────
    # MINDMAP
    # ─────────────────────────────────────────────────────────────────
    def _draw_mindmap(self, d: Diagram, canvas_w: int, canvas_h: int, y_offset: int = 0) -> None:
        if not d.mindmap_root:
            return
        # Use the layout's computed _x (depth) and _y (in-order index)
        # Collect all nodes
        nodes_flat = []

        def collect(n, parent=None):
            nodes_flat.append((n, parent))
            for c in n.children:
                collect(c, n)
        collect(d.mindmap_root)

        if not nodes_flat:
            return
        max_depth = max((getattr(n, "_x", 0) for n, _ in nodes_flat), default=0) or 1
        max_y = max((getattr(n, "_y", 0) for n, _ in nodes_flat), default=0) or 1
        col_w = (canvas_w - self._sc(80)) / (max_depth + 1)
        row_h = (canvas_h - y_offset - self._sc(60)) / (max_y + 1)

        node_color = _hex_to_rgb(self.p.accent_soft)
        stroke = _hex_to_rgb(self.p.accent)
        text_color = _hex_to_rgb(self.p.text_primary)
        line_color = _hex_to_rgb(self.p.border)
        line_w = max(1, self._sc(1.4))

        # Draw connectors
        for n, parent in nodes_flat:
            if parent is None:
                continue
            x1 = self._sc(40) + getattr(parent, "_x", 0) * col_w + col_w * 0.85
            y1 = y_offset + self._sc(30) + getattr(parent, "_y", 0) * row_h + row_h * 0.5
            x2 = self._sc(40) + getattr(n, "_x", 0) * col_w + col_w * 0.15
            y2 = y_offset + self._sc(30) + getattr(n, "_y", 0) * row_h + row_h * 0.5
            mid_x = (x1 + x2) / 2
            self._draw.line([(x1, y1), (mid_x, y1), (mid_x, y2), (x2, y2)],
                            fill=line_color, width=line_w)

        for n, _ in nodes_flat:
            x = self._sc(40) + getattr(n, "_x", 0) * col_w + col_w * 0.15
            y = y_offset + self._sc(30) + getattr(n, "_y", 0) * row_h + row_h * 0.25
            w = col_w * 0.7
            h = row_h * 0.5
            self._rounded_rect(int(x), int(y), int(x + w), int(y + h),
                               self._sc(8), node_color, stroke, line_w)
            self._draw_centered_text(n.label, int(x), int(y), int(w), int(h),
                                     text_color, bold=False)

    # ─────────────────────────────────────────────────────────────────
    # FALLBACK (unsupported types: show source as monospace)
    # ─────────────────────────────────────────────────────────────────
    def _draw_fallback(self, d: Diagram, canvas_w: int, canvas_h: int) -> None:
        msg = "Mermaid diagram (rendered as source)"
        font_msg = self._font(11, bold=True)
        self._draw.text((self._sc(20), self._sc(20)), msg, font=font_msg,
                        fill=_hex_to_rgb(self.p.text_secondary))
        if d.warnings:
            wf = self._font(9)
            self._draw.text((self._sc(20), self._sc(46)),
                            " | ".join(d.warnings[:2]), font=wf,
                            fill=_hex_to_rgb(self.p.accent_warm))
        try:
            font = _get_font(int(11 * 1.33 * self._S), bold=False)
        except Exception:
            font = ImageFont.load_default()
        y = self._sc(74)
        for line in d.source.splitlines()[:40]:
            self._draw.text((self._sc(20), y), line, font=font,
                            fill=_hex_to_rgb(self.p.text_primary))
            y += int(font.size * 1.2)
            if y > canvas_h - self._sc(30):
                break
