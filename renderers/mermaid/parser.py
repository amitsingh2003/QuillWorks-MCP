"""
renderers/mermaid/parser.py — Pure-Python Mermaid parser.

Hand-written regex parser. No PEG library, no Node, no network.
Trades some Mermaid edge cases for zero-dep simplicity.

Coverage:
    ✓ flowchart / graph (TD/LR/TB/RL/BT) with all node shapes + edge styles
    ✓ sequenceDiagram (sync/async/return, self-messages, participant aliases)
    ✓ classDiagram (members, visibility, methods, all relation kinds)
    ✓ stateDiagram / stateDiagram-v2 (treated as flowchart with rounded nodes)
    ✓ erDiagram (entities + cardinality relationships)
    ✓ journey (sections + tasks)
    ✓ pie (slices)
    ✓ mindmap (indented hierarchy)
    ⚠ gantt — parsed loosely, rendered as table fallback
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

from .ir import (
    ClassMember,
    ClassRelation,
    Diagram,
    DiagramKind,
    Edge,
    EdgeStyle,
    ErEntity,
    ErRelationship,
    JourneyTask,
    MindmapNode,
    Node,
    NodeShape,
    PieSlice,
    SequenceMessage,
)


class ParseError(ValueError):
    """Raised when Mermaid source cannot be parsed."""


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def parse(code: str) -> Diagram:
    """Parse a Mermaid source string into a Diagram IR. Never raises — returns
    a Diagram with `kind=UNKNOWN` and the source preserved if parsing fails."""
    return MermaidParser().parse(code)


# ─────────────────────────────────────────────────────────────────────────────
# Parser
# ─────────────────────────────────────────────────────────────────────────────

class MermaidParser:
    """Stateless Mermaid parser. Call `.parse(code)` per diagram."""

    # ── entry ─────────────────────────────────────────────────────────────
    def parse(self, code: str) -> Diagram:
        code = (code or "").strip()
        if not code:
            return Diagram(kind=DiagramKind.UNKNOWN, source=code,
                           warnings=["Empty source"])

        lines = self._preprocess(code)
        if not lines:
            return Diagram(kind=DiagramKind.UNKNOWN, source=code,
                           warnings=["No content after preprocessing"])

        header = lines[0].strip().lower()
        body = lines[1:]

        try:
            if header.startswith(("flowchart", "graph")):
                return self._parse_flowchart(lines, code)
            if header.startswith("sequencediagram"):
                return self._parse_sequence(body, code)
            if header.startswith("classdiagram"):
                return self._parse_class(body, code)
            if header.startswith(("statediagram-v2", "statediagram")):
                return self._parse_state(body, code)
            if header.startswith("erdiagram"):
                return self._parse_er(body, code)
            if header.startswith("journey"):
                return self._parse_journey(body, code)
            if header.startswith("pie"):
                return self._parse_pie(lines, code)
            if header.startswith("mindmap"):
                return self._parse_mindmap(body, code)
            if header.startswith("gantt"):
                return Diagram(kind=DiagramKind.GANTT, source=code,
                               warnings=["Gantt rendered as fallback table"])
        except Exception as e:
            return Diagram(kind=DiagramKind.UNKNOWN, source=code,
                           warnings=[f"Parser error: {e!s}"])

        return Diagram(kind=DiagramKind.UNKNOWN, source=code,
                       warnings=[f"Unrecognized diagram type: {header.split()[0] if header else '?'}"])

    # ── preprocessing ─────────────────────────────────────────────────────
    @staticmethod
    def _preprocess(code: str) -> List[str]:
        """Strip comments, normalise whitespace, drop blank lines."""
        out: List[str] = []
        for raw in code.splitlines():
            line = raw.rstrip()
            # Strip %% comments (Mermaid's comment syntax)
            if "%%" in line:
                # Preserve %%{init: ...}%% directives only as ignored
                line = re.sub(r"%%.*$", "", line)
            if line.strip():
                out.append(line)
        return out

    # ──────────────────────────────────────────────────────────────────────
    # FLOWCHART / GRAPH
    # ──────────────────────────────────────────────────────────────────────

    # Node-with-shape patterns (longest-first matters — try double brackets before single)
    # We match: identifier followed by shape brackets containing text
    _SHAPE_PATTERNS = [
        # (regex_open, regex_close, NodeShape)
        (r"\(\(\(", r"\)\)\)", NodeShape.DOUBLE_CIRCLE),
        (r"\(\(", r"\)\)", NodeShape.CIRCLE),
        (r"\[\[", r"\]\]", NodeShape.SUBROUTINE),
        (r"\[\(", r"\)\]", NodeShape.CYLINDER),
        (r"\[/", r"/\]", NodeShape.PARALLELOGRAM),
        (r"\[/", r"\\\]", NodeShape.TRAPEZOID),
        (r"\(\[", r"\]\)", NodeShape.STADIUM),
        (r"\{\{", r"\}\}", NodeShape.HEX),
        (r"\{", r"\}", NodeShape.DIAMOND),
        (r"\(", r"\)", NodeShape.ROUND),
        (r"\[", r"\]", NodeShape.RECT),
    ]

    # Edge operator forms (longest-first)
    _EDGE_PATTERNS = [
        # (regex, EdgeStyle, has_arrow_target, has_arrow_source)
        (re.compile(r"<--+>"), EdgeStyle.SOLID, True, True),
        (re.compile(r"<==+>"), EdgeStyle.THICK, True, True),
        (re.compile(r"<-\.+->"), EdgeStyle.DOTTED, True, True),
        (re.compile(r"-\.+->"), EdgeStyle.DOTTED, True, False),
        (re.compile(r"==+>"), EdgeStyle.THICK, True, False),
        (re.compile(r"--+>"), EdgeStyle.SOLID, True, False),
        (re.compile(r"--+"), EdgeStyle.NONE, False, False),
        (re.compile(r"==+"), EdgeStyle.THICK, False, False),
        (re.compile(r"~~~+"), EdgeStyle.INVISIBLE, False, False),
    ]

    # Edge with label:  A -- "label" --> B   or   A -->|label| B
    _EDGE_LABEL_PIPE = re.compile(r"\|([^|]+)\|")

    def _parse_flowchart(self, lines: List[str], source: str) -> Diagram:
        header = lines[0].strip()
        # Extract direction
        m = re.match(r"(?:flowchart|graph)\s+(TB|TD|BT|RL|LR)", header, re.I)
        direction = m.group(1).upper() if m else "TD"
        # Normalise TB → TD
        if direction == "TB":
            direction = "TD"

        d = Diagram(kind=DiagramKind.FLOWCHART, direction=direction, source=source)
        nodes_by_id: dict = {}

        for line in lines[1:]:
            stripped = line.strip()
            if not stripped:
                continue
            # Skip subgraph declarations (treated transparently — children flow up)
            if stripped.lower().startswith("subgraph") or stripped.lower() == "end":
                continue
            # Skip class/style declarations (best-effort: record css_class for ::: syntax)
            if re.match(r"^(classDef|class|style|linkStyle|click)\b", stripped, re.I):
                # `class A,B someClass` — assign css_class to listed nodes
                m = re.match(r"^class\s+([\w,\s]+)\s+(\w+)\s*$", stripped, re.I)
                if m:
                    ids = [x.strip() for x in m.group(1).split(",")]
                    css = m.group(2)
                    for nid in ids:
                        if nid in nodes_by_id:
                            nodes_by_id[nid].css_class = css
                continue

            self._parse_flowchart_line(stripped, d, nodes_by_id)

        return d

    def _parse_flowchart_line(self, line: str, d: Diagram, nodes_by_id: dict) -> None:
        """Parse a single flowchart line containing nodes and edges."""
        # Strip trailing semicolons (optional in Mermaid)
        line = line.rstrip(";").strip()
        if not line:
            return

        # Walk through the line: extract nodes and operators alternately.
        # Strategy: repeatedly find the first node-or-edge token.
        cursor = 0
        segments: List[Tuple[str, object]] = []  # ("node", Node) | ("edge", (style, label, at, asc))

        while cursor < len(line):
            # Skip whitespace
            while cursor < len(line) and line[cursor].isspace():
                cursor += 1
            if cursor >= len(line):
                break

            # Try to match an edge operator at cursor (incl. optional label)
            edge_match = self._match_edge_at(line, cursor)
            if edge_match:
                style, label, has_arrow_t, has_arrow_s, end = edge_match
                segments.append(("edge", (style, label, has_arrow_t, has_arrow_s)))
                cursor = end
                continue

            # Otherwise: try to consume a node
            node, end = self._consume_node(line, cursor)
            if node is None:
                # Unparseable token — skip 1 char to avoid infinite loop
                cursor += 1
                continue
            # Dedup nodes by id (preserve first label/shape; later refs just re-use)
            if node.id in nodes_by_id:
                existing = nodes_by_id[node.id]
                if node.label and not existing.label:
                    existing.label = node.label
                if node.shape != NodeShape.RECT and existing.shape == NodeShape.RECT:
                    existing.shape = node.shape
            else:
                nodes_by_id[node.id] = node
                d.nodes.append(node)
            segments.append(("node", nodes_by_id[node.id]))
            cursor = end

        # Pair adjacent (node, edge, node) triples into edges
        for i in range(len(segments) - 2):
            if (segments[i][0] == "node"
                    and segments[i + 1][0] == "edge"
                    and segments[i + 2][0] == "node"):
                src: Node = segments[i][1]                       # type: ignore
                style, label, has_t, has_s = segments[i + 1][1]  # type: ignore
                tgt: Node = segments[i + 2][1]                   # type: ignore
                d.edges.append(Edge(
                    source=src.id, target=tgt.id,
                    label=label, style=style,
                    arrow_target=has_t, arrow_source=has_s,
                ))

    def _match_edge_at(self, line: str, cursor: int):
        """Try to match an edge operator at position cursor.
        Returns (style, label, arrow_target, arrow_source, end_cursor) or None.
        """
        # Look for pattern: <edge_op>[|label|]<edge_op>?  or  --[label]-->
        # Simplified: match edge operator, optionally followed by |label|, then maybe ' --> ' continuation? No — pipe label is post-fix.
        # Strategy:
        #   1. Find edge operator at cursor.
        #   2. After it, optionally consume |label|.
        #   3. After |label|, allow another short operator like '->'.
        for rx, style, has_t, has_s in self._EDGE_PATTERNS:
            m = rx.match(line, cursor)
            if not m:
                continue
            end = m.end()
            label = ""
            # Optional |label|
            mp = self._EDGE_LABEL_PIPE.match(line, end)
            if mp:
                label = mp.group(1).strip()
                end = mp.end()
                # Optional trailing arrow tail after pipe
                m2 = re.match(r"\s*-+>", line[end:])
                if m2:
                    end += m2.end()
                    has_t = True
                else:
                    m2 = re.match(r"\s*-+", line[end:])
                    if m2:
                        end += m2.end()
            return (style, label, has_t, has_s, end)

        # Mermaid also allows `A-- text -->B`: -- text --> form
        m = re.match(r"-+\s+([^-\n]+?)\s+-+>", line[cursor:])
        if m:
            label = m.group(1).strip()
            return (EdgeStyle.SOLID, label, True, False, cursor + m.end())
        return None

    # Identifier: alphanumeric + underscore; cannot start with digit (Mermaid is lenient — we are too)
    _ID_RX = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*")

    def _consume_node(self, line: str, cursor: int) -> Tuple[Optional[Node], int]:
        """Consume one node token starting at cursor. Returns (node, new_cursor)."""
        m = self._ID_RX.match(line, cursor)
        if not m:
            return None, cursor + 1
        nid = m.group(0)
        end = m.end()

        # ::: cssClass suffix (after possible shape)
        # Check for a shape immediately after the id
        shape = NodeShape.RECT
        label = ""

        for open_rx, close_rx, sh in self._SHAPE_PATTERNS:
            om = re.match(open_rx, line[end:])
            if not om:
                continue
            content_start = end + om.end()
            cm = re.search(close_rx, line[content_start:])
            if not cm:
                continue
            label_raw = line[content_start:content_start + cm.start()]
            label = self._unquote(label_raw).strip()
            end = content_start + cm.end()
            shape = sh
            break

        # ::: cssClass
        css = ""
        cm = re.match(r":::(\w+)", line[end:])
        if cm:
            css = cm.group(1)
            end += cm.end()

        if not label:
            label = nid
        return Node(id=nid, label=label, shape=shape, css_class=css), end

    @staticmethod
    def _unquote(s: str) -> str:
        s = s.strip()
        if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
            s = s[1:-1]
        # HTML <br> → newline
        s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
        return s

    # ──────────────────────────────────────────────────────────────────────
    # SEQUENCE DIAGRAM
    # ──────────────────────────────────────────────────────────────────────

    _SEQ_MSG = re.compile(
        r"^\s*(\w+)\s*(->>|-->>|->|-->|-x|--x|-\)|--\))\s*(\w+)\s*:\s*(.+?)\s*$"
    )
    _SEQ_PARTICIPANT = re.compile(
        r"^\s*(participant|actor)\s+(\w+)(?:\s+as\s+(.+?))?\s*$", re.I
    )
    _SEQ_NOTE = re.compile(r"^\s*Note\s+", re.I)

    def _parse_sequence(self, body: List[str], source: str) -> Diagram:
        d = Diagram(kind=DiagramKind.SEQUENCE, source=source)
        seen: dict = {}

        def ensure_actor(actor_id: str, label: str = "") -> Node:
            if actor_id in seen:
                if label and seen[actor_id].label == actor_id:
                    seen[actor_id].label = label
                return seen[actor_id]
            n = Node(id=actor_id, label=label or actor_id, shape=NodeShape.RECT)
            seen[actor_id] = n
            d.actors.append(n)
            return n

        for line in body:
            stripped = line.strip()
            if not stripped:
                continue

            # explicit participant / actor declaration
            mp = self._SEQ_PARTICIPANT.match(stripped)
            if mp:
                aid = mp.group(2)
                alabel = (mp.group(3) or aid).strip()
                ensure_actor(aid, alabel)
                continue

            # Note over A,B : text   — store as warning (rendered as floating annotation)
            if self._SEQ_NOTE.match(stripped):
                d.warnings.append(f"note: {stripped}")
                continue

            # Skip activations/deactivations and control flow blocks
            if re.match(r"^(activate|deactivate|loop|alt|else|opt|par|and|critical|break|rect|end|autonumber)\b",
                        stripped, re.I):
                continue

            mm = self._SEQ_MSG.match(stripped)
            if not mm:
                continue
            src_id, op, tgt_id, label = mm.group(1), mm.group(2), mm.group(3), mm.group(4)
            ensure_actor(src_id)
            ensure_actor(tgt_id)
            is_async = op in ("->>", "-->>", "-)", "--)")
            is_return = op in ("-->", "-->>", "--)")
            style = EdgeStyle.DOTTED if is_return else EdgeStyle.SOLID
            d.messages.append(SequenceMessage(
                source=src_id, target=tgt_id, label=label,
                style=style, is_async=is_async, is_return=is_return,
                is_self=(src_id == tgt_id),
            ))
        return d

    # ──────────────────────────────────────────────────────────────────────
    # CLASS DIAGRAM
    # ──────────────────────────────────────────────────────────────────────

    _CLASS_DECL = re.compile(r"^\s*class\s+(\w+)\s*(?:\{(.*?)\})?\s*$", re.I | re.S)
    _CLASS_MEMBER_INLINE = re.compile(r"^\s*(\w+)\s*:\s*(.+)$")  # ClassName : +member
    # Relations
    _CLASS_REL_RX = [
        # (regex, kind, swap_direction_for_target_arrow)
        (re.compile(r"^\s*(\w+)\s*<\|--\s*(\w+)\s*(?::\s*(.+))?$"), "inheritance"),
        (re.compile(r"^\s*(\w+)\s*--\|>\s*(\w+)\s*(?::\s*(.+))?$"), "inheritance"),
        (re.compile(r"^\s*(\w+)\s*\*--\s*(\w+)\s*(?::\s*(.+))?$"), "composition"),
        (re.compile(r"^\s*(\w+)\s*--\*\s*(\w+)\s*(?::\s*(.+))?$"), "composition"),
        (re.compile(r"^\s*(\w+)\s*o--\s*(\w+)\s*(?::\s*(.+))?$"), "aggregation"),
        (re.compile(r"^\s*(\w+)\s*--o\s*(\w+)\s*(?::\s*(.+))?$"), "aggregation"),
        (re.compile(r"^\s*(\w+)\s*\.\.>\s*(\w+)\s*(?::\s*(.+))?$"), "dependency"),
        (re.compile(r"^\s*(\w+)\s*<\.\.\s*(\w+)\s*(?::\s*(.+))?$"), "dependency"),
        (re.compile(r"^\s*(\w+)\s*<\|\.\.\s*(\w+)\s*(?::\s*(.+))?$"), "realization"),
        (re.compile(r"^\s*(\w+)\s*\.\.\|>\s*(\w+)\s*(?::\s*(.+))?$"), "realization"),
        (re.compile(r"^\s*(\w+)\s*-->\s*(\w+)\s*(?::\s*(.+))?$"), "association"),
        (re.compile(r"^\s*(\w+)\s*--\s*(\w+)\s*(?::\s*(.+))?$"), "association"),
    ]

    def _parse_class(self, body: List[str], source: str) -> Diagram:
        d = Diagram(kind=DiagramKind.CLASS, source=source)
        members: dict = {}

        def ensure_class(name: str) -> None:
            if name not in members:
                members[name] = []
                d.nodes.append(Node(id=name, label=name, shape=NodeShape.RECT))

        # First pass: extract all multi-line `class Name { ... }` blocks from joined text
        joined = "\n".join(body)
        consumed_spans: List[Tuple[int, int]] = []
        for m in re.finditer(r"class\s+(\w+)\s*\{(.*?)\}", joined, re.S):
            cname = m.group(1)
            ensure_class(cname)
            block = m.group(2)
            for raw in block.splitlines():
                self._add_class_member(members[cname], raw)
            consumed_spans.append((m.start(), m.end()))

        # Rebuild a residual line list without the consumed class blocks
        if consumed_spans:
            keep_chars = []
            cursor = 0
            for s, e in consumed_spans:
                keep_chars.append(joined[cursor:s])
                cursor = e
            keep_chars.append(joined[cursor:])
            residual = "".join(keep_chars).splitlines()
        else:
            residual = list(body)

        for line in residual:
            line = line.strip()
            if not line:
                continue

            # Single-line "class Name" declaration (no body)
            m1 = re.match(r"^class\s+(\w+)\s*$", line, re.I)
            if m1:
                ensure_class(m1.group(1))
                continue

            # ClassName : +memberSignature
            mi = self._CLASS_MEMBER_INLINE.match(line)
            if mi and not any(op in line for op in
                              ("<|--", "--|>", "*--", "--*", "o--", "--o",
                               "..>", "<..", "<|..", "..|>", "-->")):
                cname, rest = mi.group(1), mi.group(2)
                ensure_class(cname)
                self._add_class_member(members[cname], rest)
                continue

            # Relations
            for rx, kind in self._CLASS_REL_RX:
                rm = rx.match(line)
                if not rm:
                    continue
                a, b, label = rm.group(1), rm.group(2), (rm.group(3) or "").strip()
                ensure_class(a)
                ensure_class(b)
                d.class_relations.append(ClassRelation(source=a, target=b, kind=kind, label=label))
                d.edges.append(Edge(source=a, target=b, label=label,
                                    style=EdgeStyle.SOLID, arrow_target=True))
                break

        d.class_members = members
        return d

    @staticmethod
    def _add_class_member(member_list: List[ClassMember], raw: str) -> None:
        raw = raw.strip()
        if not raw:
            return
        vis = "+"
        if raw[0] in ("+", "-", "#", "~"):
            vis, raw = raw[0], raw[1:].strip()
        is_method = "(" in raw and ")" in raw
        name = raw
        sig = raw if is_method else ""
        member_list.append(ClassMember(visibility=vis, name=name, is_method=is_method, signature=sig))

    # ──────────────────────────────────────────────────────────────────────
    # STATE DIAGRAM (treated as flowchart with rounded nodes)
    # ──────────────────────────────────────────────────────────────────────

    _STATE_TRANSITION = re.compile(r"^\s*(\[\*\]|\w+)\s*-->\s*(\[\*\]|\w+)(?:\s*:\s*(.+))?$")

    def _parse_state(self, body: List[str], source: str) -> Diagram:
        d = Diagram(kind=DiagramKind.STATE, direction="TD", source=source)
        seen: dict = {}

        def ensure_state(name: str) -> Node:
            # [*] becomes a special start/end pseudo-state
            if name == "[*]":
                # Each occurrence gets a unique id so we can have start and end
                nid = f"__state_term_{len(seen) + 1}"
                node = Node(id=nid, label="●", shape=NodeShape.CIRCLE)
                d.nodes.append(node)
                return node
            if name in seen:
                return seen[name]
            node = Node(id=name, label=name, shape=NodeShape.ROUND)
            seen[name] = node
            d.nodes.append(node)
            return node

        for line in body:
            stripped = line.strip()
            if not stripped or stripped.lower().startswith(("state ", "note", "[*]")) and "-->" not in stripped:
                continue
            m = self._STATE_TRANSITION.match(stripped)
            if not m:
                continue
            src = ensure_state(m.group(1))
            tgt = ensure_state(m.group(2))
            label = (m.group(3) or "").strip()
            d.edges.append(Edge(source=src.id, target=tgt.id, label=label,
                                style=EdgeStyle.SOLID, arrow_target=True))
        return d

    # ──────────────────────────────────────────────────────────────────────
    # ER DIAGRAM
    # ──────────────────────────────────────────────────────────────────────

    # ENTITY {  type name }  — entity with attributes (multiline block)
    _ER_ENTITY_BLOCK = re.compile(
        r"^\s*(\w+)\s*\{(.*?)\}\s*$",
        re.S | re.M,
    )
    # CUSTOMER ||--o{ ORDER : places
    _ER_REL = re.compile(
        r"^\s*(\w+)\s+([|}o][|}o\}{]*[|}o{])--([|}o][|}o\}{]*[|}o{])\s+(\w+)\s*(?::\s*(.+))?$"
    )

    _ER_CARD_MAP = {
        "||": "1", "|o": "0..1", "}o": "0..*", "}|": "1..*", "o{": "0..*",
        "|{": "1..*", "o|": "0..1",
    }

    def _parse_er(self, body: List[str], source: str) -> Diagram:
        d = Diagram(kind=DiagramKind.ER, source=source)
        text = "\n".join(body)
        # Find entity blocks
        for m in self._ER_ENTITY_BLOCK.finditer(text):
            name = m.group(1)
            attrs_raw = m.group(2)
            attrs: List[Tuple[str, str]] = []
            for line in attrs_raw.splitlines():
                parts = line.strip().split()
                if len(parts) >= 2:
                    attrs.append((parts[0], parts[1]))
            d.er_entities.append(ErEntity(name=name, attributes=attrs))

        # Find relationships (single-line)
        for line in body:
            m = self._ER_REL.match(line.strip())
            if not m:
                continue
            a, lc, rc, b = m.group(1), m.group(2), m.group(3), m.group(4)
            label = (m.group(5) or "").strip()
            d.er_relations.append(ErRelationship(
                source=a, target=b, label=label,
                source_cardinality=self._ER_CARD_MAP.get(lc, lc),
                target_cardinality=self._ER_CARD_MAP.get(rc, rc),
            ))
            # Ensure both entities exist
            for e_name in (a, b):
                if not any(e.name == e_name for e in d.er_entities):
                    d.er_entities.append(ErEntity(name=e_name))
        return d

    # ──────────────────────────────────────────────────────────────────────
    # JOURNEY
    # ──────────────────────────────────────────────────────────────────────

    _JOURNEY_SECTION = re.compile(r"^\s*section\s+(.+)$", re.I)
    _JOURNEY_TASK = re.compile(r"^\s*(.+?)\s*:\s*(\d+)\s*:\s*(.+)$")

    def _parse_journey(self, body: List[str], source: str) -> Diagram:
        d = Diagram(kind=DiagramKind.JOURNEY, source=source)
        current_section = ""
        for line in body:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith("title "):
                d.title = stripped[6:].strip()
                continue
            ms = self._JOURNEY_SECTION.match(stripped)
            if ms:
                current_section = ms.group(1).strip()
                continue
            mt = self._JOURNEY_TASK.match(stripped)
            if mt:
                title = mt.group(1).strip()
                score = int(mt.group(2))
                actors = [a.strip() for a in mt.group(3).split(",")]
                d.journey_tasks.append(JourneyTask(
                    section=current_section, title=title, score=score, actors=actors,
                ))
        return d

    # ──────────────────────────────────────────────────────────────────────
    # PIE
    # ──────────────────────────────────────────────────────────────────────

    _PIE_SLICE = re.compile(r'^\s*"([^"]+)"\s*:\s*([\d.]+)\s*$')

    def _parse_pie(self, lines: List[str], source: str) -> Diagram:
        d = Diagram(kind=DiagramKind.PIE, source=source)
        # header may be `pie title Some Title` or `pie showData`
        m = re.match(r"pie(?:\s+showData)?(?:\s+title\s+(.+))?", lines[0].strip(), re.I)
        if m and m.group(1):
            d.title = m.group(1).strip()
        for line in lines[1:]:
            mp = self._PIE_SLICE.match(line)
            if mp:
                d.pie_slices.append(PieSlice(label=mp.group(1), value=float(mp.group(2))))
        return d

    # ──────────────────────────────────────────────────────────────────────
    # MINDMAP (indentation-based)
    # ──────────────────────────────────────────────────────────────────────

    def _parse_mindmap(self, body: List[str], source: str) -> Diagram:
        d = Diagram(kind=DiagramKind.MINDMAP, source=source)
        # Build tree by indent level
        stack: List[Tuple[int, MindmapNode]] = []
        for raw in body:
            if not raw.strip():
                continue
            # Count leading spaces (treat tabs as 2 spaces)
            stripped_left = raw.lstrip()
            indent = len(raw) - len(stripped_left)
            label = stripped_left.strip()
            # Strip shape markers: ((text)), (text), [text], {{text}}, etc.
            shape = NodeShape.ROUND
            for open_rx, close_rx, sh in self._SHAPE_PATTERNS:
                om = re.match(open_rx, label)
                if not om:
                    continue
                cm = re.search(close_rx, label[om.end():])
                if not cm:
                    continue
                inner = label[om.end():om.end() + cm.start()]
                label = inner.strip()
                shape = sh
                break
            node = MindmapNode(label=label or "?", shape=shape)
            # Pop deeper-or-equal indents
            while stack and stack[-1][0] >= indent:
                stack.pop()
            if not stack:
                d.mindmap_root = node
            else:
                stack[-1][1].children.append(node)
            stack.append((indent, node))
        return d
