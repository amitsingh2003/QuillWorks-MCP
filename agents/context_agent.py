"""
agents/context_agent.py – The Librarian.

Retrieves grounded, factual code context for document generation.
Uses the AST engine and code graph to provide ONLY real data –
never guesses, never fabricates.

Responsibilities:
    - Answer "what does this project contain?" with AST facts
    - Provide section-specific context via graph queries
    - Resolve symbol references to real code locations
    - Supply dependency maps, call graphs, class hierarchies
    - Detect project type, frameworks, languages used

Every piece of data returned is backed by a real AST node.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from cache.ast_engine import get_workspace_ast, WorkspaceAST
from cache.graph_rag import CodeGraph, get_code_graph
from cache.graph_queries import (
    query_architecture,
    query_api_surface,
    query_tests,
    query_dependencies,
    query_components,
)
from cache.git_tracker import get_git_tracker, GitTracker

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ProjectContext:
    """Complete grounded context about the workspace."""
    workspace_path: str = ""
    project_name: str = ""
    languages: Dict[str, int] = field(default_factory=dict)
    total_files: int = 0
    total_symbols: int = 0
    entry_points: List[str] = field(default_factory=list)
    frameworks: List[str] = field(default_factory=list)
    layers: Dict[str, List[str]] = field(default_factory=dict)
    public_api_count: int = 0
    test_count: int = 0
    has_git: bool = False
    branch: str = ""


@dataclass
class SectionContext:
    """Grounded context for a specific document section."""
    section_type: str
    symbols: List[Dict[str, Any]] = field(default_factory=list)
    summaries: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


# ══════════════════════════════════════════════════════════════════════════════
# CONTEXT AGENT
# ══════════════════════════════════════════════════════════════════════════════

class ContextAgent:
    """
    The Librarian – retrieves factual code context.

    All data comes from:
      - Tree-sitter AST (Phase 1): symbol names, signatures, structure
      - NetworkX graph (Phase 2): relationships, call chains, dependencies
      - Git tracker (Phase 3): change history, branch info

    NEVER generates or infers data. Only reports what exists.
    """

    def __init__(self, workspace_path: str) -> None:
        self._workspace_path = workspace_path
        self._ast: Optional[WorkspaceAST] = None
        self._graph: Optional[CodeGraph] = None
        self._git: Optional[GitTracker] = None
        self._initialized = False

    def initialize(self) -> None:
        """Load AST, build graph, connect to git."""
        if self._initialized:
            return

        logger.info("ContextAgent: Initializing...")
        self._ast = get_workspace_ast(self._workspace_path)
        self._graph = get_code_graph(self._workspace_path)
        self._git = get_git_tracker(self._workspace_path)
        self._initialized = True
        logger.info(
            f"ContextAgent: Ready. "
            f"{self._ast.total_files} files, "
            f"{self._ast.total_symbols} symbols, "
            f"{self._graph.get_stats().total_edges} relationships"
        )

    @property
    def graph(self) -> CodeGraph:
        self.initialize()
        return self._graph  # type: ignore

    @property
    def ast(self) -> WorkspaceAST:
        self.initialize()
        return self._ast  # type: ignore

    # ──────────────────────────────────────────────────────────────────────────
    # HIGH-LEVEL CONTEXT
    # ──────────────────────────────────────────────────────────────────────────

    def get_project_context(self) -> ProjectContext:
        """Get a complete grounded overview of the project."""
        self.initialize()
        assert self._ast and self._graph and self._git

        ctx = ProjectContext(
            workspace_path=self._workspace_path,
            project_name=Path(self._workspace_path).name,
            languages=self._ast.get_languages_used(),
            total_files=self._ast.total_files,
            total_symbols=self._ast.total_symbols,
        )

        # Entry points from graph
        entries = self._graph.get_entry_points()
        ctx.entry_points = [e.get("name", "") for e in entries]

        # Detect frameworks from imports
        ctx.frameworks = self._detect_frameworks()

        # Architecture layers
        arch = query_architecture(self._graph)
        ctx.layers = arch.layer_groups

        # API surface
        api = query_api_surface(self._graph)
        ctx.public_api_count = api.total_public_symbols

        # Tests
        tests = query_tests(self._graph)
        ctx.test_count = tests.total_tests

        # Git info
        git_status = self._git.get_status()
        ctx.has_git = self._git.is_git_repo
        ctx.branch = git_status.branch

        return ctx

    # ──────────────────────────────────────────────────────────────────────────
    # SECTION-SPECIFIC CONTEXT
    # ──────────────────────────────────────────────────────────────────────────

    def get_context_for_section(self, section_type: str) -> SectionContext:
        """
        Get grounded context appropriate for a document section type.

        Maps section types to specific graph queries.
        """
        self.initialize()
        assert self._graph

        ctx = SectionContext(section_type=section_type)
        section_lower = section_type.lower()

        if "architect" in section_lower or "overview" in section_lower or "system" in section_lower:
            arch = query_architecture(self._graph)
            ctx.symbols = self._graph.get_entry_points() + [
                {"name": name, "connections": degree}
                for name, degree in arch.hotspots[:10]
            ]
            ctx.metadata = {
                "layers": arch.layer_groups,
                "dependency_map": arch.dependency_map,
                "core_modules": arch.core_modules,
            }
            ctx.summaries = [
                f"Entry points: {', '.join(e.get('name', '') for e in self._graph.get_entry_points())}",
                f"Layers: {', '.join(arch.layer_groups.keys())}",
            ]

        elif "api" in section_lower or "interface" in section_lower or "endpoint" in section_lower:
            api = query_api_surface(self._graph)
            ctx.symbols = api.public_classes + api.public_functions
            ctx.metadata = {"total_public": api.total_public_symbols}
            ctx.summaries = [
                f"Public classes: {len(api.public_classes)}",
                f"Public functions: {len(api.public_functions)}",
            ]

        elif "test" in section_lower or "quality" in section_lower:
            tests = query_tests(self._graph)
            ctx.symbols = tests.test_functions
            ctx.metadata = {
                "test_files": tests.test_files,
                "total_tests": tests.total_tests,
            }
            ctx.summaries = [f"Test files: {', '.join(tests.test_files)}"]

        elif "depend" in section_lower or "import" in section_lower:
            deps = query_dependencies(self._graph)
            ctx.metadata = {
                "internal_deps": deps.internal_deps,
                "most_imported": deps.most_imported,
            }
            ctx.summaries = [
                f"Most imported: {', '.join(f[0] for f in deps.most_imported[:5])}"
            ]

        elif "component" in section_lower or "module" in section_lower:
            comps = query_components(self._graph)
            ctx.metadata = {
                "components": {k: len(v) for k, v in comps.components.items()},
            }
            ctx.summaries = [f"Components: {len(comps.components)}"]

        elif "class" in section_lower or "model" in section_lower:
            classes = self._ast.get_all_classes()
            ctx.symbols = [
                {
                    "name": c.name,
                    "signature": c.signature,
                    "file": c.file_name,
                    "docstring": c.docstring[:100] if c.docstring else "",
                }
                for c in classes[:30]
            ]
            ctx.summaries = [f"Total classes: {len(classes)}"]

        elif "function" in section_lower or "method" in section_lower:
            funcs = self._ast.get_all_functions()
            ctx.symbols = [
                {
                    "name": f.name,
                    "signature": f.signature,
                    "file": f.file_name,
                    "is_async": f.is_async,
                }
                for f in funcs[:30]
            ]
            ctx.summaries = [f"Total functions: {len(funcs)}"]

        elif "tech" in section_lower or "stack" in section_lower:
            ctx.metadata = {
                "languages": self._ast.get_languages_used(),
                "frameworks": self._detect_frameworks(),
                "entry_points": [e.get("name") for e in self._graph.get_entry_points()],
            }

        elif "risk" in section_lower or "issue" in section_lower:
            # Hotspots = potential risk areas (highly coupled code)
            hotspots = self._graph.get_most_connected(10)
            ctx.symbols = [
                {"name": name, "connections": degree}
                for name, degree in hotspots
            ]
            ctx.summaries = [
                f"High-coupling hotspots: {', '.join(h[0] for h in hotspots[:5])}"
            ]

        else:
            # Fallback: public API
            ctx.symbols = self._graph.get_context_for_section(section_type)

        return ctx

    # ──────────────────────────────────────────────────────────────────────────
    # SPECIFIC QUERIES
    # ──────────────────────────────────────────────────────────────────────────

    def lookup_symbol(self, name: str) -> Dict[str, Any]:
        """Look up a specific symbol with full details."""
        self.initialize()
        assert self._graph

        if not self._graph.symbol_exists(name):
            return {"exists": False, "name": name}

        symbols = self._graph.get_symbol(name)
        if not symbols:
            return {"exists": False, "name": name}

        info = symbols[0]
        info["exists"] = True

        # Add methods if it's a class
        if info.get("kind") == "class":
            methods = self._graph.get_class_methods(name)
            info["methods"] = [m.get("name") for m in methods]
            info["hierarchy"] = self._graph.get_class_hierarchy(name)

        # Add callers/callees if it's a function
        if info.get("kind") in ("function", "method"):
            info["called_by"] = [c.get("name") for c in self._graph.get_callers(name)]
            info["calls"] = [c.get("name") for c in self._graph.get_callees(name)]

        return info

    def get_file_context(self, file_path: str) -> Dict[str, Any]:
        """Get full context for a specific file."""
        self.initialize()
        assert self._ast and self._graph

        file_ast = self._ast.files.get(file_path)
        if not file_ast:
            return {"exists": False, "file_path": file_path}

        deps = self._graph.get_file_dependencies(file_path)
        return {
            "exists": True,
            "file_name": file_ast.file_name,
            "language": file_ast.language,
            "line_count": file_ast.line_count,
            "module_docstring": file_ast.module_docstring[:200] if file_ast.module_docstring else "",
            "classes": [s.name for s in file_ast.classes],
            "functions": [s.name for s in file_ast.functions],
            "imports": file_ast.imports[:20],
            "exports": file_ast.exports,
            "dependencies": deps,
        }

    def verify_names(self, names: List[str]) -> Dict[str, bool]:
        """Batch verify if symbol names exist (anti-hallucination)."""
        self.initialize()
        assert self._graph
        return self._graph.verify_symbols(names)

    # ──────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ──────────────────────────────────────────────────────────────────────────

    def _detect_frameworks(self) -> List[str]:
        """Detect frameworks from actual import statements."""
        if not self._ast:
            return []

        framework_signals = {
            # Python
            "fastapi": "FastAPI",
            "flask": "Flask",
            "django": "Django",
            "pydantic": "Pydantic",
            "sqlalchemy": "SQLAlchemy",
            "pytest": "Pytest",
            "mcp": "MCP SDK",
            "uvicorn": "Uvicorn",
            "matplotlib": "Matplotlib",
            "numpy": "NumPy",
            "watchdog": "Watchdog",
            "tree_sitter": "Tree-sitter",
            "networkx": "NetworkX",
            # JS / TS
            "react": "React",
            "express": "Express",
            "nextjs": "Next.js",
            "@angular": "Angular",
            "vue": "Vue.js",
            "@nestjs": "NestJS",
            # .NET / C# (matches both NuGet IDs and `using` namespaces)
            "nservicebus": "NServiceBus",
            "microsoft.aspnetcore": "ASP.NET Core",
            "microsoft.entityframeworkcore": "Entity Framework Core",
            "entityframework": "Entity Framework",
            "blazor": "Blazor",
            "autofac": "Autofac",
            "masstransit": "MassTransit",
            "dapper": "Dapper",
            "automapper": "AutoMapper",
            "serilog": "Serilog",
            "nlog": "NLog",
            "xunit": "xUnit",
            "nunit": "NUnit",
            "mediatr": "MediatR",
            "fluentvalidation": "FluentValidation",
            "swashbuckle": "Swashbuckle (Swagger)",
            "polly": "Polly",
            "hangfire": "Hangfire",
            # Java
            "org.springframework.boot": "Spring Boot",
            "org.springframework": "Spring Framework",
            "org.hibernate": "Hibernate",
            "junit": "JUnit",
            # Go
            "github.com/gin-gonic/gin": "Gin",
            "github.com/labstack/echo": "Echo",
            "github.com/gofiber/fiber": "Fiber",
            "github.com/spf13/cobra": "Cobra",
            # Rust
            "actix-web": "Actix Web",
            "axum": "Axum",
            "tokio": "Tokio",
            "serde": "Serde",
        }

        all_imports = self._ast.get_all_imports()
        import_text = " ".join(
            imp for imports in all_imports.values() for imp in imports
        ).lower()

        detected = []
        for signal, name in framework_signals.items():
            if signal in import_text:
                detected.append(name)

        return detected


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════════════════

_context_agents: Dict[str, ContextAgent] = {}
_context_lock = threading.Lock()


def get_context_agent(workspace_path: Optional[str] = None) -> ContextAgent:
    """Return the ContextAgent for *workspace_path* — one instance per workspace.

    Previously a single global instance that silently ignored workspace_path on
    the second and later calls, so a second workspace reused the first one's AST
    / code graph. Keyed per workspace (like get_orchestrator) to avoid that
    cross-workspace contamination.
    """
    key = workspace_path or "."
    with _context_lock:
        if key not in _context_agents:
            _context_agents[key] = ContextAgent(key)
        return _context_agents[key]
