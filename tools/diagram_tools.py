"""
tools/diagram_tools.py – Native shapes diagram generation via COM.

Creates fully editable diagrams inside PowerPoint and Word documents using
Office native shape objects (Shapes.AddShape, Shapes.AddConnector).

Unlike embedded PNG images, native diagrams are:
  • Fully editable — click any box to change its text
  • Re-styleable — apply Office shape/theme formatting
  • Vectorised — stay sharp at any zoom level
  • Live — connectors re-route automatically when nodes are moved

Supported targets: .pptx (PowerPoint), .docx (Word)

──────────────────────────────────────────────────────────────────────────────
Data format
──────────────────────────────────────────────────────────────────────────────

{
  "layout": "top_down",          // "top_down" | "left_right"
  "nodes": [
    {"id": "start",    "label": "Start",      "shape": "oval"},
    {"id": "process",  "label": "Process",    "shape": "rect"},
    {"id": "decision", "label": "Valid?",     "shape": "diamond", "color": "#FFF9C4"},
    {"id": "end",      "label": "End",        "shape": "oval"}
  ],
  "edges": [
    {"from": "start",    "to": "process",  "label": ""},
    {"from": "process",  "to": "decision", "label": ""},
    {"from": "decision", "to": "end",      "label": "Yes"},
    {"from": "decision", "to": "process",  "label": "No"}
  ]
}

Supported node shapes
─────────────────────
  rect / rectangle         Standard process box
  rounded / rounded_rect   Rounded corners (default)
  oval / circle            Start / End terminal
  diamond / decision       Decision (Yes/No branch)
  parallelogram            Input / Output
  hexagon                  Preparation / Pre-condition
  cylinder                 Database / Storage

Semantic colour defaults (override with node "color")
──────────────────────────────────────────────────────
  oval/circle   → light green  #E8F5E9  (terminal nodes)
  diamond       → pale yellow  #FFF9C4  (decision nodes)
  parallelogram → pale blue    #E3F2FD  (I/O nodes)
  everything else → light blue #DEEBF7  (process nodes)
"""

from __future__ import annotations

import json
import logging
import re
from collections import deque
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── COM shape type constants (msoAutoShapeType) ───────────────────────────────
_SHAPE_MAP: dict[str, int] = {
    "rect":          1,   # msoShapeRectangle
    "rectangle":     1,
    "rounded":       5,   # msoShapeRoundedRectangle
    "rounded_rect":  5,
    "oval":          9,   # msoShapeOval
    "circle":        9,
    "diamond":       4,   # msoShapeDiamond
    "decision":      4,
    "parallelogram": 25,  # msoShapeParallelogram
    "hexagon":       10,  # msoShapeHexagon
    "cylinder":      22,  # msoShapeCylinder
}
_DEFAULT_SHAPE_TYPE = 5   # rounded rectangle

# ── Semantic colour defaults ──────────────────────────────────────────────────
_SHAPE_DEFAULT_BG: dict[str, str] = {
    "oval":          "#E8F5E9",
    "circle":        "#E8F5E9",
    "diamond":       "#FFF9C4",
    "decision":      "#FFF9C4",
    "parallelogram": "#E3F2FD",
}
_FALLBACK_BG = "#DEEBF7"

# Connector / border colours
_CONNECTOR_COLOR = "#1E3A5F"
_LABEL_TEXT_COLOR = "#555555"
_LABEL_BG_COLOR   = "#FFFFFF"
_TEXT_COLOR        = "#1A1A2E"


from core.constants import hex_to_office_color as _hex_to_bgr


# ── Layout engine ─────────────────────────────────────────────────────────────

