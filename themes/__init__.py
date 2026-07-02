import logging
from typing import Optional

from models.presentation_models import PresentationSpec
from themes.ppt_theme_engine import PptCreativeTheme

logger = logging.getLogger(__name__)

# Registry to hold all themes
_THEME_REGISTRY: dict[str, PptCreativeTheme] = {}

def register_theme(theme: PptCreativeTheme):
    _THEME_REGISTRY[theme.name] = theme

def get_theme(name: str) -> Optional[PptCreativeTheme]:
    """Fuzzy-match a theme name from the registry. Returns None for no match."""
    if not name:
        return None
        
    try:
        import themes.future_themes
        import themes.global_themes
        import themes.indian_themes
    except ImportError as e:
        logger.warning(f"Error loading creative themes: {e}")
        
    import re

    name = re.sub(r"[^a-z0-9]+", "_", name.lower().strip())
    name = re.sub(r"_+", "_", name).strip("_")
    
    # Exact match
    if name in _THEME_REGISTRY:
        return _THEME_REGISTRY[name]
        
    # Name substring match
    for k, v in _THEME_REGISTRY.items():
        if name in k or k in name:
            return v
            
    # Number match (if user entered "1" or "12")
    try:
        num = int(name)
        # Sort keys to maintain order from gallery 1 to 20
        # Hardcoding the map is safer here
        theme_map = {
            1: "neobrutalism", 2: "dark_academia", 3: "blueprint", 4: "glassmorphism",
            5: "art_deco", 6: "swiss_style", 7: "memphis", 8: "synthwave",
            9: "y2k", 10: "kawaii", 11: "warli", 12: "madhubani", 13: "pichwai",
            14: "gond", 15: "tanjore", 16: "mughal", 17: "kalamkari", 18: "pattachitra",
            19: "phad", 20: "rogan"
        }
        if num in theme_map and theme_map[num] in _THEME_REGISTRY:
            return _THEME_REGISTRY[theme_map[num]]
    except ValueError:
        pass
        
    return None

def apply_creative_theme_to_spec(
    spec: PresentationSpec,
    theme_name: str,
) -> PresentationSpec:
    """
    Apply theme to spec. Modifies ONLY the style fields.
    Returns the same spec unchanged if theme not found.
    This function is the SOLE bridge between the theme world and the spec world.
    """
    # Initialize all themes (lazy load them here to avoid circular imports and ensure they register)
    # They are already loaded in get_theme now, but this doesn't hurt.

    theme = get_theme(theme_name)
    if not theme:
        logger.warning("Theme '%s' not found, using default", theme_name)
        return spec   # ← unchanged, safe fallback

    # Inject theme into spec style
    spec.style.accent_color = theme.accent_color
    spec.style.background_color = theme.background_color
    spec.style.title_font = theme.heading_font
    spec.style.body_font = theme.body_font

    # Attach theme name for hero_slides.py / renderer to pick up.
    # Keep the public field and the private compatibility attribute in sync.
    spec.creative_theme_name = theme.name
    try:
        object.__setattr__(spec, "_creative_theme", theme.name)
    except Exception:
        logger.debug("Unable to set private creative theme attribute on spec", exc_info=True)

    return spec
