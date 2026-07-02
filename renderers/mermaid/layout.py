"""
renderers/mermaid/layout.py — Auto-layout engine.

Computes (x, y, width, height) for every node in the IR.
Backends consume the computed geometry — they don't have to know about layout.

Strategies:
    flowchart / state → layered (Sugiyama-style, simplified)
                         + Manhattan edge routing hint
    sequence          → swimlane (actors as columns, messages as rows)
    class             → grid placement using inheritance hierarchy as ranks
    er                → force-relaxed grid (entities in a wrap layout)
    journey           → swimlane per section, horizontal task strip
    pie               → handled by backend directly (no node geometry needed)
    mindmap           → radial / tree
"""

from __future__ import annotations

from typing import Dict, List, Set, Tuple

from .ir import Diagram, DiagramKind, Node, NodeShape, Edge


# ─────────────────────────────────────────────────────────────────────────────
# Tuning constants — pixel-equivalents (later scaled to inches / EMUs)
# ─────────────────────────────────────────────────────────────────────────────

# Flowchart node sizing
NODE_MIN_W = 130
NODE_MIN_H = 54
NODE_PAD_X = 24
NODE_PAD_Y = 16
NODE_GAP_X = 90
NODE_GAP_Y = 80

# Sequence layout
SEQ_LANE_W = 180
SEQ_LANE_H_HEAD = 70
SEQ_LANE_GAP = 60
SEQ_MSG_GAP = 50
SEQ_TOP_PAD = 30
SEQ_BOTTOM_PAD = 30

# Class diagram
CLASS_MIN_W = 180
CLASS_HEADER_H = 38
CLASS_ROW_H = 22

# ER
ER_MIN_W = 180
ER_HEADER_H = 36
ER_ATTR_H = 22

# Char width estimate for text → node sizing (Calibri/Segoe UI ~ 9 px / char at 11pt in PPT)
CHAR_W = 9.0
LINE_H = 20


def layout(d: Diagram) -> Tuple[int, int]:
    """Compute geometry on the diagram in-place.
    Returns (canvas_width, canvas_height) in pixel-equivalents."""
    if d.kind == DiagramKind.FLOWCHART or d.kind == DiagramKind.STATE:
        return _layout_flowchart(d)
    if d.kind == DiagramKind.SEQUENCE:
        return _layout_sequence(d)
    if d.kind == DiagramKind.CLASS:
        return _layout_class(d)
    if d.kind == DiagramKind.ER:
        return _layout_er(d)
    if d.kind == DiagramKind.JOURNEY:
        return _layout_journey(d)
    if d.kind == DiagramKind.PIE:
        return 700, 500
    if d.kind == DiagramKind.MINDMAP:
        return _layout_mindmap(d)
    return 800, 400


# ─────────────────────────────────────────────────────────────────────────────
# Helpers — measure text / size nodes
# ─────────────────────────────────────────────────────────────────────────────

def _size_node(node: Node) -> None:
    """Set width/height based on label. No-op if dimensions are already set."""
    if node.width > 0 and node.height > 0:
        return
    lines = node.label.split("\n") if node.label else [node.id]
    longest = max((len(ln) for ln in lines), default=1)
    w = max(NODE_MIN_W, int(longest * CHAR_W) + 2 * NODE_PAD_X)
    h = max(NODE_MIN_H, len(lines) * LINE_H + 2 * NODE_PAD_Y)
    # Decision diamond → wider to accommodate
    if node.shape == NodeShape.DIAMOND:
        w += 40
        h += 20
    if node.shape in (NodeShape.CIRCLE, NodeShape.DOUBLE_CIRCLE):
        # square aspect for circles
        side = max(w, h)
        w = h = side
    node.width = w
    node.height = h


# ─────────────────────────────────────────────────────────────────────────────
# FLOWCHART / STATE — layered DAG layout
# ─────────────────────────────────────────────────────────────────────────────

