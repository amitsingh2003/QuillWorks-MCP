from themes.ppt_theme_engine import PptCreativeTheme
from themes import register_theme
from themes.generators import build_generator

# Mapping of theme ID to display name and configuration
# Categories: "noise", "grid", "folk", "chaos", "default"
THEME_DEFINITIONS = {
    "brutalism_graphic_web": {"display": "Brutalism (Graphic/Web)", "cat": "chaos", "bg": "#F5F5F5", "p": ["#FF3366", "#000000"]},
    "swiss_style_international_typographic_style": {"display": "Swiss Style (International Typographic Style)", "cat": "grid", "bg": "#F0F0F0", "line": "#333333", "size": 100},
    "surrealism": {"display": "Surrealism", "cat": "noise", "c1": "#2c3e50", "c2": "#e74c3c", "c3": "#ecf0f1", "intensity": 0.8},
    "minimalism": {"display": "Minimalism", "cat": "grid", "bg": "#FFFFFF", "line": "#E0E0E0", "size": 200},
    "maximalism": {"display": "Maximalism", "cat": "chaos", "bg": "#111111", "p": ["#FF00FF", "#00FFFF", "#FFFF00", "#FF0000"]},
    "hand_drawn_sketchbook_collage": {"display": "Hand Drawn / Sketchbook Collage", "cat": "chaos", "bg": "#FFF8DC", "p": ["#8B4513", "#A0522D"]},
    "retro_70s_90s_general": {"display": "Retro (70s-90s General)", "cat": "noise", "c1": "#FF7F50", "c2": "#FFD700", "c3": "#8A2BE2", "intensity": 1.2},
    "memphis_design": {"display": "Memphis Design", "cat": "chaos", "bg": "#FFFFFF", "p": ["#FF1493", "#00BFFF", "#FFD700", "#32CD32", "#FF4500"]},
    "luxury_high_fashion_editorial": {"display": "Luxury / High Fashion Editorial", "cat": "default", "bg": "#1A1A1A"},
    "futuristic_sci_fi": {"display": "Futuristic / Sci-Fi", "cat": "grid", "bg": "#000B18", "line": "#00FFCC", "size": 60},
    "isometric_design": {"display": "Isometric Design", "cat": "grid", "bg": "#F4F4F9", "line": "#B0C4DE", "size": 120},
    "deconstructivism": {"display": "Deconstructivism", "cat": "chaos", "bg": "#222222", "p": ["#555555", "#888888", "#DDDDDD"]},
    "japandi": {"display": "Japandi", "cat": "default", "bg": "#EFEBE5"},
    "streetwear_streetwear_graphics": {"display": "Streetwear / Streetwear Graphics", "cat": "chaos", "bg": "#000000", "p": ["#FFFFFF", "#FF0000"]},
    "kawaii": {"display": "Kawaii", "cat": "noise", "c1": "#FFB7B2", "c2": "#FFDAC1", "c3": "#E2F0CB", "intensity": 0.5},
    "riviera_cote_dazur": {"display": "Riviera / Cote d'Azur", "cat": "noise", "c1": "#1E90FF", "c2": "#00FA9A", "c3": "#FFFACD", "intensity": 0.7},
    "new_liquid_liquid_chrome": {"display": "New Liquid / Liquid Chrome", "cat": "noise", "c1": "#C0C0C0", "c2": "#E0E0E0", "c3": "#FFFFFF", "intensity": 1.5},
    "retro_gorpcore": {"display": "Retro Gorpcore", "cat": "default", "bg": "#4B5320"},
    "wabi_sabi": {"display": "Wabi-Sabi", "cat": "noise", "c1": "#8B7D6B", "c2": "#CDAA7D", "c3": "#EED5B7", "intensity": 0.4},
    "urban_void": {"display": "Urban Void", "cat": "default", "bg": "#0A0A0A"},
    "holographic_aurora": {"display": "Holographic / Aurora", "cat": "noise", "c1": "#ff00cc", "c2": "#333399", "c3": "#00ffff", "intensity": 1.5},
    "70s_sci_fi": {"display": "70s Sci-Fi", "cat": "noise", "c1": "#ff4e00", "c2": "#ec9f05", "c3": "#bf3100", "intensity": 1.1},
    "heatmap_data_visualization": {"display": "Heatmap / Data Visualization", "cat": "noise", "c1": "#000080", "c2": "#FF0000", "c3": "#FFFF00", "intensity": 1.0},
    "analog_film_grain": {"display": "Analog / Film Grain", "cat": "noise", "c1": "#333333", "c2": "#666666", "c3": "#999999", "intensity": 0.8},
    "art_deco": {"display": "Art Deco", "cat": "folk", "bg": "#111111", "motif": "#D4AF37", "style": "deco"},
    "8_bit_pixel_art": {"display": "8-Bit / Pixel Art", "cat": "grid", "bg": "#000000", "line": "#333333", "size": 40},
    "chrome_heart_chrome_aesthetic": {"display": "Chrome Heart / Chrome Aesthetic", "cat": "noise", "c1": "#808080", "c2": "#A9A9A9", "c3": "#D3D3D3", "intensity": 1.3},
    "ascii_art": {"display": "ASCII Art", "cat": "grid", "bg": "#000000", "line": "#00FF00", "size": 20},
    "sketchbook_collage": {"display": "Sketchbook Collage", "cat": "chaos", "bg": "#FAF0E6", "p": ["#000000", "#555555"]},
    "blurry_floral": {"display": "Blurry Floral", "cat": "noise", "c1": "#FFB6C1", "c2": "#DB7093", "c3": "#FFF0F5", "intensity": 1.8},
    "y2k": {"display": "Y2K", "cat": "noise", "c1": "#FF00FF", "c2": "#00FFFF", "c3": "#C0C0C0", "intensity": 1.4},
    "overprint_risograph": {"display": "Overprint / Risograph", "cat": "noise", "c1": "#FF6347", "c2": "#4682B4", "c3": "#FFD700", "intensity": 0.9},
    "anti_design": {"display": "Anti-Design", "cat": "chaos", "bg": "#FFFF00", "p": ["#0000FF", "#FF0000", "#000000"]},
    "madhubani_mithila": {"display": "Madhubani / Mithila", "cat": "folk", "bg": "#FFFACD", "motif": "#8B0000", "style": "kolam"},
    "pattachitra": {"display": "Pattachitra", "cat": "folk", "bg": "#F5DEB3", "motif": "#A52A2A", "style": "kolam"},
    "kalamkari": {"display": "Kalamkari", "cat": "folk", "bg": "#FDF5E6", "motif": "#800000", "style": "kolam"},
    "pichwai": {"display": "Pichwai", "cat": "folk", "bg": "#006400", "motif": "#FFD700", "style": "kolam"},
    "gond_art": {"display": "Gond Art", "cat": "folk", "bg": "#2F4F4F", "motif": "#FF4500", "style": "warli"},
    "warli": {"display": "Warli", "cat": "folk", "bg": "#8B4513", "motif": "#FFFFFF", "style": "warli"},
    "batik_indian_tradition": {"display": "Batik (Indian tradition)", "cat": "noise", "c1": "#00008B", "c2": "#4169E1", "c3": "#87CEEB", "intensity": 0.7},
    "mughal_miniature": {"display": "Mughal Miniature", "cat": "folk", "bg": "#FAFAD2", "motif": "#228B22", "style": "deco"},
    "phad_painting": {"display": "Phad Painting", "cat": "folk", "bg": "#FF0000", "motif": "#FFFF00", "style": "warli"},
    "tanjore_thanjavur_painting": {"display": "Tanjore / Thanjavur Painting", "cat": "folk", "bg": "#B8860B", "motif": "#FFD700", "style": "deco"},
    "rogan_art": {"display": "Rogan Art", "cat": "folk", "bg": "#000000", "motif": "#FFD700", "style": "kolam"},
    "chittara": {"display": "Chittara", "cat": "folk", "bg": "#A0522D", "motif": "#FFFFFF", "style": "kolam"},
}

