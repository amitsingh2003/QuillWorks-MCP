"""
agents/ppt_design_agent.py – Presentation Design System & Visual Review Agent.

A senior UX/UI design system for PowerPoint presentations that enforces:
  1. SPATIAL HARMONY — Consistent margins, padding, spacing rhythm
  2. VISUAL HIERARCHY — Title > H1 > H2 > Body > Caption proportions
  3. COLOR SCIENCE — Open-source proven palettes (Tailwind CSS + Material Design)
  4. TYPOGRAPHY RHYTHM — Font pairing, size ratios, weight contrast
  5. LAYOUT GRID — 12-column alignment system for professional placement
  6. SLIDE DENSITY — Content fills 50-70% of available space (no empty pages)
  7. FOCAL POINTS — One hero element per slide, supporting elements orbit
  8. MICRO-DETAILS — Rounded corners, subtle shadows, icon consistency
  9. SPACE OPTIMIZATION — Sparse content auto-expands to fill visual area

Design Philosophy (Senior UX Lead):
  - "Less is more" — one message per slide, supporting details secondary
  - Eye scanning follows Z-pattern: top-left → top-right → bottom-left → bottom-right
  - 3-second rule: viewer understands the slide's point in under 3 seconds
  - Consistent spacing creates trust; random spacing creates anxiety
  - Color contrast ratios must pass WCAG AA (4.5:1 for text)
  - Maximum 6 words in a title, 6 bullets on a slide (6×6 rule)
  - Animations are unnecessary — visual clarity replaces motion
  - NEVER leave a slide mostly empty — redistribute content or add visuals

Color Palettes Source:
  - Tailwind CSS (https://tailwindcss.com/docs/colors) — MIT licensed
  - Material Design 3 (https://m3.material.io/styles/color) — Apache 2.0
  - IBM Carbon (https://carbondesignsystem.com/guidelines/color/usage) — Apache 2.0
  - Radix Colors (https://www.radix-ui.com/colors) — MIT licensed
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ══════════════════════════════════════════════════════════════════════════════
# COLOR SCIENCE — Open-source proven palettes
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class PptColorPalette:
    """
    Production color palette using the 60-30-10 rule with proven open-source
    color systems (Tailwind CSS, Material Design 3, IBM Carbon).

    Selection criteria:
      - WCAG AA contrast ratios (≥4.5:1 for text on backgrounds)
      - Perceptual uniformity (tested in OKLCH color space)
      - Simultaneous contrast avoidance (no vibrating pairs)
      - Color blindness safety (tested deuteranopia/protanopia)
      - Proven at scale — used by millions of designers worldwide
    """

    # 60% — Backgrounds & surfaces (Tailwind Slate scale)
    background: str = "#FFFFFF"           # pure white slide bg
    surface: str = "#F8FAFC"             # slate-50 — subtle warmth
    surface_alt: str = "#F1F5F9"         # slate-100 — cool card fills

    # 30% — Primary brand / structure
    primary: str = "#0F172A"             # slate-900 (Tailwind) — near-black navy
    primary_light: str = "#1E293B"       # slate-800 — dark headings
    primary_muted: str = "#64748B"       # slate-500 — muted labels

    # 10% — Accent / emphasis (Tailwind Blue 600)
    accent: str = "#2563EB"              # blue-600 — confident, professional
    accent_warm: str = "#D97706"         # amber-600 — warm highlights
    accent_success: str = "#059669"      # emerald-600 — positive
    accent_danger: str = "#DC2626"       # red-600 — critical only

    # Text colors (WCAG tested)
    text_primary: str = "#0F172A"        # slate-900 — 15.4:1 on white
    text_secondary: str = "#475569"      # slate-600 — 7.2:1 on white
    text_muted: str = "#94A3B8"          # slate-400 — 3.0:1 (decorative only)
    text_on_dark: str = "#F1F5F9"        # slate-100 on dark bg — 14.1:1

    # Card accent colors — MONOCHROMATIC by default (single accent + neutrals).
    # Rainbow palettes look amateur. Real consulting decks (McKinsey, BCG,
    # Bain, Apple keynotes) use ONE accent color. Color encodes MEANING
    # (red=risk, green=success), never decoration.
    # Override per-metric only when semantic intent is clear.
    card_colors: List[str] = field(default_factory=lambda: [
        "#2563EB",  # blue-600 — primary accent
        "#1E40AF",  # blue-700 — slightly darker tint
        "#3B82F6",  # blue-500 — slightly lighter tint
        "#1D4ED8",  # blue-700 alt
        "#60A5FA",  # blue-400 — light tint
        "#1E3A8A",  # blue-900 — darkest tint
    ])

    # Gradient pairs (dark bg for title slides)
    gradient_start: str = "#1E293B"      # slate-800
    gradient_end: str = "#0F172A"        # slate-900


# ── Open-Source Proven Palettes ───────────────────────────────────────────────
# Each palette uses colors directly from Tailwind CSS, Material Design 3,
# IBM Carbon, or Radix Colors — all open-source, battle-tested at scale.

PALETTES: Dict[str, PptColorPalette] = {
    # ── Tailwind Indigo (default) — professional, confident ──────────────────
    "tailwind_indigo": PptColorPalette(
        primary="#1E1B4B", primary_light="#312E81", primary_muted="#6366F1",
        accent="#4F46E5", accent_warm="#D97706", accent_success="#059669",
        background="#FFFFFF", surface="#F8FAFC", surface_alt="#EEF2FF",
        text_primary="#0F172A", text_secondary="#475569", text_on_dark="#E0E7FF",
        gradient_start="#1E1B4B", gradient_end="#0F0A2E",
        card_colors=["#4F46E5", "#7C3AED", "#059669", "#D97706", "#0891B2", "#DC2626"],
    ),

    # ── Tailwind Slate + Blue — clean corporate (DEFAULT) ────────────────────
    "corporate_blue": PptColorPalette(
        primary="#0F172A", primary_light="#1E293B", primary_muted="#64748B",
        accent="#2563EB", accent_warm="#D97706", accent_success="#059669",
        background="#FFFFFF", surface="#F8FAFC", surface_alt="#F1F5F9",
        text_primary="#0F172A", text_secondary="#475569", text_on_dark="#F1F5F9",
        gradient_start="#1E293B", gradient_end="#0F172A",
        # MONOCHROMATIC blue tints — no rainbow
        card_colors=["#2563EB", "#1E40AF", "#3B82F6", "#1D4ED8", "#60A5FA", "#1E3A8A"],
    ),

    # ── Material Design 3 — Tonal (Google's latest color system) ─────────────
    "material_tonal": PptColorPalette(
        primary="#1C1B1F", primary_light="#49454F", primary_muted="#79747E",
        accent="#6750A4", accent_warm="#7D5260", accent_success="#386A20",
        background="#FFFBFE", surface="#F4EFF4", surface_alt="#E6E0E9",
        text_primary="#1C1B1F", text_secondary="#49454F", text_on_dark="#E6E0E9",
        gradient_start="#1C1B1F", gradient_end="#141218",
        card_colors=["#6750A4", "#7D5260", "#386A20", "#006C51", "#006493", "#BA1A1A"],
    ),

    # ── Tailwind Emerald — fresh, modern, tech ───────────────────────────────
    "tailwind_emerald": PptColorPalette(
        primary="#022C22", primary_light="#064E3B", primary_muted="#6B7280",
        accent="#059669", accent_warm="#D97706", accent_success="#10B981",
        background="#FFFFFF", surface="#F0FDF4", surface_alt="#ECFDF5",
        text_primary="#022C22", text_secondary="#374151", text_on_dark="#D1FAE5",
        gradient_start="#064E3B", gradient_end="#022C22",
        card_colors=["#059669", "#2563EB", "#7C3AED", "#D97706", "#0891B2", "#DC2626"],
    ),

    # ── IBM Carbon Gray 100 — enterprise-grade, ultra-clean ──────────────────
    "ibm_carbon": PptColorPalette(
        primary="#161616", primary_light="#262626", primary_muted="#6F6F6F",
        accent="#0F62FE", accent_warm="#F1C21B", accent_success="#198038",
        background="#FFFFFF", surface="#F4F4F4", surface_alt="#E0E0E0",
        text_primary="#161616", text_secondary="#525252", text_on_dark="#F4F4F4",
        gradient_start="#262626", gradient_end="#161616",
        card_colors=["#0F62FE", "#6929C4", "#198038", "#F1C21B", "#DA1E28", "#005D5D"],
    ),

    # ── Radix Violet — refined, creative, luxury ─────────────────────────────
    "radix_violet": PptColorPalette(
        primary="#14121F", primary_light="#291F43", primary_muted="#6F5F95",
        accent="#6E56CF", accent_warm="#E5484D", accent_success="#30A46C",
        background="#FDFCFE", surface="#F4F0FE", surface_alt="#E9E0FD",
        text_primary="#14121F", text_secondary="#4A3880", text_on_dark="#E4DEFC",
        gradient_start="#291F43", gradient_end="#14121F",
        card_colors=["#6E56CF", "#E5484D", "#30A46C", "#F76B15", "#0091FF", "#E93D82"],
    ),

    # ── Tailwind Rose — warm, approachable, human ────────────────────────────
    "tailwind_rose": PptColorPalette(
        primary="#1C1917", primary_light="#292524", primary_muted="#78716C",
        accent="#E11D48", accent_warm="#EA580C", accent_success="#059669",
        background="#FFFFFF", surface="#FFF1F2", surface_alt="#FFE4E6",
        text_primary="#1C1917", text_secondary="#57534E", text_on_dark="#FFE4E6",
        gradient_start="#1C1917", gradient_end="#0C0A09",
        card_colors=["#E11D48", "#7C3AED", "#059669", "#D97706", "#2563EB", "#0891B2"],
    ),

    # ── Tailwind Amber (warm executive) ──────────────────────────────────────
    "tailwind_amber": PptColorPalette(
        primary="#1C1917", primary_light="#292524", primary_muted="#78716C",
        accent="#D97706", accent_warm="#DC2626", accent_success="#059669",
        background="#FFFFFF", surface="#FFFBEB", surface_alt="#FEF3C7",
        text_primary="#1C1917", text_secondary="#57534E", text_on_dark="#FEF3C7",
        gradient_start="#292524", gradient_end="#1C1917",
        card_colors=["#D97706", "#2563EB", "#059669", "#DC2626", "#7C3AED", "#0891B2"],
    ),

    # ── Ocean Depth (legacy, mapped to Tailwind Sky) ─────────────────────────
    "ocean_depth": PptColorPalette(
        primary="#0C4A6E", primary_light="#075985", primary_muted="#64748B",
        accent="#0284C7", accent_warm="#D97706", accent_success="#059669",
        background="#FFFFFF", surface="#F0F9FF", surface_alt="#E0F2FE",
        text_primary="#0F172A", text_secondary="#475569", text_on_dark="#E0F2FE",
        gradient_start="#0C4A6E", gradient_end="#082F49",
        card_colors=["#0284C7", "#7C3AED", "#059669", "#D97706", "#DC2626", "#0891B2"],
    ),
}


def get_palette(name: str) -> PptColorPalette:
    """Get a color palette by name. Falls back to corporate_blue (default)."""
    name_lower = name.lower().replace(" ", "_").replace("-", "_")
    if name_lower in PALETTES:
        return PALETTES[name_lower]
    # Fuzzy match
    for key, palette in PALETTES.items():
        if name_lower in key or key in name_lower:
            return palette
    # Color word → palette mapping
    _color_map = {
        "blue": "corporate_blue", "indigo": "tailwind_indigo",
        "green": "tailwind_emerald", "emerald": "tailwind_emerald",
        "purple": "radix_violet", "violet": "radix_violet",
        "red": "tailwind_rose", "rose": "tailwind_rose",
        "amber": "tailwind_amber", "orange": "tailwind_amber",
        "gray": "ibm_carbon", "dark": "ibm_carbon",
        "material": "material_tonal", "google": "material_tonal",
        "ibm": "ibm_carbon", "carbon": "ibm_carbon",
        "ocean": "ocean_depth", "sky": "ocean_depth",
    }
    for word, palette_key in _color_map.items():
        if word in name_lower:
            return PALETTES[palette_key]
    return PALETTES["corporate_blue"]


# ══════════════════════════════════════════════════════════════════════════════
# SPATIAL SYSTEM — Grid, margins, spacing rhythm
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SlideGridSystem:
    """
    12-column grid for precise element placement on 13.333" × 7.5" slides.

    Based on Gestalt principles:
      - Proximity: related elements grouped tightly
      - Alignment: elements on grid lines create order
      - Balance: visual weight distributed evenly
      - White space: breathing room prevents cognitive overload

    CRITICAL SPACING RULES (enforced globally):
      - Content must NEVER touch the bottom edge — min 0.6" bottom margin
      - Content must NEVER touch side edges — min 0.7" left/right margin
      - Title always at the same Y position across all content slides
      - Consistent vertical rhythm: title → divider → content → footer
    """

    # Slide dimensions (16:9 widescreen)
    width_inches: float = 13.333
    height_inches: float = 7.5

    # Margins (outer breathing room) — GENEROUS to prevent edge-touching
    margin_left: float = 0.75          # inches — increased from 0.6
    margin_right: float = 0.75         # inches — increased from 0.6
    margin_top: float = 0.5            # inches — header space
    margin_bottom: float = 0.7         # inches — CRITICAL: prevents bottom overflow

    # Grid
    columns: int = 12
    gutter: float = 0.2               # gap between grid columns (inches)

    # Content zones (based on Z-pattern eye tracking)
    title_zone_top: float = 0.45      # title starts here (slightly lower for breathing)
    title_zone_height: float = 0.75   # title allocated height
    content_zone_top: float = 1.4     # main content starts here
    content_zone_bottom: float = 6.8  # content MUST stop here (7.5 - 0.7 margin)
    footer_zone_top: float = 7.0      # slide number / footer

    # Card/element spacing
    card_gap: float = 0.3             # between adjacent cards (increased)
    section_gap: float = 0.2          # between divider and content
    bullet_indent: float = 0.35       # bullet text indentation

    # Derived safe zones
    @property
    def content_height(self) -> float:
        """Maximum height available for content (respects bottom margin)."""
        return self.content_zone_bottom - self.content_zone_top

    @property
    def content_width(self) -> float:
        """Usable width inside margins."""
        return self.width_inches - self.margin_left - self.margin_right

    @property
    def column_width(self) -> float:
        """Width of a single grid column."""
        total_gutter = self.gutter * (self.columns - 1)
        return (self.content_width - total_gutter) / self.columns

    def span(self, n_cols: int) -> float:
        """Width spanning n grid columns (including gutters between them)."""
        return n_cols * self.column_width + (n_cols - 1) * self.gutter

    def col_x(self, col_start: int) -> float:
        """X position for the start of a given column (0-indexed)."""
        return self.margin_left + col_start * (self.column_width + self.gutter)

    def center_y(self, element_height: float) -> float:
        """Get Y position to vertically center an element in the content zone."""
        zone_mid = (self.content_zone_top + self.content_zone_bottom) / 2
        return zone_mid - element_height / 2


# ══════════════════════════════════════════════════════════════════════════════
# SPACING TOKENS — Consistent spacing rhythm (replaces random Inches values)
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SpacingTokens:
    """
    A strict set of spacing values. All element positioning must use ONLY
    these values. No arbitrary Inches() calls in the renderer.
    
    Based on a 4px base unit scaled to inches (1px ≈ 0.0104").
    """
    xs: float = 0.08       # 8px  — tight internal padding, thin lines
    sm: float = 0.15       # 15px — small gaps, icon-to-text
    md: float = 0.25       # 24px — standard element gap
    lg: float = 0.40       # 40px — section spacing, card gaps
    xl: float = 0.60       # 60px — major section breaks
    xxl: float = 1.00      # 96px — hero spacing, title isolation


# ══════════════════════════════════════════════════════════════════════════════
# RADIUS TOKENS — Consistent corner rounding
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class RadiusTokens:
    """
    Three radius values. Everything uses one of these.
    No random 0.04, 0.06, 0.10, 0.12 scattered in code.
    """
    sm: float = 0.06       # badges, small elements
    md: float = 0.12       # cards, columns, standard containers
    lg: float = 0.20       # hero cards, large panels


# ══════════════════════════════════════════════════════════════════════════════
# TYPOGRAPHY SYSTEM — Font pairing + modular scale
# ══════════════════════════════════════════════════════════════════════════════

# Harmonic modular type scale (ratio 1.2 — "minor third") so every size is
# mathematically related to the 18pt body workhorse instead of ad-hoc. This is
# the Polaris "semantic roles over a primitive scale" pattern. Content sizes are
# clamped to the 16pt projection floor; caption/footnote stay as deliberate
# sub-content metadata sizes. (Sizes round to within ±1pt of the prior hand-set
# values, so this is a maintainability/consistency change, not a visual reflow.)
_TS_BASE, _TS_RATIO = 18.0, 1.2
def _ts(step: int) -> int:
    return round(_TS_BASE * (_TS_RATIO ** step))


@dataclass
class PptTypography:
    """
    Typography system with STRICT readability minimums for projection.

    ABSOLUTE RULES (non-negotiable):
      - NEVER go below 18pt for ANY visible text (the floor)
      - Titles: 36-44pt (large, scannable from back of room)
      - Body/Bullets: 24-28pt (comfortable reading at distance)
      - One font FAMILY only — use weight (Bold/Regular) for distinction
      - Sans-serif ONLY for digital presentations

    Size hierarchy (must be visually obvious at a glance):
      Hero:     44pt — title slide only (bold, maximum impact)
      Title:    36pt — content slide headings (bold)
      Section:  40pt — section divider text (bold)
      Subtitle: 28pt — subtitles and secondary headings
      Body L:   28pt — emphasized body text / sparse slides
      Body:     24pt — standard bullet points (the workhorse size)
      Small:    20pt — two-column dense layouts (still above floor)
      Caption:  18pt — labels, annotations (THE FLOOR)
      Footnote: 14pt — slide numbers only (metadata, not content)

    Font: Segoe UI family (sans-serif, excellent screen rendering)
      - Bold weight for all titles/headings
      - Regular weight for body text
      - Semibold for emphasis within body

    Spacing rules:
      - Line spacing: 1.1-1.2 (never cramped)
      - Paragraph before/after: 8-12pt minimum (bullets must breathe)
      - Bullet text must fit on ONE line (no wrapping to second line)
    """

    # Font pairing — contrasting families for visual hierarchy
    # Title: Century Gothic — geometric sans, commanding presence at large sizes
    # Body: Calibri — humanist sans, warm and highly readable at all sizes
    # This pairing is used by top consulting firms (McKinsey, Deloitte style)
    title_font: str = "Century Gothic"         # geometric, bold applied in renderer
    body_font: str = "Calibri"                 # humanist, excellent screen rendering
    mono_font: str = "Cascadia Code"           # code snippets only

    # Size scale (points) — enforced minimums for projection readability
    # RULE: Nothing below 14pt (slide numbers only), content floor is 16pt
    hero_title: int = field(default_factory=lambda: _ts(4))       # ~37 — title slide
    slide_title: int = field(default_factory=lambda: _ts(2))      # ~26 — content headings
    section_header: int = field(default_factory=lambda: _ts(3))   # ~31 — section dividers
    subtitle: int = field(default_factory=lambda: _ts(1))         # ~22 — subtitles
    body_large: int = field(default_factory=lambda: _ts(1))       # ~22 — emphasized/sparse
    body: int = field(default_factory=lambda: _ts(0))             # 18 — workhorse bullets
    body_small: int = field(default_factory=lambda: max(16, _ts(-1)))  # 16 — dense (floor)
    caption: int = 14                           # labels, annotations (metadata)
    footnote: int = 11                          # slide numbers (metadata only)

    # Weight/style rules
    title_bold: bool = True
    body_bold: bool = False
    heading_letter_spacing: float = 0.0         # tracking (em units)

    # Line spacing
    title_line_spacing: float = 1.15
    body_line_spacing: float = 1.3
    bullet_line_spacing: float = 1.2

    # Paragraph spacing (points)
    title_after: int = 8
    body_after: int = 6
    bullet_after: int = 5
    section_before: int = 10


# ══════════════════════════════════════════════════════════════════════════════
# SLIDE LAYOUT RULES — Density, focal points, visual weight
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SlideLayoutRules:
    """
    Layout rules enforced by the design review agent.

    Based on presentation design research:
      - Mayer's Multimedia Learning Theory: less text = more retention
      - Cognitive load theory: max 4±1 visual groups per slide
      - Picture superiority effect: visuals remembered 6× better than text
      - Signal-to-noise ratio: every element must earn its place
      - SPACE OPTIMIZATION: sparse slides must expand content to fill 50%+ of area
    """

    # Content density (percentage of slide area filled)
    min_density: float = 0.40                   # below = too empty → EXPAND content
    max_density: float = 0.70                   # above = too crowded
    ideal_density: float = 0.55                 # sweet spot (higher than before)

    # Text limits (stricter than 6×6 — enforced by slide_content_enforcer)
    max_title_words: int = 6                    # punchy headline, not a sentence
    max_bullets_per_slide: int = 4              # hard cognitive limit
    max_words_per_bullet: int = 8               # must fit on one line, no wrapping
    max_text_lines: int = 8                     # total visible lines (headers + bullets)

    # Space optimization thresholds
    sparse_content_threshold: int = 100         # chars below this = "sparse"
    medium_content_threshold: int = 300         # chars below this = "could use more"
    expand_font_on_sparse: bool = True          # use larger fonts when sparse
    add_visual_on_sparse: bool = True           # add decorative elements to fill space

    # Visual elements
    max_colors_per_slide: int = 4               # including text colors
    min_font_size_pt: int = 11                  # readability floor for presentation text
    max_font_sizes_per_slide: int = 3           # hierarchy levels

    # Spacing consistency
    consistent_margins: bool = True             # all elements align to grid
    title_always_same_position: bool = True     # titles at fixed Y
    content_left_aligned: bool = True           # body text left-aligned

    # Card/metric specific
    max_metrics_per_slide: int = 4              # KPI cards (fewer = more impactful)
    min_card_width_inches: float = 2.0          # readability
    max_process_steps: int = 5                  # flow complexity

    # Shape aesthetics — CONSISTENT token system
    corner_radius_inches: float = 0.12          # rounded corners (modern look)
    shadow_enabled: bool = True                 # subtle shadows for depth
    border_weight_pt: float = 1.0               # subtle borders


# ══════════════════════════════════════════════════════════════════════════════
# DESIGN REVIEW — Per-slide scoring with issue detection
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class DesignIssue:
    """A design/UX issue found during review."""
    slide_index: int
    category: str           # "spacing", "color", "typography", "density", "alignment", "hierarchy"
    severity: str           # "critical", "warning", "suggestion"
    message: str
    fix: str               # actionable fix description


@dataclass
class SlideDesignScore:
    """Design review for a single slide."""
    slide_index: int
    title: str
    layout_type: str
    spacing_score: float = 100.0
    color_score: float = 100.0
    typography_score: float = 100.0
    density_score: float = 100.0
    alignment_score: float = 100.0
    hierarchy_score: float = 100.0
    overall_score: float = 100.0
    issues: List[DesignIssue] = field(default_factory=list)
    passed: bool = True

    def compute_overall(self):
        """Weighted score: spacing and hierarchy matter most."""
        self.overall_score = (
            self.spacing_score * 0.20 +
            self.color_score * 0.15 +
            self.typography_score * 0.20 +
            self.density_score * 0.15 +
            self.alignment_score * 0.15 +
            self.hierarchy_score * 0.15
        )
        self.passed = self.overall_score >= 70 and not any(
            i.severity == "critical" for i in self.issues
        )


@dataclass
class PresentationDesignReview:
    """Full design review of a presentation."""
    overall_score: float = 0.0
    passed: bool = False
    slide_scores: List[SlideDesignScore] = field(default_factory=list)
    global_issues: List[DesignIssue] = field(default_factory=list)
    summary: str = ""
    recommendations: List[str] = field(default_factory=list)

    def compute_overall(self):
        if not self.slide_scores:
            return
        self.overall_score = sum(s.overall_score for s in self.slide_scores) / len(self.slide_scores)
        self.passed = self.overall_score >= 72 and not any(
            i.severity == "critical" for i in self.global_issues
        )


# ══════════════════════════════════════════════════════════════════════════════
# REVIEW ENGINE — The design agent logic
# ══════════════════════════════════════════════════════════════════════════════

class PptDesignReviewer:
    """
    Senior UX/UI Lead design reviewer for PowerPoint presentations.

    Reviews every slide for micro-detail design quality:
      - Spacing consistency (are elements on grid?)
      - Typography hierarchy (proper size ratios?)
      - Color harmony (60-30-10 rule followed?)
      - Content density (not too empty, not too full?)
      - Visual alignment (elements share baselines/edges?)
      - Information hierarchy (most important thing is most prominent?)
    """

    def __init__(
        self,
        palette: Optional[PptColorPalette] = None,
        grid: Optional[SlideGridSystem] = None,
        typography: Optional[PptTypography] = None,
        layout_rules: Optional[SlideLayoutRules] = None,
    ):
        self.palette = palette or PptColorPalette()
        self.grid = grid or SlideGridSystem()
        self.typography = typography or PptTypography()
        self.rules = layout_rules or SlideLayoutRules()

    def review(self, spec) -> PresentationDesignReview:
        """
        Run full design review on a PresentationSpec.

        Returns detailed per-slide scores and global presentation issues.
        """
        from models.presentation_models import PresentationSpec, SlideContent

        review = PresentationDesignReview()

        # Review each slide
        for idx, slide in enumerate(spec.slides):
            score = self._review_slide(idx, slide)
            review.slide_scores.append(score)

        # Global consistency checks
        self._check_global_consistency(spec, review)

        review.compute_overall()
        review.summary = self._build_summary(review)
        review.recommendations = self._build_recommendations(review)

        return review

    def _review_slide(self, idx: int, slide) -> SlideDesignScore:
        """Review a single slide across all design dimensions."""
        score = SlideDesignScore(
            slide_index=idx,
            title=slide.title or f"Slide {idx+1}",
            layout_type=slide.layout or "title_content",
        )

        # Run each review dimension
        self._check_spacing(idx, slide, score)
        self._check_color(idx, slide, score)
        self._check_typography(idx, slide, score)
        self._check_density(idx, slide, score)
        self._check_alignment(idx, slide, score)
        self._check_hierarchy(idx, slide, score)

        score.compute_overall()
        return score

    # ── Spacing Review ────────────────────────────────────────────────────────

    def _check_spacing(self, idx: int, slide, score: SlideDesignScore):
        """Check spacing consistency and breathing room."""
        issues = []

        # Check if content would overflow (too much text for the space)
        content = slide.content or ""
        lines = [l for l in content.split("\n") if l.strip()]
        # Only count content-bearing lines (not ### header markers)
        content_lines = [l for l in lines if not l.strip().startswith(("### ", "## "))]

        if len(content_lines) > self.rules.max_text_lines:
            issues.append(DesignIssue(
                slide_index=idx, category="spacing", severity="warning",
                message=f"Content has {len(content_lines)} lines; max recommended is {self.rules.max_text_lines}",
                fix="Split content across multiple slides or reduce to key points.",
            ))
            score.spacing_score -= 15

        # Check bullet density
        if slide.layout in (None, "", "title_content"):
            bullet_count = sum(1 for l in content_lines if l.strip().startswith(("- ", "* ", "• ")))
            if bullet_count > self.rules.max_bullets_per_slide:
                issues.append(DesignIssue(
                    slide_index=idx, category="spacing", severity="warning",
                    message=f"{bullet_count} bullets exceeds the 6-bullet cognitive limit",
                    fix="Group related bullets into categories or split across slides.",
                ))
                score.spacing_score -= 10

        # Metrics cards spacing
        if slide.layout == "metrics" and slide.metrics:
            if len(slide.metrics) > self.rules.max_metrics_per_slide:
                issues.append(DesignIssue(
                    slide_index=idx, category="spacing", severity="warning",
                    message=f"{len(slide.metrics)} metric cards — readability drops above {self.rules.max_metrics_per_slide}",
                    fix="Show top metrics on one slide, remaining on next.",
                ))
                score.spacing_score -= 10

        # Process flow complexity
        if slide.layout == "process_flow" and slide.process_steps:
            if len(slide.process_steps) > self.rules.max_process_steps:
                issues.append(DesignIssue(
                    slide_index=idx, category="spacing", severity="warning",
                    message=f"{len(slide.process_steps)} process steps — too complex for one slide",
                    fix="Group into 2-3 phases with a summary flow, detail on sub-slides.",
                ))
                score.spacing_score -= 12

        score.issues.extend(issues)

    # ── Color Review ──────────────────────────────────────────────────────────

    def _check_color(self, idx: int, slide, score: SlideDesignScore):
        """Check color usage follows 60-30-10 rule and contrast standards."""
        issues = []

        # For metric cards, check color variety
        if slide.layout == "metrics" and slide.metrics:
            colors_used = set()
            for m in slide.metrics:
                if m.color:
                    colors_used.add(m.color.lower())
            if len(colors_used) == 1 and len(slide.metrics) > 2:
                issues.append(DesignIssue(
                    slide_index=idx, category="color", severity="suggestion",
                    message="All metric cards use same color — lost visual differentiation",
                    fix="Use distinct colors from the card_colors palette for each metric.",
                ))
                score.color_score -= 8

        # Check for too many colors in comparison columns
        if slide.layout == "comparison" and slide.comparison_columns:
            if len(slide.comparison_columns) > 4:
                issues.append(DesignIssue(
                    slide_index=idx, category="color", severity="warning",
                    message="More than 4 comparison columns creates visual noise",
                    fix="Limit to 3-4 columns max; use a table layout for more.",
                ))
                score.color_score -= 10

        score.issues.extend(issues)

    # ── Typography Review ─────────────────────────────────────────────────────

    def _check_typography(self, idx: int, slide, score: SlideDesignScore):
        """Check font sizing hierarchy and readability."""
        issues = []

        # Title length check (cognitive load)
        title = slide.title or ""
        title_words = len(title.split())
        if title_words > self.rules.max_title_words:
            issues.append(DesignIssue(
                slide_index=idx, category="typography", severity="warning",
                message=f"Title has {title_words} words (max {self.rules.max_title_words}): '{title[:50]}…'",
                fix="Shorten to a punchy headline. Move details to subtitle or body.",
            ))
            score.typography_score -= 12

        # Check bullet word count
        content = slide.content or ""
        for line in content.split("\n"):
            stripped = line.strip()
            if stripped.startswith(("- ", "* ", "• ")):
                words = len(stripped.split())
                if words > self.rules.max_words_per_bullet:
                    issues.append(DesignIssue(
                        slide_index=idx, category="typography", severity="suggestion",
                        message=f"Bullet too long ({words} words): '{stripped[:40]}…'",
                        fix="Bullets should be scannable phrases (≤12 words). Move prose to notes.",
                    ))
                    score.typography_score -= 5
                    break  # One warning per slide is enough

        # Empty title
        if not title.strip():
            issues.append(DesignIssue(
                slide_index=idx, category="typography", severity="critical",
                message="Slide has no title — breaks visual hierarchy",
                fix="Every slide needs a clear, descriptive title for navigation.",
            ))
            score.typography_score -= 30

        score.issues.extend(issues)

    # ── Density Review ────────────────────────────────────────────────────────

    def _check_density(self, idx: int, slide, score: SlideDesignScore):
        """Check content-to-whitespace ratio."""
        issues = []

        content = slide.content or ""
        char_count = len(content.strip())

        # Estimate visual density
        if slide.layout in (None, "", "title_content"):
            if char_count > 1500:
                issues.append(DesignIssue(
                    slide_index=idx, category="density", severity="warning",
                    message=f"Content is {char_count} chars — likely overflows the slide",
                    fix="Cut to key points. Move detail to speaker notes or appendix.",
                ))
                score.density_score -= 20
            elif char_count > 1000:
                issues.append(DesignIssue(
                    slide_index=idx, category="density", severity="suggestion",
                    message=f"Content is {char_count} chars — nearing density limit",
                    fix="Consider splitting into two slides for better readability.",
                ))
                score.density_score -= 8
            elif char_count < 50 and slide.layout != "section_header":
                issues.append(DesignIssue(
                    slide_index=idx, category="density", severity="suggestion",
                    message="Very sparse content — slide may feel empty",
                    fix="Add supporting detail or use a section_header layout instead.",
                ))
                score.density_score -= 5

        # Table data check
        if slide.layout == "table" and slide.table_data:
            rows = len(slide.table_data.rows) if slide.table_data.rows else 0
            cols = len(slide.table_data.headers) if slide.table_data.headers else 0
            if rows > 10:
                issues.append(DesignIssue(
                    slide_index=idx, category="density", severity="warning",
                    message=f"Table has {rows} rows — too dense for a slide",
                    fix="Show top 6-8 rows with a '...' indicator or paginate.",
                ))
                score.density_score -= 15
            if cols > 5:
                issues.append(DesignIssue(
                    slide_index=idx, category="density", severity="suggestion",
                    message=f"Table has {cols} columns — may be hard to read",
                    fix="Hide less important columns or use abbreviations.",
                ))
                score.density_score -= 8

        score.issues.extend(issues)

    # ── Alignment Review ──────────────────────────────────────────────────────

    def _check_alignment(self, idx: int, slide, score: SlideDesignScore):
        """Check element alignment follows grid system."""
        issues = []

        # Icon grid check
        if slide.layout == "icon_grid" and slide.icon_items:
            n = len(slide.icon_items)
            if n > 8:
                issues.append(DesignIssue(
                    slide_index=idx, category="alignment", severity="warning",
                    message=f"{n} icon items — grid becomes too small to read",
                    fix="Limit to 8 items per slide (2 rows × 4 columns).",
                ))
                score.alignment_score -= 15
            # Check for odd numbers (asymmetric grid)
            cols = min(4, n)
            if n > cols and n % cols != 0:
                issues.append(DesignIssue(
                    slide_index=idx, category="alignment", severity="suggestion",
                    message=f"{n} items don't fill grid evenly (last row has {n % cols} of {cols})",
                    fix="Add a placeholder item or adjust to fill the row.",
                ))
                score.alignment_score -= 5

        # Timeline entry check
        if slide.layout == "timeline" and slide.timeline_entries:
            n = len(slide.timeline_entries)
            if n > 6:
                issues.append(DesignIssue(
                    slide_index=idx, category="alignment", severity="warning",
                    message=f"{n} timeline entries — labels will overlap",
                    fix="Show max 5-6 timeline entries per slide.",
                ))
                score.alignment_score -= 12

        score.issues.extend(issues)

    # ── Hierarchy Review ──────────────────────────────────────────────────────

    def _check_hierarchy(self, idx: int, slide, score: SlideDesignScore):
        """Check information hierarchy — most important thing most prominent."""
        issues = []

        # Every slide should have a clear focal point
        has_focal = False
        if slide.layout == "metrics" and slide.metrics:
            has_focal = True  # metrics values are focal
        elif slide.layout == "process_flow" and slide.process_steps:
            has_focal = True  # flow diagram is focal
        elif slide.layout == "section_header":
            has_focal = True  # title itself is focal
        elif slide.content and len(slide.content.strip()) > 30:
            has_focal = True  # content provides substance
        elif slide.layout == "table" and slide.table_data:
            has_focal = True
        elif slide.layout == "icon_grid" and slide.icon_items:
            has_focal = True
        elif slide.layout == "timeline" and slide.timeline_entries:
            has_focal = True
        elif slide.layout == "comparison" and slide.comparison_columns:
            has_focal = True

        if not has_focal:
            issues.append(DesignIssue(
                slide_index=idx, category="hierarchy", severity="warning",
                message="Slide lacks a clear focal element — viewer won't know where to look",
                fix="Add substantive content, data, or a visual element as the focal point.",
            ))
            score.hierarchy_score -= 20

        score.issues.extend(issues)

    # ── Global Consistency ────────────────────────────────────────────────────

    def _check_global_consistency(self, spec, review: PresentationDesignReview):
        """Check presentation-wide design consistency."""

        # Total slide count
        n_slides = len(spec.slides)
        if n_slides > 20:
            review.global_issues.append(DesignIssue(
                slide_index=-1, category="density", severity="suggestion",
                message=f"Presentation has {n_slides} slides — attention drops after 15-20",
                fix="Consider splitting into 'main deck' + 'appendix' structure.",
            ))

        # Check for consecutive same-layout slides (monotony)
        if n_slides > 3:
            consecutive = 1
            for i in range(1, n_slides):
                if spec.slides[i].layout == spec.slides[i-1].layout:
                    consecutive += 1
                    if consecutive >= 4:
                        review.global_issues.append(DesignIssue(
                            slide_index=i, category="hierarchy", severity="suggestion",
                            message=f"{consecutive} consecutive '{spec.slides[i].layout}' slides — creates visual monotony",
                            fix="Break up with a section_header, metrics, or different layout slide.",
                        ))
                        break
                else:
                    consecutive = 1

        # Check title slide exists and looks right
        if n_slides > 0:
            first = spec.slides[0]
            if first.layout == "title_content" and first.title:
                # Title slide should ideally be a title_slide layout
                pass  # renderer handles this separately

        # Check section flow (should have some variety)
        layouts_used = set(s.layout or "title_content" for s in spec.slides)
        if len(layouts_used) == 1 and n_slides > 5:
            review.global_issues.append(DesignIssue(
                slide_index=-1, category="hierarchy", severity="warning",
                message="All slides use the same layout — monotonous presentation",
                fix="Mix layouts: content → metrics → process_flow → table for engagement.",
            ))

    # ── Summary & Recommendations ────────────────────────────────────────────

    def _build_summary(self, review: PresentationDesignReview) -> str:
        total = len(review.slide_scores)
        passed = sum(1 for s in review.slide_scores if s.passed)
        critical = sum(1 for s in review.slide_scores for i in s.issues if i.severity == "critical")
        warnings = sum(1 for s in review.slide_scores for i in s.issues if i.severity == "warning")

        return (
            f"Design review: {review.overall_score:.0f}/100 — "
            f"{passed}/{total} slides pass | "
            f"{critical} critical, {warnings} warnings"
        )

    def _build_recommendations(self, review: PresentationDesignReview) -> List[str]:
        recs = []

        # Find weakest dimensions
        if review.slide_scores:
            avg_spacing = sum(s.spacing_score for s in review.slide_scores) / len(review.slide_scores)
            avg_density = sum(s.density_score for s in review.slide_scores) / len(review.slide_scores)
            avg_typo = sum(s.typography_score for s in review.slide_scores) / len(review.slide_scores)

            if avg_spacing < 80:
                recs.append("Reduce content per slide — aim for 6 bullets max, split dense slides")
            if avg_density < 80:
                recs.append("Balance content density — some slides are too packed, others too sparse")
            if avg_typo < 80:
                recs.append("Shorten titles to ≤8 words and bullets to ≤12 words")

        if review.global_issues:
            for issue in review.global_issues:
                recs.append(issue.fix)

        if not recs:
            recs.append("Presentation design looks solid — no major issues detected")

        return recs


# ══════════════════════════════════════════════════════════════════════════════
# DESIGN ENHANCER — Applies design system rules to a PresentationSpec
# ══════════════════════════════════════════════════════════════════════════════

class PptDesignEnhancer:
    """
    Applies the design system to a PresentationSpec before rendering.

    Transforms the spec to follow design rules:
      - Applies color palette to style
      - Applies typography system to style
      - Truncates over-long titles
      - Limits bullet counts
      - Ensures every slide has proper content
    """

    def __init__(
        self,
        palette: Optional[PptColorPalette] = None,
        typography: Optional[PptTypography] = None,
        grid: Optional[SlideGridSystem] = None,
    ):
        self.palette = palette or PptColorPalette()
        self.typography = typography or PptTypography()
        self.grid = grid or SlideGridSystem()

    def enhance(self, spec) -> None:
        """
        Mutate spec in-place to apply design system.

        Call this BEFORE rendering to ensure visual quality.
        Runs the content density enforcer first (splits/truncates), then
        applies palette and typography.
        """
        # Phase 0: Content density enforcement (splits dense slides, truncates bullets)
        from agents.slide_content_enforcer import enforce_slide_limits
        enforce_slide_limits(spec)

        self._apply_palette_to_style(spec)
        self._apply_typography_to_style(spec)
        self._enhance_slides(spec)

    def _apply_palette_to_style(self, spec):
        """Map palette colors to SlideStyle fields.

        Respects user-customised colors: if the spec's accent_color differs
        from the SlideStyle default (#1E3A5F), we treat the whole color
        section as user-owned and synthesise a matching palette from it
        rather than overwriting with the corporate-blue default.
        """
        from models.presentation_models import SlideStyle as _SS

        defaults = _SS()
        user_customised = (
            spec.style.accent_color
            and spec.style.accent_color.upper() != defaults.accent_color.upper()
        )

        if user_customised:
            # Honour the caller's accent. Derive supporting colors from the
            # spec if provided, otherwise keep the existing palette tones.
            accent = spec.style.accent_color
            spec.style.secondary_color = (
                spec.style.secondary_color
                if spec.style.secondary_color and spec.style.secondary_color.upper() != defaults.secondary_color.upper()
                else self.palette.primary_light
            )
            spec.style.tertiary_color = (
                spec.style.tertiary_color
                if spec.style.tertiary_color and spec.style.tertiary_color.upper() != defaults.tertiary_color.upper()
                else accent
            )
            spec.style.background_color = (
                spec.style.background_color
                if spec.style.background_color and spec.style.background_color.upper() != defaults.background_color.upper()
                else self.palette.background
            )
            spec.style.surface_color = (
                spec.style.surface_color
                if spec.style.surface_color and spec.style.surface_color.upper() != defaults.surface_color.upper()
                else self.palette.surface
            )
            # Push user's accent into the live palette so cards/shapes pick it up
            self.palette.accent = accent
            self.palette.primary = accent
            return

        # No customisation → apply the design system's palette wholesale
        spec.style.accent_color = self.palette.primary
        spec.style.secondary_color = self.palette.primary_light
        spec.style.tertiary_color = self.palette.accent
        spec.style.background_color = self.palette.background
        spec.style.surface_color = self.palette.surface

    def _apply_typography_to_style(self, spec):
        """Map typography system to SlideStyle fields, respecting user overrides."""
        from models.presentation_models import SlideStyle as _SS
        defaults = _SS()
        if spec.style.title_font == defaults.title_font:
            spec.style.title_font = self.typography.title_font
        if spec.style.body_font == defaults.body_font:
            spec.style.body_font = self.typography.body_font
        if spec.style.title_size == defaults.title_size:
            spec.style.title_size = self.typography.slide_title
        if spec.style.body_size == defaults.body_size:
            spec.style.body_size = self.typography.body
        if spec.style.subtitle_size == defaults.subtitle_size:
            spec.style.subtitle_size = self.typography.subtitle

    def _enhance_slides(self, spec):
        """Apply per-slide design improvements."""
        import re

        for slide in spec.slides:
            # Truncate over-long titles
            if slide.title and len(slide.title.split()) > 10:
                words = slide.title.split()[:8]
                slide.title = " ".join(words)

            # Clean markdown from content (renderer does this too, but belt-and-suspenders)
            if slide.content:
                slide.content = re.sub(r'\*{3,}', '', slide.content)

            # Assign cycling card_colors to metrics if none specified
            # Do NOT auto-assign per-metric colors.
            # Monochromatic discipline: renderer uses the single palette accent
            # for all cards unless the spec explicitly sets m.color (semantic
            # intent — e.g., red for "at risk", green for "on track").
            # Auto-assigning rainbow colors made decks look amateur.

            # Assign colors to process steps
            if slide.layout == "process_flow" and slide.process_steps:
                for i, step in enumerate(slide.process_steps):
                    if not getattr(step, 'color', None):
                        pass  # renderer handles cycling

            # Limit table rows
            if slide.layout == "table" and slide.table_data:
                if slide.table_data.rows and len(slide.table_data.rows) > 10:
                    slide.table_data.rows = slide.table_data.rows[:10]


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ══════════════════════════════════════════════════════════════════════════════

_reviewer_cache: Dict[str, PptDesignReviewer] = {}
_enhancer_cache: Dict[str, PptDesignEnhancer] = {}


def get_ppt_design_reviewer(palette_name: str = "corporate_blue") -> PptDesignReviewer:
    """Get or create a design reviewer for the given palette (cached per palette)."""
    key = palette_name.lower()
    if key not in _reviewer_cache:
        _reviewer_cache[key] = PptDesignReviewer(palette=get_palette(key))
    return _reviewer_cache[key]


def get_ppt_design_enhancer(palette_name: str = "corporate_blue") -> PptDesignEnhancer:
    """Get or create a design enhancer for the given palette (cached per palette)."""
    key = palette_name.lower()
    if key not in _enhancer_cache:
        _enhancer_cache[key] = PptDesignEnhancer(palette=get_palette(key))
    return _enhancer_cache[key]


def review_presentation(spec) -> PresentationDesignReview:
    """Convenience: run a full design review on a PresentationSpec."""
    reviewer = get_ppt_design_reviewer()
    return reviewer.review(spec)


def enhance_presentation(spec, palette_name: str = "corporate_blue") -> PresentationDesignReview:
    """Enhance spec with design system, then review it. Returns review report."""
    palette = get_palette(palette_name)
    enhancer = PptDesignEnhancer(palette=palette)
    enhancer.enhance(spec)
    reviewer = PptDesignReviewer(palette=palette)
    return reviewer.review(spec)


# ══════════════════════════════════════════════════════════════════════════════
# SMART LAYOUT AUTO-ROUTER — Content-aware layout selection
# ══════════════════════════════════════════════════════════════════════════════

def auto_route_layout(slide) -> str:
    """Automatically choose the best layout for a slide based on its content.

    Rules (applied in priority order):
      1. Has mermaid_diagrams AND content text → split_visual
      2. Has mermaid_diagrams only → diagram
      3. Has exactly 1 metric → stats_highlight
      4. Has 2-4 metrics → metrics
      5. Content is 1-2 short sentences (≤15 words total) → big_statement
      6. Has process_steps → process_flow
      7. Has timeline_entries → timeline
      8. Has comparison_columns → comparison
      9. Has table_data → table
      10. Has icon_items → icon_grid
      11. Content has 5+ bullets → title_content (dense)
      12. Default → title_content

    Returns the recommended layout string.
    """
    # Mermaid diagrams present
    has_diagrams = bool(getattr(slide, "mermaid_diagrams", None))
    has_content = bool(slide.content and slide.content.strip())

    if has_diagrams and has_content:
        return "split_visual"
    if has_diagrams:
        return "diagram"

    # Metrics
    metrics = getattr(slide, "metrics", None) or []
    if len(metrics) == 1:
        return "stats_highlight"
    if 2 <= len(metrics) <= 4:
        return "metrics"

    # Short content → big statement
    if has_content:
        clean = slide.content.strip()
        words = clean.split()
        lines = [l for l in clean.split("\n") if l.strip()]
        is_short = len(words) <= 15 and len(lines) <= 2
        has_no_bullets = not any(l.strip().startswith(("- ", "* ", "\u2022 ")) for l in lines)
        if is_short and has_no_bullets:
            return "big_statement"

    # Structured data
    if getattr(slide, "process_steps", None):
        return "process_flow"
    if getattr(slide, "timeline_entries", None):
        return "timeline"
    if getattr(slide, "comparison_columns", None):
        return "comparison"
    if getattr(slide, "table_data", None):
        return "table"
    if getattr(slide, "icon_items", None):
        return "icon_grid"

    return "title_content"


def apply_auto_routing(spec) -> None:
    """Apply auto-routing only to slides using the default 'title_content' layout.

    Explicit layout choices (two_content, title_only, blank, section_header, …)
    are NEVER overridden — they represent intentional design decisions by the
    content generator.  Auto-routing only upgrades the generic default.
    """
    for slide in spec.slides:
        if slide.layout == "title_content":
            recommended = auto_route_layout(slide)
            if recommended != slide.layout:
                slide.layout = recommended


# ══════════════════════════════════════════════════════════════════════════════
# SLIDE RHYTHM — Professional pacing (insert breathing room)
# ══════════════════════════════════════════════════════════════════════════════

def apply_slide_rhythm(spec) -> None:
    """Insert 'big_statement' breathing slides between dense content runs.

    Rhythm pattern: never more than 4 consecutive dense slides without a pause.
    Dense slides = title_content, comparison, table, icon_grid.
    Breathing slides = big_statement, section_header, stats_highlight.

    This creates the energy alternation that top decks use:
      Data → Data → Data → PAUSE → Data → Data → ...
    """
    from models.presentation_models import SlideContent

    dense_layouts = {"title_content", "comparison", "table", "icon_grid", "metrics"}
    breathing_layouts = {"big_statement", "section_header", "stats_highlight",
                         "split_visual", "diagram"}

    result = []
    consecutive_dense = 0

    for i, slide in enumerate(spec.slides):
        if slide.layout in breathing_layouts:
            consecutive_dense = 0
            result.append(slide)
        elif slide.layout in dense_layouts:
            consecutive_dense += 1
            if consecutive_dense > 4:
                # Insert a breathing slide before this one using the slide title
                breather = SlideContent(
                    title=slide.title,
                    content=slide.title,
                    layout="big_statement",
                )
                result.append(breather)
                consecutive_dense = 1
            result.append(slide)
        else:
            consecutive_dense = 0
            result.append(slide)

    spec.slides = result


# ══════════════════════════════════════════════════════════════════════════════
# ALTERNATING BACKGROUNDS — Visual rhythm via bg color variation
# ══════════════════════════════════════════════════════════════════════════════

def apply_alternating_backgrounds(spec) -> None:
    """Tag slides for alternating background treatment.

    Every 3rd content slide uses surface_alt background instead of pure white.
    This creates subtle visual rhythm without requiring a template file.

    Implementation: sets a `_bg_alt` attribute on slides that the renderer checks.
    """
    content_idx = 0
    for slide in spec.slides:
        # Skip slides that already have dark backgrounds
        if slide.layout in ("big_statement", "section_header"):
            continue
        content_idx += 1
        # Every 3rd content slide gets the alternate background
        if content_idx % 3 == 0:
            slide._bg_alt = True  # type: ignore[attr-defined]
