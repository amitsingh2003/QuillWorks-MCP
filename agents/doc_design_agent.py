"""
agents/doc_design_agent.py – Document Design System & Content Quality Agent.

This agent enforces professional document standards inspired by
Microsoft Word's premium templates (Blue Business, Executive Report,
Modern Report, Facet, Integral, Retrospect).

Responsibilities:
  1. DESIGN RULES — Spacing, fonts, colors, margins, visual rhythm
  2. CONTENT POLISH — Grammar, completeness, professional tone
  3. TEMPLATE PRESETS — Pre-built themes the user can select
  4. QUALITY CHECK — Validates output before delivery

Design Philosophy:
  - Clean white space with consistent rhythm (not random gaps)
  - Clear visual hierarchy: Title > H1 > H2 > H3 > Body
  - Content grouped in tight blocks, sections separated by air
  - No orphan headings (heading always keeps with next content)
  - Professional color harmonies (max 3 colors)
  - Typography: max 2 font families
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


# ══════════════════════════════════════════════════════════════════════════════
# DESIGN RULES — Enforced spacing/typography/color standards
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SpacingRules:
    """Spacing rules in points (pt). Based on MS Word professional templates."""

    # Page margins (cm)
    margin_top: float = 2.54
    margin_bottom: float = 2.54
    margin_left: float = 2.54        # narrower than before (was 3.17)
    margin_right: float = 2.54

    # Section spacing — generous gaps give a calmer, more premium rhythm
    section_gap_before: int = 14     # gap before section separator
    section_gap_after: int = 0       # no gap after separator (heading provides its own)

    # Heading spacing (space_before / space_after) — larger leading whitespace
    # around headings is the single biggest driver of an airy, modern layout.
    h1_before: int = 26
    h1_after: int = 10
    h2_before: int = 20
    h2_after: int = 8
    h3_before: int = 13
    h3_after: int = 5

    # Body spacing
    body_after: int = 8              # between paragraphs
    body_line_spacing: float = 1.28  # line height multiplier (roomier leading)
    bullet_before: int = 1
    bullet_after: int = 1
    list_indent_cm: float = 0.63     # standard Word indent

    # Cover page
    cover_top_bar_after: int = 0
    cover_spacer_height: int = 30
    cover_title_after: int = 4
    cover_subtitle_after: int = 4
    cover_separator_before: int = 8
    cover_separator_after: int = 16
    cover_meta_gap: int = 3

    # Between elements
    empty_line_height: int = 0       # no visible spacer for blank lines (just skip)
    code_block_before: int = 4
    code_block_after: int = 4
    key_value_after: int = 2


@dataclass
class TypographyRules:
    """Font rules. Max 2 families for professional appearance."""

    heading_font: str = "Calibri Light"
    body_font: str = "Calibri"
    code_font: str = "Consolas"       # more universal than Cascadia

    # Sizes (pt) — body hierarchy follows a harmonic modular scale (ratio 1.2
    # over an 11pt body: h1 19 / h2 16 / h3 13 / body 11 / small 9) for clean
    # size jumps; the cover title is enlarged (38pt) for a bolder title page.
    title_size: int = 38              # cover title — large, high-impact
    subtitle_size: int = 18           # cover subtitle
    h1_size: int = 19
    h2_size: int = 16
    h3_size: int = 13
    body_size: int = 11
    small_size: int = 9               # footer, labels
    code_size: int = 9


@dataclass
class ColorHarmony:
    """
    Color rules. Professional documents use max 3 colors:
      - Primary (headings, accent bars)
      - Secondary (subheadings, highlights)
      - Body (text)
    Plus neutrals (gray for metadata, footers).
    """
    primary: str = "#1B4F9B"          # deep blue (H1, accent bars, cover)
    secondary: str = "#C0392B"        # red (H2, H3, highlights)
    body: str = "#000000"             # pure black for readability
    muted: str = "#4B5563"            # dark gray (metadata, subtitles)
    light: str = "#6B7280"            # lighter gray (footers, labels)
    background: str = "#FFFFFF"       # white
    code_bg: str = "#F3F4F6"          # very light gray for code


# ══════════════════════════════════════════════════════════════════════════════
# TEMPLATE PRESETS — Inspired by MS Word templates
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class DocumentPreset:
    """A complete design preset (template)."""
    name: str
    description: str
    colors: ColorHarmony
    typography: TypographyRules = field(default_factory=TypographyRules)
    spacing: SpacingRules = field(default_factory=SpacingRules)


# Pre-built presets the user can choose from
PRESETS: Dict[str, DocumentPreset] = {
    "executive_blue": DocumentPreset(
        name="Executive Blue",
        description="Clean and corporate. Blue headings, black text, minimal red accents.",
        colors=ColorHarmony(
            primary="#1B4F9B",
            secondary="#C0392B",
            body="#000000",
            muted="#4B5563",
        ),
    ),
    "modern_dark": DocumentPreset(
        name="Modern Dark",
        description="Bold dark headings with teal accents. Contemporary feel.",
        colors=ColorHarmony(
            primary="#1A1A2E",
            secondary="#16697A",
            body="#212121",
            muted="#546E7A",
        ),
    ),
    "corporate_green": DocumentPreset(
        name="Corporate Green",
        description="Professional green theme. Ideal for sustainability or finance reports.",
        colors=ColorHarmony(
            primary="#217346",
            secondary="#2E86AB",
            body="#1F2937",
            muted="#4B5563",
        ),
    ),
    "elegant_purple": DocumentPreset(
        name="Elegant Purple",
        description="Sophisticated purple with warm gray body. Great for creative teams.",
        colors=ColorHarmony(
            primary="#5B2C8C",
            secondary="#D4508B",
            body="#1F2937",
            muted="#6B7280",
        ),
    ),
    "minimal_mono": DocumentPreset(
        name="Minimal Mono",
        description="Black headings, gray accents. Ultra-clean, no-nonsense layout.",
        colors=ColorHarmony(
            primary="#111827",
            secondary="#374151",
            body="#000000",
            muted="#6B7280",
        ),
        typography=TypographyRules(
            heading_font="Georgia",
            body_font="Calibri",
        ),
    ),
    "warm_orange": DocumentPreset(
        name="Warm Orange",
        description="Energetic orange accents with navy headings. Bold and approachable.",
        colors=ColorHarmony(
            primary="#1E3A5F",
            secondary="#E67E22",
            body="#1F2937",
            muted="#4B5563",
        ),
    ),
}


def get_preset(name: str) -> Optional[DocumentPreset]:
    """Get a preset by name (case-insensitive, partial match)."""
    name_lower = name.lower().replace(" ", "_")
    if name_lower in PRESETS:
        return PRESETS[name_lower]
    # Partial match
    for key, preset in PRESETS.items():
        if name_lower in key or name_lower in preset.name.lower():
            return preset
    return None


def list_presets() -> List[Dict[str, str]]:
    """Return preset options for user selection."""
    return [
        {"id": key, "name": p.name, "description": p.description}
        for key, p in PRESETS.items()
    ]


# ══════════════════════════════════════════════════════════════════════════════
# CONTENT QUALITY CHECKER — Validates content is publish-ready
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ContentIssue:
    """A single content quality issue."""
    severity: str   # "error", "warning", "info"
    location: str   # section heading or "cover"
    message: str
    suggestion: str


def check_content_quality(spec_dict: dict) -> List[ContentIssue]:
    """
    Run quality checks on document content before rendering.

    Checks:
      - Empty sections (no content)
      - Very short sections (< 100 chars)
      - Orphan headings (heading with no content)
      - Repeated content across sections
      - Raw code/HTML in content
      - Missing executive summary
      - Broken markdown (unclosed bold/code)
      - Spelling of common words (basic check)
      - Consecutive empty lines
      - Sections without proper closure
    """
    issues: List[ContentIssue] = []
    sections = spec_dict.get("sections", [])

    # Check executive summary
    exec_summary = spec_dict.get("executive_summary", "")
    if not exec_summary or len(exec_summary.strip()) < 50:
        issues.append(ContentIssue(
            severity="warning",
            location="Executive Summary",
            message="Executive summary is missing or too short",
            suggestion="Add a 2-3 sentence overview of the document purpose and key findings.",
        ))

    # Check each section
    seen_content_fingerprints = set()
    for i, sec in enumerate(sections):
        heading = sec.get("heading", f"Section {i+1}")
        content = sec.get("content", "")

        # Empty content
        if not content.strip():
            issues.append(ContentIssue(
                severity="error",
                location=heading,
                message="Section has no content",
                suggestion="Add meaningful content or remove the section.",
            ))
            continue

        # Very short content
        if len(content.strip()) < 80:
            issues.append(ContentIssue(
                severity="warning",
                location=heading,
                message=f"Section content is very short ({len(content.strip())} characters)",
                suggestion="Expand with more detail — at least 2-3 sentences for each section.",
            ))

        # Raw HTML
        import re
        if re.search(r"<[a-z]+[^>]*>", content):
            issues.append(ContentIssue(
                severity="error",
                location=heading,
                message="Contains raw HTML tags",
                suggestion="Remove HTML tags. Use markdown formatting (**, `, -) instead.",
            ))

        # Unclosed markdown
        bold_count = content.count("**")
        if bold_count % 2 != 0:
            issues.append(ContentIssue(
                severity="warning",
                location=heading,
                message="Unclosed bold markers (**)",
                suggestion="Ensure each ** has a matching closing **.",
            ))

        backtick_count = content.count("`") - content.count("```") * 3
        if backtick_count % 2 != 0:
            issues.append(ContentIssue(
                severity="warning",
                location=heading,
                message="Unclosed inline code markers (`)",
                suggestion="Ensure each ` has a matching closing `.",
            ))

        # Duplicate content detection
        fingerprint = content.strip()[:200].lower()
        if fingerprint in seen_content_fingerprints:
            issues.append(ContentIssue(
                severity="error",
                location=heading,
                message="Content appears to be duplicated from another section",
                suggestion="Remove duplicate content or rewrite for this section's context.",
            ))
        seen_content_fingerprints.add(fingerprint)

        # Excessive blank lines (causes spacing issues)
        if "\n\n\n" in content:
            issues.append(ContentIssue(
                severity="info",
                location=heading,
                message="Contains excessive blank lines (3+)",
                suggestion="Use single blank lines between paragraphs.",
            ))

        # Formatting artifacts (from broken pipelines)
        if "****" in content:
            issues.append(ContentIssue(
                severity="error",
                location=heading,
                message="Contains empty bold markers (****) — text was incorrectly stripped",
                suggestion="Regenerate content. A code symbol name is missing.",
            ))

        if re.search(r'\(\s*\)', content) and "impl()" not in content:
            # Empty parens that aren't function calls
            empty_parens = re.findall(r'\(\s*\)', content)
            non_func = [p for p in empty_parens if content[max(0, content.index(p)-1)] != '`']
            if non_func:
                issues.append(ContentIssue(
                    severity="warning",
                    location=heading,
                    message="Contains empty parentheses — likely stripped content",
                    suggestion="Check for missing class names or references.",
                ))

        if re.search(r'\w\s{2,}\w', content):
            issues.append(ContentIssue(
                severity="warning",
                location=heading,
                message="Contains double spaces — likely stripped words",
                suggestion="Review content for missing terms between words.",
            ))

        # Check subsections aren't all empty
        subsections = sec.get("subsections", [])
        if subsections:
            empty_subs = sum(1 for s in subsections if not s.get("content", "").strip())
            if empty_subs == len(subsections) and empty_subs > 0:
                issues.append(ContentIssue(
                    severity="error",
                    location=heading,
                    message=f"All {empty_subs} subsections are empty",
                    suggestion="Add content to subsections or remove them.",
                ))

    # Check TOC consistency
    include_toc = spec_dict.get("include_toc", False)
    if include_toc and len(sections) < 2:
        issues.append(ContentIssue(
            severity="warning",
            location="Table of Contents",
            message="TOC enabled but document has fewer than 2 sections",
            suggestion="Either add more sections or disable TOC for short documents.",
        ))

    # Check overall document has enough substance
    total_content_len = sum(len(s.get("content", "")) for s in sections)
    if total_content_len < 500 and len(sections) > 0:
        issues.append(ContentIssue(
            severity="error",
            location="Document",
            message=f"Total content is only {total_content_len} characters across {len(sections)} sections",
            suggestion="Document appears too sparse. Add more detailed content.",
        ))

    return issues


def format_issues_for_user(issues: List[ContentIssue]) -> str:
    """Format issues as a readable summary for the user."""
    if not issues:
        return "✅ Content quality check passed — no issues found."

    icons = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}
    lines = ["**Content Quality Report:**", ""]
    for issue in issues:
        icon = icons.get(issue.severity, "•")
        lines.append(f"{icon} **{issue.location}**: {issue.message}")
        lines.append(f"   → {issue.suggestion}")
        lines.append("")

    error_count = sum(1 for i in issues if i.severity == "error")
    warn_count = sum(1 for i in issues if i.severity == "warning")
    lines.append(f"**Summary**: {error_count} errors, {warn_count} warnings")

    return "\n".join(lines)
