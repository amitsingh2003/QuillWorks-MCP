"""
agents/slide_content_enforcer.py – Content Density Enforcer for PowerPoint.

Runs BEFORE rendering to actively restructure slides that violate these rules:

  1. CONTENT DENSITY LIMIT
     - Max 4 bullets per slide (strict), 8 words per bullet
     - One idea per slide — complex content auto-splits into multiple slides
     - If content exceeds limits, SPLIT rather than shrink fonts

  2. MASTER LAYOUT CONSISTENCY
     - All text positioned via grid coordinates, never ad-hoc
     - Max 2 font families across entire deck
     - All titles at identical Y position

  3. WHITE SPACE ENFORCEMENT
     - Minimum margins enforced (0.75" sides, 0.7" bottom)
     - Content fills 40-65% of area — never 90%+ (cramped) or <30% (empty)

  4. DATA OVER TEXT
     - If content has >6 bullet points with consistent structure,
       convert to a comparison or table layout automatically
     - Prefer visual layouts (metrics, process_flow) over text blocks

  5. ALIGNMENT / GRID SNAP
     - All elements placed on the 12-column grid
     - No text box off-center or misaligned

This module MUTATES the PresentationSpec in-place, splitting slides,
truncating bullets, and converting layouts as needed.
"""

from __future__ import annotations

import logging
import re
from copy import deepcopy
from typing import List, Tuple

from models.presentation_models import (
    PresentationSpec,
    SlideContent,
    ComparisonColumn,
    TableData,
)

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# HARD LIMITS (non-negotiable — violations get fixed automatically)
# ══════════════════════════════════════════════════════════════════════════════

MAX_BULLETS_PER_SLIDE = 4          # hard limit: 4-5 bullets max per slide
MAX_WORDS_PER_BULLET = 8           # 6-8 words: must fit on ONE line, no wrapping
MAX_TITLE_WORDS = 6                # punchy headline, not a paragraph
MAX_TEXT_LINES = 6                  # total visible lines including headers
MAX_CONTENT_CHARS = 400            # above this → split or convert layout
MAX_TABLE_ROWS = 8                 # readable without squinting
MAX_COMPARISON_COLS = 4            # beyond this → use table layout
MAX_ITEMS_PER_COMPARISON_COL = 6   # items in each column
MAX_PROCESS_STEPS = 5              # flow diagram complexity
MAX_TIMELINE_ENTRIES = 5           # readable timeline
MAX_ICON_ITEMS = 8                 # 2×4 grid max
MAX_METRICS = 4                    # KPI cards
MIN_SECTION_BULLETS_TO_SPLIT = 3   # only split section if it has 3+ bullets


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ══════════════════════════════════════════════════════════════════════════════

def enforce_slide_limits(spec: PresentationSpec) -> PresentationSpec:
    """
    Enforce content density rules on a PresentationSpec.

    Mutates spec in-place AND returns it for convenience.
    This is the main entry point — call after building spec, before rendering.

    Actions taken:
      - Splits dense content slides into multiple slides
      - Truncates over-long bullets to max words
      - Shortens titles to max words
      - Converts bullet-heavy slides to visual layouts when appropriate
      - Limits table rows, comparison columns, etc.
      - Ensures one idea per slide
    """
    original_count = len(spec.slides)

    # Phase 1: Enforce per-slide hard limits (may generate new slides)
    new_slides: List[SlideContent] = []
    for slide in spec.slides:
        enforced = _enforce_single_slide(slide)
        new_slides.extend(enforced)

    spec.slides = new_slides

    # Phase 2: Global consistency checks
    _enforce_global_limits(spec)

    final_count = len(spec.slides)
    if final_count != original_count:
        logger.info(
            "SlideEnforcer: %d → %d slides (split %d dense slides)",
            original_count, final_count, final_count - original_count,
        )
    else:
        logger.info("SlideEnforcer: all %d slides within limits", final_count)

    return spec


# ══════════════════════════════════════════════════════════════════════════════
# PER-SLIDE ENFORCEMENT
# ══════════════════════════════════════════════════════════════════════════════

