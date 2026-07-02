"""
renderers/mermaid — Pure-Python Mermaid → Office diagrams.

Local-first, API-free pipeline:

    Mermaid text
        │
        ▼
    MermaidParser  ──►  DiagramIR  ──►  Layout  ──►  Backend
                                                       │
                          ┌────────────────────────────┼────────────────────┐
                          ▼                            ▼                    ▼
                    ImageBackend                 PptxBackend           DocxBackend
                  (Pillow PNG for           (python-pptx native     (insert PNG into
                   Word + Excel)             editable shapes)        python-docx doc)

Public API:
    parse(code: str) -> Diagram
    render_to_png(diagram, output_path, palette, dpi=200) -> Path
    render_to_pptx_shapes(diagram, slide, left, top, width, height, palette)
    render_to_docx(diagram, doc, palette, width_in=6.5, caption=None)

Supported diagram types:
    - flowchart / graph (TD, LR, TB, RL, BT)
    - sequenceDiagram
    - classDiagram
    - stateDiagram / stateDiagram-v2
    - erDiagram
    - journey
    - pie
    - mindmap
    - gantt (graceful degradation to table)
"""

from __future__ import annotations

from .ir import (
    Diagram,
    DiagramKind,
    Edge,
    EdgeStyle,
    Node,
    NodeShape,
    Palette,
    SequenceMessage,
    ClassMember,
    ClassRelation,
    ErEntity,
    ErRelationship,
    JourneyTask,
    PieSlice,
    MindmapNode,
)
from .parser import MermaidParser, parse, ParseError
from .render_image import ImageBackend, render_to_png
from .render_pptx import PptxBackend, render_to_pptx_shapes
from .render_docx import render_to_docx

__all__ = [
    "Diagram",
    "DiagramKind",
    "Node",
    "NodeShape",
    "Edge",
    "EdgeStyle",
    "Palette",
    "SequenceMessage",
    "ClassMember",
    "ClassRelation",
    "ErEntity",
    "ErRelationship",
    "JourneyTask",
    "PieSlice",
    "MindmapNode",
    "MermaidParser",
    "parse",
    "ParseError",
    "ImageBackend",
    "render_to_png",
    "PptxBackend",
    "render_to_pptx_shapes",
    "render_to_docx",
]
