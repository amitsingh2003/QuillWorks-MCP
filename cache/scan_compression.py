"""
cache/scan_compression.py – Headroom-style compression for scan tool responses.

When `scan_workspace` returns hundreds of files, blindly feeding the raw
JSON to the LLM wastes tokens on near-duplicate entries (e.g. 200 test
files that all look identical). This module applies the Headroom-AI
algorithm:

  1. Score each file with a relevance signal (BM25 against a query
     OR a deterministic relevance heuristic if no query is provided).
  2. Keep statistical outliers (very high or very unusual entries).
  3. Drop the "repetitive middle" — files that are structurally similar
     to many others (same directory, same extension, similar size).
  4. Bound total response to a token/char budget.

The compressed output preserves the exact shape of WorkspaceData so
downstream consumers (preview tools, spec builders) need no changes.
A `_compression` metadata block is added to record what happened.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ── Tunables ──────────────────────────────────────────────────────────────────

# Approximate chars-per-token for budget math (English+code ≈ 4).
CHARS_PER_TOKEN = 4

# If raw scan JSON exceeds this many chars, compression kicks in.
DEFAULT_COMPRESS_THRESHOLD = 60_000   # ~15K tokens

# Target total characters after compression (≈ 6K tokens).
DEFAULT_TARGET_CHARS = 24_000

# Always keep at least this many files (top-ranked + outliers).
MIN_KEPT_FILES = 12

# Max content excerpt length per file in the compressed output.
COMPRESSED_CONTENT_CHARS = 900


# ── Public API ────────────────────────────────────────────────────────────────

def compress_scan_response(
    raw_json: str,
    *,
    query: Optional[str] = None,
    target_chars: int = DEFAULT_TARGET_CHARS,
    threshold_chars: int = DEFAULT_COMPRESS_THRESHOLD,
) -> str:
    """
    Compress a `WorkspaceData` JSON string using BM25 + outlier retention.

    Args:
        raw_json:        JSON-serialized WorkspaceData (output of scan_workspace).
        query:           Optional query string for BM25 relevance. If None,
                         a deterministic "structural relevance" heuristic is used.
        target_chars:    Approx target output size in characters.
        threshold_chars: Only compress if raw_json is larger than this.

    Returns:
        Compressed JSON string (still parseable as WorkspaceData with an extra
        `_compression` metadata field), OR the original raw_json if already small.
    """
    if not raw_json or len(raw_json) < threshold_chars:
        return raw_json

    try:
        data = json.loads(raw_json)
    except (ValueError, TypeError):
        logger.debug("compress_scan_response: payload not JSON; skipping")
        return raw_json

    files: List[Dict[str, Any]] = data.get("files") or []
    if len(files) <= MIN_KEPT_FILES:
        return raw_json

    original_count = len(files)
    original_chars = len(raw_json)

    # 1. Score files
    if query:
        scores = _bm25_scores(files, query)
    else:
        scores = _structural_scores(files)

    # 2. Identify outliers (unusual size/path) to always keep
    outlier_indices = _detect_outliers(files)

    # 3. Identify repetitive cluster representatives
    cluster_map = _cluster_by_pattern(files)
    cluster_reps: Dict[int, int] = {}  # cluster_id -> file index kept
    cluster_sizes: Dict[int, int] = {}
    for idx, cid in enumerate(cluster_map):
        cluster_sizes[cid] = cluster_sizes.get(cid, 0) + 1
        # Keep highest-scoring representative per cluster
        prev = cluster_reps.get(cid)
        if prev is None or scores[idx] > scores[prev]:
            cluster_reps[cid] = idx
    kept_from_clusters = set(cluster_reps.values())

    # 4. Build keep list: outliers + cluster reps + top-N by score
    ranked = sorted(range(len(files)), key=lambda i: scores[i], reverse=True)
    keep: List[int] = []
    seen: set[int] = set()

    def _add(i: int) -> None:
        if i not in seen:
            seen.add(i)
            keep.append(i)

    for i in outlier_indices:
        _add(i)
    for i in kept_from_clusters:
        _add(i)
    for i in ranked:
        _add(i)

    # 5. Budget-aware trim: build compressed file list until target reached
    compressed_files: List[Dict[str, Any]] = []
    used = 0
    dropped_clusters: Dict[int, int] = defaultdict(int)
    for i in keep:
        f = _compress_file_entry(files[i])
        approx = len(json.dumps(f))
        if used + approx > target_chars and len(compressed_files) >= MIN_KEPT_FILES:
            cid = cluster_map[i]
            dropped_clusters[cid] += 1
            continue
        compressed_files.append(f)
        used += approx

    # 6. Add cluster summaries for omitted families
    cluster_summaries: List[Dict[str, Any]] = []
    kept_indices = set(keep[: len(compressed_files)])
    for cid, total in cluster_sizes.items():
        kept_in_cluster = sum(1 for idx, c in enumerate(cluster_map)
                              if c == cid and idx in kept_indices)
        omitted = total - kept_in_cluster
        if omitted > 0:
            sample_idx = next(idx for idx, c in enumerate(cluster_map) if c == cid)
            sample = files[sample_idx]
            cluster_summaries.append({
                "pattern": _pattern_of(sample),
                "total": total,
                "shown": kept_in_cluster,
                "omitted": omitted,
            })

    cluster_summaries.sort(key=lambda c: c["omitted"], reverse=True)

    # 7. Assemble compressed response
    data["files"] = compressed_files
    data["_compression"] = {
        "algorithm": "headroom-bm25-v1",
        "query": query or None,
        "original_files": original_count,
        "kept_files": len(compressed_files),
        "dropped_files": original_count - len(compressed_files),
        "original_chars": original_chars,
        "target_chars": target_chars,
        "estimated_token_savings": max(0, (original_chars - used) // CHARS_PER_TOKEN),
        "cluster_summaries": cluster_summaries[:20],
        "note": (
            "Response was compressed. File list contains top-relevance + outliers + "
            "one representative per repetitive cluster. Use `query` parameter on "
            "re-scan to bias toward specific topics."
        ),
    }

    out = json.dumps(data, indent=2)
    logger.info(
        "scan compressed: %d→%d files, %d→%d chars (~%d tokens saved)",
        original_count, len(compressed_files), original_chars, len(out),
        (original_chars - len(out)) // CHARS_PER_TOKEN,
    )
    return out


# ── Scoring helpers ───────────────────────────────────────────────────────────

_TOKEN_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{2,}")


def _tokenize(text: str) -> List[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


def _bm25_scores(
    files: List[Dict[str, Any]],
    query: str,
    *,
    k1: float = 1.5,
    b: float = 0.75,
) -> List[float]:
    """Standard BM25 over file content + path."""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return _structural_scores(files)

    docs = [_tokenize((f.get("path", "") + " ") * 2 + (f.get("content") or "")) for f in files]
    n = len(docs)
    if n == 0:
        return []

    avgdl = sum(len(d) for d in docs) / n or 1
    df: Counter = Counter()
    for d in docs:
        for term in set(d):
            df[term] += 1

    scores = [0.0] * n
    for i, d in enumerate(docs):
        if not d:
            continue
        tf = Counter(d)
        dl = len(d)
        s = 0.0
        for q in q_tokens:
            if q not in tf:
                continue
            idf = math.log(1 + (n - df[q] + 0.5) / (df[q] + 0.5))
            numerator = tf[q] * (k1 + 1)
            denom = tf[q] + k1 * (1 - b + b * dl / avgdl)
            s += idf * numerator / denom
        scores[i] = s
    return scores


def _structural_scores(files: List[Dict[str, Any]]) -> List[float]:
    """
    Heuristic relevance when no query is given. Boosts:
      - README / config / entry-point files
      - Larger source files (more "structurally important")
      - Top-level (shallow path) files
    """
    scores: List[float] = []
    boost_names = {"readme", "main", "index", "app", "server", "config",
                   "package", "pyproject", "dockerfile", "setup"}
    important_exts = {".py", ".ts", ".tsx", ".js", ".cs", ".java",
                      ".go", ".rs", ".md"}
    for f in files:
        path = (f.get("path") or "").replace("\\", "/").lower()
        name = (f.get("name") or "").lower()
        size = f.get("size") or len(f.get("content") or "")
        depth = path.count("/")
        score = 1.0
        if any(name.startswith(b) for b in boost_names):
            score += 3.0
        if any(name.endswith(e) for e in important_exts):
            score += 1.5
        score += max(0.0, 2.0 - 0.4 * depth)            # shallower = better
        score += min(2.0, math.log10(max(1, size)) / 2)  # bigger = mildly better
        scores.append(score)
    return scores


# ── Cluster + outlier helpers ─────────────────────────────────────────────────

def _pattern_of(file: Dict[str, Any]) -> str:
    """Cluster key: (top dir, extension)."""
    path = (file.get("path") or "").replace("\\", "/")
    parts = path.split("/")
    top = parts[0] if parts else ""
    ext = ""
    if "." in (file.get("name") or ""):
        ext = "." + file["name"].rsplit(".", 1)[-1].lower()
    return f"{top}/*{ext}"


def _cluster_by_pattern(files: List[Dict[str, Any]]) -> List[int]:
    """Assign each file a cluster id by (top_dir, ext)."""
    pattern_to_id: Dict[str, int] = {}
    out: List[int] = []
    for f in files:
        p = _pattern_of(f)
        if p not in pattern_to_id:
            pattern_to_id[p] = len(pattern_to_id)
        out.append(pattern_to_id[p])
    return out


def _detect_outliers(files: List[Dict[str, Any]]) -> List[int]:
    """Files with unusually large size relative to median are kept."""
    sizes = [f.get("size") or len(f.get("content") or "") for f in files]
    if not sizes:
        return []
    sizes_sorted = sorted(sizes)
    median = sizes_sorted[len(sizes_sorted) // 2] or 1
    outliers = [i for i, s in enumerate(sizes) if s >= median * 6]
    return outliers


def _compress_file_entry(f: Dict[str, Any]) -> Dict[str, Any]:
    """Trim verbose fields from a FileInfo entry."""
    out = dict(f)
    content = out.get("content") or ""
    if len(content) > COMPRESSED_CONTENT_CHARS:
        out["content"] = content[:COMPRESSED_CONTENT_CHARS] + "\n…[truncated]…"
        out["content_truncated"] = True
    return out
