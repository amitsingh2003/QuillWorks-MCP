"""
renderers/diff_renderer.py – Incremental rendering via spec diffing.

Instead of re-rendering an entire document when only one section/slide/sheet
changes, this module compares the old spec to the new spec and determines
the minimal set of changes needed.

For PowerPoint and Excel, we can surgically update individual slides/sheets.
For Word, we fall back to full re-render (TOC makes partial updates unreliable).

Usage:
    diff = compute_spec_diff(old_spec_dict, new_spec_dict)
    if diff.is_trivial:
        # Only style/metadata changed — quick update
        apply_quick_update(existing_path, diff)
    else:
        # Content changed — full re-render (but skip unchanged sections)
        re_render(new_spec)
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Set

logger = logging.getLogger(__name__)


@dataclass
class SpecDiff:
    """Result of comparing two document specs."""

    # What changed at the top level
    metadata_changed: bool = False       # title, subtitle, author, date
    style_changed: bool = False          # accent_color, fonts, sizes
    status_changed: bool = False         # Draft ↔ Final
    confidentiality_changed: bool = False

    # Content-level changes (by index)
    added_indices: List[int] = field(default_factory=list)    # New sections/slides/sheets
    removed_indices: List[int] = field(default_factory=list)  # Removed
    modified_indices: List[int] = field(default_factory=list) # Changed content

    # Unchanged indices (can be skipped in re-render)
    unchanged_indices: List[int] = field(default_factory=list)

    # Summary
    total_items_old: int = 0
    total_items_new: int = 0

    @property
    def is_trivial(self) -> bool:
        """True if only style/metadata changed, no content changes."""
        return (
            not self.added_indices
            and not self.removed_indices
            and not self.modified_indices
        )

    @property
    def is_no_change(self) -> bool:
        """True if nothing changed at all."""
        return (
            self.is_trivial
            and not self.metadata_changed
            and not self.style_changed
            and not self.status_changed
            and not self.confidentiality_changed
        )

    @property
    def change_summary(self) -> str:
        """Human-readable summary of changes."""
        parts = []
        if self.metadata_changed:
            parts.append("metadata")
        if self.style_changed:
            parts.append("style")
        if self.status_changed:
            parts.append("status")
        if self.confidentiality_changed:
            parts.append("confidentiality")
        if self.added_indices:
            parts.append(f"+{len(self.added_indices)} items")
        if self.removed_indices:
            parts.append(f"-{len(self.removed_indices)} items")
        if self.modified_indices:
            parts.append(f"~{len(self.modified_indices)} modified")
        if self.unchanged_indices:
            parts.append(f"={len(self.unchanged_indices)} unchanged")
        return ", ".join(parts) if parts else "no changes"


def compute_spec_diff(
    old_spec: Dict[str, Any],
    new_spec: Dict[str, Any],
    content_key: str = "sections",
) -> SpecDiff:
    """
    Compare two spec dicts and compute what changed.

    Args:
        old_spec: Previous spec dictionary.
        new_spec: Updated spec dictionary.
        content_key: Key for the list of content items
                     ("sections" for Word, "slides" for PPT, "sheets" for Excel).

    Returns:
        SpecDiff describing what changed.
    """
    diff = SpecDiff()

    # Metadata comparison
    meta_keys = {"title", "subtitle", "author", "date", "doc_type"}
    for key in meta_keys:
        if old_spec.get(key) != new_spec.get(key):
            diff.metadata_changed = True
            break

    # Style comparison
    old_style = old_spec.get("style", {})
    new_style = new_spec.get("style", {})
    if old_style != new_style:
        diff.style_changed = True

    # Status
    if old_spec.get("status") != new_spec.get("status"):
        diff.status_changed = True

    # Confidentiality
    if old_spec.get("confidentiality") != new_spec.get("confidentiality"):
        diff.confidentiality_changed = True

    # Content-level diff
    old_items = old_spec.get(content_key, [])
    new_items = new_spec.get(content_key, [])
    diff.total_items_old = len(old_items)
    diff.total_items_new = len(new_items)

    # Simple index-based comparison (handles reorder as modify)
    min_len = min(len(old_items), len(new_items))

    for i in range(min_len):
        if _items_equal(old_items[i], new_items[i]):
            diff.unchanged_indices.append(i)
        else:
            diff.modified_indices.append(i)

    # Items added at the end
    for i in range(min_len, len(new_items)):
        diff.added_indices.append(i)

    # Items removed from the end
    for i in range(min_len, len(old_items)):
        diff.removed_indices.append(i)

    logger.debug(
        "Spec diff: %s (old=%d, new=%d items)",
        diff.change_summary,
        diff.total_items_old,
        diff.total_items_new,
    )

    return diff


def _items_equal(a: Any, b: Any) -> bool:
    """Deep-compare two content items (section/slide/sheet dicts)."""
    if type(a) != type(b):
        return False
    if isinstance(a, dict) and isinstance(b, dict):
        return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    return a == b


def should_full_rerender(diff: SpecDiff, doc_type: str) -> bool:
    """
    Determine if a full re-render is needed or if incremental update is possible.

    Word always gets full re-render (TOC dependencies).
    PPT/Excel can be incremental if only a few items changed.
    """
    if doc_type == "word":
        # Word TOC depends on all headings — always full re-render
        return True

    if diff.is_no_change:
        return False

    if diff.is_trivial:
        # Only style/metadata — could do quick update but simpler to re-render
        return True

    # If more than 50% changed, just re-render everything
    total = max(diff.total_items_new, 1)
    changed = len(diff.modified_indices) + len(diff.added_indices) + len(diff.removed_indices)
    if changed / total > 0.5:
        return True

    # Otherwise, incremental is possible (for PPT/Excel)
    return False


def get_items_to_render(diff: SpecDiff) -> Set[int]:
    """
    Get the set of item indices that need rendering.

    Returns indices of added + modified items (unchanged can be skipped).
    """
    return set(diff.modified_indices + diff.added_indices)
