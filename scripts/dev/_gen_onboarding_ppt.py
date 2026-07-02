"""Generate the MS_MCP Onboarding Deck directly via PptxRenderer.

Bypasses the persistent MCP server (which has stale slide_content_enforcer
loaded). Uses the fresh in-process module so mermaid_diagrams survive.
"""
from pathlib import Path
import os
import shutil
import time

from models.presentation_models import (
    PresentationSpec, SlideContent, SlideStyle,
    MermaidDiagram, MetricItem, ProcessStep, TimelineEntry,
    ComparisonColumn, IconItem,
)
from renderers.ppt_renderer_pptx import PptxRenderer


arch_md = MermaidDiagram(
    code=(
        "flowchart LR\n"
        "    User([Developer / AI Client]) --> MCP[FastMCP Server\\nmain.py]\n"
        "    MCP --> Tools[tools/*_tools.py]\n"
        "    Tools --> Agents[agents/orchestrator.py]\n"
        "    Agents --> Cache[(cache/ - RAG / AST / registry)]\n"
        "    Tools --> Renderers[renderers/*]\n"
        "    Renderers --> Word[Word .docx]\n"
        "    Renderers --> PPT[PowerPoint .pptx]\n"
        "    Renderers --> Excel[Excel .xlsx]\n"
        "    Renderers --> Mermaid[renderers/mermaid - PNG / native shapes]\n"
    ),
    caption="High-level system architecture",
)

pipeline_md = MermaidDiagram(
    code=(
        "flowchart TD\n"
        "    A[scan_and_preview] --> B[Workspace scan + RAG]\n"
        "    B --> C[Build DocumentSpec]\n"
        "    C --> D[Render to TEMP file]\n"
        "    D --> E{User reviews}\n"
        "    E -->|changes| F[preview_document spec_json]\n"
        "    F --> D\n"
        "    E -->|approve| G[approve_document]\n"
        "    G --> H[(Downloads/)]\n"
    ),
    caption="Preview - Review - Approve",
)

sequence_md = MermaidDiagram(
    code=(
        "sequenceDiagram\n"
        "    autonumber\n"
        "    actor User\n"
        "    participant AI as AI Agent\n"
        "    participant MCP as MCP Server\n"
        "    participant Office as MS Office COM\n"
        "    User->>AI: Create a report for this project\n"
        "    AI->>User: Clarifying questions\n"
        "    User->>AI: Answers\n"
        "    AI->>MCP: scan_and_preview(workspace_path)\n"
        "    MCP->>Office: Render to TEMP\n"
        "    MCP-->>AI: Preview summary\n"
        "    AI->>User: Preview ready, save it?\n"
        "    User->>AI: Approve\n"
        "    AI->>MCP: approve_document(temp_path)\n"
        "    MCP-->>AI: Saved to ~/Downloads\n"
    ),
    caption="Request lifecycle",
)

class_md = MermaidDiagram(
    code=(
        "classDiagram\n"
        "    class DocumentSpec {\n"
        "      +title\n"
        "      +sections\n"
        "      +style\n"
        "    }\n"
        "    class DocumentSection {\n"
        "      +heading\n"
        "      +content\n"
        "      +mermaid_diagrams\n"
        "    }\n"
        "    class MermaidDiagram {\n"
        "      +code\n"
        "      +caption\n"
        "    }\n"
        "    class PresentationSpec {\n"
        "      +title\n"
        "      +slides\n"
        "    }\n"
        "    class SlideContent {\n"
        "      +title\n"
        "      +layout\n"
        "      +mermaid_diagrams\n"
        "    }\n"
        "    DocumentSpec --> DocumentSection\n"
        "    DocumentSection --> MermaidDiagram\n"
        "    PresentationSpec --> SlideContent\n"
        "    SlideContent --> MermaidDiagram\n"
    ),
    caption="Spec classes shared by every renderer",
)

