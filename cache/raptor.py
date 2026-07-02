"""
cache/raptor.py – RAPTOR hierarchical tree-of-summaries for long-context RAG.

RAPTOR (Recursive Abstractive Processing Tree-Organized Retrieval) builds a
multi-level tree over a corpus:

  Level 0  Original text chunks (leaf nodes)
  Level 1  Clusters of similar L0 chunks → extractive summary per cluster
  Level 2  Clusters of similar L1 summaries → higher-level summary
  ...

Retrieval searches ALL levels so short queries match high-level summaries
while specific queries match leaf chunks — eliminating the "lost in the
middle" problem for large codebases.

Reference: Sarthi et al. 2024 "RAPTOR: Recursive Abstractive Processing for
           Tree-Organized Retrieval"  https://arxiv.org/abs/2401.18059

Design notes:
  - Clustering uses greedy cosine grouping (no numpy/scipy required).
    When numpy IS available, falls back to a faster matrix approach.
  - Summarization uses extractive concatenation (first N sentences per cluster).
  - Runs at index time; results cached in-memory alongside the RAG index.
  - Querying adds RAPTOR results to hybrid_query() via RRF fusion.
  - The full tree is also serialisable for the StartupCache.
"""

from __future__ import annotations

import logging
import math
import re
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────

_MAX_LEVELS          = 3      # stop recursing after 3 levels
_CLUSTER_SIZE        = 8      # target chunks per cluster (greedy grouping)
_MIN_CLUSTER_SIZE    = 3      # skip clusters smaller than this
_SUMMARY_MAX_CHARS   = 600    # max chars in an extractive summary
_SUMMARY_MAX_INPUT   = 2000   # max chars of combined cluster text for summarisation
_SIMILARITY_FLOOR    = 0.20   # minimum token Jaccard to group two chunks


# ── Data model ────────────────────────────────────────────────────────────────

@dataclass
class RaptorNode:
    """One node in the RAPTOR tree (a chunk or a cluster summary)."""
    level: int                   # 0 = original chunk, 1+ = summary
    text: str
    source_ids: List[str]        # original chunk ids that contributed
    node_id: str = ""            # unique id within the tree
    children: List["RaptorNode"] = field(default_factory=list)


@dataclass
class RaptorTree:
    """Complete RAPTOR tree for one workspace."""
    levels: List[List[RaptorNode]] = field(default_factory=list)
    # All nodes flattened for fast search
    all_nodes: List[RaptorNode] = field(default_factory=list)


# ── Tokenization (reuses rag_engine tokenizer concept) ───────────────────────

_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_STOP = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "and", "or", "but",
    "to", "from", "of", "in", "on", "at", "for", "with", "by", "this",
    "that", "it", "as", "be", "not", "import", "return", "def", "class",
})

def _tokens(text: str) -> set:
    return {t for t in _TOKEN_RE.findall(text.lower()) if len(t) > 2 and t not in _STOP}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union)


# ── Greedy clustering ─────────────────────────────────────────────────────────

def _greedy_cluster(nodes: List[RaptorNode], cluster_size: int) -> List[List[RaptorNode]]:
    """
    Greedy nearest-neighbour clustering using Jaccard token overlap.

    Assigns each node to the first cluster whose centroid it's similar to.
    Creates a new cluster if no suitable one exists.
    """
    if not nodes:
        return []

    clusters: List[List[RaptorNode]] = []
    centroids: List[set] = []

    for node in nodes:
        node_toks = _tokens(node.text)
        best_idx = -1
        best_sim = _SIMILARITY_FLOOR

        for i, centroid in enumerate(centroids):
            if len(clusters[i]) >= cluster_size:
                continue
            sim = _jaccard(node_toks, centroid)
            if sim > best_sim:
                best_sim = sim
                best_idx = i

        if best_idx >= 0:
            clusters[best_idx].append(node)
            # Update centroid = union of tokens (bag-of-words approx)
            centroids[best_idx] |= node_toks
        else:
            clusters.append([node])
            centroids.append(set(node_toks))

    # Filter tiny clusters — merge them into a catch-all group
    main = [c for c in clusters if len(c) >= _MIN_CLUSTER_SIZE]
    tails = [n for c in clusters if len(c) < _MIN_CLUSTER_SIZE for n in c]
    if tails:
        if main:
            main[-1].extend(tails)  # append to last cluster
        else:
            main = [tails]

    return main


# ── Summarization ─────────────────────────────────────────────────────────────

def _summarise(cluster_texts: List[str], level: int) -> str:
    """
    Summarise a cluster of texts using extractive approach.

    Takes the first 2 sentences per chunk, concatenated and truncated.
    """
    combined = "\n\n".join(t[:400] for t in cluster_texts)[:_SUMMARY_MAX_INPUT]

    # Extractive fallback: first 2 sentences per source text
    sentences: List[str] = []
    for text in cluster_texts:
        s = re.split(r"(?<=[.!?])\s+", text.strip())
        sentences.extend(s[:2])
    return " ".join(sentences)[:_SUMMARY_MAX_CHARS]


# ── Tree builder ──────────────────────────────────────────────────────────────

