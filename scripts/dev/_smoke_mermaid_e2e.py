"""End-to-end smoke test: render a Word doc and a PowerPoint deck that
embed several Mermaid diagrams. Outputs land in ./outputs/mermaid_e2e/."""

from __future__ import annotations

from pathlib import Path

from models.document_models import (
    DocumentSpec, DocumentSection, MermaidDiagram, DocumentStyle,
)
from models.presentation_models import (
    PresentationSpec, SlideContent, SlideStyle,
    MermaidDiagram as PptMermaidDiagram,
)
from renderers.word_renderer_docx import WordDocxRenderer
from renderers.ppt_renderer_pptx import PptxRenderer


FLOW = """flowchart LR
    A[Start] --> B{Has cache?}
    B -->|yes| C[(Read cache)]
    B -->|no| D[/Fetch source/]
    D --> E[Process]
    C --> E
    E --> F([Done])
"""

SEQ = """sequenceDiagram
    participant U as User
    participant API
    participant DB
    U->>API: POST /report
    API->>DB: query()
    DB-->>API: rows
    API-->>U: 200 OK
"""

CLS = """classDiagram
    class Animal {
        +String name
        +int age
        +makeSound() void
    }
    class Dog {
        +String breed
        +bark() void
    }
    Animal <|-- Dog
"""

ER = """erDiagram
    CUSTOMER ||--o{ ORDER : places
    ORDER ||--|{ LINE_ITEM : contains
    CUSTOMER {
        int id
        string name
    }
    ORDER {
        int id
        date placed_at
    }
"""

PIE = """pie title Module Coverage
    "Renderers" : 42
    "Agents"    : 25
    "Cache"     : 18
    "Tools"     : 15
"""


def out_dir() -> Path:
    p = Path(__file__).resolve().parent / "outputs" / "mermaid_e2e"
    p.mkdir(parents=True, exist_ok=True)
    return p


def build_word(target: Path) -> None:
    spec = DocumentSpec(
        title="Mermaid E2E - Word",
        subtitle="Smoke test for embedded diagrams",
        doc_type="Technical Specification",
        status="Draft",
        confidentiality="Internal Use Only",
        author="Smoke Test",
        style=DocumentStyle(accent_color="#1F6FEB"),
        sections=[
            DocumentSection(
                heading="Pipeline Flow",
                content="The processing pipeline branches on cache availability.",
                mermaid_diagrams=[MermaidDiagram(code=FLOW, caption="Request pipeline", width_inches=6.0)],
            ),
            DocumentSection(
                heading="Request Lifecycle",
                content="A typical request traverses the API and database.",
                mermaid_diagrams=[MermaidDiagram(code=SEQ, caption="HTTP request sequence", width_inches=5.5)],
            ),
            DocumentSection(
                heading="Domain Model",
                content="Core class hierarchy for the demo subsystem.",
                mermaid_diagrams=[
                    MermaidDiagram(code=CLS, caption="Class hierarchy", width_inches=5.5),
                    MermaidDiagram(code=ER, caption="Persistence schema", width_inches=6.0),
                ],
            ),
        ],
    )
    renderer = WordDocxRenderer()
    renderer.render(spec, target)


def build_ppt(target: Path) -> None:
    spec = PresentationSpec(
        title="Mermaid E2E - Deck",
        subtitle="Smoke test for embedded diagrams",
        status="Draft",
        confidentiality="Internal Use Only",
        author="Smoke Test",
        style=SlideStyle(accent_color="#1F6FEB"),
        slides=[
            SlideContent(
                title="Mermaid E2E",
                layout="title_slide",
                content="Embedded diagrams smoke test",
            ),
            SlideContent(
                title="Pipeline Flow",
                layout="diagram",
                content="Branching pipeline.",
                mermaid_diagrams=[PptMermaidDiagram(code=FLOW, caption="Pipeline")],
            ),
            SlideContent(
                title="Request Sequence",
                layout="diagram",
                mermaid_diagrams=[PptMermaidDiagram(code=SEQ, caption="HTTP sequence")],
            ),
            SlideContent(
                title="Class Hierarchy",
                layout="diagram",
                mermaid_diagrams=[PptMermaidDiagram(code=CLS, caption="Domain classes")],
            ),
            SlideContent(
                title="Persistence Schema",
                layout="diagram",
                mermaid_diagrams=[PptMermaidDiagram(code=ER, caption="ER model")],
            ),
            SlideContent(
                title="Coverage",
                layout="diagram",
                mermaid_diagrams=[PptMermaidDiagram(code=PIE, caption="Module breakdown")],
            ),
        ],
    )
    renderer = PptxRenderer()
    renderer.render(spec, target)


def main() -> None:
    od = out_dir()
    word_target = od / "mermaid_e2e.docx"
    ppt_target = od / "mermaid_e2e.pptx"
    print(f"Building Word -> {word_target}")
    build_word(word_target)
    print(f"  OK  {word_target.stat().st_size/1024:.1f} KB")
    print(f"Building PPT  -> {ppt_target}")
    build_ppt(ppt_target)
    print(f"  OK  {ppt_target.stat().st_size/1024:.1f} KB")


if __name__ == "__main__":
    main()