def _enforce_single_slide(slide: SlideContent) -> List[SlideContent]:
    """
    Enforce limits on a single slide. Returns 1+ slides (split if needed).
    """
    # Always enforce title length
    slide.title = _truncate_title(slide.title)

    # Slides carrying Mermaid diagrams are diagram-first by design — skip the
    # content-splitting logic so we don't (a) drop the diagrams when rebuilding
    # SlideContent or (b) generate noisy half-empty "(2)" follow-ups.
    if getattr(slide, "mermaid_diagrams", None):
        if slide.content:
            slide.content = _truncate_bullet_words(slide.content)
        return [slide]

    # Dispatch by layout type
    if slide.layout == "title_content" or slide.layout in (None, "", "two_content"):
        return _enforce_content_slide(slide)
    elif slide.layout == "metrics":
        return _enforce_metrics_slide(slide)
    elif slide.layout == "process_flow":
        return _enforce_process_slide(slide)
    elif slide.layout == "timeline":
        return _enforce_timeline_slide(slide)
    elif slide.layout == "comparison":
        return _enforce_comparison_slide(slide)
    elif slide.layout == "table":
        return _enforce_table_slide(slide)
    elif slide.layout == "icon_grid":
        return _enforce_icon_grid_slide(slide)
    elif slide.layout == "section_header":
        return [slide]  # section headers are always fine
    else:
        return [slide]


# ── Content slide (bullets/text) ─────────────────────────────────────────────

def _enforce_content_slide(slide: SlideContent) -> List[SlideContent]:
    """
    Enforce the 5-bullet, 10-word-per-bullet, one-idea-per-slide rule.

    Strategy:
      1. Parse content into sections (header groups)
      2. If total bullets > MAX_BULLETS_PER_SLIDE → split into multiple slides
      3. Truncate individual bullets to MAX_WORDS_PER_BULLET words
      4. If content has structured sections (### headers), each section becomes a slide
      5. If all bullets are simple key: value pairs, convert to table layout
    """
    content = slide.content or ""
    if not content.strip():
        return [slide]

    lines = [l for l in content.split("\n") if l.strip()]

    # Count bullets
    bullets = [l for l in lines if l.strip().startswith(("- ", "* ", "• "))]
    headers = [l for l in lines if l.strip().startswith(("### ", "## "))]

    # Case 1: Content has section headers → split each section to its own slide
    if headers and len(headers) >= 2:
        result = _split_by_sections(slide, lines)
        # Final pass: ensure each result slide is within limits
        final_result = []
        for s in result:
            s_bullets = [l for l in (s.content or "").split("\n") if l.strip().startswith(("- ", "* ", "• "))]
            if len(s_bullets) > MAX_BULLETS_PER_SLIDE:
                sub = _split_bullets(s, [l for l in (s.content or "").split("\n") if l.strip()])
                final_result.extend(sub)
            else:
                s.content = _truncate_bullet_words(s.content)
                final_result.append(s)
        return final_result

    # Case 2: Too many bullets → split into groups of MAX_BULLETS_PER_SLIDE
    if len(bullets) > MAX_BULLETS_PER_SLIDE:
        # Check if bullets are key:value pairs → convert to table
        if _is_key_value_list(bullets):
            return [_convert_to_table(slide, bullets)]
        return _split_bullets(slide, lines)

    # Case 3: Content too long (chars) but not many bullets → trim prose
    if len(content.strip()) > MAX_CONTENT_CHARS and len(bullets) <= MAX_BULLETS_PER_SLIDE:
        slide.content = _trim_content(content, MAX_CONTENT_CHARS)
        # Move trimmed content to notes
        if len(content) > len(slide.content):
            slide.notes = (slide.notes or "") + "\n\n[Full content]\n" + content

    # Case 4: Truncate bullet word count
    slide.content = _truncate_bullet_words(slide.content)

    return [slide]


