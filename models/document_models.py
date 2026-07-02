"""
models/document_models.py – Pydantic data models shared across the project.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class DocumentStyle(BaseModel):
    """
    Visual styling applied to the entire Word document.

    The AI caller (Copilot / Claude) can set any of these fields when
    calling create_word_document to customise the look of the report.

    Colors are standard hex strings: "#RRGGBB"  e.g. "#2E74B5" = MS blue
    """

    # ── Colors ────────────────────────────────────────────────────────────────
    accent_color: str = Field(
        default="#2B579A",
        description='Heading and accent color as hex "#RRGGBB". '
                    'Examples: "#2B579A" Word blue, "#217346" Excel green, '
                    '"#B7472A" PPT red, "#7030A0" purple, "#ED7D31" orange',
    )
    subheading_color: str = Field(
        default="",
        description='Color for H2/H3 subheadings. Defaults to accent_color if empty. Use "#C0392B" for red.',
    )
    body_text_color: str = Field(
        default="#1F2937",
        description='Body text color. Use "#000000" for pure black.',
    )
    header_footer_color: str = Field(
        default="#6B7280",
        description="Header/footer text color as hex",
    )
    cover_subtitle_color: str = Field(
        default="#4B5563",
        description="Subtitle text color on cover page",
    )

    # ── Fonts ─────────────────────────────────────────────────────────────────
    body_font: str = Field(default="Calibri", description="Body paragraph font")
    heading_font: str = Field(default="Calibri Light", description="Heading font")
    cover_font: str = Field(default="Calibri Light", description="Cover page title font")

    # ── Sizes (pt) ────────────────────────────────────────────────────────────
    body_size: int = Field(default=11, description="Body text size in points")
    h1_size: int = Field(default=20, description="Heading 1 size in points")
    h2_size: int = Field(default=15, description="Heading 2 size in points")
    h3_size: int = Field(default=12, description="Heading 3 size in points")


class MermaidDiagram(BaseModel):
    """A Mermaid diagram embedded inside a document section or slide.

    Render pipeline is fully local: pure-Python parser → IR → Pillow PNG (Word/Excel)
    or python-pptx native shapes (PowerPoint).
    Supported diagram types: flowchart / graph (TD/LR/TB/RL/BT), sequenceDiagram,
    classDiagram, stateDiagram(-v2), erDiagram, journey, pie, mindmap.
    """

    code: str = Field(
        ...,
        description=(
            "Raw Mermaid source code (without ```mermaid fences). "
            "Example: 'flowchart LR\\n  A[Start] --> B{Decision}\\n  B -->|yes| C[End]'"
        ),
    )
    caption: str = Field(default="", description="Figure caption shown below the diagram")
    width_inches: float = Field(
        default=6.5,
        description="Width in inches when inserted into Word (1.0–7.0).",
        ge=1.0,
        le=7.0,
    )


class SectionFigure(BaseModel):
    """A caller-supplied image embedded within a document section.

    Lets the caller drop their own PNG/JPG (a screenshot, a logo, an externally
    generated chart) into the document flow — complementary to the auto-generated
    Mermaid diagrams. Rendered centered with an optional numbered caption.
    """

    image_path: str = Field(
        ...,
        description="Absolute path to an image file (.png/.jpg/.jpeg/.gif/.bmp).",
    )
    caption: str = Field(default="", description="Caption shown beneath the figure")
    width_inches: float = Field(
        default=6.0,
        description="Image width in inches when inserted into Word (1.0–7.0).",
        ge=1.0,
        le=7.0,
    )


class SectionTable(BaseModel):
    """A table to embed within a document section."""

    caption: str = Field(default="", description="Optional table caption/title shown above")
    headers: List[str] = Field(..., description="Column header labels")
    rows: List[List[str]] = Field(default_factory=list, description="Row data (list of cell values per row)")


class DocumentSection(BaseModel):
    """A single section (or subsection) in a Word document."""

    heading: str = Field(..., description="Section heading text")
    level: int = Field(default=1, ge=1, le=6, description="Heading level (1–6)")
    content: str = Field(default="", description="Body text (plain; use '- ' for bullets)")
    tables: List[SectionTable] = Field(
        default_factory=list,
        description=(
            "Structured tables to embed after the content text. "
            "Use for dependencies, API endpoints, config matrices, etc. "
            "The renderer creates proper Word tables with styled headers."
        ),
    )
    subsections: List["DocumentSection"] = Field(default_factory=list)
    mermaid_diagrams: List[MermaidDiagram] = Field(
        default_factory=list,
        description=(
            "Mermaid diagrams to embed at the end of this section, in order. "
            "Rendered as PNG figures with optional captions."
        ),
    )
    figures: List[SectionFigure] = Field(
        default_factory=list,
        description=(
            "Caller-supplied images (PNG/JPG) to embed at the end of this section, "
            "in order — e.g. screenshots, logos, or externally generated charts."
        ),
    )

    model_config = {"populate_by_name": True}


# Enable forward-reference resolution
DocumentSection.model_rebuild()


class DocumentSpec(BaseModel):
    """
    Full specification for a Word document.

    Produced by the AI module and consumed by the Word renderer.
    The AI caller can set `style` to control colors, fonts, and sizes.
    """

    title: str = Field(..., description="Document / report title")
    subtitle: str = Field(default="", description="Subtitle shown on cover page")
    author: str = Field(default="Automated Project Analysis", description="Author shown on cover page")
    date: str = Field(
        default_factory=lambda: datetime.now().strftime("%B %d, %Y"),
        description="Date shown on cover page",
    )

    # ── Organisational metadata ───────────────────────────────────────────────
    doc_type: str = Field(
        default="Project Report",
        description=(
            "Document type / purpose. "
            "Examples: 'Status Report', 'Technical Specification', 'Executive Summary', "
            "'Client Handover', 'Architecture Overview', 'Onboarding Guide', "
            "'Compliance Report', 'PRD', 'Meeting Notes'."
        ),
    )
    status: Literal["Draft", "Final"] = Field(
        default="Draft",
        description=(
            "Document lifecycle status. "
            "'Draft' adds a visible DRAFT badge on the cover page. "
            "'Final' shows no badge."
        ),
    )
    confidentiality: Literal["Internal Use Only", "Confidential", "Restricted", "Public"] = Field(
        default="Internal Use Only",
        description=(
            "Sensitivity classification label printed on the cover page. "
            "Options: 'Internal Use Only', 'Confidential', 'Restricted', 'Public'."
        ),
    )

    executive_summary: str = Field(default="", description="Executive summary paragraphs")
    sections: List[DocumentSection] = Field(default_factory=list, description="Document body")
    include_toc: bool = Field(default=True, description="Insert a Table of Contents")
    template_path: Optional[str] = Field(default=None, description="Optional .dotx template path")
    style: DocumentStyle = Field(
        default_factory=DocumentStyle,
        description=(
            "Visual style: colors, fonts, sizes. "
            "Set accent_color to change heading/cover color. "
            'Examples: "#70AD47" green, "#C00000" red, "#7030A0" purple.'
        ),
    )
    diagrams: List[str] = Field(
        default_factory=lambda: ["auto"],
        description=(
            "Diagrams to include in the document. "
            "Options: 'architecture', 'pipeline', 'component', 'tool_flow', 'all', 'none', 'auto'. "
            "Auto mode includes architecture + pipeline for technical docs."
        ),
    )


class FileInfo(BaseModel):
    """Metadata and (optional) content for a single scanned file."""

    path: str = Field(..., description="Path relative to workspace root")
    name: str = Field(..., description="Filename")
    extension: str = Field(..., description="File extension including dot, e.g. '.py'")
    size_bytes: int = Field(..., description="File size in bytes")
    content: Optional[str] = Field(default=None, description="File content (None if too large)")


class WorkspaceData(BaseModel):
    """Result of scanning a workspace directory."""

    workspace_path: str = Field(..., description="Absolute path that was scanned")
    project_name: str = Field(..., description="Inferred project name")
    total_files: int = Field(..., description="Total files found in directory tree")
    scanned_files: int = Field(..., description="Files actually read and included")
    files: List[FileInfo] = Field(default_factory=list, description="Scanned file details")