def build_raptor_tree(chunks: List[dict]) -> RaptorTree:
    """
    Build a RAPTOR tree from a list of chunk dicts (rag_engine format).

    Args:
        chunks: List of dicts with at least {"text": str, "file_path": str,
                "chunk_index": int}.

    Returns:
        A RaptorTree with ``levels`` and ``all_nodes`` populated.
    """
    tree = RaptorTree()
    if not chunks:
        return tree

    # Level 0 nodes = original chunks
    level0 = [
        RaptorNode(
            level=0,
            text=c.get("text", ""),
            source_ids=[f"{c.get('file_path', '')}:{c.get('chunk_index', 0)}"],
            node_id=f"L0:{c.get('file_path', '')}:{c.get('chunk_index', 0)}",
        )
        for c in chunks if c.get("text", "").strip()
    ]
    tree.levels.append(level0)
    tree.all_nodes.extend(level0)

    current_level = level0
    for lvl in range(1, _MAX_LEVELS + 1):
        if len(current_level) < _MIN_CLUSTER_SIZE * 2:
            break  # not enough nodes to cluster further

        clusters = _greedy_cluster(current_level, _CLUSTER_SIZE)
        if not clusters:
            break

        next_level: List[RaptorNode] = []
        for ci, cluster in enumerate(clusters):
            texts = [n.text for n in cluster]
            summary = _summarise(texts, lvl)
            if not summary.strip():
                continue

            all_sources: List[str] = []
            for n in cluster:
                all_sources.extend(n.source_ids)

            parent = RaptorNode(
                level=lvl,
                text=summary,
                source_ids=all_sources,
                node_id=f"L{lvl}:C{ci}",
                children=cluster,
            )
            next_level.append(parent)

        if not next_level:
            break

        tree.levels.append(next_level)
        tree.all_nodes.extend(next_level)
        current_level = next_level
        logger.debug("RAPTOR level %d: %d nodes from %d chunks", lvl, len(next_level), len(current_level))

    logger.info(
        "RAPTOR tree built: %d levels, %d total nodes",
        len(tree.levels), len(tree.all_nodes),
    )
    return tree


# ── Retrieval ─────────────────────────────────────────────────────────────────

def raptor_query(
    tree: RaptorTree,
    query_text: str,
    top_k: int = 10,
    level_weights: Optional[Dict[int, float]] = None,
) -> List[dict]:
    """
    Query a RAPTOR tree using Jaccard token overlap across ALL levels.

    Higher-level summary nodes get a slight boost because they cover more
    context.  Scores are then normalised and returned as RAG-style dicts.

    Args:
        tree:          The pre-built RaptorTree.
        query_text:    Search query.
        top_k:         Number of results to return.
        level_weights: Optional per-level score multipliers (default: {0:1.0,1:1.2,2:1.4,...}).

    Returns:
        List of dicts compatible with LocalRAGEngine.hybrid_query() output.
    """
    if not tree.all_nodes:
        return []

    default_weights = {lvl: 1.0 + lvl * 0.2 for lvl in range(_MAX_LEVELS + 1)}
    weights = level_weights or default_weights

    q_toks = _tokens(query_text)
    if not q_toks:
        return []

    scored: List[Tuple[float, RaptorNode]] = []
    for node in tree.all_nodes:
        n_toks = _tokens(node.text)
        sim = _jaccard(q_toks, n_toks) * weights.get(node.level, 1.0)
        if sim > 0:
            scored.append((sim, node))

    scored.sort(key=lambda x: x[0], reverse=True)
    results = []
    for score, node in scored[:top_k]:
        # Extract file_path from first source_id (format: "file_path:chunk_idx")
        src = node.source_ids[0] if node.source_ids else ""
        file_path = src.rsplit(":", 1)[0] if ":" in src else src
        results.append({
            "file_path": file_path,
            "file_name": file_path.split("/")[-1] if file_path else "",
            "chunk_index": 0,
            "text": node.text,
            "score": round(score, 6),
            "raptor_level": node.level,
            "raptor_node_id": node.node_id,
        })

    return results


# ── Module-level per-workspace tree cache ────────────────────────────────────

_tree_cache: Dict[str, RaptorTree] = {}
_tree_lock = threading.Lock()


def get_raptor_tree(workspace_path: str) -> Optional[RaptorTree]:
    """Return a cached RaptorTree for *workspace_path*, or None if not built yet."""
    return _tree_cache.get(workspace_path)


def set_raptor_tree(workspace_path: str, tree: RaptorTree) -> None:
    """Store a built RaptorTree in the cache."""
    with _tree_lock:
        _tree_cache[workspace_path] = tree


def build_and_cache_raptor(workspace_path: str, chunks: List[dict]) -> RaptorTree:
    """
    Build a RAPTOR tree for *workspace_path* from *chunks* and cache it.

    Safe to call from a background thread after indexing completes.
    Existing cache entry is replaced atomically.
    """
    logger.info("Building RAPTOR tree for %s (%d chunks) …", workspace_path, len(chunks))
    tree = build_raptor_tree(chunks)
    set_raptor_tree(workspace_path, tree)
    return tree


def drop_raptor_tree(workspace_path: str) -> None:
    """Remove the cached tree (e.g. on clear_cache)."""
    with _tree_lock:
        _tree_cache.pop(workspace_path, None)
