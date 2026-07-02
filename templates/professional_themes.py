"""
templates/professional_themes.py – Market-standard professional design themes.

Provides curated, high-quality design configurations for:
  - Different audiences (Executive, Client, Development, etc.)
  - Different document types (Status Report, Architecture, PRD, etc.)
  - Different output formats (Word, PowerPoint, Excel)

Every generated document looks top-notch by default. When the user
doesn't specify design preferences, we use the best professional defaults.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


# ══════════════════════════════════════════════════════════════════════════════
# COLOR PALETTES – Market-standard professional palettes
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ColorPalette:
    """A coordinated set of colors for professional documents."""
    primary: str          # Main accent (headings, title bars)
    secondary: str        # Secondary accent (subheadings, highlights)
    tertiary: str         # Tertiary (subtle accents, borders)
    background: str       # Background color
    surface: str          # Card/surface background
    text_primary: str     # Main body text
    text_secondary: str   # Secondary text (subtitles, captions)
    text_muted: str       # Muted text (footnotes, metadata)
    success: str          # Positive indicators
    warning: str          # Warning indicators
    danger: str           # Negative/critical indicators
    highlight: str        # Highlight/selection color


# Professional palettes inspired by top consulting firms and tech companies
PALETTE_EXECUTIVE = ColorPalette(
    primary="#1B365D",       # Deep navy (McKinsey/Deloitte-inspired)
    secondary="#2E5090",     # Royal blue
    tertiary="#4A7CC9",      # Medium blue
    background="#FFFFFF",
    surface="#F8F9FA",
    text_primary="#1A1A2E",
    text_secondary="#404040",
    text_muted="#6B7280",
    success="#0D7E3F",
    warning="#D4760A",
    danger="#B91C1C",
    highlight="#E8F0FE",
)

PALETTE_CLIENT = ColorPalette(
    primary="#0F4C81",       # Professional teal-blue
    secondary="#1A73A8",     # Trust blue
    tertiary="#5BA4CF",      # Lighter accent
    background="#FFFFFF",
    surface="#F5F8FA",
    text_primary="#1F2937",
    text_secondary="#374151",
    text_muted="#6B7280",
    success="#047857",
    warning="#D97706",
    danger="#DC2626",
    highlight="#EBF5FF",
)

PALETTE_MODERN = ColorPalette(
    primary="#2563EB",       # Vibrant blue (modern tech style)
    secondary="#7C3AED",     # Purple accent
    tertiary="#06B6D4",      # Cyan accent
    background="#FFFFFF",
    surface="#F9FAFB",
    text_primary="#111827",
    text_secondary="#374151",
    text_muted="#6B7280",
    success="#059669",
    warning="#D97706",
    danger="#DC2626",
    highlight="#EFF6FF",
)

PALETTE_CORPORATE = ColorPalette(
    primary="#1E3A5F",       # Dark corporate blue
    secondary="#2E74B5",     # Microsoft blue
    tertiary="#5B9BD5",      # Light blue
    background="#FFFFFF",
    surface="#F2F7FC",
    text_primary="#212529",
    text_secondary="#495057",
    text_muted="#6C757D",
    success="#198754",
    warning="#FFC107",
    danger="#DC3545",
    highlight="#E7F3FF",
)

PALETTE_MINIMAL = ColorPalette(
    primary="#18181B",       # Near black
    secondary="#3F3F46",     # Dark gray
    tertiary="#71717A",      # Medium gray
    background="#FFFFFF",
    surface="#FAFAFA",
    text_primary="#18181B",
    text_secondary="#3F3F46",
    text_muted="#71717A",
    success="#16A34A",
    warning="#CA8A04",
    danger="#DC2626",
    highlight="#F4F4F5",
)

PALETTE_WARM = ColorPalette(
    primary="#92400E",       # Warm brown-orange
    secondary="#B45309",     # Amber
    tertiary="#D97706",      # Gold
    background="#FFFBF5",
    surface="#FEF7ED",
    text_primary="#1C1917",
    text_secondary="#44403C",
    text_muted="#78716C",
    success="#15803D",
    warning="#A16207",
    danger="#B91C1C",
    highlight="#FEF3C7",
)


# ══════════════════════════════════════════════════════════════════════════════
# TYPOGRAPHY – Professional font stacks
# ══════════════════════════════════════════════════════════════════════════════

# Harmonic modular type scale for print documents (ratio 1.2 over an 11pt body),
# mirroring the slide-side PptTypography scale so sizes are mathematically related
# rather than ad-hoc. Yields h1 19 / h2 16 / h3 13 / body 11 / caption 9 — within
# ±2pt of the prior hand-set values but with cleaner hierarchy separation.
_WORD_TS_BASE, _WORD_TS_RATIO = 11.0, 1.2
def _wts(step: int) -> int:
    return round(_WORD_TS_BASE * (_WORD_TS_RATIO ** step))


@dataclass
class Typography:
    """Coordinated font configuration."""
    heading_font: str
    body_font: str
    cover_font: str
    mono_font: str = "Cascadia Code"
    h1_size: int = _wts(3)        # ~19 — section headings
    h2_size: int = _wts(2)        # ~16 — subsection headings
    h3_size: int = _wts(1)        # ~13 — minor headings
    body_size: int = _wts(0)      # 11 — body text (the base)
    caption_size: int = _wts(-1)  # ~9 — captions / footnotes
    line_spacing: float = 1.15


TYPOGRAPHY_EXECUTIVE = Typography(
    heading_font="Calibri Light",
    body_font="Calibri",
    cover_font="Calibri Light",
    h1_size=20,
    h2_size=15,
    h3_size=12,
    body_size=11,
    line_spacing=1.2,
)

TYPOGRAPHY_CLIENT = Typography(
    heading_font="Segoe UI Light",
    body_font="Segoe UI",
    cover_font="Segoe UI Light",
    h1_size=22,
    h2_size=16,
    h3_size=13,
    body_size=11,
    line_spacing=1.15,
)

TYPOGRAPHY_MODERN = Typography(
    heading_font="Segoe UI Semibold",
    body_font="Segoe UI",
    cover_font="Segoe UI Light",
    h1_size=20,
    h2_size=15,
    h3_size=12,
    body_size=11,
    line_spacing=1.15,
)

TYPOGRAPHY_TECHNICAL = Typography(
    heading_font="Consolas",
    body_font="Segoe UI",
    cover_font="Segoe UI Light",
    mono_font="Cascadia Code",
    h1_size=18,
    h2_size=14,
    h3_size=12,
    body_size=10,
    line_spacing=1.2,
)

TYPOGRAPHY_CLASSIC = Typography(
    heading_font="Georgia",
    body_font="Garamond",
    cover_font="Georgia",
    h1_size=20,
    h2_size=15,
    h3_size=12,
    body_size=11,
    line_spacing=1.3,
)


# ══════════════════════════════════════════════════════════════════════════════
# AUDIENCE PROFILES – Auto-select theme based on who reads the document
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class AudienceProfile:
    """Design configuration for a specific audience type."""
    palette: ColorPalette
    typography: Typography
    # Content style hints
    use_executive_language: bool = False
    minimize_technical_detail: bool = False
    emphasize_outcomes: bool = False
    formal_tone: bool = True
    include_visual_separators: bool = True
    use_tables_for_data: bool = True


AUDIENCE_PROFILES: Dict[str, AudienceProfile] = {
    "executive": AudienceProfile(
        palette=PALETTE_EXECUTIVE,
        typography=TYPOGRAPHY_EXECUTIVE,
        use_executive_language=True,
        minimize_technical_detail=True,
        emphasize_outcomes=True,
        formal_tone=True,
        include_visual_separators=True,
        use_tables_for_data=True,
    ),
    "client": AudienceProfile(
        palette=PALETTE_CLIENT,
        typography=TYPOGRAPHY_CLIENT,
        use_executive_language=False,
        minimize_technical_detail=True,
        emphasize_outcomes=True,
        formal_tone=True,
        include_visual_separators=True,
        use_tables_for_data=True,
    ),
    "development": AudienceProfile(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        use_executive_language=False,
        minimize_technical_detail=False,
        emphasize_outcomes=False,
        formal_tone=False,
        include_visual_separators=True,
        use_tables_for_data=True,
    ),
    "cross_functional": AudienceProfile(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_EXECUTIVE,
        use_executive_language=False,
        minimize_technical_detail=False,
        emphasize_outcomes=True,
        formal_tone=True,
        include_visual_separators=True,
        use_tables_for_data=True,
    ),
    "auditors": AudienceProfile(
        palette=PALETTE_MINIMAL,
        typography=TYPOGRAPHY_EXECUTIVE,
        use_executive_language=False,
        minimize_technical_detail=False,
        emphasize_outcomes=False,
        formal_tone=True,
        include_visual_separators=False,
        use_tables_for_data=True,
    ),
    "onboarding": AudienceProfile(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        use_executive_language=False,
        minimize_technical_detail=False,
        emphasize_outcomes=False,
        formal_tone=False,
        include_visual_separators=True,
        use_tables_for_data=False,
    ),
}


# ══════════════════════════════════════════════════════════════════════════════
# DOCUMENT TYPE THEMES – Formatting rules per document type
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class WordDocTheme:
    """Complete Word document styling theme."""
    palette: ColorPalette
    typography: Typography
    # Layout
    margin_top: float = 1.0       # inches
    margin_bottom: float = 1.0
    margin_left: float = 1.0
    margin_right: float = 1.0
    # Spacing
    paragraph_spacing_after: int = 8    # points
    heading_spacing_before: int = 18
    heading_spacing_after: int = 8
    # Features
    include_toc: bool = True
    include_cover_page: bool = True
    include_page_numbers: bool = True
    include_header_line: bool = True
    use_colored_headings: bool = True
    add_section_separators: bool = True
    # Table styling
    table_style: str = "professional"   # professional, minimal, striped


@dataclass
class PptDocTheme:
    """Complete PowerPoint styling theme."""
    palette: ColorPalette
    typography: Typography
    # Slide design
    title_slide_has_gradient: bool = True
    use_accent_bar: bool = True
    accent_bar_position: str = "bottom"     # bottom, top, left
    accent_bar_height: int = 8              # points
    content_slide_has_accent: bool = True
    # Typography overrides for slides
    title_size: int = 32
    subtitle_size: int = 20
    body_size: int = 18
    # Features
    add_slide_numbers: bool = True
    add_footer_text: bool = False
    use_shape_decorations: bool = True


@dataclass
class ExcelDocTheme:
    """Complete Excel styling theme."""
    palette: ColorPalette
    typography: Typography
    # Header styling
    header_height: int = 25         # row height in points
    header_bold: bool = True
    # Data styling
    alternating_rows: bool = True
    alternating_color: str = ""     # auto-derived from palette if empty
    cell_padding: int = 2           # extra column width padding
    # Borders
    use_borders: bool = True
    border_color: str = ""          # auto-derived
    # Features
    freeze_headers: bool = True
    auto_filters: bool = True
    include_totals: bool = True
    # Summary sheet
    summary_has_chart_data: bool = True


# ── Document-type specific themes ────────────────────────────────────────────

WORD_DOC_TYPE_THEMES: Dict[str, WordDocTheme] = {
    "status_report": WordDocTheme(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_EXECUTIVE,
        include_toc=True,
        add_section_separators=True,
        use_colored_headings=True,
    ),
    "technical_spec": WordDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        include_toc=True,
        add_section_separators=True,
        table_style="professional",
    ),
    "executive_summary": WordDocTheme(
        palette=PALETTE_EXECUTIVE,
        typography=TYPOGRAPHY_EXECUTIVE,
        include_toc=False,
        add_section_separators=True,
        margin_left=1.25,
        margin_right=1.25,
    ),
    "client_handover": WordDocTheme(
        palette=PALETTE_CLIENT,
        typography=TYPOGRAPHY_CLIENT,
        include_toc=True,
        add_section_separators=True,
    ),
    "architecture_overview": WordDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_TECHNICAL,
        include_toc=True,
        add_section_separators=True,
        table_style="professional",
    ),
    "onboarding_guide": WordDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        include_toc=True,
        add_section_separators=True,
        use_colored_headings=True,
    ),
    "compliance_report": WordDocTheme(
        palette=PALETTE_MINIMAL,
        typography=TYPOGRAPHY_EXECUTIVE,
        include_toc=True,
        add_section_separators=False,
        table_style="minimal",
    ),
    "prd": WordDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        include_toc=True,
        add_section_separators=True,
    ),
    "meeting_notes": WordDocTheme(
        palette=PALETTE_MINIMAL,
        typography=TYPOGRAPHY_MODERN,
        include_toc=False,
        include_cover_page=False,
        add_section_separators=False,
    ),
    "default": WordDocTheme(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_EXECUTIVE,
        include_toc=True,
        add_section_separators=True,
    ),
}

PPT_DOC_TYPE_THEMES: Dict[str, PptDocTheme] = {
    "project_overview": PptDocTheme(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_EXECUTIVE,
        title_slide_has_gradient=True,
        use_accent_bar=True,
        use_shape_decorations=True,
    ),
    "technical_architecture": PptDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        title_slide_has_gradient=True,
        use_accent_bar=True,
        title_size=30,
        body_size=16,
    ),
    "executive_briefing": PptDocTheme(
        palette=PALETTE_EXECUTIVE,
        typography=TYPOGRAPHY_EXECUTIVE,
        title_slide_has_gradient=True,
        use_accent_bar=True,
        title_size=34,
        body_size=20,
    ),
    "client_demo": PptDocTheme(
        palette=PALETTE_CLIENT,
        typography=TYPOGRAPHY_CLIENT,
        title_slide_has_gradient=True,
        use_accent_bar=True,
        use_shape_decorations=True,
    ),
    "sprint_review": PptDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        title_slide_has_gradient=False,
        use_accent_bar=True,
        title_size=28,
        body_size=18,
    ),
    "training_material": PptDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        title_slide_has_gradient=True,
        use_accent_bar=True,
        body_size=20,
    ),
    "default": PptDocTheme(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_EXECUTIVE,
        title_slide_has_gradient=True,
        use_accent_bar=True,
        use_shape_decorations=True,
    ),
}

EXCEL_DOC_TYPE_THEMES: Dict[str, ExcelDocTheme] = {
    "file_inventory": ExcelDocTheme(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_MODERN,
        alternating_rows=True,
        include_totals=True,
    ),
    "test_case_summary": ExcelDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        alternating_rows=True,
        include_totals=True,
    ),
    "api_catalog": ExcelDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_TECHNICAL,
        alternating_rows=True,
        include_totals=False,
    ),
    "dependency_matrix": ExcelDocTheme(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_MODERN,
        alternating_rows=True,
        include_totals=False,
    ),
    "sprint_metrics": ExcelDocTheme(
        palette=PALETTE_MODERN,
        typography=TYPOGRAPHY_MODERN,
        alternating_rows=True,
        include_totals=True,
        summary_has_chart_data=True,
    ),
    "config_audit": ExcelDocTheme(
        palette=PALETTE_MINIMAL,
        typography=TYPOGRAPHY_MODERN,
        alternating_rows=True,
        include_totals=False,
    ),
    "default": ExcelDocTheme(
        palette=PALETTE_CORPORATE,
        typography=TYPOGRAPHY_MODERN,
        alternating_rows=True,
        include_totals=True,
    ),
}


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC API – Get the right theme for any document
# ══════════════════════════════════════════════════════════════════════════════

def _normalize_doc_type(doc_type: str) -> str:
    """Normalize a doc_type string to a lookup key."""
    return doc_type.lower().replace(" ", "_").replace("-", "_").strip()


def get_word_theme(
    doc_type: str = "default",
    audience: str = "",
) -> WordDocTheme:
    """
    Get the best Word theme for a given document type and audience.

    Falls back to 'default' theme if no specific match found.
    Audience preference overrides the palette/typography if specified.
    """
    key = _normalize_doc_type(doc_type)
    theme = WORD_DOC_TYPE_THEMES.get(key, WORD_DOC_TYPE_THEMES["default"])

    # Audience override
    if audience:
        audience_key = _normalize_doc_type(audience)
        profile = AUDIENCE_PROFILES.get(audience_key)
        if profile:
            theme = WordDocTheme(
                palette=profile.palette,
                typography=profile.typography,
                margin_top=theme.margin_top,
                margin_bottom=theme.margin_bottom,
                margin_left=theme.margin_left,
                margin_right=theme.margin_right,
                paragraph_spacing_after=theme.paragraph_spacing_after,
                heading_spacing_before=theme.heading_spacing_before,
                heading_spacing_after=theme.heading_spacing_after,
                include_toc=theme.include_toc,
                include_cover_page=theme.include_cover_page,
                include_page_numbers=theme.include_page_numbers,
                include_header_line=theme.include_header_line,
                use_colored_headings=theme.use_colored_headings,
                add_section_separators=theme.add_section_separators,
                table_style=theme.table_style,
            )

    return theme


def get_ppt_theme(
    doc_type: str = "default",
    audience: str = "",
) -> PptDocTheme:
    """Get the best PowerPoint theme for a given document type and audience."""
    key = _normalize_doc_type(doc_type)
    theme = PPT_DOC_TYPE_THEMES.get(key, PPT_DOC_TYPE_THEMES["default"])

    if audience:
        audience_key = _normalize_doc_type(audience)
        profile = AUDIENCE_PROFILES.get(audience_key)
        if profile:
            theme = PptDocTheme(
                palette=profile.palette,
                typography=profile.typography,
                title_slide_has_gradient=theme.title_slide_has_gradient,
                use_accent_bar=theme.use_accent_bar,
                accent_bar_position=theme.accent_bar_position,
                accent_bar_height=theme.accent_bar_height,
                content_slide_has_accent=theme.content_slide_has_accent,
                title_size=theme.title_size,
                subtitle_size=theme.subtitle_size,
                body_size=theme.body_size,
                add_slide_numbers=theme.add_slide_numbers,
                add_footer_text=theme.add_footer_text,
                use_shape_decorations=theme.use_shape_decorations,
            )

    return theme


def get_excel_theme(
    doc_type: str = "default",
    audience: str = "",
) -> ExcelDocTheme:
    """Get the best Excel theme for a given document type and audience."""
    key = _normalize_doc_type(doc_type)
    theme = EXCEL_DOC_TYPE_THEMES.get(key, EXCEL_DOC_TYPE_THEMES["default"])

    if audience:
        audience_key = _normalize_doc_type(audience)
        profile = AUDIENCE_PROFILES.get(audience_key)
        if profile:
            theme = ExcelDocTheme(
                palette=profile.palette,
                typography=profile.typography,
                header_height=theme.header_height,
                header_bold=theme.header_bold,
                alternating_rows=theme.alternating_rows,
                alternating_color=theme.alternating_color,
                cell_padding=theme.cell_padding,
                use_borders=theme.use_borders,
                border_color=theme.border_color,
                freeze_headers=theme.freeze_headers,
                auto_filters=theme.auto_filters,
                include_totals=theme.include_totals,
                summary_has_chart_data=theme.summary_has_chart_data,
            )

    return theme


def apply_theme_to_word_style(theme: WordDocTheme) -> dict:
    """
    Convert a WordDocTheme into a dict matching DocumentStyle fields.

    Use this to populate spec.style from a professional theme.
    """
    return {
        "accent_color": theme.palette.primary,
        "header_footer_color": theme.palette.text_muted,
        "cover_subtitle_color": theme.palette.text_secondary,
        "body_font": theme.typography.body_font,
        "heading_font": theme.typography.heading_font,
        "cover_font": theme.typography.cover_font,
        "body_size": theme.typography.body_size,
        "h1_size": theme.typography.h1_size,
        "h2_size": theme.typography.h2_size,
        "h3_size": theme.typography.h3_size,
    }


def apply_theme_to_ppt_style(theme: PptDocTheme) -> dict:
    """Convert a PptDocTheme into a dict matching SlideStyle fields."""
    return {
        "accent_color": theme.palette.primary,
        "secondary_color": theme.palette.secondary,
        "tertiary_color": theme.palette.tertiary,
        "background_color": theme.palette.background,
        "surface_color": theme.palette.surface,
        "title_font": theme.typography.heading_font,
        "body_font": theme.typography.body_font,
        "title_size": theme.title_size,
        "body_size": theme.body_size,
        "subtitle_size": theme.subtitle_size,
    }


def apply_theme_to_excel_style(theme: ExcelDocTheme) -> dict:
    """Convert an ExcelDocTheme into a dict matching SpreadsheetStyle fields."""
    alt_color = theme.alternating_color or theme.palette.highlight
    return {
        "accent_color": theme.palette.primary,
        "header_font_color": "#FFFFFF",
        "body_font": theme.typography.body_font,
        "header_font": theme.typography.heading_font,
        "body_size": theme.typography.body_size,
        "header_size": theme.typography.body_size + 1,
        "alternating_row_color": alt_color,
    }
