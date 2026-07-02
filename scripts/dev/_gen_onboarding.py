"""Generate the MS_MCP Onboarding Guide directly via WordDocxRenderer."""
from pathlib import Path
import os
import shutil
import time

from models.document_models import (
    DocumentSpec, DocumentSection, DocumentStyle, MermaidDiagram,
)
from renderers.word_renderer_docx import WordDocxRenderer


arch_diagram = MermaidDiagram(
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
    width_inches=6.3,
)

pipeline_diagram = MermaidDiagram(
    code=(
        "flowchart TD\n"
        "    A[scan_and_preview] --> B[Workspace scan + RAG]\n"
        "    B --> C[Build DocumentSpec]\n"
        "    C --> D[Render to TEMP .docx]\n"
        "    D --> E{User reviews}\n"
        "    E -->|changes| F[preview_document spec_json]\n"
        "    F --> D\n"
        "    E -->|approve| G[approve_document]\n"
        "    G --> H[(Downloads/)]\n"
    ),
    caption="Document approval pipeline",
    width_inches=6.3,
)

components_diagram = MermaidDiagram(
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
        "    class WordDocxRenderer {\n"
        "      +render(spec, path)\n"
        "    }\n"
        "    DocumentSpec --> DocumentSection\n"
        "    DocumentSection --> MermaidDiagram\n"
        "    WordDocxRenderer ..> DocumentSpec\n"
    ),
    caption="Core domain model",
    width_inches=6.3,
)

mcp_flow_diagram = MermaidDiagram(
    code=(
        "sequenceDiagram\n"
        "    participant C as Client\n"
        "    participant M as FastMCP\n"
        "    participant T as Tool\n"
        "    participant R as Renderer\n"
        "    C->>M: call scan_and_preview\n"
        "    M->>T: dispatch\n"
        "    T->>T: scan workspace + build spec\n"
        "    T->>R: render(spec, temp.docx)\n"
        "    R-->>T: file path\n"
        "    T-->>M: spec_json + temp_path\n"
        "    M-->>C: preview summary\n"
        "    C->>M: approve_document(temp_path)\n"
        "    M-->>C: saved to Downloads\n"
    ),
    caption="MCP tool request lifecycle",
    width_inches=6.3,
)