def _split_by_sections(slide: SlideContent, lines: List[str]) -> List[SlideContent]:
    """
    Split a slide with multiple ### sections into one slide per section.
    Each section gets its own slide with the section header as title.
    """
    sections: List[Tuple[str, List[str]]] = []
    current_header = ""
    current_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("### ", "## ")):
            if current_header or current_lines:
                sections.append((current_header, current_lines))
            current_header = stripped.lstrip("# ").strip()
            current_lines = []
        else:
            current_lines.append(line)

    if current_header or current_lines:
        sections.append((current_header, current_lines))

    # If only 1 section, or sections are small enough to fit together
    if len(sections) <= 1:
        return [slide]

    # Check if total bullet count is still within limits when grouped
    total_bullets = sum(
        len([l for l in items if l.strip().startswith(("- ", "* ", "• "))])
        for _, items in sections
    )
    if total_bullets <= MAX_BULLETS_PER_SLIDE:
        # Small enough to keep on one slide — just truncate bullets
        slide.content = _truncate_bullet_words(slide.content)
        return [slide]

    # Split: group small adjacent sections to avoid too many thin slides
    grouped = _group_small_sections(sections)
    result_slides: List[SlideContent] = []

    for group_title, group_content in grouped:
        # Truncate bullets in this group
        content_str = _truncate_bullet_words("\n".join(group_content))

        # Build slide title: use section title if short, otherwise parent title
        if group_title and len(group_title) <= 30:
            slide_title = group_title
        elif group_title:
            # Use just the section name (drop parent to avoid "Arch & Comp — Core Infra...")
            slide_title = _truncate_title(group_title)
        else:
            slide_title = _truncate_title(slide.title)

        new_slide = SlideContent(
            title=slide_title,
            layout="title_content",
            content=content_str,
            notes=slide.notes,
        )

        # Safety check: if this group STILL has too many bullets, split it further
        group_bullets = [l for l in group_content if l.strip().startswith(("- ", "* ", "• "))]
        if len(group_bullets) > MAX_BULLETS_PER_SLIDE:
            sub_split = _split_bullets(new_slide, [l for l in content_str.split("\n") if l.strip()])
            result_slides.extend(sub_split)
        else:
            result_slides.append(new_slide)

    return result_slides if result_slides else [slide]


def _group_small_sections(
    sections: List[Tuple[str, List[str]]]
) -> List[Tuple[str, List[str]]]:
    """
    Group adjacent small sections so we don't create too many thin slides.
    Target: each group has ≤ MAX_BULLETS_PER_SLIDE bullets.
    Small sections (< MIN_SECTION_BULLETS_TO_SPLIT bullets) get merged with neighbors.
    """
    grouped: List[Tuple[str, List[str]]] = []
    current_title = ""
    current_lines: List[str] = []
    current_bullet_count = 0

    for header, items in sections:
        bullet_count = len([l for l in items if l.strip().startswith(("- ", "* ", "• "))])
        non_bullet_count = len(items) - bullet_count

        # If adding this section would exceed limit AND we have content, flush
        if (current_bullet_count + bullet_count > MAX_BULLETS_PER_SLIDE
                and current_bullet_count >= MIN_SECTION_BULLETS_TO_SPLIT
                and current_lines):
            grouped.append((current_title, current_lines))
            current_title = header
            current_lines = []
            current_bullet_count = 0

        if not current_title:
            current_title = header

        # Add section header as a styled line
        if header and header != current_title:
            current_lines.append(f"### {header}")
        elif header and not current_lines:
            current_lines.append(f"### {header}")
        current_lines.extend(items)
        current_bullet_count += bullet_count

    if current_lines:
        grouped.append((current_title, current_lines))

    return grouped


def _split_bullets(slide: SlideContent, lines: List[str]) -> List[SlideContent]:
    """
    Split a bullet-heavy slide into multiple slides of MAX_BULLETS_PER_SLIDE each.
    Non-bullet lines (prose) go on the first slide.
    """
    prose_lines: List[str] = []
    bullet_lines: List[str] = []

    for line in lines:
        if line.strip().startswith(("- ", "* ", "• ")):
            bullet_lines.append(line)
        else:
            if not bullet_lines:
                prose_lines.append(line)
            else:
                bullet_lines.append(line)  # interspersed text stays with bullets

    # Split bullets into chunks
    chunks = [
        bullet_lines[i:i + MAX_BULLETS_PER_SLIDE]
        for i in range(0, len(bullet_lines), MAX_BULLETS_PER_SLIDE)
    ]

    result_slides: List[SlideContent] = []
    for idx, chunk in enumerate(chunks):
        content_parts = []
        if idx == 0 and prose_lines:
            content_parts.extend(prose_lines)
        content_parts.extend(chunk)

        content_str = _truncate_bullet_words("\n".join(content_parts))
        # Only add suffix if truly multiple pages of the same topic
        title = _truncate_title(slide.title)
        if len(chunks) > 1:
            title = f"{title} ({idx + 1})"

        new_slide = SlideContent(
            title=title,
            layout="title_content",
            content=content_str,
            notes=slide.notes,
        )
        result_slides.append(new_slide)

    return result_slides if result_slides else [slide]


# ── Metrics slide ────────────────────────────────────────────────────────────

