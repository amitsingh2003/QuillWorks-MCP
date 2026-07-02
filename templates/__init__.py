"""
templates/ – Professional document design templates and theme presets.

Provides audience-specific, document-type-specific design configurations
that produce high-quality, market-standard outputs regardless of whether
the user specifies design preferences.
"""

from templates.professional_themes import (
    get_word_theme,
    get_ppt_theme,
    get_excel_theme,
    AUDIENCE_PROFILES,
    WORD_DOC_TYPE_THEMES,
    PPT_DOC_TYPE_THEMES,
    EXCEL_DOC_TYPE_THEMES,
)

__all__ = [
    "get_word_theme",
    "get_ppt_theme",
    "get_excel_theme",
    "AUDIENCE_PROFILES",
    "WORD_DOC_TYPE_THEMES",
    "PPT_DOC_TYPE_THEMES",
    "EXCEL_DOC_TYPE_THEMES",
]