def _layout_flowchart(d: Diagram) -> Tuple[int, int]:
    """Sugiyama-style: assign ranks by longest path, place within rank."""
    # 1. Build adjacency
    succ: Dict[str, List[str]] = {n.id: [] for n in d.nodes}
    pred: Dict[str, List[str]] = {n.id: [] for n in d.nodes}
    for e in d.edges:
        if e.source in succ and e.target in succ:
            succ[e.source].append(e.target)
            pred[e.target].append(e.source)

    # 2. Rank assignment via longest-path from sources (handles DAG cleanly)
    ranks: Dict[str, int] = {}
    # Topological order using Kahn's algorithm
    indeg = {nid: len(pred[nid]) for nid in succ}
    queue = [nid for nid, d_ in indeg.items() if d_ == 0]
    if not queue:
        # cycle: just take first node as rank 0
        queue = [d.nodes[0].id] if d.nodes else []
    topo: List[str] = []
    visited: Set[str] = set()
    while queue:
        nid = queue.pop(0)
        if nid in visited:
            continue
        visited.add(nid)
        topo.append(nid)
        for s in succ[nid]:
            indeg[s] -= 1
            if indeg[s] <= 0 and s not in visited:
                queue.append(s)
    # Add any unreached nodes (cycles)
    for n in d.nodes:
        if n.id not in visited:
            topo.append(n.id)

    for nid in topo:
        if not pred[nid]:
            ranks[nid] = 0
        else:
            ranks[nid] = max(ranks.get(p, 0) + 1 for p in pred[nid])

    # 3. Group nodes by rank
    rank_to_nodes: Dict[int, List[Node]] = {}
    for n in d.nodes:
        r = ranks.get(n.id, 0)
        n.rank = r
        rank_to_nodes.setdefault(r, []).append(n)

    # 4. Within-rank ordering: barycenter heuristic (one pass)
    sorted_ranks = sorted(rank_to_nodes.keys())
    for n in d.nodes:
        _size_node(n)

    # Initial order: by insertion
    for r in sorted_ranks:
        for i, n in enumerate(rank_to_nodes[r]):
            n.order = i

    # Sweep down: reorder by avg position of predecessors
    for r in sorted_ranks[1:]:
        nodes = rank_to_nodes[r]
        def bary(n: Node) -> float:
            ps = [p for p in pred[n.id] if p in {x.id for x in rank_to_nodes.get(r - 1, [])}]
            if not ps:
                return n.order
            prev_rank = rank_to_nodes[r - 1]
            id_to_pos = {x.id: x.order for x in prev_rank}
            return sum(id_to_pos[p] for p in ps) / len(ps)
        nodes.sort(key=bary)
        for i, n in enumerate(nodes):
            n.order = i

    # 5. Geometry — TD/LR
    is_lr = d.direction in ("LR", "RL")
    canvas_pad = 40

    # Compute rank-wise widths/heights for centering
    if is_lr:
        # columns = ranks, rows = nodes within rank
        rank_w: Dict[int, float] = {}
        rank_h: Dict[int, float] = {}
        for r, nodes in rank_to_nodes.items():
            rank_w[r] = max(n.width for n in nodes)
            rank_h[r] = sum(n.height for n in nodes) + (len(nodes) - 1) * NODE_GAP_Y
        max_rank_h = max(rank_h.values()) if rank_h else 0
        x = canvas_pad
        for r in sorted_ranks:
            nodes = rank_to_nodes[r]
            col_w = rank_w[r]
            col_h = rank_h[r]
            y0 = canvas_pad + (max_rank_h - col_h) / 2
            y = y0
            for n in nodes:
                n.x = x + (col_w - n.width) / 2
                n.y = y
                y += n.height + NODE_GAP_Y
            x += col_w + NODE_GAP_X
        if d.direction == "RL":
            total_w = x - NODE_GAP_X + canvas_pad
            for n in d.nodes:
                n.x = total_w - n.x - n.width
        cw = int(x - NODE_GAP_X + canvas_pad)
        ch = int(canvas_pad * 2 + max_rank_h)
    else:
        # TD / BT — rows = ranks, columns = nodes within rank
        rank_h: Dict[int, float] = {}
        rank_w: Dict[int, float] = {}
        for r, nodes in rank_to_nodes.items():
            rank_h[r] = max(n.height for n in nodes)
            rank_w[r] = sum(n.width for n in nodes) + (len(nodes) - 1) * NODE_GAP_X
        max_rank_w = max(rank_w.values()) if rank_w else 0
        y = canvas_pad
        for r in sorted_ranks:
            nodes = rank_to_nodes[r]
            row_w = rank_w[r]
            row_h = rank_h[r]
            x0 = canvas_pad + (max_rank_w - row_w) / 2
            x = x0
            for n in nodes:
                n.x = x
                n.y = y + (row_h - n.height) / 2
                x += n.width + NODE_GAP_X
            y += row_h + NODE_GAP_Y
        if d.direction == "BT":
            total_h = y - NODE_GAP_Y + canvas_pad
            for n in d.nodes:
                n.y = total_h - n.y - n.height
        cw = int(canvas_pad * 2 + max_rank_w)
        ch = int(y - NODE_GAP_Y + canvas_pad)

    return cw, ch


