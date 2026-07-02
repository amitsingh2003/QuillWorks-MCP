"""
cache/diagram_builder.py – Auto-generate Mermaid diagrams from hybrid search graph.

Uses the CodeGraph data (class hierarchies, call edges, module dependencies,
PageRank centrality) to produce Mermaid diagram code that can be embedded
into Word sections or PPT slides.

Diagram types generated:
  - Architecture flowchart (module-level dependencies, layered)
  - Class diagram (inheritance + key methods)
  - Sequence diagram (call flow for entry points)
  - Component relationships (top-connected modules)

This replaces the old static PNG approach with editable native Mermaid
diagrams that render as PowerPoint shapes or Word inline figures.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class GeneratedDiagram:
    """A Mermaid diagram generated from code analysis."""
    kind: str           # "flowchart", "classDiagram", "sequenceDiagram", etc.
    code: str           # Raw Mermaid source
    caption: str = ""   # Figure caption
    category: str = ""  # "architecture", "data_models", "api_surface", etc.
    width_inches: float = 6.5  # Suggested width for Word


# ══════════════════════════════════════════════════════════════════════════════
# CONTENT-AWARE SIZING
# ══════════════════════════════════════════════════════════════════════════════

def _fit_width(node_count: int, *, direction: str = "TD", kind: str = "flowchart") -> float:
    """
    Scale the embedded width to the node count so sparse diagrams don't get
    blown up and dense ones don't get cramped.

    A fixed width (the old behaviour) means a 3-node graph is stretched to
    6.5in — Mermaid's small SVG scales up and the boxes/text balloon. We size
    to content instead:

      • LR flowcharts & sequence diagrams grow *horizontally* with node count,
        so width tracks the count directly.
      • TD / classDiagram grow *vertically* (height); their width is bound by
        how many boxes sit side-by-side, so it saturates quickly.

    Both are clamped so nothing exceeds the printable column width.
    """
    n = max(1, node_count)
    if direction == "LR" or kind == "sequenceDiagram":
        return round(max(2.8, min(6.5, 1.6 + 0.55 * n)), 2)
    return round(max(3.0, min(6.0, 2.4 + 0.55 * n)), 2)


# ══════════════════════════════════════════════════════════════════════════════
# MAIN API
# ══════════════════════════════════════════════════════════════════════════════

def generate_diagrams_from_graph(
    graph: Any,
    *,
    diagram_prefs: List[str] = None,
    max_diagrams: int = 4,
) -> List[GeneratedDiagram]:
    """
    Auto-generate Mermaid diagrams directly from a CodeGraph instance.

    Preferred over generate_diagrams_from_hybrid when the graph is already
    built (e.g. during report generation after a workspace scan).  No hybrid
    search engine or extra indexing step required.

    Always adds a cycle diagram first when circular imports are detected,
    then fills remaining budget with architecture/class/sequence/call diagrams.

    Args:
        graph:          A CodeGraph instance (from cache.graph_rag).
        diagram_prefs:  List of preference strings — same tokens as
                        generate_diagrams_from_hybrid.
        max_diagrams:   Maximum total diagrams returned.

    Returns:
        List of GeneratedDiagram objects ready to embed in Word/PPT.
    """
    if diagram_prefs is None:
        diagram_prefs = ["auto"]

    prefs = [p.lower().strip() for p in diagram_prefs]
    if "none" in prefs:
        return []

    diagrams: List[GeneratedDiagram] = []

    # ── Cycle diagram (always included when cycles exist) ─────────────────────
    try:
        cycle_d = _build_cycle_diagram(graph)
        if cycle_d:
            diagrams.append(cycle_d)
    except Exception as exc:
        logger.info("Cycle diagram skipped: %s", exc)

    # ── Select remaining targets ───────────────────────────────────────────────
    remaining = max_diagrams - len(diagrams)
    if remaining <= 0:
        return [d for d in diagrams if _diagram_is_renderable(d)]

    if "all" in prefs:
        targets = ["architecture", "class", "call_hierarchy", "component"]
    elif "auto" in prefs:
        stats = graph.get_stats()
        logger.info(
            "Diagram gen auto stats: file_nodes=%s class_nodes=%s calls_edges=%s imports_edges=%s total_nodes=%s",
            getattr(stats, "file_nodes", "?"), getattr(stats, "class_nodes", "?"),
            getattr(stats, "calls_edges", "?"), getattr(stats, "imports_edges", "?"),
            getattr(stats, "total_nodes", "?"),
        )
        targets = []
        if stats.file_nodes >= 3:
            targets.append("architecture")
        if stats.class_nodes >= 2:
            targets.append("class")
        if stats.calls_edges >= 5:
            targets.append("call_hierarchy")
        if stats.imports_edges >= 5 and "architecture" not in targets:
            targets.append("component")
    else:
        pref_map = {
            "architecture": "architecture",
            "system architecture": "architecture",
            "pipeline": "call_hierarchy",
            "pipeline flow": "call_hierarchy",
            "component": "component",
            "component relationships": "component",
            "class": "class",
            "data models": "class",
            "call hierarchy": "call_hierarchy",
        }
        targets = []
        for p in prefs:
            mapped = pref_map.get(p)
            if mapped and mapped not in targets:
                targets.append(mapped)

    for target in targets[:remaining]:
        try:
            d: Optional[GeneratedDiagram] = None
            if target == "architecture":
                d = _build_architecture_diagram(graph)
            elif target == "class":
                d = _build_class_diagram(graph)
            elif target == "call_hierarchy":
                d = _build_call_hierarchy_diagram(graph)
            elif target == "component":
                d = _build_component_diagram(graph)
            if d and d.code.strip():
                diagrams.append(d)
                logger.info("Diagram gen: added %s diagram", target)
            else:
                logger.info("Diagram gen: %s returned None or empty", target)
        except Exception as exc:
            logger.info("Failed to generate %s diagram: %s", target, exc, exc_info=True)

    # Guardrail: validate every diagram against the SAME parser the renderer uses.
    # If a diagram won't parse, the renderer can't draw it (blank/garbled output),
    # so drop it rather than embed something broken. Deterministic — no LLM loop.
    diagrams = [d for d in diagrams if _diagram_is_renderable(d)]
    return diagrams[:max_diagrams]


def generate_diagrams_from_hybrid(
    workspace_path: str,
    *,
    diagram_prefs: List[str] = None,
    max_diagrams: int = 4,
) -> List[GeneratedDiagram]:
    """
    Auto-generate Mermaid diagrams using the hybrid search engine's graph.

    Args:
        workspace_path: Path to the indexed workspace.
        diagram_prefs: User preferences ("auto", "architecture", "pipeline",
                       "component", "all", "none").
        max_diagrams: Maximum number of diagrams to generate.

    Returns:
        List of GeneratedDiagram objects ready to embed.
    """
    if diagram_prefs is None:
        diagram_prefs = ["auto"]

    # Normalize
    prefs = [p.lower().strip() for p in diagram_prefs]

    if "none" in prefs:
        return []

    try:
        from cache.hybrid_search import get_hybrid_engine
        engine = get_hybrid_engine(workspace_path)

        logger.info(
            "Diagram gen: engine.is_indexed=%s, _graph=%s",
            engine.is_indexed, type(engine._graph).__name__ if engine._graph else None,
        )
        if not engine.is_indexed or not engine._graph:
            logger.info("No graph available for diagram generation — trying cold rebuild")
            # Try forcing graph rebuild since engine may be indexed but graph not yet loaded
            try:
                engine._rebuild_graph()
                logger.info("Diagram gen: graph after rebuild = %s", type(engine._graph).__name__ if engine._graph else None)
            except Exception as _rb_exc:
                logger.info("Graph rebuild failed: %s", _rb_exc)
            if not engine._graph:
                return []
    except Exception as exc:
        logger.info("Cannot access hybrid engine for diagrams: %s", exc)
        return []

    graph = engine._graph
    # Delegate to generate_diagrams_from_graph which includes cycle detection
    result = generate_diagrams_from_graph(
        graph,
        diagram_prefs=diagram_prefs,
        max_diagrams=max_diagrams,
    )
    logger.info("Diagram gen: produced %d diagrams from graph", len(result))
    return result


# ══════════════════════════════════════════════════════════════════════════════
# ARCHITECTURE DIAGRAM (Module dependency flowchart)
# ══════════════════════════════════════════════════════════════════════════════

def _build_architecture_diagram(graph) -> Optional[GeneratedDiagram]:
    """
    Generate a flowchart showing module-level dependencies.
    Uses PageRank to select the most architecturally important modules.
    """
    dep_graph = graph.get_module_dependency_graph()
    if not dep_graph or len(dep_graph) < 2:
        return None

    # Use PageRank to find the most important modules
    try:
        pr = graph.compute_pagerank()
        # Get file-level PageRank scores
        file_scores: Dict[str, float] = {}
        for node_id, score in pr.items():
            node_data = graph._graph.nodes.get(node_id, {})
            if node_data.get("kind") == "file":
                name = node_data.get("name", "")
                if name:
                    file_scores[name] = score

        # Sort by importance, take top N. Capped at 8 (not 12) so the rendered
        # flowchart stays legible when fit to the page — more nodes = smaller text.
        top_modules = sorted(file_scores.items(), key=lambda x: -x[1])[:8]
        important_names = {m[0] for m in top_modules}
    except Exception:
        # Fallback: just use modules with most connections
        important_names = set(list(dep_graph.keys())[:8])

    # Build flowchart. Compute the edges FIRST, then declare ONLY the nodes that
    # participate in at least one edge. Declaring orphan nodes (modules whose
    # dependencies fall outside the top-N set) makes Mermaid scatter them across
    # the canvas with no arrows — the "missing arrows / random spacing /
    # misaligned boxes" the diagrams previously showed.
    node_ids: Dict[str, str] = {}
    node_counter = 0

    def _get_id(name: str) -> str:
        nonlocal node_counter
        if name not in node_ids:
            node_ids[name] = f"M{node_counter}"
            node_counter += 1
        return node_ids[name]

    edge_pairs: List[Tuple[str, str]] = []
    seen_pairs: Set[Tuple[str, str]] = set()
    connected: Set[str] = set()
    for source, targets in dep_graph.items():
        if source not in important_names:
            continue
        for target in targets:
            if target not in important_names or target == source:
                continue
            pair = (source, target)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            edge_pairs.append(pair)
            connected.add(source)
            connected.add(target)

    if len(edge_pairs) < 2:
        return None

    lines = ["flowchart TD"]
    for name in sorted(connected):
        nid = _get_id(name)
        clean_name = _sanitize_label(name.replace(".py", ""))
        lines.append(f"    {nid}[{clean_name}]")
    for source, target in edge_pairs:
        lines.append(f"    {_get_id(source)} --> {_get_id(target)}")

    return GeneratedDiagram(
        kind="flowchart",
        code="\n".join(lines),
        caption="System Architecture — Module Dependencies",
        category="architecture",
        width_inches=_fit_width(len(connected), direction="TD"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# CLASS DIAGRAM (Inheritance + key methods)
# ══════════════════════════════════════════════════════════════════════════════

def _build_class_diagram(graph) -> Optional[GeneratedDiagram]:
    """
    Generate a classDiagram showing inheritance and key methods.
    Focuses on the most connected/important classes.
    """
    stats = graph.get_stats()
    if stats.class_nodes < 2:
        return None

    # Get all class nodes
    classes: List[Dict[str, Any]] = []
    for node_id, data in graph._graph.nodes(data=True):
        if data.get("kind") == "class":
            classes.append({"id": node_id, **data})

    if len(classes) < 2:
        return None

    # Sort by connectivity (most connected first)
    class_connectivity = []
    for cls in classes:
        degree = graph._graph.degree(cls["id"])
        class_connectivity.append((cls, degree))
    class_connectivity.sort(key=lambda x: -x[1])

    # Take top N classes, deduped by name (the same class name can appear in
    # multiple modules — without dedup we'd emit duplicate `class X {}` blocks
    # that Mermaid renders as garbled/overlapping boxes).
    _seen_cls: Set[str] = set()
    top_classes = []
    for c, _deg in class_connectivity:
        nm = c.get("name", "")
        if not nm or nm in _seen_cls:
            continue
        _seen_cls.add(nm)
        top_classes.append(c)
        # Cap at 6 classes (not 10): a classDiagram is the densest layout, and
        # too many boxes force Mermaid to shrink everything to unreadable text.
        if len(top_classes) >= 6:
            break
    class_names = {c["name"] for c in top_classes}

    lines = ["classDiagram"]

    # Add each class with its key methods
    for cls in top_classes:
        name = _sanitize_mermaid_id(cls["name"])
        lines.append(f"    class {name} {{")

        # Get methods — show the top 3 public ones (not 5) to keep each class
        # box compact and the overall diagram legible at page size.
        methods = graph.get_class_methods(cls["name"])
        public_methods = [m for m in methods if not m.get("name", "").startswith("_")][:3]

        for method in public_methods:
            sig = method.get("signature", method.get("name", ""))
            # Simplify signature for display
            method_name = method.get("name", "")
            return_type = method.get("return_type", "")
            if return_type:
                lines.append(f"        +{method_name}() {return_type}")
            else:
                lines.append(f"        +{method_name}()")

        lines.append("    }")

    # Add inheritance relationships
    for cls in top_classes:
        hierarchy = graph.get_class_hierarchy(cls["name"])
        child_name = _sanitize_mermaid_id(cls["name"])

        for parent in hierarchy.get("parents", []):
            if parent in class_names:
                parent_name = _sanitize_mermaid_id(parent)
                lines.append(f"    {parent_name} <|-- {child_name}")

    return GeneratedDiagram(
        kind="classDiagram",
        code="\n".join(lines),
        caption="Class Hierarchy & Key Methods",
        category="data_models",
        width_inches=_fit_width(len(top_classes), kind="classDiagram"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# SEQUENCE DIAGRAM (Call flow from entry points)
# ══════════════════════════════════════════════════════════════════════════════

def _build_sequence_diagram(graph, engine) -> Optional[GeneratedDiagram]:
    """
    Generate a sequenceDiagram showing the main request flow.
    Traces from entry points through key call chains.
    """
    # Find entry points
    entries = graph.get_entry_points()
    if not entries:
        return None

    # Pick the most important entry file
    entry = entries[0]
    entry_path = entry.get("file_path", "")

    # Get the main symbols in this file
    symbols = graph.get_file_symbols(entry_path)
    functions = [s for s in symbols if s.get("kind") in ("function", "method")]

    if not functions:
        return None

    # Find the "main" function or the first public one
    main_fn = None
    for fn in functions:
        name = fn.get("name", "")
        if name in ("main", "serve", "run", "start", "app"):
            main_fn = fn
            break
    if not main_fn:
        # Pick the first public function
        main_fn = next((f for f in functions if not f.get("name", "").startswith("_")), functions[0])

    # Trace call chain from main
    lines = ["sequenceDiagram"]
    participants: List[str] = []
    seen_calls: Set[Tuple[str, str]] = set()

    def _trace_calls(fn_name: str, caller_label: str, depth: int = 0):
        if depth > 3:
            return
        callees = graph.get_callees(fn_name)
        for callee in callees[:3]:  # ≤3 callees/level keeps the sequence readable
            callee_name = callee.get("name", "")
            if not callee_name or callee_name.startswith("_"):
                continue
            callee_file = Path(callee.get("file_path", "")).stem

            # Create participant label (module.function)
            callee_label = f"{callee_file}" if callee_file else callee_name

            # Avoid duplicate edges
            edge_key = (caller_label, callee_name)
            if edge_key in seen_calls:
                continue
            seen_calls.add(edge_key)

            # Add participant
            if callee_label not in participants:
                participants.append(callee_label)

            caller_safe = _sanitize_mermaid_id(caller_label)
            callee_safe = _sanitize_mermaid_id(callee_label)
            lines.append(f"    {caller_safe}->>+{callee_safe}: {callee_name}()")

            # Recurse
            _trace_calls(callee_name, callee_label, depth + 1)

            lines.append(f"    {callee_safe}-->>-{caller_safe}: response")

    entry_label = Path(entry_path).stem
    participants.append(entry_label)
    _trace_calls(main_fn.get("name", ""), entry_label)

    if len(seen_calls) < 2:
        return None

    # Insert participant declarations at the top
    participant_lines = []
    for p in participants[:6]:  # cap participants so the diagram isn't too wide
        safe = _sanitize_mermaid_id(p)
        participant_lines.append(f"    participant {safe}")

    final_lines = [lines[0]] + participant_lines + lines[1:]

    return GeneratedDiagram(
        kind="sequenceDiagram",
        code="\n".join(final_lines),
        caption="Request Flow — Entry Point Call Chain",
        category="architecture",
        width_inches=_fit_width(len(participants[:6]), kind="sequenceDiagram"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# COMPONENT DIAGRAM (Top-connected modules as flowchart)
# ══════════════════════════════════════════════════════════════════════════════

def _build_component_diagram(graph) -> Optional[GeneratedDiagram]:
    """
    Generate a flowchart showing the most-connected components and
    their relationships. Uses degree centrality to select key modules.
    """
    most_connected = graph.get_most_connected(top_n=7)
    if len(most_connected) < 3:
        return None

    node_ids: Dict[str, str] = {}
    node_counter = 0

    def _get_id(name: str) -> str:
        nonlocal node_counter
        if name not in node_ids:
            node_ids[name] = f"C{node_counter}"
            node_counter += 1
        return node_ids[name]

    component_names = {name for name, _ in most_connected}

    # Compute call edges FIRST, then render only connected components (no orphans,
    # no duplicate nodes) so Mermaid lays the graph out cleanly.
    edge_pairs: List[Tuple[str, str]] = []
    seen_pairs: Set[Tuple[str, str]] = set()
    connected: Set[str] = set()
    for name, _ in most_connected:
        for callee in graph.get_callees(name):
            callee_name = callee.get("name", "")
            if callee_name not in component_names or callee_name == name:
                continue
            pair = (name, callee_name)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            edge_pairs.append(pair)
            connected.add(name)
            connected.add(callee_name)

    if len(edge_pairs) < 2:
        return None

    # Top-down (not LR): a portrait page is taller than wide, so TD keeps node
    # text readable, whereas a wide LR chain shrinks to tiny text when page-fit.
    lines = ["flowchart TD"]
    for name in sorted(connected):
        nid = _get_id(name)
        clean = _sanitize_label(name)
        # Use different shapes based on kind
        symbols = graph.get_symbol(name)
        kind = symbols[0].get("kind", "") if symbols else ""
        if kind == "class":
            lines.append(f"    {nid}[/{clean}\\]")  # trapezoid for classes
        else:
            lines.append(f"    {nid}({clean})")  # rounded for functions
    for source, target in edge_pairs:
        lines.append(f"    {_get_id(source)} --> {_get_id(target)}")

    return GeneratedDiagram(
        kind="flowchart",
        code="\n".join(lines),
        caption="Key Components & Relationships",
        category="architecture",
        width_inches=_fit_width(len(connected), direction="TD"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# CYCLE DIAGRAM (Circular import detection via Tarjan SCC)
# ══════════════════════════════════════════════════════════════════════════════

def _build_cycle_diagram(graph) -> Optional[GeneratedDiagram]:
    """
    Generate a flowchart that highlights circular import chains.

    Calls graph.get_cycle_report() (Tarjan SCC from Phase 1) and produces
    a Mermaid flowchart where each cycle is a distinct styled subgraph.
    Returns None when no cycles exist (clean codebase).
    """
    try:
        report = graph.get_cycle_report()
    except Exception:
        return None

    if not report.get("has_cycles"):
        return None

    cycles: List[Dict[str, Any]] = report.get("cycles", [])
    if not cycles:
        return None

    lines = ["flowchart TD"]
    node_ids: Dict[str, str] = {}
    node_counter = 0

    def _get_id(name: str) -> str:
        nonlocal node_counter
        if name not in node_ids:
            node_ids[name] = f"CY{node_counter}"
            node_counter += 1
        return node_ids[name]

    for cycle in cycles[:6]:  # cap at 6 cycles for readability
        files = cycle.get("files", [])
        if len(files) < 2:
            continue
        for fname in files:
            nid = _get_id(fname)
            label = _sanitize_label(fname)
            lines.append(f"    {nid}[{label}]:::cycle")
        # Circular edges: A → B → C → A
        for j in range(len(files)):
            src = _get_id(files[j])
            tgt = _get_id(files[(j + 1) % len(files)])
            lines.append(f"    {src} --> {tgt}")

    if len(node_ids) < 2:
        return None

    lines.append("    classDef cycle fill:#ffe0e0,stroke:#c00000,color:#333")
    n = report["total_cycles"]
    f = report["total_files_in_cycles"]
    return GeneratedDiagram(
        kind="flowchart",
        code="\n".join(lines),
        caption=f"Circular Import Dependencies — {n} cycle(s) across {f} file(s)",
        category="circular_deps",
        width_inches=_fit_width(len(node_ids), direction="TD"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# CALL HIERARCHY DIAGRAM (PageRank-ranked call graph)
# ══════════════════════════════════════════════════════════════════════════════

def _build_call_hierarchy_diagram(graph) -> Optional[GeneratedDiagram]:
    """
    Generate a flowchart showing call relationships between the most
    architecturally important functions/methods (ranked by PageRank).

    Unlike the sequence diagram (which traces a single linear flow),
    this shows the full call web for the top-N hub functions so readers
    can see which functions are called by many others.
    """
    # Select top hub symbols via PageRank
    try:
        top = graph.get_most_important(top_n=12, kinds={"function", "method", "class"})
    except Exception:
        top = graph.get_most_connected(top_n=10)

    if len(top) < 3:
        return None

    top_names: Set[str] = {name for name, _ in top}

    node_ids: Dict[str, str] = {}
    node_counter = 0

    def _get_id(name: str) -> str:
        nonlocal node_counter
        if name not in node_ids:
            node_ids[name] = f"F{node_counter}"
            node_counter += 1
        return node_ids[name]

    # Compute call edges between top symbols FIRST, then render only the
    # functions that actually participate. Declaring every top-N symbol as a node
    # left many orphans (no calls among the set) which Mermaid scattered; iterating
    # the (possibly duplicate-named) top list to declare nodes also produced
    # duplicate boxes for same-named functions in different files. Building from
    # the connected set (a set, deduped) fixes both.
    edge_pairs: List[Tuple[str, str]] = []
    seen_pairs: Set[Tuple[str, str]] = set()
    connected: Set[str] = set()
    for name, _ in top:
        for callee in graph.get_callees(name):
            callee_name = callee.get("name", "")
            if callee_name not in top_names or callee_name == name:
                continue
            pair = (name, callee_name)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            edge_pairs.append(pair)
            connected.add(name)
            connected.add(callee_name)

    if len(edge_pairs) < 2:
        return None

    lines = ["flowchart LR"]
    for name in sorted(connected):
        nid = _get_id(name)
        label = _sanitize_label(name)
        symbols = graph.get_symbol(name)
        kind = symbols[0].get("kind", "function") if symbols else "function"
        if kind == "class":
            lines.append(f"    {nid}[[{label}]]")       # subroutine box for classes
        else:
            lines.append(f"    {nid}({label})")          # rounded for functions
    for source, target in edge_pairs:
        lines.append(f"    {_get_id(source)} --> {_get_id(target)}")

    return GeneratedDiagram(
        kind="flowchart",
        code="\n".join(lines),
        caption="Call Hierarchy — Key Functions & Methods (PageRank-ranked)",
        category="call_hierarchy",
        width_inches=_fit_width(len(connected), direction="LR"),
    )


# ══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _diagram_is_renderable(d: "GeneratedDiagram") -> bool:
    """
    Validate a generated diagram against the project's own Mermaid parser — the
    exact code path the renderer uses to turn Mermaid into Office shapes/PNG.

    If parse() raises, the renderer would fail or emit a blank/garbled figure, so
    we drop the diagram instead of embedding broken output. This is the
    deterministic equivalent of an LLM "validation feedback loop": validate, and
    on failure omit rather than ship invalid Mermaid. Never raises.
    """
    try:
        from renderers.mermaid import parse as _mermaid_parse
    except Exception:
        # Parser unavailable — don't block diagram emission on a missing import.
        return True
    try:
        parsed = _mermaid_parse(d.code)
    except Exception as exc:
        logger.info("Diagram '%s' failed Mermaid validation — dropping: %s", d.caption, exc)
        return False
    # Reject empty parses (no nodes) — they render as blank boxes.
    nodes = getattr(parsed, "nodes", None)
    if nodes is not None and len(nodes) == 0:
        logger.info("Diagram '%s' parsed to zero nodes — dropping.", d.caption)
        return False
    return True


def _sanitize_label(text: str) -> str:
    """Clean a label for Mermaid (remove special chars, truncate)."""
    # Remove file extensions
    text = re.sub(r"\.\w+$", "", text)
    # Replace problematic chars
    text = text.replace('"', "'").replace("(", "").replace(")", "")
    text = text.replace("[", "").replace("]", "")
    # Truncate
    if len(text) > 30:
        text = text[:27] + "..."
    return text


def _sanitize_mermaid_id(text: str) -> str:
    """Create a safe Mermaid node/participant ID."""
    # Remove non-alphanumeric except underscore
    safe = re.sub(r"[^a-zA-Z0-9_]", "", text)
    if not safe:
        safe = "Node"
    # Ensure starts with letter
    if safe[0].isdigit():
        safe = "N" + safe
    return safe
