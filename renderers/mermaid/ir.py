"""
renderers/mermaid/ir.py — Intermediate Representation for Mermaid diagrams.

All diagram types are normalised into a single `Diagram` dataclass with
type-specific payloads. Backends consume only this IR — they never see
raw Mermaid syntax.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class DiagramKind(str, Enum):
    FLOWCHART = "flowchart"
    SEQUENCE = "sequence"
    CLASS = "class"
    STATE = "state"
    ER = "er"
    JOURNEY = "journey"
    PIE = "pie"
    MINDMAP = "mindmap"
    GANTT = "gantt"
    UNKNOWN = "unknown"


class NodeShape(str, Enum):
    RECT = "rect"           # [text]      — process box
    ROUND = "round"         # (text)      — rounded rect / state
    STADIUM = "stadium"     # ([text])    — pill
    SUBROUTINE = "sub"      # [[text]]    — subroutine
    CYLINDER = "cyl"        # [(text)]    — database
    CIRCLE = "circle"       # ((text))    — start/end
    DIAMOND = "diamond"     # {text}      — decision
    HEX = "hex"             # {{text}}    — hexagon
    PARALLELOGRAM = "par"   # [/text/]    — input/output
    TRAPEZOID = "trap"      # [/text\]    — manual op
    DOUBLE_CIRCLE = "dcir"  # (((text)))  — terminator
    NOTE = "note"           # sequence diagram note


class EdgeStyle(str, Enum):
    SOLID = "solid"         # -->
    DOTTED = "dotted"       # -.->
    THICK = "thick"         # ==>
    INVISIBLE = "invis"     # ~~~
    NONE = "none"           # ---  (no arrow)


# ─────────────────────────────────────────────────────────────────────────────
# Flowchart / Graph / State
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Node:
    id: str
    label: str = ""
    shape: NodeShape = NodeShape.RECT
    # Computed by layout pass
    rank: int = 0            # column (LR) or row (TD)
    order: int = 0           # position within rank
    x: float = 0.0           # final x in pixels (or px-equiv)
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    # Optional class/style hints (parsed from Mermaid `class` / `:::` syntax)
    css_class: str = ""


@dataclass
class Edge:
    source: str
    target: str
    label: str = ""
    style: EdgeStyle = EdgeStyle.SOLID
    arrow_target: bool = True
    arrow_source: bool = False


# ─────────────────────────────────────────────────────────────────────────────
# Sequence diagram
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SequenceMessage:
    """A single message between two actors at a vertical time-step."""
    source: str               # actor id
    target: str               # actor id
    label: str = ""
    style: EdgeStyle = EdgeStyle.SOLID
    is_async: bool = False    # ->> async
    is_return: bool = False   # -->> return
    is_self: bool = False     # source == target


# ─────────────────────────────────────────────────────────────────────────────
# Class diagram
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ClassMember:
    visibility: str = "+"     # +, -, #, ~
    name: str = ""
    is_method: bool = False
    signature: str = ""       # full signature for methods


@dataclass
class ClassRelation:
    """Relationship between two classes."""
    source: str
    target: str
    kind: str = "association"  # association, inheritance, composition, aggregation, realization, dependency
    label: str = ""
    source_cardinality: str = ""
    target_cardinality: str = ""


# ─────────────────────────────────────────────────────────────────────────────
# ER diagram
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ErEntity:
    name: str
    attributes: List[Tuple[str, str]] = field(default_factory=list)  # (type, name)


@dataclass
class ErRelationship:
    source: str
    target: str
    label: str = ""
    source_cardinality: str = "1"   # one, many, zero-or-one, etc.
    target_cardinality: str = "1"
    identifying: bool = False


# ─────────────────────────────────────────────────────────────────────────────
# Journey
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class JourneyTask:
    section: str
    title: str
    score: int = 3            # 1-5 happiness
    actors: List[str] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────────────
# Pie
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class PieSlice:
    label: str
    value: float


# ─────────────────────────────────────────────────────────────────────────────
# Mindmap
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class MindmapNode:
    label: str
    shape: NodeShape = NodeShape.ROUND
    children: List["MindmapNode"] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────────────
# Top-level Diagram
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Diagram:
    """Unified IR for any Mermaid diagram type."""
    kind: DiagramKind
    title: str = ""
    direction: str = "TD"     # TD, LR, TB, RL, BT — for flowchart-like

    # Flowchart / state — nodes + edges
    nodes: List[Node] = field(default_factory=list)
    edges: List[Edge] = field(default_factory=list)

    # Sequence
    actors: List[Node] = field(default_factory=list)            # actor as Node (id + label)
    messages: List[SequenceMessage] = field(default_factory=list)

    # Class
    class_members: Dict[str, List[ClassMember]] = field(default_factory=dict)
    class_relations: List[ClassRelation] = field(default_factory=list)

    # ER
    er_entities: List[ErEntity] = field(default_factory=list)
    er_relations: List[ErRelationship] = field(default_factory=list)

    # Journey
    journey_tasks: List[JourneyTask] = field(default_factory=list)

    # Pie
    pie_slices: List[PieSlice] = field(default_factory=list)

    # Mindmap
    mindmap_root: Optional[MindmapNode] = None

    # Raw source (for fallback rendering)
    source: str = ""

    # Diagnostics
    warnings: List[str] = field(default_factory=list)

    # ── helpers ────────────────────────────────────────────────────────────
    def node_by_id(self, nid: str) -> Optional[Node]:
        for n in self.nodes:
            if n.id == nid:
                return n
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Palette (theme — passed from active document/slide style)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Palette:
    """Theme colors used by all backends. Keep aligned with rest of project."""
    primary: str = "#0F172A"        # dark text
    accent: str = "#2563EB"         # primary accent (blue)
    accent_soft: str = "#DBEAFE"    # tint for default boxes
    accent_warm: str = "#D97706"    # amber — decisions
    accent_warm_soft: str = "#FEF3C7"
    accent_success: str = "#059669" # green — start/end
    accent_success_soft: str = "#D1FAE5"
    accent_info: str = "#7C3AED"    # purple — databases
    accent_info_soft: str = "#EDE9FE"
    accent_teal: str = "#0D9488"    # teal — I/O
    accent_teal_soft: str = "#CCFBF1"
    accent_pink: str = "#DB2777"    # pink — hex / special
    accent_pink_soft: str = "#FCE7F3"
    surface: str = "#FFFFFF"        # canvas background
    surface_alt: str = "#F1F5F9"
    text_primary: str = "#0F172A"
    text_secondary: str = "#475569"
    text_on_accent: str = "#FFFFFF"
    border: str = "#CBD5E1"
    arrow: str = "#334155"          # slightly darker for legibility
    # Vibrant categorical palette for pie/journey/mindmap
    categorical: List[str] = field(default_factory=lambda: [
        "#2563EB",  # blue
        "#059669",  # green
        "#D97706",  # amber
        "#7C3AED",  # purple
        "#DB2777",  # pink
        "#0D9488",  # teal
        "#DC2626",  # red
        "#CA8A04",  # gold
        "#4F46E5",  # indigo
        "#0891B2",  # cyan
    ])

    @classmethod
    def from_hex(cls, accent: str, primary: str = "#0F172A") -> "Palette":
        """Quick palette from just an accent color (uses defaults for the rest)."""
        return cls(primary=primary, accent=accent)

    def shape_colors(self, shape: "NodeShape") -> Tuple[str, str]:
        """Return (fill_hex, stroke_hex) for a node based on its semantic shape.

        Start/end → green, decision → amber, database → purple, I/O → teal,
        hex/special → pink, default boxes → accent blue.
        """
        if shape in (NodeShape.CIRCLE, NodeShape.DOUBLE_CIRCLE):
            return self.accent_success_soft, self.accent_success
        if shape == NodeShape.DIAMOND:
            return self.accent_warm_soft, self.accent_warm
        if shape == NodeShape.CYLINDER:
            return self.accent_info_soft, self.accent_info
        if shape in (NodeShape.PARALLELOGRAM, NodeShape.TRAPEZOID):
            return self.accent_teal_soft, self.accent_teal
        if shape == NodeShape.HEX:
            return self.accent_pink_soft, self.accent_pink
        # RECT / ROUND / STADIUM / SUBROUTINE / NOTE
        return self.accent_soft, self.accent