# ─────────────────────────────────────────────────────────────────────────────
# SEQUENCE
# ─────────────────────────────────────────────────────────────────────────────

def _layout_sequence(d: Diagram) -> Tuple[int, int]:
    if not d.actors:
        return 600, 200
    # Compute actor head box widths
    for a in d.actors:
        _size_node(a)
        a.width = max(SEQ_LANE_W, a.width)
        a.height = SEQ_LANE_H_HEAD
    # Place actors horizontally with equal gap
    x = 40
    for a in d.actors:
        a.x = x
        a.y = SEQ_TOP_PAD
        x += a.width + SEQ_LANE_GAP
    total_w = x - SEQ_LANE_GAP + 40

    msg_count = max(1, len(d.messages))
    total_h = SEQ_TOP_PAD + SEQ_LANE_H_HEAD + 20 + msg_count * SEQ_MSG_GAP + SEQ_BOTTOM_PAD + SEQ_LANE_H_HEAD
    return total_w, total_h


# ─────────────────────────────────────────────────────────────────────────────
# CLASS — grid by inheritance rank
# ─────────────────────────────────────────────────────────────────────────────

def _layout_class(d: Diagram) -> Tuple[int, int]:
    # Treat as flowchart on inheritance edges
    # Each class node height = header + member count rows
    for n in d.nodes:
        members = d.class_members.get(n.id, [])
        text_w = max(len(n.label), max((len(m.signature or m.name) for m in members), default=0))
        n.width = max(CLASS_MIN_W, int(text_w * CHAR_W) + 32)
        n.height = CLASS_HEADER_H + max(len(members), 1) * CLASS_ROW_H + 8
    # Use flowchart layout with TD direction
    d.direction = "TD"
    return _layout_flowchart(d)


# ─────────────────────────────────────────────────────────────────────────────
# ER — grid layout
# ─────────────────────────────────────────────────────────────────────────────

def _layout_er(d: Diagram) -> Tuple[int, int]:
    # Compute entity sizes
    canvas_pad = 40
    entities = list(d.er_entities)
    if not entities:
        return 600, 300

    # Build node-like entries on diagram for backend convenience (reuse edges/relations)
    # We'll synthesize Node objects for entities to leverage geometry
    d.nodes.clear()
    for e in entities:
        text_lines = [e.name] + [f"{t} {n}" for t, n in e.attributes]
        longest = max(len(s) for s in text_lines)
        w = max(ER_MIN_W, int(longest * CHAR_W) + 32)
        h = ER_HEADER_H + max(len(e.attributes), 0) * ER_ATTR_H + 12
        d.nodes.append(Node(id=e.name, label=e.name, shape=NodeShape.RECT,
                            width=w, height=h))
    # Also synthesize edges from relations for layout
    d.edges = [Edge(source=r.source, target=r.target, label=r.label) for r in d.er_relations]
    d.direction = "TD"
    return _layout_flowchart(d)


# ─────────────────────────────────────────────────────────────────────────────
# JOURNEY
# ─────────────────────────────────────────────────────────────────────────────

def _layout_journey(d: Diagram) -> Tuple[int, int]:
    n = max(1, len(d.journey_tasks))
    return 200 + n * 160, 320


# ─────────────────────────────────────────────────────────────────────────────
# MINDMAP — tree layout
# ─────────────────────────────────────────────────────────────────────────────

def _layout_mindmap(d: Diagram) -> Tuple[int, int]:
    if not d.mindmap_root:
        return 600, 300
    # Simple horizontal tree: depth → x, in-order → y
    counter = {"i": 0}

    def walk(n, depth=0):
        if not n.children:
            n._x = depth  # type: ignore[attr-defined]
            n._y = counter["i"]  # type: ignore[attr-defined]
            counter["i"] += 1
            return
        for c in n.children:
            walk(c, depth + 1)
        n._x = depth  # type: ignore[attr-defined]
        n._y = sum(c._y for c in n.children) / len(n.children)  # type: ignore[attr-defined]

    walk(d.mindmap_root)
    leaves = counter["i"]
    return 220 + 220 * 5, max(300, 80 * max(leaves, 1) + 60)
