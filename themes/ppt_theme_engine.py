from dataclasses import dataclass
import typing
@dataclass
class PptCreativeTheme:
    name: str                    # e.g., "madhubani"
    display_name: str            # e.g., "Madhubani"
    category: str                # "indian_heritage" | "modern_global"
    description: str             # One-line gallery description
    mood_hint: str               # Passed to LLM

    # Hero slide overrides
    title_hero_css_override: str
    section_hero_css_override: str
    content_header_css_override: str
    closing_hero_css_override: str

    # python-pptx overrides
    accent_color: str            # Primary hex color
    background_color: str        # Slide bg hex
    text_color: str              # Body text hex
    heading_font: str            # Font name
    body_font: str               # Body font
    google_fonts_url: str = ""   # If needed

    # Algorithmic Canvas Generator (Injects HTML/SVG/WebGL into hero slides)
    # The callback should return a string of raw HTML/SVG.
    algorithmic_generator: 'typing.Optional[typing.Callable[[], str]]' = None

    # Fallback
    fallback_accent: str = "#2B579A"
