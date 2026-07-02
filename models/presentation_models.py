"""
models/presentation_models.py – Pydantic data models for PowerPoint generation.

Supports rich visual slide types: metrics cards, process flows, timelines,
comparison tables, icon grids, and more — all rendered via COM shapes.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


class SlideStyle(BaseModel):
    """
    Visual styling applied to the entire PowerPoint presentation.

    Colors are standard hex strings: "#RRGGBB"
    """

    accent_color: str = Field(
        default="#1E3A5F",
        description='Primary accent color as hex "#RRGGBB". Used for title bars, shapes.',
    )
    secondary_color: str = Field(
        default="#2E74B5",
        description="Secondary accent color for gradients, alternating elements.",
    )
    tertiary_color: str = Field(
        default="#5B9BD5",
        description="Tertiary color for lighter accents.",
    )
    background_color: str = Field(
        default="#FFFFFF",
        description="Slide background color",
    )
    surface_color: str = Field(
        default="#F2F7FC",
        description="Card/shape surface background color.",
    )
    title_font: str = Field(default="Century Gothic", description="Title/heading font — geometric sans")
    body_font: str = Field(default="Calibri", description="Body text font — humanist sans")
    title_size: int = Field(default=32, description="Title text size in points")
    body_size: int = Field(default=18, description="Body text size in points")
    subtitle_size: int = Field(default=22, description="Subtitle text size in points")


# ── Structured data for rich slide types ─────────────────────────────────────

class MetricItem(BaseModel):
    """A single KPI / metric card shown on a metrics slide."""
    label: str = Field(..., description="Metric label, e.g. 'Total Files'")
    value: str = Field(..., description="Metric value, e.g. '142' or '98%'")
    subtitle: str = Field(default="", description="Small subtitle below the value")
    color: str = Field(default="", description="Override accent color for this card")


class ProcessStep(BaseModel):
    """One step in a process flow / chevron diagram."""
    title: str = Field(..., description="Step name")
    description: str = Field(default="", description="Brief description")


class TimelineEntry(BaseModel):
    """One entry on a timeline slide."""
    label: str = Field(..., description="Time label, e.g. 'Phase 1' or 'Q1 2025'")
    title: str = Field(..., description="Milestone title")
    description: str = Field(default="", description="Short description")


class ComparisonColumn(BaseModel):
    """A column in a comparison / feature-matrix slide."""
    heading: str = Field(..., description="Column header")
    items: List[str] = Field(default_factory=list, description="Row values")


class TableData(BaseModel):
    """Structured table data for a table slide."""
    headers: List[str] = Field(default_factory=list)
    rows: List[List[str]] = Field(default_factory=list)


class IconItem(BaseModel):
    """An item for icon-grid slides (shape + label)."""
    label: str = Field(..., description="Icon label text")
    description: str = Field(default="", description="Short description")
    icon_shape: str = Field(
        default="rounded_rect",
        description="Shape type: rounded_rect, circle, diamond, hexagon",
    )


class MermaidDiagram(BaseModel):
    """A Mermaid diagram embedded into a slide as native (editable) shapes.

    For the 'diagram' layout the diagram fills the slide body.
    For other layouts, diagrams are placed inline below the slide content.
    Supported types: flowchart, sequenceDiagram, classDiagram, stateDiagram(-v2),
    erDiagram, journey, pie, mindmap.
    """
    code: str = Field(
        ...,
        description=(
            "Raw Mermaid source code (without ```mermaid fences). "
            "Example: 'sequenceDiagram\\n  User->>API: request\\n  API-->>User: response'"
        ),
    )
    caption: str = Field(default="", description="Caption shown beneath the diagram")


class SlideContent(BaseModel):
    """A single slide in the presentation — supports both text and visual layouts."""

    title: str = Field(..., description="Slide title text")
    layout: Literal[
        "title_slide",
        "title_content",
        "section_header",
        "two_content",
        "blank",
        "title_only",
        # Rich visual layouts
        "metrics",
        "process_flow",
        "timeline",
        "comparison",
        "table",
        "icon_grid",
        "diagram",
        "image",
        # High-impact visual layouts
        "big_statement",
        "stats_highlight",
        "split_visual",
    ] = Field(
        default="title_content",
        description="Slide layout type",
    )
    content: str = Field(
        default="",
        description="Main body text. Use '- ' for bullet points, '1. ' for numbered lists.",
    )
    right_content: str = Field(
        default="",
        description="Right-column content (only used with 'two_content' layout).",
    )
    notes: str = Field(default="", description="Speaker notes for the slide")
    speaker_notes: str = Field(
        default="",
        description=(
            "Extended speaker script (overflow from slide content). "
            "Rendered into PowerPoint Notes pane, NOT shown on slide. "
            "Use this for detailed talking points that don't fit the 6×6 rule."
        ),
    )

    # Rich data fields (used by visual layouts)
    metrics: List[MetricItem] = Field(default_factory=list, description="For 'metrics' layout")
    process_steps: List[ProcessStep] = Field(default_factory=list, description="For 'process_flow' layout")
    timeline_entries: List[TimelineEntry] = Field(default_factory=list, description="For 'timeline' layout")
    comparison_columns: List[ComparisonColumn] = Field(default_factory=list, description="For 'comparison' layout")
    table_data: Optional[TableData] = Field(default=None, description="For 'table' layout")
    icon_items: List[IconItem] = Field(default_factory=list, description="For 'icon_grid' layout")
    image_path: str = Field(
        default="",
        description=(
            "Absolute path to a PNG/JPG image for the 'image' layout (e.g. a "
            "generated chart). Title renders on top; image is centered in the body. "
            "Use the 'content' field for an optional caption below the image."
        ),
    )
    full_bleed: bool = Field(
        default=False,
        description=(
            "For the 'image' layout: when true the image covers the entire slide "
            "edge-to-edge with no title bar or caption (used for HTML/CSS hero "
            "slides — title/section/closing backgrounds)."
        ),
    )
    mermaid_diagrams: List[MermaidDiagram] = Field(
        default_factory=list,
        description=(
            "Mermaid diagrams. For 'diagram' layout, the first diagram fills the slide. "
            "For other layouts, additional diagrams are placed inline as native shapes."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_fields(cls, data):
        """Accept legacy / alternative field names so LLM callers don't get
        silently-dropped content.

        Supported aliases (merged into `content`):
          - bullets: list[str]       → joined as '- item' lines
          - body / text: str         → used directly if `content` is empty
          - body_bullets: list[str]  → same as `bullets`
        """
        if not isinstance(data, dict):
            return data

        extra_lines: List[str] = []

        for key in ("bullets", "body_bullets", "items"):
            val = data.pop(key, None)
            if isinstance(val, list):
                for item in val:
                    if item is None:
                        continue
                    s = str(item).strip()
                    if not s:
                        continue
                    if s.startswith(("- ", "* ", "\u2022 ")):
                        extra_lines.append(s)
                    else:
                        extra_lines.append(f"- {s}")
            elif isinstance(val, str) and val.strip():
                extra_lines.append(val.strip())

        for key in ("body", "text"):
            val = data.pop(key, None)
            if isinstance(val, str) and val.strip() and not data.get("content"):
                data["content"] = val

        if extra_lines:
            existing = data.get("content") or ""
            data["content"] = (existing + ("\n" if existing else "") + "\n".join(extra_lines)).strip()

        return data


class PresentationSpec(BaseModel):
    """
    Full specification for a PowerPoint presentation.

    Produced by the AI caller and consumed by the PowerPoint renderer.
    """

    title: str = Field(..., description="Presentation title (cover slide)")
    subtitle: str = Field(default="", description="Subtitle on cover slide")
    author: str = Field(default="Automated Project Analysis", description="Author name")
    date: str = Field(
        default_factory=lambda: datetime.now().strftime("%B %d, %Y"),
        description="Date shown on cover slide",
    )

    doc_type: str = Field(
        default="Presentation",
        description="Presentation type / purpose.",
    )
    status: Literal["Draft", "Final"] = Field(
        default="Draft",
        description="'Draft' adds a visible DRAFT badge on the title slide.",
    )
    confidentiality: Literal[
        "Internal Use Only", "Confidential", "Restricted", "Public"
    ] = Field(
        default="Internal Use Only",
        description="Sensitivity label shown on title slide.",
    )

    creative_theme_name: str = Field(
        default="",
        description="The creative theme name applied to this spec, e.g. 'madhubani' or 'blueprint'",
    )
    content_bg_image_path: str = Field(
        default="",
        description="Absolute path to a generated PNG to use as the full-bleed background for standard content slides.",
    )

    slides: List[SlideContent] = Field(default_factory=list, description="Slide list")
    style: SlideStyle = Field(
        default_factory=SlideStyle,
        description="Visual style: colors, fonts, sizes.",
    )
    cover_image_path: str = Field(
        default="",
        description=(
            "Optional absolute path to a full-bleed cover background PNG (e.g. an "
            "HTML/CSS hero render). When set and readable, the renderer uses it as "
            "the cover slide instead of the native shape-based title slide."
        ),
    )
