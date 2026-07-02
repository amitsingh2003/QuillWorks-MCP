"""
renderers/mermaid/render_pptx.py — Native python-pptx shape backend for Mermaid IR.

Emits fully-editable PowerPoint shapes (rectangles, diamonds, connectors, text frames).
The user can click and edit any element after opening the .pptx — no flattened image.

For unsupported diagram types we fall back to embedding the PNG output from
the ImageBackend so PowerPoint slides still get a visual.
"""

from __future__ import annotations

from io import BytesIO
from typing import Optional

from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.util import Emu, Pt
from pptx.dml.color import RGBColor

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
from .layout import (
    layout as compute_layout,
    CLASS_HEADER_H,
    CLASS_ROW_H,
    ER_HEADER_H,
    ER_ATTR_H,
    SEQ_TOP_PAD,
    SEQ_LANE_H_HEAD,
    SEQ_MSG_GAP,
    SEQ_BOTTOM_PAD,
)


# Mapping IR shape → PowerPoint auto-shape
_SHAPE_MAP = {
    NodeShape.RECT: MSO_SHAPE.ROUNDED_RECTANGLE,
    NodeShape.ROUND: MSO_SHAPE.ROUNDED_RECTANGLE,
    NodeShape.STADIUM: MSO_SHAPE.ROUNDED_RECTANGLE,
    NodeShape.SUBROUTINE: MSO_SHAPE.RECTANGLE,
    NodeShape.CYLINDER: MSO_SHAPE.CAN,
    NodeShape.CIRCLE: MSO_SHAPE.OVAL,
    NodeShape.DOUBLE_CIRCLE: MSO_SHAPE.OVAL,
    NodeShape.DIAMOND: MSO_SHAPE.DIAMOND,
    NodeShape.HEX: MSO_SHAPE.HEXAGON,
    NodeShape.PARALLELOGRAM: MSO_SHAPE.PARALLELOGRAM,
    NodeShape.TRAPEZOID: MSO_SHAPE.TRAPEZOID,
}


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def render_to_pptx_shapes(
    diagram: Diagram,
    slide,
    left_emu: int,
    top_emu: int,
    width_emu: int,
    height_emu: int,
    palette: Optional[Palette] = None,
) -> None:
    """Render `diagram` as native shapes onto the given pptx slide.

    Geometry: all four bounds are EMUs. The IR's pixel-equivalent geometry is
    proportionally scaled to fit inside (left, top, left+width, top+height).
    """
    palette = palette or Palette()
    PptxBackend(palette).render(diagram, slide, left_emu, top_emu, width_emu, height_emu)


