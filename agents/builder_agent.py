"""
agents/builder_agent.py – The Dev.

Constructs document specifications (Word/PPT/Excel) from verified
context provided by the Context Agent.

Responsibilities:
    - Map section types to document content using ONLY grounded data
    - Build DocumentSpec / PresentationSpec / SpreadsheetSpec
    - Format symbols, signatures, and relationships into readable prose
    - Never fabricate – only structures data from Context Agent

The Builder never queries the codebase directly. It receives
pre-verified context and formats it into document structure.
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .context_agent import ContextAgent, ProjectContext, SectionContext
from .agent_handoff import AgentHandoff

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SectionContent:
    """Built content for a document section."""
    heading: str
    content: str
    bullet_points: List[str] = field(default_factory=list)
    code_blocks: List[str] = field(default_factory=list)
    tables: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentBlueprint:
    """Complete blueprint for a document, ready for rendering."""
    title: str
    subtitle: str = ""
    doc_type: str = ""
    sections: List[SectionContent] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


# ══════════════════════════════════════════════════════════════════════════════
# BUILDER AGENT
# ══════════════════════════════════════════════════════════════════════════════

class BuilderAgent:
    """
    The Dev – builds document content from verified context.

    Takes grounded data from ContextAgent and formats it into
    structured document sections. Never accesses the codebase
    directly – works only with pre-verified data.
    """

    def __init__(self, context_agent: ContextAgent) -> None:
        self._context = context_agent

    # ──────────────────────────────────────────────────────────────────────────
    # DOCUMENT BUILDING
    # ──────────────────────────────────────────────────────────────────────────

    def build_document(
        self,
        doc_type: str,
        section_headings: List[str],
        title: str = "",
        subtitle: str = "",
        handoff: Optional[AgentHandoff] = None,
    ) -> DocumentBlueprint:
        """
        Build a complete document blueprint from section headings.

        Each section is populated with grounded context from the
        Context Agent — no fabrication possible.

        Args:
            doc_type:        Document type (e.g. "Technical Specification").
            section_headings: List of section headings to populate.
            title:           Optional document title.
            subtitle:        Optional subtitle / audience hint.
            handoff:         Optional typed handoff envelope. When supplied,
                             its ``pinned_objective`` is stored on each
                             section's metadata so downstream agents (and
                             future LLM-backed builders) can see the
                             north-star prompt even after context is evicted.
        """
        project = self._context.get_project_context()

        if not title:
            title = f"{project.project_name} – {doc_type}"

        # ── Dynamic repo map: focus context on relevant symbols ────────────
        # Aider-style adaptive scaling: include more detail for symbols
        # relevant to the document being generated, less for peripheral ones.
        repo_map: List[dict] = []
        try:
            from cache.graph_rag import get_code_graph
            graph = get_code_graph(self._context._workspace_path)
            if graph._graph.number_of_nodes() > 0:
                repo_map = graph.dynamic_repo_map(
                    doc_type=doc_type,
                    section_headings=section_headings,
                    token_budget=5000,
                )
        except Exception as exc:
            logger.debug("dynamic_repo_map skipped: %s", exc)

        blueprint = DocumentBlueprint(
            title=title,
            subtitle=subtitle,
            doc_type=doc_type,
            metadata={
                "project_name": project.project_name,
                "languages": project.languages,
                "total_files": project.total_files,
                "total_symbols": project.total_symbols,
                "frameworks": project.frameworks,
                "repo_map": repo_map,
                "repo_map_symbols": len(repo_map),
            },
        )

        # ── Build sections in parallel ─────────────────────────────────────
        # _build_section is CPU-bound (pure Python, no I/O awaits), so
        # ThreadPoolExecutor gives genuine parallelism here.  Results are
        # collected in original heading order for deterministic output.
        max_workers = min(len(section_headings), 6)  # cap at 6 threads
        ordered_sections: List[Optional[SectionContent]] = [None] * len(section_headings)

        def _build_and_polish(idx: int, heading: str) -> tuple[int, SectionContent]:
            section = self._build_section(heading, project)
            return idx, section

        if max_workers > 1:
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="builder") as pool:
                futures = {
                    pool.submit(_build_and_polish, i, h): i
                    for i, h in enumerate(section_headings)
                }
                for future in as_completed(futures):
                    try:
                        idx, section = future.result()
                        ordered_sections[idx] = section
                    except Exception as exc:
                        i = futures[future]
                        logger.warning("Section build failed for '%s': %s", section_headings[i], exc)
        else:
            for i, heading in enumerate(section_headings):
                _, section = _build_and_polish(i, heading)
                ordered_sections[i] = section

        for section in ordered_sections:
            if section is not None:
                if handoff is not None and handoff.pinned_objective:
                    section.metadata.setdefault("pinned_objective", handoff.pinned_objective)
                blueprint.sections.append(section)

        if handoff is not None and handoff.pinned_objective:
            blueprint.metadata.setdefault("pinned_objective", handoff.pinned_objective)
            blueprint.metadata.setdefault("handoff_job_id", handoff.job_id)

        return blueprint

    def _build_section(self, heading: str, project: ProjectContext) -> SectionContent:
        """Build a single section using context agent data."""
        ctx = self._context.get_context_for_section(heading)

        heading_lower = heading.lower()

        if "architect" in heading_lower or "overview" in heading_lower:
            return self._build_architecture_section(heading, ctx, project)
        elif "api" in heading_lower or "interface" in heading_lower:
            return self._build_api_section(heading, ctx)
        elif "test" in heading_lower:
            return self._build_test_section(heading, ctx)
        elif "depend" in heading_lower:
            return self._build_dependency_section(heading, ctx)
        elif "component" in heading_lower or "module" in heading_lower:
            return self._build_component_section(heading, ctx)
        elif "tech" in heading_lower or "stack" in heading_lower:
            return self._build_tech_stack_section(heading, ctx, project)
        elif "class" in heading_lower or "model" in heading_lower:
            return self._build_class_section(heading, ctx)
        elif "risk" in heading_lower or "issue" in heading_lower:
            return self._build_risk_section(heading, ctx)
        else:
            return self._build_generic_section(heading, ctx, project)

    # ──────────────────────────────────────────────────────────────────────────
    # SECTION BUILDERS
    # ──────────────────────────────────────────────────────────────────────────

    def _build_architecture_section(
        self, heading: str, ctx: SectionContext, project: ProjectContext
    ) -> SectionContent:
        """Build architecture overview from graph data."""
        layers = ctx.metadata.get("layers", {})
        core = ctx.metadata.get("core_modules", [])

        content_parts = []
        content_parts.append(
            f"The {project.project_name} project is organized into "
            f"{len(layers)} architectural layers with "
            f"{project.total_files} source files containing "
            f"{project.total_symbols} code symbols."
        )

        if project.entry_points:
            content_parts.append(
                f"Entry points: {', '.join(project.entry_points)}."
            )

        bullets = []
        for layer_name, files in layers.items():
            bullets.append(f"{layer_name}: {', '.join(files[:5])}"
                          + (f" (+{len(files)-5} more)" if len(files) > 5 else ""))

        tables = []
        if core:
            tables.append({
                "title": "Core Modules (Most Connected)",
                "headers": ["Module", "Role"],
                "rows": [[name, "High-connectivity hub"] for name in core[:5]],
            })

        return SectionContent(
            heading=heading,
            content="\n\n".join(content_parts),
            bullet_points=bullets,
            tables=tables,
            metadata={"layers": layers, "entry_points": project.entry_points},
        )

    def _build_api_section(self, heading: str, ctx: SectionContext) -> SectionContent:
        """Build API surface documentation."""
        total = ctx.metadata.get("total_public", 0)

        content = f"The project exposes {total} public symbols in its API surface."

        bullets = []
        classes = [s for s in ctx.symbols if s.get("kind") == "class"]
        functions = [s for s in ctx.symbols if s.get("kind") == "function"]

        if classes:
            bullets.append(f"Public classes ({len(classes)}): "
                          + ", ".join(c.get("name", "") for c in classes[:10]))
        if functions:
            bullets.append(f"Public functions ({len(functions)}): "
                          + ", ".join(f.get("name", "") for f in functions[:10]))

        tables = []
        if classes:
            tables.append({
                "title": "Key Classes",
                "headers": ["Class", "File", "Signature"],
                "rows": [
                    [c.get("name", ""), Path_name(c.get("file_path", "")), c.get("signature", "")]
                    for c in classes[:15]
                ],
            })

        return SectionContent(
            heading=heading,
            content=content,
            bullet_points=bullets,
            tables=tables,
        )

    def _build_test_section(self, heading: str, ctx: SectionContext) -> SectionContent:
        """Build testing section."""
        total = ctx.metadata.get("total_tests", 0)
        test_files = ctx.metadata.get("test_files", [])

        content = f"The project contains {total} test functions across {len(test_files)} test files."

        bullets = []
        if test_files:
            bullets.append(f"Test files: {', '.join(test_files)}")

        # Group tests by file
        tables = []
        if ctx.symbols:
            tables.append({
                "title": "Test Functions",
                "headers": ["Test", "File"],
                "rows": [
                    [s.get("name", ""), Path_name(s.get("file_path", ""))]
                    for s in ctx.symbols[:20]
                ],
            })

        return SectionContent(
            heading=heading,
            content=content,
            bullet_points=bullets,
            tables=tables,
        )

    def _build_dependency_section(self, heading: str, ctx: SectionContext) -> SectionContent:
        """Build dependency analysis section."""
        most_imported = ctx.metadata.get("most_imported", [])
        internal_deps = ctx.metadata.get("internal_deps", {})

        content = (
            f"The project has {len(internal_deps)} files with internal dependencies. "
            f"Below are the most imported modules."
        )

        bullets = [
            f"{name}: imported by {count} file(s)"
            for name, count in most_imported[:10]
        ]

        return SectionContent(
            heading=heading,
            content=content,
            bullet_points=bullets,
            metadata={"internal_deps": internal_deps},
        )

    def _build_component_section(self, heading: str, ctx: SectionContext) -> SectionContent:
        """Build component breakdown."""
        components = ctx.metadata.get("components", {})

        content = f"The project is organized into {len(components)} components."

        tables = [{
            "title": "Components",
            "headers": ["Component", "Symbols"],
            "rows": [
                [comp, str(count)]
                for comp, count in sorted(components.items(), key=lambda x: x[1], reverse=True)[:20]
            ],
        }]

        return SectionContent(
            heading=heading,
            content=content,
            tables=tables,
        )

    def _build_tech_stack_section(
        self, heading: str, ctx: SectionContext, project: ProjectContext
    ) -> SectionContent:
        """Build tech stack section."""
        langs = project.languages
        frameworks = project.frameworks

        content_parts = [
            f"Primary languages: {', '.join(f'{lang} ({count} files)' for lang, count in langs.items())}."
        ]
        if frameworks:
            content_parts.append(f"Frameworks & libraries: {', '.join(frameworks)}.")

        bullets = []
        for fw in frameworks:
            bullets.append(f"{fw}")

        return SectionContent(
            heading=heading,
            content="\n\n".join(content_parts),
            bullet_points=bullets,
            metadata={"languages": langs, "frameworks": frameworks},
        )

    def _build_class_section(self, heading: str, ctx: SectionContext) -> SectionContent:
        """Build class/model documentation."""
        content = f"The project defines {len(ctx.symbols)} classes/models."

        tables = [{
            "title": "Classes",
            "headers": ["Class", "File", "Description"],
            "rows": [
                [
                    s.get("name", ""),
                    s.get("file", ""),
                    s.get("docstring", "")[:60] or "–",
                ]
                for s in ctx.symbols[:20]
            ],
        }]

        return SectionContent(
            heading=heading,
            content=content,
            tables=tables,
        )

    def _build_risk_section(self, heading: str, ctx: SectionContext) -> SectionContent:
        """Build risks/issues section from coupling hotspots."""
        content = (
            "The following symbols have high coupling (many connections), "
            "which may indicate architectural risk or complexity hotspots."
        )

        bullets = [
            f"{s.get('name', '')}: {s.get('connections', 0)} connections"
            for s in ctx.symbols[:10]
        ]

        return SectionContent(
            heading=heading,
            content=content,
            bullet_points=bullets,
        )

    def _build_generic_section(
        self, heading: str, ctx: SectionContext, project: ProjectContext
    ) -> SectionContent:
        """Fallback builder for unknown section types."""
        content = f"This section covers {heading.lower()} for {project.project_name}."

        bullets = ctx.summaries if ctx.summaries else []

        if ctx.symbols:
            bullets.extend([
                s.get("signature", s.get("name", ""))
                for s in ctx.symbols[:10]
            ])

        return SectionContent(
            heading=heading,
            content=content,
            bullet_points=bullets,
        )


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def Path_name(file_path: str) -> str:
    """Extract just the filename from a path."""
    if not file_path:
        return ""
    from pathlib import Path
    return Path(file_path).name


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════════════════

_builder_agents: Dict[str, BuilderAgent] = {}
_builder_lock = threading.Lock()


def get_builder_agent(workspace_path: Optional[str] = None) -> BuilderAgent:
    """Return the BuilderAgent for *workspace_path* — one instance per workspace.

    Keyed per workspace (like get_orchestrator) so its underlying ContextAgent
    matches the requested workspace instead of whichever one created the first
    global instance.
    """
    key = workspace_path or "."
    with _builder_lock:
        if key not in _builder_agents:
            from .context_agent import get_context_agent
            _builder_agents[key] = BuilderAgent(get_context_agent(workspace_path))
        return _builder_agents[key]
