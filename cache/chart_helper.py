"""
cache/chart_helper.py — data-viz charts for the scan/preview pipeline.

Renders simple, professional charts (bar charts of module metrics) from the
workspace scan so generated documents include real data-viz, not just tables.

matplotlib/numpy are imported lazily *inside* the render function — they load
slowly on some environments (AV / cloud-synced venv), so we keep them off the
pipeline's hot import path and only pay the cost when a chart is actually drawn.
On failure (or matplotlib unavailable) the helpers return None and the caller
simply omits the chart.
"""

from __future__ import annotations

import logging
import tempfile
from collections import Counter
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def _module_file_counts(workspace_data: dict, top_n: int = 10) -> list:
    """Return [(module, file_count), …] grouped by top-level directory."""
    files = (workspace_data or {}).get("files") or []
    counts: Counter = Counter()
    for f in files:
        path = (f.get("path") or f.get("name") or "") if isinstance(f, dict) else getattr(f, "path", "")
        parts = Path(str(path)).parts
        module = parts[0] if len(parts) > 1 else "root"
        counts[module] += 1
    return counts.most_common(top_n)


def build_module_bar_chart(workspace_data: dict, accent: str = "#2B579A") -> Optional[str]:
    """Render a 'files per module' bar chart → PNG path (None if not possible)."""
    data = _module_file_counts(workspace_data)
    if len(data) < 2:
        return None
    labels = [m for m, _ in data]
    values = [c for _, c in data]

    try:
        import matplotlib
        matplotlib.use("Agg")  # headless backend
        import matplotlib.pyplot as plt
    except Exception as e:  # numpy/matplotlib unavailable or slow-load failure
        logger.warning("chart_helper: matplotlib unavailable (%s) — skipping chart", e)
        return None

    try:
        fig, ax = plt.subplots(figsize=(8.0, 4.2))
        bars = ax.bar(labels, values, color=accent, alpha=0.9)
        ax.bar_label(bars, padding=2, fontsize=8, color="#374151")
        ax.set_title("Files per Module", fontweight="bold")
        ax.set_ylabel("Files")
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color("#D1D5DB")
        ax.tick_params(colors="#6B7280", length=0)
        ax.grid(axis="y", alpha=0.25, linestyle="--", color="#9CA3AF")
        ax.set_axisbelow(True)
        plt.xticks(rotation=30, ha="right", fontsize=8)
        plt.tight_layout()

        out_dir = Path(tempfile.gettempdir()) / "ms-word-mcp" / "charts"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / "module_files_chart.png"
        fig.savefig(str(out_path), dpi=150, bbox_inches="tight", facecolor="white")
        plt.close(fig)
        return str(out_path)
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("chart_helper: chart render failed: %s", e)
        try:
            plt.close("all")
        except Exception:
            pass
        return None