def _compute_layout(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    layout: str,
    node_w: float,
    node_h: float,
    h_gap: float,
    v_gap: float,
    margin: float = 20.0,
) -> dict[str, tuple[float, float]]:
    """
    Topological-rank layout.  Returns {node_id: (x, y)} relative offsets in points.

    Rank 0 = source nodes (no incoming edges).
    Rank N = furthest nodes from a source.
    Layout direction:
      "top_down"  → rank increases downward (rows), siblings spread horizontally
      "left_right" → rank increases rightward (columns), siblings spread vertically
    """
    node_ids = [n["id"] for n in nodes]

    if not node_ids:
        return {}

    in_degree: dict[str, int] = {nid: 0 for nid in node_ids}
    successors: dict[str, list[str]] = {nid: [] for nid in node_ids}

    for edge in edges:
        f, t = edge.get("from", ""), edge.get("to", "")
        if f in successors and t in in_degree:
            successors[f].append(t)
            in_degree[t] += 1

    # Kahn's BFS for topological rank
    rank: dict[str, int] = {nid: 0 for nid in node_ids}
    queue: deque[str] = deque(nid for nid in node_ids if in_degree[nid] == 0)
    if not queue:                     # purely cyclic graph — start from first node
        queue.append(node_ids[0])

    visited: set[str] = set()
    while queue:
        nid = queue.popleft()
        if nid in visited:
            continue
        visited.add(nid)
        for succ in successors.get(nid, []):
            rank[succ] = max(rank[succ], rank[nid] + 1)
            queue.append(succ)

    # Group by rank, then position
    rank_groups: dict[int, list[str]] = {}
    for nid in node_ids:
        rank_groups.setdefault(rank[nid], []).append(nid)

    positions: dict[str, tuple[float, float]] = {}
    for r, group in sorted(rank_groups.items()):
        for i, nid in enumerate(group):
            if layout == "left_right":
                x = margin + r * (node_w + h_gap)
                y = margin + i * (node_h + v_gap)
            else:  # top_down (default)
                x = margin + i * (node_w + h_gap)
                y = margin + r * (node_h + v_gap)
            positions[nid] = (x, y)

    return positions


def _diagram_bounds(
    positions: dict[str, tuple[float, float]],
    node_w: float,
    node_h: float,
) -> tuple[float, float]:
    """Return (total_width, total_height) needed for the diagram area."""
    if not positions:
        return 200.0, 100.0
    max_x = max(p[0] for p in positions.values()) + node_w
    max_y = max(p[1] for p in positions.values()) + node_h
    return max_x, max_y


# ══════════════════════════════════════════════════════════════════════════════
# Public API
# ══════════════════════════════════════════════════════════════════════════════