slides = [
    SlideContent(
        title="Welcome to MS Office Automation MCP",
        layout="section_header",
        content=(
            "Generate professional Word, PowerPoint & Excel documents from natural language.\n"
            "Zero AI keys - Fully local - Approval-first."
        ),
    ),
    SlideContent(
        title="What You'll Learn Today",
        layout="title_content",
        content=(
            "- What the MCP server does and why it exists\n"
            "- How the approval-first workflow keeps you in control\n"
            "- The 34 MCP tools at a glance\n"
            "- Architecture, RAG pipeline, multi-agent design\n"
            "- How to run, extend, and debug locally"
        ),
    ),
    SlideContent(
        title="Project at a Glance",
        layout="metrics",
        metrics=[
            MetricItem(label="MCP Tools", value="34", subtitle="Word / PPT / Excel / charts / diagrams"),
            MetricItem(label="Tests", value="235", subtitle="all passing"),
            MetricItem(label="AI Keys", value="0", subtitle="fully local"),
            MetricItem(label="Modules", value="8", subtitle="packages"),
        ],
    ),
    SlideContent(
        title="Technology Stack",
        layout="icon_grid",
        icon_items=[
            IconItem(label="Python 3.13", description="Core language", icon_shape="circle"),
            IconItem(label="FastMCP", description="stdio MCP server", icon_shape="rounded_rect"),
            IconItem(label="pywin32", description="Office COM automation", icon_shape="rounded_rect"),
            IconItem(label="Pydantic v2", description="Typed specs", icon_shape="rounded_rect"),
            IconItem(label="SQLite + FTS5", description="Cache & registry", icon_shape="rounded_rect"),
            IconItem(label="FastEmbed", description="Local semantic RAG", icon_shape="rounded_rect"),
        ],
    ),
    SlideContent(
        title="System Architecture",
        layout="title_content",
        content="How the pieces fit together end-to-end.",
        mermaid_diagrams=[arch_md],
    ),
    SlideContent(
        title="Document Approval Pipeline",
        layout="title_content",
        content="Every document goes through preview -> review -> approve.",
        mermaid_diagrams=[pipeline_md],
    ),
    SlideContent(
        title="Request Lifecycle",
        layout="title_content",
        content="Sequence of messages for a single document request.",
        mermaid_diagrams=[sequence_md],
    ),
    SlideContent(
        title="Core Domain Model",
        layout="title_content",
        content="The Pydantic specs that drive every renderer.",
        mermaid_diagrams=[class_md],
    ),
    SlideContent(
        title="Multi-Agent Pipeline",
        layout="process_flow",
        process_steps=[
            ProcessStep(title="Orchestrator", description="Routes the request, manages retries"),
            ProcessStep(title="Context Agent", description="Retrieves grounded facts via AST + Graph + RAG"),
            ProcessStep(title="Builder Agent", description="Constructs the spec from verified context"),
            ProcessStep(title="Reviewer Agent", description="Quality scores; gates output"),
        ],
    ),
    SlideContent(
        title="Getting Started Locally",
        layout="process_flow",
        process_steps=[
            ProcessStep(title="Clone & setup", description="git clone, then run setup.bat"),
            ProcessStep(title="Open VS Code", description="Copilot Agent mode auto-detects .vscode/mcp.json"),
            ProcessStep(title="Try a prompt", description="Generate a Word report for this project"),
            ProcessStep(title="Review preview", description="Inspect summary, request changes if needed"),
            ProcessStep(title="Approve", description="Say save it -> file lands in Downloads"),
        ],
    ),
    SlideContent(
        title="Where the Code Lives",
        layout="comparison",
        comparison_columns=[
            ComparisonColumn(heading="tools/", items=[
                "MCP tool implementations",
                "Word, PPT, Excel, charts",
                "diagrams, registry, utility",
            ]),
            ComparisonColumn(heading="renderers/", items=[
                "COM renderers",
                "python-docx / python-pptx",
                "renderers/mermaid (pure-Python)",
            ]),
            ComparisonColumn(heading="cache/", items=[
                "SQLite + FTS5 cache",
                "RAG, RAPTOR, HyDE",
                "AST, GraphRAG, embeddings",
            ]),
            ComparisonColumn(heading="agents/ + core/", items=[
                "4-stage agent pipeline",
                "Hooks, security, tracing",
                "Health, metrics, progress",
            ]),
        ],
    ),
    SlideContent(
        title="Roadmap & Next Steps",
        layout="timeline",
        timeline_entries=[
            TimelineEntry(label="Now", title="Mermaid polish", description="Shape-semantic colors, page-aware sizing"),
            TimelineEntry(label="Next", title="Auto-generated diagrams", description="Emit dependency graphs from cache/code_intel"),
            TimelineEntry(label="Later", title="More backends", description="PDF-native renderer, HTML export"),
            TimelineEntry(label="Future", title="Plugin system", description="3rd-party renderers via hook registry"),
        ],
    ),
    SlideContent(
        title="Welcome Aboard",
        layout="section_header",
        content=(
            "Read the README - Try a prompt - Open an issue if you get stuck.\n"
            "Questions? Ping the team in #ms-mcp."
        ),
    ),
]

spec = PresentationSpec(
    title="MS Office Automation MCP",
    subtitle="Onboarding Deck for New Team Members",
    author="MS MCP Team",
    date="May 31, 2026",
    doc_type="Onboarding Presentation",
    status="Final",
    confidentiality="Public",
    slides=slides,
    style=SlideStyle(
        accent_color="#D97706",
        secondary_color="#B45309",
        tertiary_color="#F59E0B",
        background_color="#FFFBEB",
        surface_color="#FEF3C7",
        title_font="Calibri",
        body_font="Calibri",
        title_size=28,
        body_size=18,
        subtitle_size=20,
    ),
)

out_dir = Path(__file__).parent / "outputs"
out_dir.mkdir(exist_ok=True)
temp_path = out_dir / "MS_MCP_Onboarding_Deck.pptx"
print(f"Rendering -> {temp_path}")

start = time.time()
renderer = PptxRenderer()
renderer.render(spec, temp_path, None)
elapsed = time.time() - start
size_kb = temp_path.stat().st_size / 1024
print(f"Render done in {elapsed:.1f}s ({size_kb:.1f} KB)")

# Copy to Downloads with versioned name
downloads = Path(os.path.expanduser("~/Downloads"))
final = downloads / "MS_MCP_Onboarding_Deck.pptx"
n = 2
while final.exists():
    final = downloads / f"MS_MCP_Onboarding_Deck_v{n}.pptx"
    n += 1
shutil.copy2(temp_path, final)
print(f"Saved -> {final}")