def generate_theme_css(name: str, display: str, cat: str, params: dict):
    # Depending on background intensity/color, we pick text colors
    bg_dark = False
    bg = params.get("bg", "#FFF")
    if bg in ["#000000", "#111111", "#1A1A1A", "#000B18", "#222222", "#4B5320", "#0A0A0A", "#8B4513", "#2F4F4F", "#006400", "#00008B", "#FF0000"]:
        bg_dark = True
    
    # Text colors
    text_primary = "#FFFFFF" if bg_dark else "#1A1A1A"
    text_secondary = "#E0E0E0" if bg_dark else "#4A4A4A"
    accent = params.get("motif", params.get("line", params.get("c1", "#4A90D9")))

    # Minimalist clean layout for the content wrapper so it sits ON TOP of the rich SVG background
    css = f"""
    .slide {{
        font-family: 'Inter', 'Segoe UI', sans-serif;
    }}
    .wrap {{
        position: absolute;
        left: 5%;
        right: 5%;
        top: 50%;
        transform: translateY(-50%);
        padding: 50px 60px;
        background: rgba({"0,0,0,0.85" if bg_dark else "255,255,255,0.92"});
        backdrop-filter: blur(10px);
        border: 1px solid rgba({"255,255,255,0.15" if bg_dark else "0,0,0,0.1"});
        border-radius: 12px;
        box-shadow: 0 25px 50px -12px rgba(0,0,0,0.25);
        z-index: 10;
    }}
    .kicker {{
        font-size: 14px;
        font-weight: 700;
        color: {accent};
        letter-spacing: 4px;
        text-transform: uppercase;
        margin-bottom: 24px;
    }}
    .title {{
        font-size: 64px;
        font-weight: 800;
        color: {text_primary};
        line-height: 1.1;
        margin-bottom: 24px;
        letter-spacing: -1.5px;
    }}
    .title strong {{
        color: {accent};
    }}
    .rule {{
        width: 120px;
        height: 4px;
        background: {accent};
        margin: 32px 0;
        border-radius: 2px;
    }}
    .sub {{
        font-size: 24px;
        font-weight: 400;
        color: {text_secondary};
        line-height: 1.6;
        max-width: 900px;
    }}
    """
    return css