async def create_diagram_impl(
    document_path: str,
    diagram_json: str,
    slide_index: int = 0,
    title: str = "",
    layout: str = "top_down",
    node_width: float = 120.0,
    node_height: float = 50.0,
    accent_color: str = "#1E3A5F",
) -> str:
    """
    Add a fully editable native shapes diagram to a Word or PowerPoint file.

    Uses COM Shapes.AddShape + Shapes.AddConnector — the result is a true
    Office diagram, not a static image.  The user can click any shape, change
    text, recolour, or move nodes after the document is generated.

    Args:
        document_path:  Absolute path to target .docx or .pptx file.
        diagram_json:   JSON string (see module docstring for full schema).
        slide_index:    PPT only — slide to add the diagram to (0 = last slide).
        title:          Optional title label drawn above the diagram.
        layout:         "top_down" (default) or "left_right".
        node_width:     Node box width in points (default 120 = 1.67 in).
        node_height:    Node box height in points (default 50 = 0.69 in).
        accent_color:   Hex color used for node borders and connectors.

    Returns:
        JSON: {"success": true, "nodes": N, "edges": N, "message": "…",
               "document_path": "…"}
    """
    doc_path = Path(document_path)
    if not doc_path.exists():
        return json.dumps({"success": False, "error": f"File not found: {document_path}"})

    ext = doc_path.suffix.lower()
    if ext not in (".docx", ".pptx"):
        return json.dumps({
            "success": False,
            "error": f"create_diagram supports .docx and .pptx only (got {ext}). "
                     "For Excel, embed a chart image via embed_chart_in_document.",
        })

    # Security: validate document path
    from core.sandbox import validate_document_path, SecurityError
    try:
        doc_path = validate_document_path(doc_path)
    except SecurityError as sec_err:
        return json.dumps({"success": False, "error": str(sec_err)})

    try:
        data: dict[str, Any] = json.loads(diagram_json)
    except json.JSONDecodeError as exc:
        return json.dumps({"success": False, "error": f"Invalid diagram_json: {exc}"})

    nodes: list[dict[str, Any]] = data.get("nodes", [])
    edges: list[dict[str, Any]] = data.get("edges", [])
    layout_dir: str = data.get("layout", layout)

    if not nodes:
        return json.dumps({"success": False, "error": "diagram_json must contain at least one node."})

    # Native editable shapes need Windows + Office COM. Everywhere else (non-Windows
    # or MS_MCP_NO_COM), fall back to a Mermaid-rendered diagram image so the tool
    # still works cross-platform instead of raising a pywin32 ImportError.
    from core.com_guard import com_available
    if not com_available():
        return await _diagram_via_mermaid(
            doc_path, nodes, edges, layout_dir, title, accent_color, ext, slide_index
        )

    h_gap, v_gap = 45.0, 65.0
    positions = _compute_layout(nodes, edges, layout_dir, node_width, node_height, h_gap, v_gap)

    try:
        if ext == ".pptx":
            return await _diagram_ppt(
                doc_path, nodes, edges, positions,
                slide_index, title, node_width, node_height, accent_color,
            )
        else:
            return await _diagram_word(
                doc_path, nodes, edges, positions,
                title, node_width, node_height, accent_color,
            )
    except Exception as exc:
        logger.error("create_diagram failed: %s", exc, exc_info=True)
        return json.dumps({"success": False, "error": str(exc)})


# ── Cross-platform fallback (no COM): nodes/edges → Mermaid → rendered image ───

def _diagram_to_mermaid(nodes: list, edges: list, layout_dir: str) -> str:
    """Translate the create_diagram node/edge schema into a Mermaid flowchart."""
    direction = "LR" if str(layout_dir).lower() in ("left_right", "lr", "horizontal") else "TD"
    lines = [f"flowchart {direction}"]
    safe: dict[str, str] = {}
    used: set[str] = set()
    for i, n in enumerate(nodes):
        nid = str(n.get("id", f"n{i}"))
        s = re.sub(r"\W", "_", nid) or f"n{i}"
        while s in used:
            s += "_"
        used.add(s)
        safe[nid] = s
        label = str(n.get("label", nid)).replace('"', "'")
        shape = str(n.get("shape", "rect")).lower()
        if shape in ("oval", "circle"):
            lines.append(f'    {s}(("{label}"))')
        elif shape in ("diamond", "decision"):
            lines.append(f'    {s}{{"{label}"}}')
        elif shape == "parallelogram":
            lines.append(f'    {s}[/"{label}"/]')
        elif shape == "hexagon":
            lines.append(f'    {s}{{{{"{label}"}}}}')
        elif shape == "cylinder":
            lines.append(f'    {s}[("{label}")]')
        elif shape in ("rounded", "rounded_rect"):
            lines.append(f'    {s}("{label}")')
        else:  # rect / rectangle / default
            lines.append(f'    {s}["{label}"]')
    for e in edges:
        a = safe.get(str(e.get("from")))
        b = safe.get(str(e.get("to")))
        if not a or not b:
            continue
        lbl = str(e.get("label", "")).replace('"', "'").strip()
        lines.append(f'    {a} -->|"{lbl}"| {b}' if lbl else f"    {a} --> {b}")
    return "\n".join(lines)