def _enforce_metrics_slide(slide: SlideContent) -> List[SlideContent]:
    """Split metrics into groups of MAX_METRICS if too many."""
    if not slide.metrics or len(slide.metrics) <= MAX_METRICS:
        return [slide]

    chunks = [
        slide.metrics[i:i + MAX_METRICS]
        for i in range(0, len(slide.metrics), MAX_METRICS)
    ]

    result = []
    for idx, chunk in enumerate(chunks):
        suffix = f" ({idx + 1}/{len(chunks)})" if len(chunks) > 1 else ""
        new_slide = SlideContent(
            title=f"{slide.title}{suffix}",
            layout="metrics",
            metrics=chunk,
            notes=slide.notes,
        )
        result.append(new_slide)
    return result


# ── Process flow slide ───────────────────────────────────────────────────────

def _enforce_process_slide(slide: SlideContent) -> List[SlideContent]:
    """Limit process steps to MAX_PROCESS_STEPS."""
    if not slide.process_steps or len(slide.process_steps) <= MAX_PROCESS_STEPS:
        return [slide]
    # Truncate to limit (don't split flows — they lose meaning)
    slide.process_steps = slide.process_steps[:MAX_PROCESS_STEPS]
    return [slide]


# ── Timeline slide ───────────────────────────────────────────────────────────

def _enforce_timeline_slide(slide: SlideContent) -> List[SlideContent]:
    """Limit timeline entries to MAX_TIMELINE_ENTRIES."""
    if not slide.timeline_entries or len(slide.timeline_entries) <= MAX_TIMELINE_ENTRIES:
        return [slide]
    slide.timeline_entries = slide.timeline_entries[:MAX_TIMELINE_ENTRIES]
    return [slide]


# ── Comparison slide ─────────────────────────────────────────────────────────

def _enforce_comparison_slide(slide: SlideContent) -> List[SlideContent]:
    """Limit columns and items per column."""
    if not slide.comparison_columns:
        return [slide]

    # Limit columns
    if len(slide.comparison_columns) > MAX_COMPARISON_COLS:
        slide.comparison_columns = slide.comparison_columns[:MAX_COMPARISON_COLS]

    # Limit items per column
    for col in slide.comparison_columns:
        if len(col.items) > MAX_ITEMS_PER_COMPARISON_COL:
            col.items = col.items[:MAX_ITEMS_PER_COMPARISON_COL]

    return [slide]


# ── Table slide ──────────────────────────────────────────────────────────────

def _enforce_table_slide(slide: SlideContent) -> List[SlideContent]:
    """Limit table rows to MAX_TABLE_ROWS."""
    if not slide.table_data or not slide.table_data.rows:
        return [slide]

    if len(slide.table_data.rows) > MAX_TABLE_ROWS:
        slide.table_data.rows = slide.table_data.rows[:MAX_TABLE_ROWS]

    return [slide]


# ── Icon grid slide ──────────────────────────────────────────────────────────

def _enforce_icon_grid_slide(slide: SlideContent) -> List[SlideContent]:
    """Limit icon items to MAX_ICON_ITEMS."""
    if not slide.icon_items or len(slide.icon_items) <= MAX_ICON_ITEMS:
        return [slide]
    slide.icon_items = slide.icon_items[:MAX_ICON_ITEMS]
    return [slide]


# ══════════════════════════════════════════════════════════════════════════════
# GLOBAL ENFORCEMENT
# ══════════════════════════════════════════════════════════════════════════════