class PptxBackend:
    def __init__(self, palette: Palette):
        self.p = palette

    def render(self, d: Diagram, slide, left: int, top: int, width: int, height: int) -> None:
        # Run layout to populate node geometry (in px-equivalents)
        cw, ch = compute_layout(d)
        # Compute scale to fit
        if cw <= 0 or ch <= 0:
            cw, ch = max(cw, 100), max(ch, 100)
        scale_x = width / cw
        scale_y = height / ch
        self.scale = min(scale_x, scale_y)
        # Center inside bounds
        scaled_w = cw * self.scale
        scaled_h = ch * self.scale
        self.ox = left + (width - scaled_w) / 2
        self.oy = top + (height - scaled_h) / 2

        if d.kind in (DiagramKind.FLOWCHART, DiagramKind.STATE):
            self._draw_flowchart(d, slide)
        elif d.kind == DiagramKind.SEQUENCE:
            self._draw_sequence(d, slide)
        elif d.kind == DiagramKind.CLASS:
            self._draw_class(d, slide)
        elif d.kind == DiagramKind.ER:
            self._draw_er(d, slide)
        elif d.kind in (DiagramKind.PIE, DiagramKind.JOURNEY, DiagramKind.MINDMAP,
                        DiagramKind.GANTT, DiagramKind.UNKNOWN):
            self._draw_fallback_image(d, slide, left, top, width, height)

    # ── geometry helpers ──────────────────────────────────────────────────
    def _x(self, v): return int(self.ox + v * self.scale)
    def _y(self, v): return int(self.oy + v * self.scale)
    def _s(self, v): return int(v * self.scale)

    # ── flowchart / state ────────────────────────────────────────────────
    def _draw_flowchart(self, d: Diagram, slide) -> None:
        node_map = {}
        # Nodes
        for n in d.nodes:
            shape_id = _SHAPE_MAP.get(n.shape, MSO_SHAPE.ROUNDED_RECTANGLE)
            shp = slide.shapes.add_shape(
                shape_id, self._x(n.x), self._y(n.y),
                self._s(n.width), self._s(n.height),
            )
            self._style_box(shp, n.label, shape=n.shape)
            node_map[n.id] = shp

        # Edges
        is_lr = d.direction in ("LR", "RL")
        for e in d.edges:
            if e.style == EdgeStyle.INVISIBLE:
                continue
            src = node_map.get(e.source); tgt = node_map.get(e.target)
            if not src or not tgt:
                continue
            self._connect(slide, src, tgt, e, horizontal=is_lr)

    def _connect(self, slide, src_shape, tgt_shape, e: Edge, horizontal: bool = False) -> None:
        # Choose connection points based on flow direction:
        # horizontal (LR/RL): exit right (3) → enter left (1)
        # vertical (TD/BT):   exit bottom (2) → enter top (0)
        if horizontal:
            begin_idx, end_idx = 3, 1  # right → left
        else:
            begin_idx, end_idx = 2, 0  # bottom → top

        conn = slide.shapes.add_connector(
            MSO_CONNECTOR.ELBOW,
            src_shape.left + src_shape.width // 2,
            src_shape.top + src_shape.height // 2,
            tgt_shape.left + tgt_shape.width // 2,
            tgt_shape.top + tgt_shape.height // 2,
        )
        conn.begin_connect(src_shape, begin_idx)
        conn.end_connect(tgt_shape, end_idx)
        line = conn.line
        line.color.rgb = self._rgb(self.p.arrow)
        line.width = Pt(1.5 if e.style == EdgeStyle.THICK else 1.0)
        if e.style == EdgeStyle.DOTTED:
            try:
                from pptx.enum.dml import MSO_LINE_DASH_STYLE
                line.dash_style = MSO_LINE_DASH_STYLE.DASH
            except Exception:
                pass

        # Label: midpoint of connector (use shape centers, not top-left corners)
        if e.label:
            mx = (src_shape.left + src_shape.width // 2 + tgt_shape.left + tgt_shape.width // 2) // 2
            my = (src_shape.top + src_shape.height // 2 + tgt_shape.top + tgt_shape.height // 2) // 2
            label_offset = Emu(160000)  # ~0.175 inch offset away from the line
            if horizontal:
                my -= label_offset
            else:
                mx += label_offset
            label_w = max(Emu(914400), Emu(int(len(e.label) * 82296)))
            tb = slide.shapes.add_textbox(mx - label_w // 2, my, label_w, Emu(228600))
            tf = tb.text_frame
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            p = tf.paragraphs[0]
            from pptx.enum.text import PP_ALIGN
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = e.label
            r.font.size = Pt(9)
            r.font.color.rgb = self._rgb(self.p.text_secondary)

    # ── sequence ─────────────────────────────────────────────────────────
    def _draw_sequence(self, d: Diagram, slide) -> None:
        if not d.actors:
            return
        msg_count = max(1, len(d.messages))
        bottom_y_raw = SEQ_TOP_PAD + SEQ_LANE_H_HEAD + 20 + msg_count * SEQ_MSG_GAP + SEQ_BOTTOM_PAD
        actor_centers = {}
        for a in d.actors:
            # top head
            shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,
                                         self._x(a.x), self._y(a.y),
                                         self._s(a.width), self._s(a.height))
            self._style_box(shp, a.label, bold=True)
            # bottom head
            bshp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,
                                          self._x(a.x), self._y(bottom_y_raw),
                                          self._s(a.width), self._s(a.height))
            self._style_box(bshp, a.label, bold=True)
            # lifeline
            cx = self._x(a.x + a.width / 2)
            y1 = self._y(a.y + a.height)
            y2 = self._y(bottom_y_raw)
            lifeline = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, cx, y1, cx, y2)
            lifeline.line.color.rgb = self._rgb(self.p.border)
            lifeline.line.width = Pt(0.75)
            try:
                from pptx.enum.dml import MSO_LINE_DASH_STYLE
                lifeline.line.dash_style = MSO_LINE_DASH_STYLE.DASH
            except Exception:
                pass
            actor_centers[a.id] = cx

        # Messages
        msg_y_raw = SEQ_TOP_PAD + SEQ_LANE_H_HEAD + 30
        loop_w = self._s(60)   # horizontal extent of self-message loop
        loop_h = self._s(24)   # vertical drop of self-message loop
        for i, m in enumerate(d.messages):
            y = self._y(msg_y_raw + i * SEQ_MSG_GAP)
            if m.source not in actor_centers or m.target not in actor_centers:
                continue
            sx, tx = actor_centers[m.source], actor_centers[m.target]

            def _style_arrow(conn):
                conn.line.color.rgb = self._rgb(self.p.arrow)
                conn.line.width = Pt(1.0)
                if m.style == EdgeStyle.DOTTED:
                    try:
                        from pptx.enum.dml import MSO_LINE_DASH_STYLE
                        conn.line.dash_style = MSO_LINE_DASH_STYLE.DASH
                    except Exception:
                        pass

            if sx == tx:
                # Self-message: three-segment rectangular loop to the right of the lifeline
                rx = sx + loop_w
                _style_arrow(slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, sx, y, rx, y))
                _style_arrow(slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, rx, y, rx, y + loop_h))
                _style_arrow(slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, rx, y + loop_h, sx, y + loop_h))
                if m.label:
                    tb = slide.shapes.add_textbox(rx + Emu(50000), y - Emu(50000), Emu(914400), Emu(228600))
                    tf = tb.text_frame
                    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                    p = tf.paragraphs[0]
                    r = p.add_run()
                    r.text = m.label
                    r.font.size = Pt(9)
                    r.font.color.rgb = self._rgb(self.p.text_secondary)
            else:
                arrow = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, sx, y, tx, y)
                _style_arrow(arrow)
                if m.label:
                    # Full-width label box centered over the arrow
                    dist = abs(tx - sx)
                    tb_w = max(dist, Emu(914400))
                    tb_left = min(sx, tx) - max(0, (tb_w - dist) // 2)
                    tb = slide.shapes.add_textbox(tb_left, y - Emu(228600), tb_w, Emu(228600))
                    tf = tb.text_frame
                    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                    p = tf.paragraphs[0]
                    from pptx.enum.text import PP_ALIGN
                    p.alignment = PP_ALIGN.CENTER
                    r = p.add_run()
                    r.text = m.label
                    r.font.size = Pt(9)
                    r.font.color.rgb = self._rgb(self.p.text_secondary)

    # ── class / er — same as flowchart but member rows ───────────────────
    def _draw_class(self, d: Diagram, slide) -> None:
        node_map = {}
        for n in d.nodes:
            shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,
                                         self._x(n.x), self._y(n.y),
                                         self._s(n.width), self._s(n.height))
            # Build label with member lines
            members = d.class_members.get(n.id, [])
            lines = [n.label, "─" * 20] if members else [n.label]
            for m in members:
                lines.append(f"{m.visibility} {m.signature or m.name}")
            self._style_box_multiline(shp, lines)
            node_map[n.id] = shp
        for e in d.edges:
            src = node_map.get(e.source); tgt = node_map.get(e.target)
            if src and tgt:
                self._connect(slide, src, tgt, e)

    def _draw_er(self, d: Diagram, slide) -> None:
        node_map = {}
        ent_by_name = {e.name: e for e in d.er_entities}
        for n in d.nodes:
            shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE,
                                         self._x(n.x), self._y(n.y),
                                         self._s(n.width), self._s(n.height))
            ent = ent_by_name.get(n.id)
            lines = [n.label]
            if ent and ent.attributes:
                lines.append("─" * 20)
                for typ, name in ent.attributes:
                    lines.append(f"{typ}  {name}")
            self._style_box_multiline(shp, lines)
            node_map[n.id] = shp
        for rel in d.er_relations:
            src = node_map.get(rel.source); tgt = node_map.get(rel.target)
            if not src or not tgt:
                continue
            self._connect(slide, src, tgt,
                          Edge(source=rel.source, target=rel.target,
                               label=f"{rel.source_cardinality}..{rel.target_cardinality}"
                                     + (f"  {rel.label}" if rel.label else ""),
                               style=EdgeStyle.SOLID))

    # ── fallback: render PNG via image backend, insert as picture ────────
    def _draw_fallback_image(self, d, slide, left, top, width, height) -> None:
        from .render_image import ImageBackend
        buf = ImageBackend(self.p).render(d)
        slide.shapes.add_picture(buf, left, top, width=width, height=height)

    # ── styling helpers ──────────────────────────────────────────────────
    def _rgb(self, hex_color: str) -> RGBColor:
        h = hex_color.lstrip("#")
        return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

    def _style_box(self, shp, label: str, bold: bool = False,
                   shape: Optional[NodeShape] = None) -> None:
        fill_hex, stroke_hex = self.p.shape_colors(shape or NodeShape.RECT)
        shp.fill.solid()
        shp.fill.fore_color.rgb = self._rgb(fill_hex)
        shp.line.color.rgb = self._rgb(stroke_hex)
        shp.line.width = Pt(1.5)
        tf = shp.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Emu(91440)
        tf.margin_top = tf.margin_bottom = Emu(45720)
        p = tf.paragraphs[0]
        from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
        p.alignment = PP_ALIGN.CENTER
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        r = p.add_run()
        r.text = label or ""
        r.font.size = Pt(11)
        r.font.bold = bold
        r.font.color.rgb = self._rgb(self.p.text_primary)

    def _style_box_multiline(self, shp, lines: list) -> None:
        shp.fill.solid()
        shp.fill.fore_color.rgb = self._rgb(self.p.surface)
        shp.line.color.rgb = self._rgb(self.p.accent)
        shp.line.width = Pt(1.25)
        tf = shp.text_frame
        tf.word_wrap = True
        tf.margin_left = tf.margin_right = Emu(91440)
        tf.margin_top = tf.margin_bottom = Emu(45720)
        from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
        tf.vertical_anchor = MSO_ANCHOR.TOP
        for i, line in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = PP_ALIGN.CENTER if i == 0 else PP_ALIGN.LEFT
            r = p.add_run()
            r.text = line
            r.font.size = Pt(11 if i == 0 else 9)
            r.font.bold = (i == 0)
            r.font.color.rgb = self._rgb(self.p.text_primary if i == 0 else self.p.text_secondary)