async def _diagram_via_mermaid(
    doc_path: Path, nodes: list, edges: list, layout_dir: str,
    title: str, accent_color: str, ext: str, slide_index: int,
) -> str:
    """Render the diagram as a Mermaid image (cross-platform COM-free fallback)."""
    from tools.mermaid_tools import embed_mermaid_in_document_impl

    code = _diagram_to_mermaid(nodes, edges, layout_dir)
    res_json = await embed_mermaid_in_document_impl(
        document_path=str(doc_path), code=code,
        caption=title or "", accent_color=accent_color,
        slide_title=title or "Diagram",
    )
    res = json.loads(res_json)
    if not res.get("success"):
        return res_json
    return json.dumps({
        "success": True,
        "nodes": len(nodes),
        "edges": len(edges),
        "renderer": "mermaid-image",
        "message": (
            f"Added diagram as a rendered image ({len(nodes)} nodes, {len(edges)} edges). "
            "Native editable shapes require Windows + Office; rendered an image instead."
        ),
        "document_path": str(doc_path),
    }, indent=2)


# ── PowerPoint renderer ───────────────────────────────────────────────────────

async def _diagram_ppt(
    doc_path: Path,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    positions: dict[str, tuple[float, float]],
    slide_index: int,
    title: str,
    nw: float,
    nh: float,
    accent: str,
) -> str:
    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        ppt_app = None
        prs = None
        try:
            ppt_app = win32com.client.Dispatch("PowerPoint.Application")
            prs = ppt_app.Presentations.Open(str(doc_path.resolve()), WithWindow=False)

            n_slides = prs.Slides.Count
            idx = slide_index if 1 <= slide_index <= n_slides else n_slides
            slide = prs.Slides(idx)

            slide_w = prs.PageSetup.SlideWidth
            slide_h = prs.PageSetup.SlideHeight

            # Centre the diagram on the slide
            diag_w, diag_h = _diagram_bounds(positions, nw, nh)
            title_reserve = 55.0 if title else 0.0
            offset_x = max(30.0, (slide_w - diag_w) / 2)
            offset_y = max(title_reserve + 20.0, (slide_h - diag_h - title_reserve) / 2)

            # Title label
            if title:
                tb = slide.Shapes.AddTextbox(
                    1,
                    offset_x, offset_y - title_reserve,
                    diag_w, title_reserve - 5,
                )
                tb.Name = "DiagramTitle"
                tf = tb.TextFrame
                tf.WordWrap = True
                tr = tf.TextRange
                tr.Text = title
                tr.Font.Bold = True
                tr.Font.Size = 16
                tr.Font.Color.RGB = _hex_to_bgr(accent)
                tr.ParagraphFormat.Alignment = 2        # ppAlignCenter

            # ── Node shapes ───────────────────────────────────────────────────
            shape_obj: dict[str, Any] = {}

            for node in nodes:
                nid = node["id"]
                x, y = positions[nid]
                s_type_key = node.get("shape", "rounded_rect").lower()
                s_type_int = _SHAPE_MAP.get(s_type_key, _DEFAULT_SHAPE_TYPE)
                bg = node.get("color") or _SHAPE_DEFAULT_BG.get(s_type_key, _FALLBACK_BG)

                s = slide.Shapes.AddShape(
                    s_type_int,
                    offset_x + x,
                    offset_y + y,
                    nw, nh,
                )
                s.Name = f"node_{nid}"

                s.Fill.ForeColor.RGB = _hex_to_bgr(bg)
                s.Fill.Solid()
                s.Line.ForeColor.RGB = _hex_to_bgr(accent)
                s.Line.Weight = 1.5

                tf = s.TextFrame
                tr = tf.TextRange
                tr.Text = node.get("label", nid)
                tr.Font.Size = 11
                tr.Font.Color.RGB = _hex_to_bgr(_TEXT_COLOR)
                tf.VerticalAnchor = 3       # msoAnchorMiddle
                tr.ParagraphFormat.Alignment = 2  # ppAlignCenter
                tf.AutoSize = 0             # ppAutoSizeNone
                tf.WordWrap = True

                shape_obj[nid] = s

            # ── Connectors ────────────────────────────────────────────────────
            for edge in edges:
                f_id = edge.get("from", "")
                t_id = edge.get("to", "")
                if f_id not in shape_obj or t_id not in shape_obj:
                    continue

                fs = shape_obj[f_id]
                ts = shape_obj[t_id]

                # Add connector with dummy coords — BeginConnect/EndConnect overrides
                conn = slide.Shapes.AddConnector(
                    2,                              # msoConnectorElbow
                    fs.Left, fs.Top, ts.Left, ts.Top,
                )
                conn.Name = f"edge_{f_id}_{t_id}"
                # Attach to shapes (auto-selects nearest connection site)
                conn.ConnectorFormat.BeginConnect(fs, 0)
                conn.ConnectorFormat.EndConnect(ts, 0)
                conn.Line.ForeColor.RGB = _hex_to_bgr(accent)
                conn.Line.Weight = 1.5
                conn.Line.EndArrowheadStyle = 2     # ppArrowheadTriangle

                # Edge label
                lbl = edge.get("label", "").strip()
                if lbl:
                    mid_x = (fs.Left + fs.Width / 2 + ts.Left + ts.Width / 2) / 2
                    mid_y = (fs.Top  + fs.Height / 2 + ts.Top + ts.Height / 2) / 2
                    ltb = slide.Shapes.AddTextbox(1, mid_x - 22, mid_y - 11, 50, 22)
                    ltf = ltb.TextFrame
                    ltf.TextRange.Text = lbl
                    ltf.TextRange.Font.Size = 9
                    ltf.TextRange.Font.Color.RGB = _hex_to_bgr(_LABEL_TEXT_COLOR)
                    ltb.Fill.Visible = True
                    ltb.Fill.ForeColor.RGB = _hex_to_bgr(_LABEL_BG_COLOR)
                    ltb.Fill.Solid()
                    ltb.Line.Visible = False

            prs.Save()

            return json.dumps({
                "success": True,
                "nodes": len(nodes),
                "edges": len(edges),
                "slide": idx,
                "message": (
                    f"✓ Native diagram added to slide {idx} of '{doc_path.name}' "
                    f"({len(nodes)} nodes, {len(edges)} edges). "
                    "All shapes are fully editable in PowerPoint."
                ),
                "document_path": str(doc_path.resolve()),
            })
        finally:
            if prs is not None:
                try:
                    prs.Close()
                except Exception:
                    pass
            if ppt_app is not None:
                try:
                    ppt_app.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    import asyncio
    return await asyncio.get_running_loop().run_in_executor(None, _run)


