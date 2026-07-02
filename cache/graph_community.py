"""
cache/graph_community.py – Community detection and graph-based query expansion.

Enterprise-grade architectural layer discovery using Louvain/Leiden community
detection. Automatically identifies cohesive subsystems, service boundaries,
and module clusters without LLM calls.

Also provides multi-hop query expansion for retrieval: given a set of
seed symbols, expand to structurally related symbols via graph traversal.

All operations are local, zero network calls.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

import networkx as nx

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# COMMUNITY DETECTION
# ══════════════════════════════════════════════════════════════════════════════


def detect_communities(
    graph: nx.DiGraph,
    resolution: float = 1.0,
    min_community_size: int = 3,
) -> List[Dict[str, Any]]:
    """
    Detect architectural communities (subsystems) in the code graph.

    Uses Louvain community detection on the undirected projection of the
    code graph. Each community represents a cohesive set of symbols that
    interact more with each other than with the rest of the codebase.

    Args:
        graph: The code knowledge graph (NetworkX DiGraph).
        resolution: Louvain resolution parameter.
                    Higher = more, smaller communities.
                    Lower = fewer, larger communities.
        min_community_size: Discard communities smaller than this.

    Returns:
        List of community dicts, each with:
        - id: int
        - name: str (auto-generated from dominant file paths)
        - nodes: List[str] (node IDs)
        - files: Set[str] (unique file paths in community)
        - size: int
        - cohesion: float (internal edge density)
        - key_symbols: List[str] (top symbols by internal degree)
    """
    if graph.number_of_nodes() < min_community_size:
        return []

    # Convert to undirected for community detection
    undirected = graph.to_undirected()

    # Apply edge weights (calls/inherits matter more than containment)
    weight_map = {
        "calls": 3.0,
        "inherits": 2.5,
        "imports": 2.0,
        "has_method": 1.5,
        "imported_by": 1.0,
        "contains": 0.5,
    }
    for u, v, data in undirected.edges(data=True):
        rel = data.get("relation", "")
        data["weight"] = weight_map.get(rel, 1.0)

    # Run Louvain
    try:
        communities = nx.community.louvain_communities(
            undirected,
            weight="weight",
            resolution=resolution,
            seed=42,
        )
    except Exception as exc:
        logger.warning("Louvain community detection failed: %s", exc)
        return []

    # Build structured community info
    result: List[Dict[str, Any]] = []
    for idx, community_nodes in enumerate(communities):
        if len(community_nodes) < min_community_size:
            continue

        # Gather metadata
        files: Set[str] = set()
        symbol_names: List[str] = []
        for node_id in community_nodes:
            data = graph.nodes.get(node_id, {})
            fp = data.get("file_path", "")
            if fp:
                files.add(fp)
            name = data.get("name", "")
            if name and data.get("kind") in ("class", "function", "method", "interface"):
                symbol_names.append(name)

        # Auto-name from dominant directory
        community_name = _infer_community_name(files, symbol_names)

        # Compute cohesion (internal edge density)
        subgraph = graph.subgraph(community_nodes)
        possible_edges = len(community_nodes) * (len(community_nodes) - 1)
        cohesion = subgraph.number_of_edges() / max(possible_edges, 1)

        # Find key symbols (highest degree within community)
        internal_degrees = sorted(
            ((n, subgraph.degree(n)) for n in community_nodes if n in subgraph),
            key=lambda x: x[1],
            reverse=True,
        )
        key_symbols = []
        for node_id, _ in internal_degrees[:5]:
            name = graph.nodes.get(node_id, {}).get("name", "")
            if name:
                key_symbols.append(name)

        result.append({
            "id": idx,
            "name": community_name,
            "nodes": list(community_nodes),
            "files": files,
            "size": len(community_nodes),
            "cohesion": round(cohesion, 4),
            "key_symbols": key_symbols,
        })

    # Sort by size descending
    result.sort(key=lambda c: c["size"], reverse=True)

    logger.info(
        "Community detection: %d communities found (sizes: %s)",
        len(result),
        [c["size"] for c in result[:10]],
    )
    return result


def _infer_community_name(files: Set[str], symbols: List[str]) -> str:
    """Auto-generate a community name from its dominant paths and symbols."""
    if not files:
        return "unnamed"

    # Extract directory names
    dir_counts: Dict[str, int] = defaultdict(int)
    for fp in files:
        parts = fp.replace("\\", "/").split("/")
        for part in parts[:-1]:  # Skip filename
            if part and not part.startswith("."):
                dir_counts[part] += 1

    if dir_counts:
        # Most common directory
        dominant_dir = max(dir_counts, key=dir_counts.get)  # type: ignore[arg-type]
        return dominant_dir.replace("_", " ").title()

    # Fallback: common prefix of symbols
    if symbols:
        return symbols[0].split("_")[0].title() if "_" in symbols[0] else symbols[0]

    return "unnamed"


def get_community_for_file(
    communities: List[Dict[str, Any]], file_path: str
) -> Optional[Dict[str, Any]]:
    """Find which community a file belongs to."""
    for community in communities:
        if file_path in community.get("files", set()):
            return community
    return None


def get_inter_community_edges(
    graph: nx.DiGraph, communities: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """
    Find edges between communities (cross-cutting concerns, API boundaries).

    These are architecturally significant — they represent coupling points.
    """
    # Build node → community index
    node_to_community: Dict[str, int] = {}
    for community in communities:
        for node_id in community["nodes"]:
            node_to_community[node_id] = community["id"]

    # Find cross-community edges
    boundary_edges: List[Dict[str, Any]] = []
    for u, v, data in graph.edges(data=True):
        src_comm = node_to_community.get(u)
        dst_comm = node_to_community.get(v)
        if src_comm is not None and dst_comm is not None and src_comm != dst_comm:
            boundary_edges.append({
                "source": graph.nodes[u].get("name", u),
                "target": graph.nodes[v].get("name", v),
                "relation": data.get("relation", ""),
                "source_community": src_comm,
                "target_community": dst_comm,
            })

    return boundary_edges


# ══════════════════════════════════════════════════════════════════════════════
# GRAPH-BASED QUERY EXPANSION
# ══════════════════════════════════════════════════════════════════════════════


def expand_query_via_graph(
    graph: nx.DiGraph,
    seed_symbols: List[str],
    symbols_by_name: Dict[str, List[str]],
    max_hops: int = 2,
    max_expanded: int = 30,
    edge_weights: Optional[Dict[str, float]] = None,
) -> List[Dict[str, Any]]:
    """
    Expand a set of seed symbols to structurally related symbols via graph traversal.

    Given initial hits from BM25/vector search, walk the graph to find:
    - Symbols called by the seeds (1-hop callees)
    - Symbols that call the seeds (1-hop callers)
    - Classes the seeds inherit from (inheritance chain)
    - Methods of classes found in seeds
    - Symbols in the same file (co-location heuristic)

    Each expanded symbol gets a relevance score based on:
    - Hop distance (closer = higher)
    - Edge type (calls > inherits > imports > contains)
    - Whether it was reached from multiple seeds (convergence bonus)

    Args:
        graph: Code knowledge graph.
        seed_symbols: Symbol names from initial retrieval.
        symbols_by_name: Name → [node_ids] index.
        max_hops: Maximum traversal depth.
        max_expanded: Maximum symbols to return.
        edge_weights: Override edge-type weights for scoring.

    Returns:
        List of expanded symbol dicts with 'expansion_score' field.
    """
    if not seed_symbols or graph.number_of_nodes() == 0:
        return []

    weights = edge_weights or {
        "calls": 1.0,
        "inherits": 0.9,
        "imports": 0.6,
        "has_method": 0.7,
        "imported_by": 0.4,
        "contains": 0.3,
    }

    # Resolve seed names to node IDs
    seed_node_ids: Set[str] = set()
    for name in seed_symbols:
        ids = symbols_by_name.get(name, [])
        seed_node_ids.update(ids[:3])  # Limit ambiguous names

    if not seed_node_ids:
        return []

    # BFS expansion with decay
    expansion_scores: Dict[str, float] = {}
    visited: Set[str] = set(seed_node_ids)

    # Track how many seeds reach each node (convergence)
    reach_count: Dict[str, int] = defaultdict(int)

    for seed_id in seed_node_ids:
        # BFS from this seed
        frontier = [(seed_id, 0)]  # (node_id, distance)
        seed_visited: Set[str] = {seed_id}

        while frontier:
            current_id, dist = frontier.pop(0)
            if dist >= max_hops:
                continue

            # Walk outgoing edges
            for _, neighbor, data in graph.out_edges(current_id, data=True):
                if neighbor in seed_visited:
                    continue
                rel = data.get("relation", "")
                edge_weight = weights.get(rel, 0.3)
                # Score decays with distance
                score = edge_weight / (dist + 1)
                expansion_scores[neighbor] = max(
                    expansion_scores.get(neighbor, 0.0), score
                )
                reach_count[neighbor] += 1
                seed_visited.add(neighbor)
                frontier.append((neighbor, dist + 1))

            # Walk incoming edges (callers, imported_by)
            for neighbor, _, data in graph.in_edges(current_id, data=True):
                if neighbor in seed_visited:
                    continue
                rel = data.get("relation", "")
                edge_weight = weights.get(rel, 0.3) * 0.8  # Slightly less for reverse
                score = edge_weight / (dist + 1)
                expansion_scores[neighbor] = max(
                    expansion_scores.get(neighbor, 0.0), score
                )
                reach_count[neighbor] += 1
                seed_visited.add(neighbor)
                frontier.append((neighbor, dist + 1))

    # Apply convergence bonus (reached from multiple seeds)
    for node_id in expansion_scores:
        if reach_count[node_id] > 1:
            expansion_scores[node_id] *= (1 + 0.3 * (reach_count[node_id] - 1))

    # Remove seed nodes from results
    for seed_id in seed_node_ids:
        expansion_scores.pop(seed_id, None)

    # Sort and collect top results
    ranked = sorted(expansion_scores.items(), key=lambda x: x[1], reverse=True)

    results: List[Dict[str, Any]] = []
    for node_id, score in ranked[:max_expanded]:
        data = graph.nodes.get(node_id)
        if not data:
            continue
        kind = data.get("kind", "")
        if kind not in ("class", "function", "method", "interface"):
            continue
        sym_dict = dict(data)
        sym_dict["expansion_score"] = round(score, 4)
        sym_dict["reach_count"] = reach_count[node_id]
        results.append(sym_dict)

    logger.debug(
        "Query expansion: %d seeds → %d expanded symbols (top score: %.3f)",
        len(seed_symbols), len(results),
        results[0]["expansion_score"] if results else 0.0,
    )
    return results


def expand_for_section(
    graph: nx.DiGraph,
    initial_results: List[Dict[str, Any]],
    symbols_by_name: Dict[str, List[str]],
    section_type: str,
    max_expanded: int = 20,
) -> List[Dict[str, Any]]:
    """
    Section-aware query expansion.

    Adjusts traversal strategy based on document section type:
    - architecture: Deeper traversal, prefer inheritance chains
    - api_surface: Shallow, prefer callees
    - testing: Follow test → tested function edges
    - data_models: Prefer inheritance and has_method

    Args:
        graph: Code knowledge graph.
        initial_results: Search results to expand from.
        symbols_by_name: Name → [node_ids] index.
        section_type: Document section type.
        max_expanded: Max additional symbols.

    Returns:
        Additional symbols found via graph expansion.
    """
    # Extract seed symbol names from initial results
    seed_names: List[str] = []
    for r in initial_results[:10]:  # Use top 10 as seeds
        name = r.get("name") or r.get("symbol_name", "")
        if name:
            seed_names.append(name)

    if not seed_names:
        return []

    # Adjust weights based on section type
    section_lower = section_type.lower()

    if "architect" in section_lower or "overview" in section_lower:
        weights = {"calls": 1.0, "inherits": 1.0, "imports": 0.8, "has_method": 0.5, "contains": 0.4, "imported_by": 0.6}
        max_hops = 3
    elif "api" in section_lower or "interface" in section_lower:
        weights = {"calls": 0.8, "inherits": 0.5, "imports": 0.3, "has_method": 0.9, "contains": 0.2, "imported_by": 0.7}
        max_hops = 2
    elif "test" in section_lower:
        weights = {"calls": 1.0, "inherits": 0.3, "imports": 0.5, "has_method": 0.4, "contains": 0.2, "imported_by": 0.2}
        max_hops = 2
    elif "model" in section_lower or "data" in section_lower:
        weights = {"calls": 0.4, "inherits": 1.0, "imports": 0.3, "has_method": 1.0, "contains": 0.5, "imported_by": 0.3}
        max_hops = 2
    else:
        weights = None
        max_hops = 2

    return expand_query_via_graph(
        graph=graph,
        seed_symbols=seed_names,
        symbols_by_name=symbols_by_name,
        max_hops=max_hops,
        max_expanded=max_expanded,
        edge_weights=weights,
    )
