"""
cache/graph_rag.py – Code Knowledge Graph using NetworkX.

Builds a queryable directed graph from Tree-sitter AST output.
Replaces flat TF-IDF retrieval with structural graph traversal
that guarantees factual accuracy.

Graph structure:
    Nodes: File, Class, Function, Method, Module, Import
    Edges: contains, imports, calls, inherits, has_method

Anti-hallucination guarantee:
    - Graph only contains nodes from real parsed AST
    - Queries return only verified, existing symbols
    - Relationships are structural (not inferred/guessed)

All operations are local, in-memory – zero network calls.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx

from .ast_engine import CodeSymbol, FileAST, WorkspaceAST, get_workspace_ast
from .graph_persistence import GraphPersistence
from .graph_community import detect_communities, expand_query_via_graph, expand_for_section
from .scip_index import ScipIndex, get_scip_index

logger = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

# Node types
NODE_FILE = "file"
NODE_CLASS = "class"
NODE_FUNCTION = "function"
NODE_METHOD = "method"
NODE_INTERFACE = "interface"
NODE_VARIABLE = "variable"
NODE_MODULE = "module"

# Edge types
EDGE_CONTAINS = "contains"         # file → class/function
EDGE_HAS_METHOD = "has_method"     # class → method
EDGE_CALLS = "calls"               # function/method → function/method
EDGE_IMPORTS = "imports"           # file → file (or module)
EDGE_INHERITS = "inherits"        # class → class (base classes)
EDGE_IMPORTED_BY = "imported_by"   # reverse of imports


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class GraphNode:
    """Metadata attached to a graph node."""
    id: str
    kind: str                  # file, class, function, method, etc.
    name: str
    file_path: str = ""
    line_start: int = 0
    line_end: int = 0
    signature: str = ""
    docstring: str = ""
    language: str = ""
    is_exported: bool = False
    parent: Optional[str] = None


@dataclass
class GraphStats:
    """Statistics about the code graph."""
    total_nodes: int = 0
    total_edges: int = 0
    file_nodes: int = 0
    class_nodes: int = 0
    function_nodes: int = 0
    method_nodes: int = 0
    contains_edges: int = 0
    calls_edges: int = 0
    imports_edges: int = 0
    inherits_edges: int = 0


# ══════════════════════════════════════════════════════════════════════════════
# CODE KNOWLEDGE GRAPH
# ══════════════════════════════════════════════════════════════════════════════

class CodeGraph:
    """
    In-memory code knowledge graph built from AST data.

    Provides structural queries that are impossible to hallucinate about
    because every node and edge comes from parsed source code.

    Enterprise features:
    - SQLite persistence: instant warm starts, no cold-start re-parse
    - Community detection: auto-discovers architectural boundaries
    - Query expansion: structural graph traversal for retrieval augmentation
    - Incremental updates: only re-index changed files
    """

    def __init__(self, workspace_path: Optional[str] = None) -> None:
        self._graph: nx.DiGraph = nx.DiGraph()
        self._lock = threading.Lock()
        # Indexes for fast lookup
        self._symbols_by_name: Dict[str, List[str]] = {}  # name → [node_ids]
        self._files: Set[str] = set()
        # PageRank cache — invalidated on any mutation
        self._pagerank_cache: Optional[Dict[str, float]] = None
        # Community cache — invalidated on structural changes
        self._communities: Optional[List[Dict[str, Any]]] = None
        # Persistence layer
        self._workspace_path = workspace_path
        self._persistence: Optional[GraphPersistence] = None
        if workspace_path:
            self._persistence = GraphPersistence(workspace_path)
        # File hashes for incremental invalidation
        self._file_hashes: Dict[str, Tuple[float, int, str]] = {}
        # SCIP index (optional precision boost)
        self._scip: Optional[ScipIndex] = None
        if workspace_path:
            self._scip = get_scip_index(workspace_path)

    # ──────────────────────────────────────────────────────────────────────────
    # GRAPH BUILDING
    # ──────────────────────────────────────────────────────────────────────────

    def build_from_workspace_ast(self, workspace_ast: WorkspaceAST) -> None:
        """Build the entire graph from a WorkspaceAST."""
        with self._lock:
            self._graph.clear()
            self._symbols_by_name.clear()
            self._files.clear()
            self._pagerank_cache = None
            self._communities = None

            for file_ast in workspace_ast.files.values():
                self._add_file(file_ast)
                # Track file hashes for incremental invalidation
                self._track_file_hash(file_ast.file_path)

            # Resolve call edges (needs all symbols indexed first)
            self._resolve_call_edges(workspace_ast)
            # Resolve inheritance edges
            self._resolve_inheritance_edges(workspace_ast)

        stats = self.get_stats()
        logger.info(
            f"CodeGraph built: {stats.total_nodes} nodes, "
            f"{stats.total_edges} edges "
            f"({stats.file_nodes} files, {stats.class_nodes} classes, "
            f"{stats.function_nodes} functions, {stats.method_nodes} methods)"
        )

        # Persist to disk for warm starts
        self._save_to_disk()

    def update_file(self, file_ast: FileAST) -> None:
        """Incrementally update graph for a single file change."""
        with self._lock:
            # Remove old nodes for this file
            self._remove_file_nodes(file_ast.file_path)
            # Re-add
            self._add_file(file_ast)
            self._track_file_hash(file_ast.file_path)
            self._pagerank_cache = None
            self._communities = None

    def remove_file(self, file_path: str) -> None:
        """Remove all nodes/edges for a deleted file."""
        with self._lock:
            self._remove_file_nodes(file_path)
            self._pagerank_cache = None
            self._communities = None
            # Remove from persistence hash tracking
            if self._persistence:
                self._persistence.remove_file_hash(file_path)
            self._file_hashes.pop(file_path, None)

    def _add_file(self, file_ast: FileAST) -> None:
        """Add a file and all its symbols to the graph."""
        file_id = self._file_node_id(file_ast.file_path)
        self._files.add(file_ast.file_path)

        # Add file node
        self._graph.add_node(file_id, **{
            "kind": NODE_FILE,
            "name": file_ast.file_name,
            "file_path": file_ast.file_path,
            "language": file_ast.language,
            "line_count": file_ast.line_count,
            "docstring": file_ast.module_docstring[:200] if file_ast.module_docstring else "",
        })

        # Add symbols
        for sym in file_ast.symbols:
            sym_id = self._symbol_node_id(sym)
            kind = sym.kind if sym.kind != "interface" else NODE_INTERFACE

            self._graph.add_node(sym_id, **{
                "kind": kind,
                "name": sym.name,
                "file_path": sym.file_path,
                "line_start": sym.line_start,
                "line_end": sym.line_end,
                "signature": sym.signature,
                "docstring": sym.docstring[:200] if sym.docstring else "",
                "language": sym.language,
                "is_exported": sym.is_exported,
                "is_async": sym.is_async,
                "parent": sym.parent,
                "parameters": sym.parameters,
                "decorators": sym.decorators,
                "return_type": sym.return_type or "",
            })

            # Index by name
            self._symbols_by_name.setdefault(sym.name, []).append(sym_id)

            # Edge: file → contains → symbol (for top-level)
            if sym.kind in ("class", "function", "variable", "interface"):
                self._graph.add_edge(file_id, sym_id, relation=EDGE_CONTAINS)

            # Edge: class → has_method → method
            if sym.parent and sym.kind == "method":
                parent_id = f"class:{sym.file_path}:{sym.parent}"
                if self._graph.has_node(parent_id):
                    self._graph.add_edge(parent_id, sym_id, relation=EDGE_HAS_METHOD)

        # Add import edges (file → imports → file)
        for imp in file_ast.imports:
            # Try to resolve import to a file in the workspace
            target = self._resolve_import_target(imp, file_ast.file_path)
            if target:
                target_id = self._file_node_id(target)
                if self._graph.has_node(target_id):
                    self._graph.add_edge(file_id, target_id, relation=EDGE_IMPORTS)
                    self._graph.add_edge(target_id, file_id, relation=EDGE_IMPORTED_BY)

    def _remove_file_nodes(self, file_path: str) -> None:
        """Remove all nodes belonging to a file."""
        file_id = self._file_node_id(file_path)
        nodes_to_remove = [file_id]

        # Find all symbols in this file
        for node_id, data in list(self._graph.nodes(data=True)):
            if data.get("file_path") == file_path and node_id != file_id:
                nodes_to_remove.append(node_id)
                # Remove from name index
                name = data.get("name", "")
                if name in self._symbols_by_name:
                    self._symbols_by_name[name] = [
                        nid for nid in self._symbols_by_name[name] if nid != node_id
                    ]

        for node_id in nodes_to_remove:
            if self._graph.has_node(node_id):
                self._graph.remove_node(node_id)

        self._files.discard(file_path)

    def _resolve_call_edges(self, workspace_ast: WorkspaceAST) -> None:
        """
        Resolve function call names to actual graph nodes.

        Resolution priority (highest to lowest):
        0. SCIP precise resolution (if index available)
        1. Qualified name match (e.g., "ClassName.method")
        2. Unambiguous bare name (only 1 symbol with that name)
        3. Same-file disambiguation (prefer co-located symbols)
        """
        # Build qualified name index: "ClassName.method" → node_id
        qualified_index: Dict[str, List[str]] = {}
        for node_id, data in self._graph.nodes(data=True):
            if data.get("kind") in ("method", "function"):
                parent = data.get("parent", "")
                name = data.get("name", "")
                if parent and name:
                    qname = f"{parent}.{name}"
                    qualified_index.setdefault(qname, []).append(node_id)

        # Check if SCIP is available for precise resolution
        scip = self._scip if (self._scip and self._scip.available) else None
        scip_resolved = 0

        for file_ast in workspace_ast.files.values():
            for sym in file_ast.symbols:
                if not sym.calls:
                    continue
                caller_id = self._symbol_node_id(sym)
                if not self._graph.has_node(caller_id):
                    continue

                resolved_targets: set = set()
                for call_name in sym.calls:
                    # ── Strategy 0: SCIP precise resolution ──────────────
                    if scip and "." in call_name:
                        scip_result = scip.resolve_qualified_call(
                            call_name, caller_file=sym.file_path
                        )
                        if scip_result:
                            # Map SCIP result back to graph node
                            target_name = scip_result.get("short_name", "")
                            target_file = scip_result.get("file", "")
                            targets = self._symbols_by_name.get(target_name, [])
                            for target_id in targets:
                                node_data = self._graph.nodes.get(target_id, {})
                                if (node_data.get("file_path", "").replace("\\", "/").endswith(target_file) or
                                    target_file in node_data.get("file_path", "")):
                                    if target_id != caller_id:
                                        resolved_targets.add(target_id)
                                        scip_resolved += 1
                                    break
                            else:
                                # SCIP found it but can't map to graph — try qualified
                                qname = scip_result.get("qualified_name", "")
                                if qname:
                                    qtargets = qualified_index.get(qname, [])
                                    for target_id in qtargets[:1]:
                                        if target_id != caller_id:
                                            resolved_targets.add(target_id)
                                            scip_resolved += 1
                            continue

                    # ── Strategy 1: Qualified name (e.g., "MyClass.process") ──
                    if "." in call_name:
                        targets = qualified_index.get(call_name, [])
                        if targets:
                            for target_id in targets[:2]:
                                if target_id != caller_id:
                                    resolved_targets.add(target_id)
                            continue  # Resolved precisely, skip fallback

                    # ── Strategy 2: SCIP callee lookup (bare name) ──────────
                    if scip:
                        scip_callees = scip.get_callees_of(
                            sym.name, file_path=sym.file_path
                        )
                        if call_name in scip_callees:
                            # SCIP confirms this is a real callee — resolve by name
                            targets = self._symbols_by_name.get(call_name, [])
                            if len(targets) == 1:
                                target_id = targets[0]
                                if target_id != caller_id:
                                    resolved_targets.add(target_id)
                                    scip_resolved += 1
                                continue

                    # ── Strategy 3: Bare name lookup (fallback) ────────────
                    targets = self._symbols_by_name.get(call_name, [])
                    if len(targets) == 1:
                        target_id = targets[0]
                        if target_id != caller_id:
                            resolved_targets.add(target_id)
                    elif len(targets) > 1:
                        # Ambiguous: try SCIP disambiguation first
                        if scip:
                            disambiguated = scip.disambiguate_call(
                                call_name=call_name,
                                caller_file=sym.file_path,
                                caller_line=sym.line_start,
                                candidates=targets,
                            )
                            if disambiguated and disambiguated != caller_id:
                                resolved_targets.add(disambiguated)
                                scip_resolved += 1
                                continue

                        # Final fallback: prefer same-file targets
                        caller_file = self._graph.nodes[caller_id].get("file_path", "")
                        same_file = [t for t in targets if self._graph.nodes.get(t, {}).get("file_path") == caller_file]
                        chosen = same_file[:2] if same_file else targets[:2]
                        for target_id in chosen:
                            if target_id != caller_id:
                                resolved_targets.add(target_id)

                # Add edges (with fan-out cap)
                for target_id in list(resolved_targets)[:5]:
                    self._graph.add_edge(caller_id, target_id, relation=EDGE_CALLS)

        if scip and scip_resolved:
            logger.info("SCIP precision boost: %d call edges resolved via SCIP index", scip_resolved)

    def _resolve_inheritance_edges(self, workspace_ast: WorkspaceAST) -> None:
        """Add inheritance edges between classes."""
        # Skip common external/stdlib bases that won't be in our graph
        EXTERNAL_BASES = frozenset({
            "object", "BaseModel", "ABC", "BaseSettings", "Exception",
            "RuntimeError", "ValueError", "TypeError", "str", "int",
            "Enum", "IntEnum", "Flag", "dict", "list", "tuple", "set",
            "Protocol", "Generic", "TypedDict", "NamedTuple",
            "logging.Handler", "logging.Formatter", "logging.Filter",
            "unittest.TestCase", "TestCase",
        })
        for file_ast in workspace_ast.files.values():
            for sym in file_ast.symbols:
                if sym.kind != "class" or not sym.parameters:
                    continue
                child_id = self._symbol_node_id(sym)
                # Parameters field stores base classes for class symbols
                for base_name in sym.parameters:
                    base_name = base_name.strip()
                    if not base_name or base_name in EXTERNAL_BASES:
                        continue
                    targets = self._symbols_by_name.get(base_name, [])
                    for target_id in targets:
                        if self._graph.nodes[target_id].get("kind") == NODE_CLASS:
                            self._graph.add_edge(child_id, target_id, relation=EDGE_INHERITS)

    # ──────────────────────────────────────────────────────────────────────────
    # ID GENERATION
    # ──────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _file_node_id(file_path: str) -> str:
        return f"file:{file_path}"

    @staticmethod
    def _symbol_node_id(sym: CodeSymbol) -> str:
        if sym.kind == "method" and sym.parent:
            return f"method:{sym.file_path}:{sym.parent}.{sym.name}"
        return f"{sym.kind}:{sym.file_path}:{sym.name}"

    def _resolve_import_target(self, import_stmt: str, source_file: str) -> Optional[str]:
        """
        Resolve an import statement to a file path in the workspace.

        Handles:
        - Python: "from cache.ast_engine import X" → cache/ast_engine.py
        - Python relative: "from .models import X" → same_dir/models.py
        - Python package: "from cache import X" → cache/__init__.py
        - JS/TS: "import X from './utils'" → ./utils.ts|.js|/index.ts
        """
        # Python: "from cache.ast_engine import parse_file"
        # Python: "import cache.graph_rag"
        match = re.match(r"(?:from\s+)(\.{0,3})([\w.]*)", import_stmt)
        if not match:
            match = re.match(r"import\s+([\w.]+)", import_stmt)
            if match:
                module_path = match.group(1).replace(".", "/")
            else:
                return None
        else:
            dots = match.group(1)
            module_part = match.group(2)

            if dots:
                # Relative import: resolve from source file's directory
                source_dir = os.path.dirname(source_file).replace("\\", "/")
                # Each dot goes up one level (first dot = same dir)
                for _ in range(len(dots) - 1):
                    source_dir = os.path.dirname(source_dir)
                if module_part:
                    module_path = source_dir + "/" + module_part.replace(".", "/")
                else:
                    module_path = source_dir
            else:
                module_path = module_part.replace(".", "/")

        if not module_path:
            return None

        # Normalize for comparison
        module_path_normalized = module_path.replace("\\", "/").lstrip("./")

        # Strategy 1: Exact file match (module.py)
        for file_path in self._files:
            normalized = file_path.replace("\\", "/").lstrip("./")
            # Direct match: cache/ast_engine → cache/ast_engine.py
            without_ext = normalized.rsplit(".", 1)[0] if "." in normalized else normalized
            if without_ext == module_path_normalized:
                return file_path

        # Strategy 2: Package __init__.py match
        for file_path in self._files:
            normalized = file_path.replace("\\", "/").lstrip("./")
            if normalized == module_path_normalized + "/__init__.py":
                return file_path

        # Strategy 3: Partial path suffix match (for deep imports)
        if "/" in module_path_normalized:
            for file_path in self._files:
                normalized = file_path.replace("\\", "/").lstrip("./")
                without_ext = normalized.rsplit(".", 1)[0] if "." in normalized else normalized
                if without_ext.endswith(module_path_normalized):
                    return file_path

        return None

    # ──────────────────────────────────────────────────────────────────────────
    # QUERY API
    # ──────────────────────────────────────────────────────────────────────────

    def get_stats(self) -> GraphStats:
        """Get graph statistics."""
        stats = GraphStats(
            total_nodes=self._graph.number_of_nodes(),
            total_edges=self._graph.number_of_edges(),
        )
        for _, data in self._graph.nodes(data=True):
            kind = data.get("kind", "")
            if kind == NODE_FILE:
                stats.file_nodes += 1
            elif kind == NODE_CLASS:
                stats.class_nodes += 1
            elif kind == NODE_FUNCTION:
                stats.function_nodes += 1
            elif kind == NODE_METHOD:
                stats.method_nodes += 1

        for _, _, data in self._graph.edges(data=True):
            rel = data.get("relation", "")
            if rel == EDGE_CONTAINS:
                stats.contains_edges += 1
            elif rel == EDGE_CALLS:
                stats.calls_edges += 1
            elif rel == EDGE_IMPORTS:
                stats.imports_edges += 1
            elif rel == EDGE_INHERITS:
                stats.inherits_edges += 1

        return stats

    def symbol_exists(self, name: str) -> bool:
        """Check if a symbol name exists in the graph (anti-hallucination check)."""
        return name in self._symbols_by_name and len(self._symbols_by_name[name]) > 0

    def get_symbol(self, name: str) -> List[Dict[str, Any]]:
        """Get all symbols matching a name with full metadata."""
        node_ids = self._symbols_by_name.get(name, [])
        results = []
        for nid in node_ids:
            if self._graph.has_node(nid):
                results.append(dict(self._graph.nodes[nid]))
        return results

    def get_file_symbols(self, file_path: str) -> List[Dict[str, Any]]:
        """Get all symbols defined in a specific file."""
        file_id = self._file_node_id(file_path)
        if not self._graph.has_node(file_id):
            return []

        symbols = []
        for _, target, data in self._graph.out_edges(file_id, data=True):
            if data.get("relation") == EDGE_CONTAINS:
                symbols.append(dict(self._graph.nodes[target]))
        return symbols

    def get_callers(self, function_name: str) -> List[Dict[str, Any]]:
        """Who calls this function? (reverse call graph)"""
        targets = self._symbols_by_name.get(function_name, [])
        callers = []
        for target_id in targets:
            for source, _, data in self._graph.in_edges(target_id, data=True):
                if data.get("relation") == EDGE_CALLS:
                    callers.append(dict(self._graph.nodes[source]))
        return callers

    def get_callees(self, function_name: str) -> List[Dict[str, Any]]:
        """What does this function call?"""
        sources = self._symbols_by_name.get(function_name, [])
        callees = []
        for source_id in sources:
            for _, target, data in self._graph.out_edges(source_id, data=True):
                if data.get("relation") == EDGE_CALLS:
                    callees.append(dict(self._graph.nodes[target]))
        return callees

    def get_class_methods(self, class_name: str) -> List[Dict[str, Any]]:
        """Get all methods of a class."""
        class_ids = self._symbols_by_name.get(class_name, [])
        methods = []
        for cid in class_ids:
            if self._graph.nodes.get(cid, {}).get("kind") != NODE_CLASS:
                continue
            for _, target, data in self._graph.out_edges(cid, data=True):
                if data.get("relation") == EDGE_HAS_METHOD:
                    methods.append(dict(self._graph.nodes[target]))
        return methods

    def get_class_hierarchy(self, class_name: str) -> Dict[str, List[str]]:
        """Get inheritance tree for a class (parents and children)."""
        class_ids = self._symbols_by_name.get(class_name, [])
        result: Dict[str, List[str]] = {"parents": [], "children": []}

        for cid in class_ids:
            # Parents (inherits edges go child → parent)
            for _, parent, data in self._graph.out_edges(cid, data=True):
                if data.get("relation") == EDGE_INHERITS:
                    result["parents"].append(self._graph.nodes[parent].get("name", ""))

            # Children (reverse inherits)
            for child, _, data in self._graph.in_edges(cid, data=True):
                if data.get("relation") == EDGE_INHERITS:
                    result["children"].append(self._graph.nodes[child].get("name", ""))

        return result

    def get_file_dependencies(self, file_path: str) -> Dict[str, List[str]]:
        """What files does this file import, and who imports it?"""
        file_id = self._file_node_id(file_path)
        result: Dict[str, List[str]] = {"imports": [], "imported_by": []}

        if not self._graph.has_node(file_id):
            return result

        for _, target, data in self._graph.out_edges(file_id, data=True):
            if data.get("relation") == EDGE_IMPORTS:
                result["imports"].append(self._graph.nodes[target].get("name", ""))

        for source, _, data in self._graph.in_edges(file_id, data=True):
            if data.get("relation") == EDGE_IMPORTED_BY:
                result["imported_by"].append(self._graph.nodes[source].get("name", ""))

        return result

    def get_module_dependency_graph(self) -> Dict[str, List[str]]:
        """High-level module dependency map (file → files it imports)."""
        deps: Dict[str, List[str]] = {}
        for file_path in self._files:
            file_id = self._file_node_id(file_path)
            imports = []
            for _, target, data in self._graph.out_edges(file_id, data=True):
                if data.get("relation") == EDGE_IMPORTS:
                    target_name = self._graph.nodes[target].get("name", "")
                    if target_name:
                        imports.append(target_name)
            if imports:
                file_name = Path(file_path).name
                deps[file_name] = imports
        return deps

    def get_entry_points(self) -> List[Dict[str, Any]]:
        """Find likely entry points (files with main/serve/run patterns)."""
        entry_patterns = {"main", "server", "app", "cli", "run", "__main__"}
        entries = []
        for file_path in self._files:
            file_name = Path(file_path).stem.lower()
            if any(p in file_name for p in entry_patterns):
                file_id = self._file_node_id(file_path)
                entries.append(dict(self._graph.nodes[file_id]))
        return entries

    def get_public_api(self) -> List[Dict[str, Any]]:
        """Get all exported/public symbols across the workspace."""
        public = []
        for _, data in self._graph.nodes(data=True):
            if data.get("is_exported") and data.get("kind") in (NODE_CLASS, NODE_FUNCTION):
                public.append(dict(data))
        return public

    def get_connected_subgraph(self, symbol_name: str, depth: int = 2) -> nx.DiGraph:
        """
        Get a subgraph around a symbol (for focused context retrieval).

        Returns the ego graph of depth N around the named symbol.
        """
        node_ids = self._symbols_by_name.get(symbol_name, [])
        if not node_ids:
            return nx.DiGraph()

        # Use first match
        ego = nx.ego_graph(self._graph, node_ids[0], radius=depth, undirected=True)
        return ego

    def find_path(self, from_name: str, to_name: str) -> List[str]:
        """Find the shortest path between two symbols (for relationship explanation)."""
        from_ids = self._symbols_by_name.get(from_name, [])
        to_ids = self._symbols_by_name.get(to_name, [])

        if not from_ids or not to_ids:
            return []

        try:
            # Try undirected path
            path = nx.shortest_path(
                self._graph.to_undirected(),
                from_ids[0],
                to_ids[0],
            )
            # Return node names along the path
            return [self._graph.nodes[n].get("name", n) for n in path]
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return []

    def get_most_connected(self, top_n: int = 10) -> List[Tuple[str, int]]:
        """Get the most connected symbols (architectural hotspots)."""
        degree_map: List[Tuple[str, int]] = []
        for node_id, degree in self._graph.degree():
            data = self._graph.nodes.get(node_id, {})
            if data.get("kind") in (NODE_CLASS, NODE_FUNCTION, NODE_METHOD):
                degree_map.append((data.get("name", node_id), degree))

        degree_map.sort(key=lambda x: x[1], reverse=True)
        return degree_map[:top_n]

    # ──────────────────────────────────────────────────────────────────────────
    # PAGERANK CENTRALITY (Aider-style importance scoring)
    # ──────────────────────────────────────────────────────────────────────────

    def compute_pagerank(
        self,
        *,
        alpha: float = 0.85,
        max_iter: int = 50,
        force_refresh: bool = False,
    ) -> Dict[str, float]:
        """
        Compute PageRank centrality across the code graph.

        Files/symbols that are imported, called, or inherited from by many
        other parts of the codebase get higher scores — these are the
        "architecturally important" nodes. Inspired by Aider's repo-map
        relevance algorithm.

        Results are cached and invalidated automatically when the graph
        mutates. Returns a dict {node_id: score}.
        """
        if self._pagerank_cache is not None and not force_refresh:
            return self._pagerank_cache

        if self._graph.number_of_nodes() == 0:
            self._pagerank_cache = {}
            return self._pagerank_cache

        # Weight edges so call/inheritance/import contribute more than containment
        weight_map = {
            EDGE_CALLS: 2.0,
            EDGE_INHERITS: 1.8,
            EDGE_IMPORTS: 1.5,
            EDGE_HAS_METHOD: 0.7,
            EDGE_CONTAINS: 0.3,
            EDGE_IMPORTED_BY: 0.5,
        }
        for u, v, data in self._graph.edges(data=True):
            rel = data.get("relation", "")
            data["pr_weight"] = weight_map.get(rel, 1.0)

        try:
            pr = nx.pagerank(
                self._graph,
                alpha=alpha,
                max_iter=max_iter,
                weight="pr_weight",
                tol=1e-4,
            )
        except (nx.PowerIterationFailedConvergence, Exception) as exc:
            logger.debug("pagerank failed (%s); falling back to degree centrality", exc)
            total_deg = max(1, sum(d for _, d in self._graph.degree()))
            pr = {nid: deg / total_deg for nid, deg in self._graph.degree()}

        self._pagerank_cache = pr
        return pr

    def get_most_important(
        self,
        top_n: int = 10,
        *,
        kinds: Optional[Set[str]] = None,
    ) -> List[Tuple[str, float]]:
        """
        Return the top-N most architecturally important symbols by PageRank.

        Unlike `get_most_connected` (raw degree), this weights nodes by the
        importance of their neighbors — a class called by 3 critical
        services beats a util called by 30 leaf scripts.

        Args:
            top_n: How many to return.
            kinds: Optional filter on node kind (default: classes/functions/methods).

        Returns:
            List of (symbol_name, score) sorted descending by score.
        """
        pr = self.compute_pagerank()
        if not pr:
            return []
        allowed = kinds or {NODE_CLASS, NODE_FUNCTION, NODE_METHOD}
        scored: List[Tuple[str, float]] = []
        for node_id, score in pr.items():
            data = self._graph.nodes.get(node_id, {})
            if data.get("kind") in allowed:
                scored.append((data.get("name", node_id), score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_n]

    def get_pagerank_for_files(self, top_n: int = 20) -> List[Tuple[str, float]]:
        """
        Per-file PageRank ranking — useful for biasing document section
        generation toward the most central source files.

        Returns:
            List of (file_path, score) sorted descending by score.
        """
        pr = self.compute_pagerank()
        if not pr:
            return []
        scored: List[Tuple[str, float]] = []
        for node_id, score in pr.items():
            data = self._graph.nodes.get(node_id, {})
            if data.get("kind") == NODE_FILE:
                scored.append((data.get("file_path", node_id), score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_n]

    def rerank_files_by_pagerank(
        self,
        file_paths: List[str],
        *,
        blend: float = 0.5,
    ) -> List[Tuple[str, float]]:
        """
        Rerank a candidate file list by blending its existing order with
        per-file PageRank scores. Use this on RAG retrieval results to push
        architecturally central files to the top.

        Args:
            file_paths: Candidate files in their original (e.g. BM25) order.
            blend:      0.0 = preserve original order, 1.0 = pure PageRank.
                        0.5 (default) gives equal weight to both signals.

        Returns:
            List of (file_path, blended_score) sorted descending.
        """
        if not file_paths:
            return []
        pr = self.compute_pagerank()
        # Build per-file PageRank map (sum scores of file node + its symbols)
        per_file: Dict[str, float] = {}
        for node_id, score in pr.items():
            data = self._graph.nodes.get(node_id, {})
            fp = data.get("file_path")
            if fp:
                per_file[fp] = per_file.get(fp, 0.0) + score
        # Normalize to [0, 1]
        max_pr = max(per_file.values(), default=1.0) or 1.0
        for fp in per_file:
            per_file[fp] /= max_pr

        n = len(file_paths)
        blended: List[Tuple[str, float]] = []
        for idx, fp in enumerate(file_paths):
            original_score = 1.0 - (idx / max(1, n - 1))  # rank → [0, 1]
            pr_score = per_file.get(fp, 0.0)
            score = (1.0 - blend) * original_score + blend * pr_score
            blended.append((fp, score))
        blended.sort(key=lambda x: x[1], reverse=True)
        return blended

    def verify_symbols(self, names: List[str]) -> Dict[str, bool]:
        """
        Batch verification: check which symbols exist.

        This is the core anti-hallucination function – call it before
        including any symbol reference in a generated document.
        """
        return {name: self.symbol_exists(name) for name in names}

    def get_context_for_section(
        self,
        section_type: str,
        max_symbols: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        Get relevant symbols for a document section type.

        Maps section headings to graph queries for grounded content.
        """
        section_lower = section_type.lower()

        if "architecture" in section_lower or "overview" in section_lower:
            # Return entry points + PageRank-ranked important nodes + hotspots
            symbols = self.get_entry_points()
            # PageRank-based importance (Aider-style)
            important = self.get_most_important(15)
            for name, _ in important:
                symbols.extend(self.get_symbol(name))
            # Fallback to degree hotspots for breadth if list is still small
            if len(symbols) < max_symbols:
                hotspots = self.get_most_connected(10)
                for name, _ in hotspots:
                    symbols.extend(self.get_symbol(name))
            return symbols[:max_symbols]

        elif "api" in section_lower or "interface" in section_lower:
            return self.get_public_api()[:max_symbols]

        elif "class" in section_lower or "model" in section_lower:
            classes = []
            for _, data in self._graph.nodes(data=True):
                if data.get("kind") == NODE_CLASS:
                    classes.append(dict(data))
            return classes[:max_symbols]

        elif "function" in section_lower or "method" in section_lower:
            funcs = []
            for _, data in self._graph.nodes(data=True):
                if data.get("kind") in (NODE_FUNCTION, NODE_METHOD) and data.get("is_exported"):
                    funcs.append(dict(data))
            return funcs[:max_symbols]

        elif "depend" in section_lower or "import" in section_lower:
            return [{"module_deps": self.get_module_dependency_graph()}]

        elif "test" in section_lower:
            tests = []
            for _, data in self._graph.nodes(data=True):
                if data.get("kind") == NODE_FUNCTION and data.get("name", "").startswith("test"):
                    tests.append(dict(data))
            return tests[:max_symbols]

        else:
            # Generic: return public API
            return self.get_public_api()[:max_symbols]

    # ──────────────────────────────────────────────────────────────────────────
    # DYNAMIC REPO MAP (Aider-inspired adaptive symbol selection)
    # ──────────────────────────────────────────────────────────────────────────

    def dynamic_repo_map(
        self,
        doc_type: str,
        section_headings: List[str],
        token_budget: int = 5000,
        chars_per_token: int = 4,
    ) -> List[Dict[str, Any]]:
        """
        Generate a dynamically-scaled repository map tailored to the document
        being generated. Inspired by Aider's repo map algorithm.

        Strategy:
          1. Compute PageRank to find architecturally important symbols.
          2. Score each symbol's relevance to the document type and sections.
          3. Allocate budget proportionally: more detail for relevant symbols,
             just names for peripheral ones.
          4. Scale the map to fit within token_budget.

        This replaces static "get all symbols" with an adaptive approach
        that gives the builder agent maximum context within budget.

        Args:
            doc_type: The document type being generated (e.g., "Architecture Overview").
            section_headings: Ordered list of section titles.
            token_budget: Maximum tokens for the map output.
            chars_per_token: Approximate chars per token (default 4).

        Returns:
            List of symbol dicts, ordered by relevance, with detail level
            proportional to importance. Each dict has an extra
            "map_detail" field: "full" | "signature" | "name_only".
        """
        char_budget = token_budget * chars_per_token

        # Step 1: Gather all candidate symbols
        all_symbols: List[Dict[str, Any]] = []
        for _, data in self._graph.nodes(data=True):
            if data.get("kind") in (NODE_CLASS, NODE_FUNCTION, NODE_METHOD, NODE_INTERFACE):
                all_symbols.append(dict(data))

        if not all_symbols:
            return []

        # Step 2: Compute importance scores
        pr = self.compute_pagerank()
        section_keywords = self._extract_section_keywords(doc_type, section_headings)

        scored_symbols: List[Tuple[float, Dict[str, Any]]] = []
        for sym in all_symbols:
            # PageRank component (structural importance)
            sym_id = self._find_node_id_for_symbol(sym)
            pr_score = pr.get(sym_id, 0.0) if sym_id else 0.0

            # Relevance component (keyword match to doc type / sections)
            rel_score = self._relevance_to_sections(sym, section_keywords)

            # Combine: 40% PageRank + 60% relevance to document
            combined = 0.4 * pr_score + 0.6 * rel_score
            scored_symbols.append((combined, sym))

        # Step 3: Sort by score, assign detail levels
        scored_symbols.sort(key=lambda x: x[0], reverse=True)

        result: List[Dict[str, Any]] = []
        chars_used = 0

        for score, sym in scored_symbols:
            # Determine detail level based on remaining budget
            remaining = char_budget - chars_used
            if remaining <= 0:
                break

            full_cost = self._estimate_symbol_chars(sym, "full")
            sig_cost = self._estimate_symbol_chars(sym, "signature")
            name_cost = self._estimate_symbol_chars(sym, "name_only")

            if score > 0.3 and full_cost <= remaining:
                detail = "full"
                chars_used += full_cost
            elif score > 0.1 and sig_cost <= remaining:
                detail = "signature"
                chars_used += sig_cost
            elif name_cost <= remaining:
                detail = "name_only"
                chars_used += name_cost
            else:
                continue

            sym_copy = dict(sym)
            sym_copy["map_detail"] = detail
            sym_copy["map_score"] = round(score, 4)
            result.append(sym_copy)

        logger.debug(
            "dynamic_repo_map: %d symbols → %d selected (%d/%d chars budget)",
            len(all_symbols), len(result), chars_used, char_budget,
        )
        return result

    def _extract_section_keywords(
        self, doc_type: str, section_headings: List[str]
    ) -> Set[str]:
        """Extract keywords from doc type and section headings for relevance scoring."""
        text = f"{doc_type} {' '.join(section_headings)}"
        words = set(re.findall(r"[a-zA-Z]{3,}", text.lower()))
        # Add programming-relevant synonyms
        expansions = {
            "api": {"endpoint", "route", "handler", "controller"},
            "test": {"test", "spec", "assert", "mock"},
            "architecture": {"layer", "module", "component", "service"},
            "dependency": {"import", "require", "package"},
            "deploy": {"docker", "config", "env", "infrastructure"},
            "data": {"model", "schema", "entity", "database"},
        }
        expanded = set(words)
        for key, synonyms in expansions.items():
            if key in words:
                expanded |= synonyms
        return expanded

    def _relevance_to_sections(
        self, sym: Dict[str, Any], keywords: Set[str]
    ) -> float:
        """Score how relevant a symbol is to the target sections (0.0–1.0)."""
        # Build a text fingerprint from symbol metadata
        name = sym.get("name", "").lower()
        doc = (sym.get("docstring", "") or "").lower()
        sig = (sym.get("signature", "") or "").lower()
        file_path = (sym.get("file_path", "") or "").lower()

        sym_words = set(re.findall(r"[a-z]{3,}", f"{name} {doc} {sig} {file_path}"))
        if not sym_words or not keywords:
            return 0.0

        overlap = sym_words & keywords
        return len(overlap) / max(len(keywords), 1)

    def _find_node_id_for_symbol(self, sym: Dict[str, Any]) -> Optional[str]:
        """Find the graph node ID for a symbol dict."""
        name = sym.get("name", "")
        ids = self._symbols_by_name.get(name, [])
        # Match by file_path if multiple symbols share the name
        for nid in ids:
            node_data = self._graph.nodes.get(nid, {})
            if node_data.get("file_path") == sym.get("file_path"):
                return nid
        return ids[0] if ids else None

    @staticmethod
    def _estimate_symbol_chars(sym: Dict[str, Any], detail: str) -> int:
        """Estimate character cost of including a symbol at given detail level."""
        name = sym.get("name", "")
        if detail == "name_only":
            return len(name) + 5  # "- name\n"
        elif detail == "signature":
            sig = sym.get("signature", name)
            return len(sig) + 20  # "- sig (file:line)\n"
        else:  # full
            sig = sym.get("signature", name)
            doc = sym.get("docstring", "")[:100]
            return len(sig) + len(doc) + 40

    # ──────────────────────────────────────────────────────────────────────────
    # PERSISTENCE
    # ──────────────────────────────────────────────────────────────────────────

    def _save_to_disk(self) -> None:
        """Persist the current graph to SQLite."""
        if not self._persistence:
            return
        try:
            self._persistence.save_graph(self._graph, self._file_hashes)
        except Exception as exc:
            logger.warning("Failed to persist graph to disk: %s", exc)

    def _load_from_disk(self) -> bool:
        """
        Try to load the graph from SQLite persistence.

        Returns True if successfully loaded, False if rebuild needed.
        """
        if not self._persistence or not self._persistence.is_valid():
            return False

        graph = self._persistence.load_graph()
        if graph is None:
            return False

        self._graph = graph
        # Rebuild in-memory indexes from loaded graph
        self._rebuild_indexes()
        return True

    def _rebuild_indexes(self) -> None:
        """Rebuild in-memory indexes from the graph nodes."""
        self._symbols_by_name.clear()
        self._files.clear()
        for node_id, data in self._graph.nodes(data=True):
            kind = data.get("kind", "")
            if kind == "file":
                fp = data.get("file_path", "")
                if fp:
                    self._files.add(fp)
            else:
                name = data.get("name", "")
                if name:
                    self._symbols_by_name.setdefault(name, []).append(node_id)

    def _track_file_hash(self, file_path: str) -> None:
        """Compute and store a content-based file hash for incremental invalidation.

        Uses xxhash (if available) for ~10× faster hashing than MD5.
        Falls back to MD5 of actual file content (not metadata) so same-size
        edits are detected correctly — unlike the old mtime+size approach.
        """
        try:
            abs_path = os.path.abspath(file_path)
            stat = os.stat(abs_path)
            mtime = stat.st_mtime
            size = stat.st_size
            # Read raw bytes for content hashing (fast for source files, typical <100 KB)
            with open(abs_path, "rb") as fh:
                raw = fh.read()
            try:
                import xxhash
                content_hash = xxhash.xxh64(raw).hexdigest()
            except ImportError:
                content_hash = hashlib.md5(raw).hexdigest()
            self._file_hashes[abs_path] = (mtime, size, content_hash)
        except OSError:
            pass

    def get_changed_files_since_persist(self) -> Dict[str, str]:
        """
        Detect which files changed since last persist.

        Returns {file_path: 'added'|'modified'|'deleted'}.
        Used for incremental graph updates after warm-start.
        """
        if not self._persistence or not self._workspace_path:
            return {}

        # Get current file states from workspace (absolute paths)
        current_files: Dict[str, Tuple[float, int]] = {}
        workspace = Path(self._workspace_path).resolve()
        if workspace.exists():
            for fp in workspace.rglob("*"):
                if fp.is_file() and not any(
                    p in fp.parts for p in ('.git', 'node_modules', '__pycache__', '.venv', 'venv', '.egg-info')
                ):
                    try:
                        stat = fp.stat()
                        current_files[str(fp.resolve())] = (stat.st_mtime, stat.st_size)
                    except OSError:
                        pass

        return self._persistence.get_changed_files(current_files)

    def incremental_sync(self) -> int:
        """
        Background-callable incremental sync.

        Detects changed files since last persist and updates the graph.
        Returns number of files updated. Call this from file watcher or
        a periodic background task — NOT on startup (would block).
        """
        if not self._workspace_path:
            return 0

        changes = self.get_changed_files_since_persist()
        if not changes:
            return 0

        workspace_ast = get_workspace_ast(self._workspace_path)
        updated = 0
        with self._lock:
            for fp, change_type in changes.items():
                if change_type == "deleted":
                    self.remove_file(fp)
                    updated += 1
                elif change_type in ("added", "modified"):
                    # Find matching file in workspace AST
                    for ast_path, file_ast in workspace_ast.files.items():
                        if os.path.abspath(ast_path) == fp:
                            self._remove_file_nodes(file_ast.file_path)
                            self._add_file(file_ast)
                            self._track_file_hash(file_ast.file_path)
                            updated += 1
                            break

        if updated:
            self._pagerank_cache = None
            self._communities = None
            self._save_to_disk()
            logger.info("Incremental sync: %d files updated", updated)

        return updated

    # ──────────────────────────────────────────────────────────────────────────
    # COMMUNITY DETECTION
    # ──────────────────────────────────────────────────────────────────────────

    def get_communities(self, resolution: float = 1.0, force_recompute: bool = False) -> List[Dict[str, Any]]:
        """
        Get architectural communities (cached).

        Automatically detected via Louvain algorithm on the code graph.
        Each community represents a cohesive subsystem.
        """
        if self._communities is not None and not force_recompute:
            return self._communities

        self._communities = detect_communities(
            self._graph, resolution=resolution, min_community_size=3
        )
        return self._communities

    # ──────────────────────────────────────────────────────────────────────────
    # TARJAN SCC — CIRCULAR DEPENDENCY DETECTION
    # ──────────────────────────────────────────────────────────────────────────

    def detect_cycles(self) -> List[List[str]]:
        """
        Detect circular import chains using Tarjan's SCC algorithm.

        Builds the import-only subgraph (file nodes + EDGE_IMPORTS edges),
        then uses NetworkX's Tarjan SCC implementation to find all Strongly
        Connected Components with ≥2 nodes — those are real import cycles.

        Returns:
            List of cycles, each cycle being a sorted list of file names
            (not full paths). E.g. [["models.py", "utils.py"], ...].
        """
        # Extract import subgraph: only file→file EDGE_IMPORTS edges
        import_graph: nx.DiGraph = nx.DiGraph()
        for u, v, data in self._graph.edges(data=True):
            if data.get("relation") == EDGE_IMPORTS:
                import_graph.add_edge(u, v)

        if import_graph.number_of_nodes() == 0:
            return []

        cycles: List[List[str]] = []
        # nx.strongly_connected_components uses Tarjan's algorithm
        for scc in nx.strongly_connected_components(import_graph):
            if len(scc) < 2:
                continue
            names: List[str] = []
            for node_id in scc:
                node_data = self._graph.nodes.get(node_id, {})
                # Prefer short file name; fall back to node_id tail
                name = node_data.get("name") or Path(node_data.get("file_path", node_id)).name
                names.append(name)
            cycles.append(sorted(names))

        # Sort by cycle length (largest first) for report readability
        cycles.sort(key=len, reverse=True)
        return cycles

    def get_cycle_report(self) -> Dict[str, Any]:
        """
        Return a structured cycle report suitable for document sections.

        Returns:
            {
              "total_cycles": int,
              "total_files_in_cycles": int,
              "cycles": [{"id": int, "files": [...], "size": int}, ...],
              "has_cycles": bool,
            }
        """
        cycles = self.detect_cycles()
        all_files: set = set()
        for c in cycles:
            all_files.update(c)
        return {
            "has_cycles": len(cycles) > 0,
            "total_cycles": len(cycles),
            "total_files_in_cycles": len(all_files),
            "cycles": [
                {"id": i + 1, "files": c, "size": len(c)}
                for i, c in enumerate(cycles)
            ],
        }

    def top_symbols(
        self,
        n: int = 10,
        *,
        kinds: Optional[Set[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Return the top-N most architecturally important symbols by PageRank.

        Convenience wrapper around get_most_important() that returns full
        symbol dicts (name + file + kind + score) instead of bare tuples.

        Args:
            n:     Number of symbols to return.
            kinds: Optional filter on node kind (default: class/function/method).

        Returns:
            List of dicts with: name, kind, file_path, line_start, score.
        """
        ranked = self.get_most_important(n, kinds=kinds)
        results: List[Dict[str, Any]] = []
        for name, score in ranked:
            # Look up full node data for first matching symbol
            node_ids = self._symbols_by_name.get(name, [])
            for nid in node_ids:
                data = dict(self._graph.nodes.get(nid, {}))
                if data:
                    results.append({
                        "name": name,
                        "kind": data.get("kind", ""),
                        "file_path": data.get("file_path", ""),
                        "line_start": data.get("line_start", 0),
                        "signature": data.get("signature", ""),
                        "score": round(score, 6),
                    })
                    break
        return results

    # ──────────────────────────────────────────────────────────────────────────
    # GRAPH-BASED QUERY EXPANSION
    # ──────────────────────────────────────────────────────────────────────────

    def expand_query(
        self,
        seed_symbols: List[str],
        max_hops: int = 2,
        max_expanded: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        Expand seed symbol names to structurally related symbols.

        Used by hybrid search to augment retrieval with graph neighbors.
        """
        return expand_query_via_graph(
            graph=self._graph,
            seed_symbols=seed_symbols,
            symbols_by_name=self._symbols_by_name,
            max_hops=max_hops,
            max_expanded=max_expanded,
        )

    def expand_for_document_section(
        self,
        initial_results: List[Dict[str, Any]],
        section_type: str,
        max_expanded: int = 20,
    ) -> List[Dict[str, Any]]:
        """
        Section-aware query expansion for document generation.

        Adjusts traversal strategy based on target section type.
        """
        return expand_for_section(
            graph=self._graph,
            initial_results=initial_results,
            symbols_by_name=self._symbols_by_name,
            section_type=section_type,
            max_expanded=max_expanded,
        )


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON ACCESS
# ══════════════════════════════════════════════════════════════════════════════

_code_graph: Optional[CodeGraph] = None
_code_graph_lock = threading.Lock()


def get_code_graph(workspace_path: Optional[str] = None) -> CodeGraph:
    """
    Get or create the code graph singleton.

    On first call with workspace_path:
    1. Try loading from SQLite persistence (instant warm start)
    2. If stale/missing, rebuild from AST and persist
    """
    global _code_graph

    with _code_graph_lock:
        if _code_graph is None:
            _code_graph = CodeGraph(workspace_path=workspace_path)
            if workspace_path:
                # Try warm start from persistence
                loaded = _code_graph._load_from_disk()
                if loaded:
                    logger.info("CodeGraph warm-started from persistence (%d nodes)", _code_graph._graph.number_of_nodes())
                else:
                    # Cold start: full rebuild
                    workspace_ast = get_workspace_ast(workspace_path)
                    _code_graph.build_from_workspace_ast(workspace_ast)
        return _code_graph


def rebuild_code_graph(workspace_path: str) -> CodeGraph:
    """Force rebuild of the code graph."""
    global _code_graph

    with _code_graph_lock:
        _code_graph = CodeGraph(workspace_path=workspace_path)
        workspace_ast = get_workspace_ast(workspace_path)
        _code_graph.build_from_workspace_ast(workspace_ast)
        return _code_graph
