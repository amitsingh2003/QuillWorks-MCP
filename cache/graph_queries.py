"""
cache/graph_queries.py – Pre-built graph query patterns for document generation.

Provides high-level query functions that map document section types
to specific graph traversals. Used by smart_content.py and report builders
to get grounded, factual content for each section.

Each query function returns structured data that can be directly
serialized into document sections – no guessing or generation needed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .graph_rag import CodeGraph, get_code_graph

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# QUERY RESULT MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ArchitectureContext:
    """Structured data for an Architecture section."""
    entry_points: List[Dict[str, Any]] = field(default_factory=list)
    core_modules: List[str] = field(default_factory=list)
    dependency_map: Dict[str, List[str]] = field(default_factory=dict)
    hotspots: List[tuple] = field(default_factory=list)
    layer_groups: Dict[str, List[str]] = field(default_factory=dict)
    # PageRank-derived importance (Aider-style centrality)
    important_symbols: List[tuple] = field(default_factory=list)
    important_files: List[tuple] = field(default_factory=list)
    # top_symbols: full metadata dicts (name, kind, file_path, score)
    top_symbols: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class APIContext:
    """Structured data for an API/Interfaces section."""
    public_classes: List[Dict[str, Any]] = field(default_factory=list)
    public_functions: List[Dict[str, Any]] = field(default_factory=list)
    total_public_symbols: int = 0


@dataclass
class TestContext:
    """Structured data for a Testing section."""
    test_functions: List[Dict[str, Any]] = field(default_factory=list)
    test_files: List[str] = field(default_factory=list)
    total_tests: int = 0


@dataclass
class DependencyContext:
    """Structured data for a Dependencies section."""
    internal_deps: Dict[str, List[str]] = field(default_factory=dict)
    import_counts: Dict[str, int] = field(default_factory=dict)
    most_imported: List[tuple] = field(default_factory=list)
    # Tarjan SCC — circular import chains (empty list = no cycles)
    circular_deps: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ComponentContext:
    """Structured data for a Component breakdown."""
    components: Dict[str, List[Dict[str, Any]]] = field(default_factory=dict)
    component_sizes: Dict[str, int] = field(default_factory=dict)


# ══════════════════════════════════════════════════════════════════════════════
# QUERY FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════════

def query_architecture(graph: Optional[CodeGraph] = None) -> ArchitectureContext:
    """
    Query for Architecture Overview section content.

    Returns entry points, module dependencies, and architectural hotspots.
    """
    if graph is None:
        graph = get_code_graph()

    ctx = ArchitectureContext()
    ctx.entry_points = graph.get_entry_points()
    ctx.dependency_map = graph.get_module_dependency_graph()
    ctx.hotspots = graph.get_most_connected(15)

    # Group files into logical layers
    for file_path in graph._files:
        name = Path(file_path).name
        parent_dir = Path(file_path).parent.name

        if parent_dir in ("tools",):
            ctx.layer_groups.setdefault("Tools Layer", []).append(name)
        elif parent_dir in ("renderers",):
            ctx.layer_groups.setdefault("Renderer Layer", []).append(name)
        elif parent_dir in ("models",):
            ctx.layer_groups.setdefault("Models Layer", []).append(name)
        elif parent_dir in ("cache",):
            ctx.layer_groups.setdefault("Cache/Intelligence Layer", []).append(name)
        elif parent_dir in ("core",):
            ctx.layer_groups.setdefault("Core Infrastructure", []).append(name)
        elif parent_dir in ("templates",):
            ctx.layer_groups.setdefault("Templates Layer", []).append(name)
        else:
            ctx.layer_groups.setdefault("Root", []).append(name)

    ctx.core_modules = [name for name, degree in ctx.hotspots[:5]]

    # PageRank-based importance (preferred when graph has enough nodes)
    try:
        ctx.important_symbols = graph.get_most_important(15)
        ctx.important_files = graph.get_pagerank_for_files(15)
        # top_symbols: rich dicts with full metadata for document sections
        ctx.top_symbols = graph.top_symbols(15)
        # Prefer PageRank for core_modules when available
        if ctx.important_symbols:
            ctx.core_modules = [name for name, _ in ctx.important_symbols[:5]]
    except Exception as exc:
        logger.debug("pagerank ranking skipped: %s", exc)

    return ctx


def query_api_surface(graph: Optional[CodeGraph] = None) -> APIContext:
    """
    Query for API/Interfaces section content.

    Returns all public/exported symbols with signatures.
    """
    if graph is None:
        graph = get_code_graph()

    ctx = APIContext()
    public = graph.get_public_api()

    for sym in public:
        if sym.get("kind") == "class":
            ctx.public_classes.append(sym)
        elif sym.get("kind") == "function":
            ctx.public_functions.append(sym)

    ctx.total_public_symbols = len(public)
    return ctx


def query_tests(graph: Optional[CodeGraph] = None) -> TestContext:
    """
    Query for Testing section content.

    Returns all test functions and test files.
    """
    if graph is None:
        graph = get_code_graph()

    ctx = TestContext()
    test_files: set = set()

    for _, data in graph._graph.nodes(data=True):
        if data.get("kind") == "function" and data.get("name", "").startswith("test"):
            ctx.test_functions.append(dict(data))
            fp = data.get("file_path", "")
            if fp:
                test_files.add(Path(fp).name)

    ctx.test_files = sorted(test_files)
    ctx.total_tests = len(ctx.test_functions)
    return ctx


def query_dependencies(graph: Optional[CodeGraph] = None) -> DependencyContext:
    """
    Query for Dependencies section content.

    Returns internal import relationships and most-imported modules.
    """
    if graph is None:
        graph = get_code_graph()

    ctx = DependencyContext()
    ctx.internal_deps = graph.get_module_dependency_graph()

    # Count how many times each file is imported
    import_counts: Dict[str, int] = {}
    for file_path in graph._files:
        file_id = graph._file_node_id(file_path)
        in_count = 0
        for _, _, data in graph._graph.in_edges(file_id, data=True):
            if data.get("relation") == "imported_by":
                in_count += 1
        if in_count > 0:
            import_counts[Path(file_path).name] = in_count

    ctx.import_counts = import_counts
    ctx.most_imported = sorted(import_counts.items(), key=lambda x: x[1], reverse=True)[:10]

    # Circular dependency detection via Tarjan SCC
    try:
        ctx.circular_deps = graph.get_cycle_report()
    except Exception as exc:
        logger.debug("cycle detection skipped: %s", exc)
        ctx.circular_deps = {"has_cycles": False, "total_cycles": 0, "total_files_in_cycles": 0, "cycles": []}

    return ctx


def query_components(graph: Optional[CodeGraph] = None) -> ComponentContext:
    """
    Query for Component Breakdown section content.

    Groups classes and functions by file/directory.
    """
    if graph is None:
        graph = get_code_graph()

    ctx = ComponentContext()

    for file_path in graph._files:
        parent_dir = Path(file_path).parent.name
        file_name = Path(file_path).name
        component_key = f"{parent_dir}/{file_name}" if parent_dir != "." else file_name

        symbols = graph.get_file_symbols(file_path)
        if symbols:
            ctx.components[component_key] = symbols
            ctx.component_sizes[component_key] = len(symbols)

    return ctx


def query_class_details(class_name: str, graph: Optional[CodeGraph] = None) -> Dict[str, Any]:
    """
    Query detailed info about a specific class.

    Returns methods, hierarchy, callers, and usage.
    """
    if graph is None:
        graph = get_code_graph()

    result: Dict[str, Any] = {
        "name": class_name,
        "exists": graph.symbol_exists(class_name),
        "info": {},
        "methods": [],
        "hierarchy": {"parents": [], "children": []},
        "used_by": [],
    }

    if not result["exists"]:
        return result

    symbols = graph.get_symbol(class_name)
    if symbols:
        result["info"] = symbols[0]

    result["methods"] = graph.get_class_methods(class_name)
    result["hierarchy"] = graph.get_class_hierarchy(class_name)

    # Who calls methods of this class?
    for method in result["methods"]:
        method_name = method.get("name", "")
        callers = graph.get_callers(method_name)
        for caller in callers:
            if caller.get("file_path") != symbols[0].get("file_path"):
                result["used_by"].append(caller.get("name", ""))

    result["used_by"] = list(set(result["used_by"]))
    return result


def query_function_context(func_name: str, graph: Optional[CodeGraph] = None) -> Dict[str, Any]:
    """
    Query full context around a function for document generation.

    Returns the function's signature, what it calls, who calls it,
    and its containing file.
    """
    if graph is None:
        graph = get_code_graph()

    result: Dict[str, Any] = {
        "name": func_name,
        "exists": graph.symbol_exists(func_name),
        "info": {},
        "calls": [],
        "called_by": [],
    }

    if not result["exists"]:
        return result

    symbols = graph.get_symbol(func_name)
    if symbols:
        result["info"] = symbols[0]

    result["calls"] = graph.get_callees(func_name)
    result["called_by"] = graph.get_callers(func_name)
    return result


def verify_document_claims(
    claimed_symbols: List[str],
    graph: Optional[CodeGraph] = None,
) -> Dict[str, Any]:
    """
    Verify that all symbols mentioned in a document actually exist.

    This is the top-level anti-hallucination check. Call this with
    all symbol names extracted from generated document content.

    Returns:
        {
            "all_valid": bool,
            "verified": ["name1", "name2"],
            "hallucinated": ["fake_name"],
            "accuracy_pct": 95.0,
        }
    """
    if graph is None:
        graph = get_code_graph()

    verification = graph.verify_symbols(claimed_symbols)
    verified = [name for name, exists in verification.items() if exists]
    hallucinated = [name for name, exists in verification.items() if not exists]

    total = len(claimed_symbols)
    accuracy = (len(verified) / total * 100) if total > 0 else 100.0

    return {
        "all_valid": len(hallucinated) == 0,
        "verified": verified,
        "hallucinated": hallucinated,
        "accuracy_pct": round(accuracy, 1),
        "total_claims": total,
    }