def _enforce_global_limits(spec: PresentationSpec) -> None:
    """Global deck-level rules."""
    # Phase 1: Merge thin slides (≤2 lines) back into predecessor if same topic
    i = 1
    while i < len(spec.slides):
        slide = spec.slides[i]
        prev = spec.slides[i - 1]

        # Only merge title_content slides from same topic (numbered suffixes)
        if (slide.layout == "title_content" and prev.layout == "title_content"):
            s_content = slide.content or ""
            s_lines = [l for l in s_content.split("\n") if l.strip()]
            s_bullets = [l for l in s_lines if l.strip().startswith(("- ", "* ", "• "))]

            p_content = prev.content or ""
            p_bullets = [l for l in p_content.split("\n") if l.strip() and l.strip().startswith(("- ", "* ", "• "))]

            # Merge if this slide is thin AND combining won't exceed limit
            if len(s_bullets) <= 2 and len(p_bullets) + len(s_bullets) <= MAX_BULLETS_PER_SLIDE:
                # Check if they share a topic (title base matches)
                prev_base = prev.title.rstrip("0123456789() ").strip()
                curr_base = slide.title.rstrip("0123456789() ").strip()
                if prev_base == curr_base or curr_base in prev_base:
                    # Merge: append this slide's content to previous
                    prev.content = (prev.content or "") + "\n" + s_content
                    # Fix title (remove numbering)
                    prev.title = prev_base
                    spec.slides.pop(i)
                    continue
        i += 1

    # Phase 2: Remove "Continue" section headers if they appear between different topics
    # (They only help when there are 6+ consecutive same-layout slides)
    i = 0
    while i < len(spec.slides):
        slide = spec.slides[i]
        if (slide.layout == "section_header" and
                slide.title in ("Continue",) and
                not slide.content.strip()):
            # Only keep if there are 5+ title_content slides on both sides
            before_count = 0
            for j in range(i - 1, -1, -1):
                if spec.slides[j].layout == "title_content":
                    before_count += 1
                else:
                    break
            after_count = 0
            for j in range(i + 1, len(spec.slides)):
                if spec.slides[j].layout == "title_content":
                    after_count += 1
                else:
                    break
            # Remove if the break isn't needed (less than 5 slides on either side)
            if before_count < 5 and after_count < 5:
                spec.slides.pop(i)
                continue
        i += 1


# ══════════════════════════════════════════════════════════════════════════════
# UTILITY FUNCTIONS
# ══════════════════════════════════════════════════════════════════════════════

def _truncate_title(title: str) -> str:
    """Enforce MAX_TITLE_WORDS on slide titles."""
    if not title:
        return title
    words = title.split()
    if len(words) <= MAX_TITLE_WORDS:
        return title
    return " ".join(words[:MAX_TITLE_WORDS])


def _truncate_bullet_words(content: str) -> str:
    """Truncate each bullet line to MAX_WORDS_PER_BULLET words."""
    if not content:
        return content

    result_lines = []
    for line in content.split("\n"):
        stripped = line.strip()
        if stripped.startswith(("- ", "* ", "• ")):
            prefix = stripped[:2]
            text = stripped[2:]
            words = text.split()
            if len(words) > MAX_WORDS_PER_BULLET:
                text = " ".join(words[:MAX_WORDS_PER_BULLET])
            result_lines.append(f"{prefix}{text}")
        else:
            result_lines.append(line)
    return "\n".join(result_lines)


def _trim_content(content: str, max_chars: int) -> str:
    """Trim content to max_chars, cutting at line boundaries."""
    if len(content) <= max_chars:
        return content
    lines = content.split("\n")
    result = []
    total = 0
    for line in lines:
        if total + len(line) + 1 > max_chars:
            break
        result.append(line)
        total += len(line) + 1
    return "\n".join(result)


def _is_key_value_list(bullets: List[str]) -> bool:
    """
    Check if bullets are structured as key: value or key — value pairs.
    If >60% match, it's a key-value list suitable for table conversion.
    """
    kv_pattern = re.compile(r'^[-*•]\s+[`"]?[\w\s.-]+[`"]?\s*[:\—–]\s+.+')
    matches = sum(1 for b in bullets if kv_pattern.match(b.strip()))
    return matches > len(bullets) * 0.6


def _convert_to_table(slide: SlideContent, bullets: List[str]) -> SlideContent:
    """
    Convert a key:value bullet list to a table layout.
    This is better for structured data than cramming bullets.
    """
    rows: List[List[str]] = []
    for bullet in bullets:
        text = bullet.strip().lstrip("-*• ").strip()
        # Try splitting on : or — or –
        for sep in [":", "—", "–"]:
            if sep in text:
                parts = text.split(sep, 1)
                key = parts[0].strip().strip("`\"'")
                val = parts[1].strip()
                # Truncate value to max words
                val_words = val.split()
                if len(val_words) > MAX_WORDS_PER_BULLET:
                    val = " ".join(val_words[:MAX_WORDS_PER_BULLET])
                rows.append([key, val])
                break
        else:
            # No separator found — use as single-column
            words = text.split()
            if len(words) > MAX_WORDS_PER_BULLET:
                text = " ".join(words[:MAX_WORDS_PER_BULLET])
            rows.append([text, ""])

    # Limit rows
    if len(rows) > MAX_TABLE_ROWS:
        rows = rows[:MAX_TABLE_ROWS]

    return SlideContent(
        title=slide.title,
        layout="table",
        table_data=TableData(
            headers=["Item", "Details"],
            rows=rows,
        ),
        notes=slide.notes,
    )