# ── Word renderer ─────────────────────────────────────────────────────────────

async def _diagram_word(
    doc_path: Path,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    positions: dict[str, tuple[float, float]],
    title: str,
    nw: float,
    nh: float,
    accent: str,
) -> str:
    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        word = None
        doc = None
        try:
            word = win32com.client.Dispatch("Word.Application")
            word.Visible = False
            doc = word.Documents.Open(str(doc_path.resolve()))

            page_w = (
                doc.PageSetup.PageWidth
                - doc.PageSetup.LeftMargin
                - doc.PageSetup.RightMargin
            )
            left_margin = doc.PageSetup.LeftMargin

            diag_w, diag_h = _diagram_bounds(positions, nw, nh)
            canvas_w = min(diag_w + 40.0, page_w)
            canvas_h = diag_h + 40.0

            # Insert title paragraph before canvas
            if title:
                end = doc.Content.End - 1
                rng = doc.Range(end, end)
                rng.InsertParagraphBefore()
                rng = doc.Range(rng.End, rng.End)
                rng.Text = title
                try:
                    rng.Style = doc.Styles("Heading 2")
                except Exception:
                    rng.Font.Bold = True
                    rng.Font.Size = 14
                rng.InsertParagraphAfter()

            # Drawing canvas groups all shapes and connectors
            canvas_left = left_margin + max(0.0, (page_w - canvas_w) / 2)
            canvas_top  = 180.0           # approx 2.5" from top of page
            canvas = doc.Shapes.AddCanvas(
                canvas_left, canvas_top, canvas_w, canvas_h
            )
            canvas.Name = "DiagramCanvas"
            items = canvas.CanvasItems

            # ── Node shapes ───────────────────────────────────────────────────
            shape_obj: dict[str, Any] = {}

            for node in nodes:
                nid = node["id"]
                x, y = positions[nid]
                s_type_key = node.get("shape", "rounded_rect").lower()
                s_type_int = _SHAPE_MAP.get(s_type_key, _DEFAULT_SHAPE_TYPE)
                bg = node.get("color") or _SHAPE_DEFAULT_BG.get(s_type_key, _FALLBACK_BG)

                # Canvas-relative coordinates (add small internal margin)
                s = items.AddShape(s_type_int, x + 20.0, y + 20.0, nw, nh)
                s.Name = f"node_{nid}"

                s.Fill.ForeColor.RGB = _hex_to_bgr(bg)
                s.Fill.Solid()
                s.Line.ForeColor.RGB = _hex_to_bgr(accent)
                s.Line.Weight = 1.5

                tf = s.TextFrame
                tr = tf.TextRange
                tr.Text = node.get("label", nid)
                tr.Font.Size = 10
                tr.Font.Color.RGB = _hex_to_bgr(_TEXT_COLOR)
                tf.VerticalAnchor = 3           # wdAnchorMiddle
                tr.ParagraphFormat.Alignment = 2  # wdAlignParagraphCenter

                shape_obj[nid] = s

            # ── Connectors ────────────────────────────────────────────────────
            for edge in edges:
                f_id = edge.get("from", "")
                t_id = edge.get("to", "")
                if f_id not in shape_obj or t_id not in shape_obj:
                    continue

                fs = shape_obj[f_id]
                ts = shape_obj[t_id]

                # Straight connector from source bottom-center to target top-center
                conn = items.AddConnector(
                    2,                                  # msoConnectorElbow
                    fs.Left + nw / 2, fs.Top + nh,     # begin: bottom-center of source
                    ts.Left + nw / 2, ts.Top,           # end: top-center of target
                )
                conn.Name = f"edge_{f_id}_{t_id}"

                # BeginConnect/EndConnect makes connectors stick to nodes
                try:
                    conn.ConnectorFormat.BeginConnect(fs, 0)
                    conn.ConnectorFormat.EndConnect(ts, 0)
                except Exception:
                    pass    # fallback: static connector already drawn above

                conn.Line.ForeColor.RGB = _hex_to_bgr(accent)
                conn.Line.Weight = 1.5
                # Word: 2 = msoArrowheadTriangle
                conn.Line.EndArrowheadStyle = 2

                # Edge label
                lbl = edge.get("label", "").strip()
                if lbl:
                    mid_x = (fs.Left + ts.Left) / 2 + nw / 2 - 20
                    mid_y = (fs.Top  + ts.Top ) / 2 + nh / 2
                    ltb = items.AddTextbox(1, mid_x, mid_y, 50, 20)
                    ltb.TextFrame.TextRange.Text = lbl
                    ltb.TextFrame.TextRange.Font.Size = 9
                    ltb.TextFrame.TextRange.Font.Color.RGB = _hex_to_bgr(_LABEL_TEXT_COLOR)

            doc.Save()

            return json.dumps({
                "success": True,
                "nodes": len(nodes),
                "edges": len(edges),
                "message": (
                    f"✓ Native diagram added to '{doc_path.name}' "
                    f"({len(nodes)} nodes, {len(edges)} edges) as a drawing canvas. "
                    "All shapes are editable in Word. "
                    "Select and drag the canvas to reposition."
                ),
                "document_path": str(doc_path.resolve()),
            })
        finally:
            if doc is not None:
                try:
                    doc.Close(SaveChanges=False)
                except Exception:
                    pass
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    import asyncio
    return await asyncio.get_running_loop().run_in_executor(None, _run)