# Dynamically generate all themes
for theme_id, config in THEME_DEFINITIONS.items():
    cat = config["cat"]
    
    bg_dark = False
    bg = config.get("bg", "#FFF")
    if bg in ["#000000", "#111111", "#1A1A1A", "#000B18", "#222222", "#4B5320", "#0A0A0A", "#8B4513", "#2F4F4F", "#006400", "#00008B", "#FF0000"]:
        bg_dark = True
    text_primary = "#FFFFFF" if bg_dark else "#1A1A1A"
    text_secondary = "#E0E0E0" if bg_dark else "#4A4A4A"
    accent = config.get("motif", config.get("line", config.get("c1", "#4A90D9")))

    css = generate_theme_css(theme_id, config["display"], cat, config)
    
    theme = PptCreativeTheme(
        name=theme_id,
        display_name=config["display"],
        category="dynamic_themes",
        description=f"Auto-generated {cat} theme.",
        mood_hint=f"Adapt to {config['display']} style.",
        title_hero_css_override=css,
        section_hero_css_override=css,
        content_header_css_override=css.replace("64px", "40px").replace("left: 5%; right: 5%;", "left: 40px; right: 40px; top: 20px; transform: none; padding: 20px 30px;"),
        closing_hero_css_override=css,
        accent_color=accent,
        background_color=bg,
        text_color=text_secondary,
        heading_font="Arial",
        body_font="Arial"
    )
    
    # Assign the correct algorithmic background generator
    gen_type = config.get("gen")
    theme.algorithmic_generator = build_generator(theme_id, cat, config, gen_type)
    
    # Register the theme
    register_theme(theme)