sections = [
    DocumentSection(
        heading="Welcome",
        content=(
            "Welcome to the MS Office Automation MCP project! This server lets AI clients "
            "such as GitHub Copilot generate professional Word, PowerPoint, and Excel documents "
            "from any workspace, with no external API keys required.\n\n"
            "This guide walks a brand-new team member through the project's purpose, structure, "
            "tooling, and day-one workflow. Read it top to bottom on your first day; come back "
            "to specific sections as a reference later."
        ),
    ),
    DocumentSection(
        heading="Project Structure at a Glance",
        content=(
            "The repository is organised by responsibility, not by file type. Each top-level "
            "folder owns one concern.\n\n"
            "- main.py / server.py - FastMCP entry point and tool registration\n"
            "- tools/ - Thin MCP tool wrappers (word, ppt, excel, preview, utility)\n"
            "- agents/ - Orchestrator + design / builder / reviewer agents\n"
            "- cache/ - RAG engine, AST engine, document registry, file watchers\n"
            "- core/ - Cross-cutting concerns: metrics, tracing, security, sandboxing\n"
            "- models/ - Pydantic specs (DocumentSpec, PresentationSpec, SpreadsheetSpec)\n"
            "- renderers/ - Pure-Python and COM renderers, plus Mermaid pipeline\n"
            "- templates/ - Professional themes\n"
            "- tests/ - Pytest suite (235 tests, all green)"
        ),
        mermaid_diagrams=[arch_diagram],
    ),
    DocumentSection(
        heading="Tech Stack",
        content=(
            "- Python 3.13 (project pins >= 3.11)\n"
            "- FastMCP - tool server framework\n"
            "- python-docx, python-pptx, openpyxl - pure-Python document writers (default path)\n"
            "- pywin32 - COM automation (legacy / fallback path)\n"
            "- Pydantic v2 - spec validation\n"
            "- Pillow - Mermaid PNG rasterisation\n"
            "- watchdog - workspace file watching\n"
            "- pytest - testing\n\n"
            "All pure-Python paths run cross-platform; COM paths require Microsoft Office on Windows."
        ),
    ),
    DocumentSection(
        heading="Setting Up Your Dev Environment",
        content=(
            "1. Clone the repo and open the folder in VS Code.\n"
            "2. Run setup.bat (Windows) - creates a venv and installs requirements.txt.\n"
            "3. Activate the venv: .\\.venv\\Scripts\\Activate.ps1\n"
            "4. Verify install: python -c \"import server\"\n"
            "5. Run the test suite: pytest -q (expect 235 passed).\n"
            "6. Configure your AI client (e.g. Claude Desktop) using claude_desktop_config.json as a starting point.\n"
            "7. Launch the server: python main.py - you should see 75 tools registered."
        ),
    ),
    DocumentSection(
        heading="How a Document Request Flows",
        content=(
            "Every user-facing document follows the same three-step approval workflow: "
            "scan_and_preview produces a TEMP file, the AI shows a summary, and approve_document "
            "copies the temp file to the user's Downloads folder. preview_document is the "
            "iteration tool used between scan and approve when the user requests changes.\n\n"
            "The same pattern applies to PowerPoint (scan_and_preview_ppt / preview_ppt_document) "
            "and Excel (scan_and_preview_excel / preview_excel_document)."
        ),
        mermaid_diagrams=[pipeline_diagram, mcp_flow_diagram],
    ),
    DocumentSection(
        heading="Working With Mermaid Diagrams",
        content=(
            "Mermaid diagrams are first-class citizens. Add them to any DocumentSection via the "
            "mermaid_diagrams field, or to any SlideContent for PowerPoint. The Mermaid pipeline "
            "is fully local - no Node, no mmdc, no Chromium.\n\n"
            "Supported kinds:\n"
            "- flowchart (TD/LR/BT/RL with all node shapes)\n"
            "- sequenceDiagram\n"
            "- classDiagram (members + relations)\n"
            "- stateDiagram\n"
            "- erDiagram (entities, attributes, cardinalities)\n"
            "- pie, journey, mindmap\n\n"
            "Word and Excel embed PNGs; PowerPoint emits native editable shapes for flowchart, "
            "sequence, class, and ER, with PNG fallback for pie / journey / mindmap."
        ),
        mermaid_diagrams=[components_diagram],
    ),
    DocumentSection(
        heading="Coding Conventions",
        content=(
            "- Type-annotated, Pydantic-validated specs at every public boundary.\n"
            "- Renderers must accept a spec + output Path and be sync-callable.\n"
            "- Two parallel renderer implementations exist by design: pure-Python (production) "
            "and COM (legacy fallback). Do not delete either.\n"
            "- New tools live in tools/ and are registered via FastMCP decorators.\n"
            "- Cross-cutting concerns (tracing, metrics, security) belong in core/.\n"
            "- All new functionality requires pytest coverage; keep the suite green."
        ),
    ),
    DocumentSection(
        heading="Your First Two Weeks",
        content=(
            "Week 1\n"
            "- Day 1: Read this guide, run setup.bat, get pytest passing locally.\n"
            "- Day 2: Generate your first document end-to-end via Claude or Copilot.\n"
            "- Day 3-4: Walk through tools/word_tools.py and renderers/word_renderer_docx.py.\n"
            "- Day 5: Pair with a teammate on a small enhancement; open your first PR.\n\n"
            "Week 2\n"
            "- Day 6-7: Explore agents/orchestrator.py and the RAG engine in cache/.\n"
            "- Day 8-9: Pick up an issue from the backlog (good-first-issue label).\n"
            "- Day 10: Demo your work to the team during sprint review."
        ),
    ),
    DocumentSection(
        heading="Key Resources and Contacts",
        content=(
            "- README.md - top-level project overview\n"
            "- .github/copilot-instructions.md - the canonical AI workflow contract\n"
            "- /memories/repo/architecture.md - internal architecture notes\n"
            "- pyproject.toml - dependencies, entry points, lint config\n"
            "- pytest.ini - test configuration\n\n"
            "Need help?\n"
            "- Onboarding buddy: assigned by your manager on day 1\n"
            "- Slack: #ms-mcp-dev for development questions\n"
            "- Office hours: Tuesdays 3-4 PM with the maintainers"
        ),
    ),
]


spec = DocumentSpec(
    title="MS Office Automation MCP - Onboarding Guide",
    subtitle="For New Team Members",
    author="MS MCP Maintainers",
    doc_type="Onboarding Guide",
    status="Final",
    confidentiality="Public",
    executive_summary=(
        "This Onboarding Guide introduces the MS Office Automation MCP server - a FastMCP "
        "service that turns workspace context into polished Word, PowerPoint, and Excel "
        "documents using local, pure-Python rendering. It covers the codebase layout, the "
        "tech stack, environment setup, the document approval workflow, the Mermaid diagram "
        "pipeline, coding conventions, and a structured two-week ramp-up plan."
    ),
    sections=sections,
    include_toc=True,
    style=DocumentStyle(
        accent_color="#1F6FEB",
        body_font="Calibri",
        heading_font="Calibri Light",
        body_size=11,
    ),
    diagrams=[],
)


out_dir = Path(__file__).resolve().parent / "outputs"
out_dir.mkdir(parents=True, exist_ok=True)
temp_path = out_dir / "MS_MCP_Onboarding_Guide.docx"

print(f"Rendering -> {temp_path}")
t0 = time.time()
renderer = WordDocxRenderer()
renderer.render(spec, temp_path, None)
print(f"Render done in {time.time() - t0:.1f}s ({temp_path.stat().st_size / 1024:.1f} KB)")

downloads = Path(os.path.expanduser("~/Downloads"))
final_name = "MS_MCP_Onboarding_Guide.docx"
final_path = downloads / final_name
i = 2
while final_path.exists():
    final_path = downloads / f"MS_MCP_Onboarding_Guide_v{i}.docx"
    i += 1
shutil.copy2(temp_path, final_path)
print(f"Saved -> {final_path}")
