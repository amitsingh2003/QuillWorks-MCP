from typing import Optional, List
import logging

from themes.ppt_theme_engine import PptCreativeTheme
from renderers.hero_slides import _save_png, _e, _render, _page

logger = logging.getLogger(__name__)

# Reusing the dimensions from hero_slides
_W, _H = 1280, 720
_FONT_STACK = "'Segoe UI', 'Helvetica Neue', Roboto, Arial, sans-serif"

_DEFAULT_TITLE_CSS = """
.wrap{position:absolute;left:96px;right:96px;top:50%;transform:translateY(-50%);z-index:10}
.kicker{font-size:20px;letter-spacing:6px;text-transform:uppercase;color:rgba(255,255,255,.9);font-weight:600;margin-bottom:26px}
.title{font-size:74px;line-height:1.05;color:#fff;font-weight:700;letter-spacing:-1.5px;max-width:1000px;text-shadow:0 2px 18px rgba(0,0,0,.18)}
.rule{width:120px;height:6px;background:#fff;border-radius:3px;margin:34px 0 26px}
.sub{font-size:30px;color:rgba(255,255,255,.95);font-weight:300;max-width:880px}
.meta{position:absolute;left:96px;bottom:54px;font-size:19px;color:rgba(255,255,255,.8);letter-spacing:.5px;z-index:10}
"""

_DEFAULT_SECTION_CSS = """
.num{position:absolute;right:40px;bottom:-90px;font-size:420px;font-weight:800;color:rgba(255,255,255,.1);line-height:1;z-index:5}
.wrap{position:absolute;left:140px;right:96px;top:50%;transform:translateY(-50%);z-index:10}
.kicker{font-size:20px;letter-spacing:6px;text-transform:uppercase;color:rgba(255,255,255,0.9);font-weight:600;margin-bottom:20px}
.title{font-size:64px;line-height:1.08;color:#fff;font-weight:700;letter-spacing:-1px;max-width:920px;text-shadow:0 2px 18px rgba(0,0,0,.18)}
"""

_DEFAULT_CLOSING_CSS = """
.wrap{position:absolute;left:96px;top:50%;transform:translateY(-50%);z-index:10}
.hl{font-size:140px;line-height:1;color:#fff;font-weight:800;letter-spacing:-3px;margin-bottom:40px;text-shadow:0 2px 18px rgba(0,0,0,.18)}
.chip-grid{display:flex;gap:16px;flex-wrap:wrap;max-width:800px}
.chip{padding:12px 24px;border-radius:30px;background:rgba(255,255,255,.1);backdrop-filter:blur(12px);color:#fff;font-size:20px;font-weight:500;letter-spacing:.5px;border:1px solid rgba(255,255,255,.2)}
"""
def _blueprint_schematic_svg() -> str:
    """Generates an inline SVG that looks like a technical engineering schematic drawing."""
    return """<svg viewBox="0 0 420 720" xmlns="http://www.w3.org/2000/svg" style="width:420px;height:720px">
  <defs>
    <style>
      .bp { stroke: #4A90D9; fill: none; stroke-width: 0.8; opacity: 0.9; }
      .bp-thin { stroke: #4A90D9; fill: none; stroke-width: 0.4; opacity: 0.5; }
      .bp-dash { stroke: #4A90D9; fill: none; stroke-width: 0.5; stroke-dasharray: 5,4; opacity: 0.55; }
      .bp-fill { fill: rgba(74,144,217,0.07); stroke: #4A90D9; stroke-width: 0.5; }
      .bp-text { fill: #4A90D9; font-family: "Courier New", monospace; font-size: 9px; opacity: 0.8; }
      .bp-label { fill: rgba(74,144,217,0.6); font-family: "Courier New", monospace; font-size: 8px; }
    </style>
  </defs>

  <!-- Title block top -->
  <rect x="20" y="20" width="380" height="40" class="bp-thin"/>
  <line x1="20" y1="40" x2="400" y2="40" class="bp-thin"/>
  <text x="30" y="34" class="bp-text">ISOMETRIC COMPONENT ASSEMBLY</text>
  <text x="30" y="54" class="bp-label">DWG NO: BP-0042-A · SCALE: 1:1 · REV: C</text>

  <!-- Main component: large circle with crosshair -->
  <circle cx="210" cy="300" r="130" class="bp"/>
  <circle cx="210" cy="300" r="100" class="bp-thin"/>
  <circle cx="210" cy="300" r="60"  class="bp-thin"/>
  <circle cx="210" cy="300" r="20"  class="bp"/>
  <circle cx="210" cy="300" r="6"   class="bp-fill"/>
  <!-- Crosshair -->
  <line x1="40"  y1="300" x2="380" y2="300" class="bp-dash"/>
  <line x1="210" y1="140" x2="210" y2="460" class="bp-dash"/>
  <!-- 45-degree construction lines -->
  <line x1="118" y1="208" x2="302" y2="392" class="bp-thin"/>
  <line x1="302" y1="208" x2="118" y2="392" class="bp-thin"/>

  <!-- Bolt holes on bolt circle (r=85) -->
  <circle cx="210" cy="215" r="8" class="bp"/>
  <circle cx="290" cy="258" r="8" class="bp"/>
  <circle cx="290" cy="342" r="8" class="bp"/>
  <circle cx="210" cy="385" r="8" class="bp"/>
  <circle cx="130" cy="342" r="8" class="bp"/>
  <circle cx="130" cy="258" r="8" class="bp"/>

  <!-- Dimension lines -->
  <!-- Horizontal span -->
  <line x1="80" y1="300" x2="340" y2="300" class="bp-thin" stroke-dasharray="0"/>
  <line x1="80"  y1="290" x2="80"  y2="310" class="bp"/>
  <line x1="340" y1="290" x2="340" y2="310" class="bp"/>
  <!-- Arrow heads -->
  <polygon points="88,300 80,296 80,304" fill="#4A90D9" opacity="0.7"/>
  <polygon points="332,300 340,296 340,304" fill="#4A90D9" opacity="0.7"/>
  <text x="183" y="295" class="bp-text">Ø 260.00</text>

  <!-- Vertical dimension -->
  <line x1="210" y1="170" x2="210" y2="430" class="bp-thin" stroke-dasharray="0" opacity="0.4"/>
  <line x1="200" y1="170" x2="220" y2="170" class="bp"/>
  <line x1="200" y1="430" x2="220" y2="430" class="bp"/>
  <text x="215" y="305" class="bp-text" transform="rotate(-90,215,305)">Ø 260.00</text>

  <!-- Callout lines -->
  <line x1="210" y1="215" x2="350" y2="175" class="bp-thin"/>
  <circle cx="350" cy="165" r="15" class="bp-thin"/>
  <text x="342" y="169" class="bp-text">A</text>

  <line x1="340" y1="300" x2="395" y2="250" class="bp-thin"/>
  <circle cx="395" cy="240" r="15" class="bp-thin"/>
  <text x="387" y="244" class="bp-text">B</text>

  <!-- Detail box bottom -->
  <rect x="20" y="520" width="380" height="160" class="bp-thin"/>
  <line x1="20"  y1="540" x2="400" y2="540" class="bp-thin"/>
  <text x="30" y="534" class="bp-text">DETAIL NOTES</text>
  <!-- Note lines -->
  <line x1="30" y1="560" x2="200" y2="560" class="bp-thin" opacity="0.3"/>
  <text x="30" y="557" class="bp-label">1. ALL DIMS IN MM UNLESS NOTED</text>
  <line x1="30" y1="580" x2="200" y2="580" class="bp-thin" opacity="0.3"/>
  <text x="30" y="577" class="bp-label">2. SURFACE FINISH: Ra 1.6μm</text>
  <line x1="30" y1="600" x2="200" y2="600" class="bp-thin" opacity="0.3"/>
  <text x="30" y="597" class="bp-label">3. TOLERANCE: ±0.05</text>
  <line x1="30" y1="620" x2="200" y2="620" class="bp-thin" opacity="0.3"/>
  <text x="30" y="617" class="bp-label">4. MATERIAL: AL 6061-T6</text>
  <!-- Material table -->
  <rect x="220" y="548" width="160" height="22" class="bp-thin"/>
  <rect x="220" y="570" width="160" height="22" class="bp-thin"/>
  <rect x="220" y="592" width="160" height="22" class="bp-thin"/>
  <rect x="220" y="614" width="160" height="22" class="bp-thin"/>
  <line x1="310" y1="548" x2="310" y2="636" class="bp-thin"/>
  <text x="228" y="562" class="bp-label">ITEM</text>
  <text x="320" y="562" class="bp-label">PART NO</text>
  <text x="228" y="584" class="bp-label">01</text>
  <text x="320" y="584" class="bp-label">BRG-6204</text>
  <text x="228" y="606" class="bp-label">02</text>
  <text x="320" y="606" class="bp-label">HSG-A42</text>
  <text x="228" y="628" class="bp-label">03</text>
  <text x="320" y="628" class="bp-label">SHFT-18MM</text>

  <!-- Section view indicator -->
  <line x1="50" y1="430" x2="50" y2="510" class="bp-dash"/>
  <line x1="50" y1="510" x2="100" y2="510" class="bp-dash"/>
  <text x="55" y="505" class="bp-text">SEC A-A</text>
</svg>"""

def _blueprint_geo_svg() -> str:
    """Section slide: geometric octagon technical drawing."""
    return """<svg viewBox="0 0 300 300" xmlns="http://www.w3.org/2000/svg">
  <defs><style>.g{stroke:#4A90D9;fill:none;stroke-width:1;opacity:.9}.gt{stroke:#4A90D9;fill:none;stroke-width:.5;opacity:.5}.gd{stroke:#4A90D9;fill:none;stroke-width:.4;stroke-dasharray:6,4;opacity:.6}.gf{fill:rgba(74,144,217,.08);stroke:#4A90D9;stroke-width:.6}.gt2{fill:#4A90D9;font-family:'Courier New',monospace;font-size:9px;opacity:.7}</style></defs>
  <!-- Outer octagon -->
  <polygon points="150,30 228,72 258,150 228,228 150,270 72,228 42,150 72,72" class="g"/>
  <!-- Inner octagon -->
  <polygon points="150,75 198,98 215,150 198,202 150,225 102,202 85,150 102,98" class="gt"/>
  <!-- Center cross -->
  <line x1="40" y1="150" x2="260" y2="150" class="gd"/>
  <line x1="150" y1="40"  x2="150" y2="260" class="gd"/>
  <!-- Circles -->
  <circle cx="150" cy="150" r="90" class="gt"/>
  <circle cx="150" cy="150" r="55" class="gt"/>
  <circle cx="150" cy="150" r="18" class="g"/>
  <circle cx="150" cy="150" r="4"  class="gf"/>
  <!-- Diagonal lines connecting octagon vertices through center -->
  <line x1="72" y1="72"   x2="228" y2="228" class="gt"/>
  <line x1="228" y1="72"  x2="72"  y2="228" class="gt"/>
  <!-- Callout dots -->
  <circle cx="150" cy="30" r="5" class="g"/>
  <circle cx="258" cy="150" r="5" class="g"/>
  <circle cx="150" cy="270" r="5" class="g"/>
  <circle cx="42" cy="150" r="5" class="g"/>
  <!-- Labels -->
  <text x="155" y="26" class="gt2">A</text>
  <text x="263" y="153" class="gt2">B</text>
  <text x="140" y="283" class="gt2">C</text>
  <text x="24" y="153" class="gt2">D</text>
</svg>"""

def _blueprint_closing_html() -> str:
    return """
<div class="bp-circle"></div>
<div class="bp-circle2"></div>
"""

def _themed_page(theme: PptCreativeTheme, body_css: str, body_html: str) -> str:
    """Wrap a body fragment in a full-canvas HTML document using theme fonts."""
    font_family = theme.body_font or theme.heading_font or _FONT_STACK
    
    html = f"""<!doctype html><html><head><meta charset="utf-8">"""
    if theme.google_fonts_url:
        html += f"""<link href="{theme.google_fonts_url}" rel="stylesheet">"""
    
    html += f"""<style>
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{_W}px;height:{_H}px;overflow:hidden;font-family:'{font_family}', {_FONT_STACK};
  -webkit-font-smoothing:antialiased}}
.slide{{position:relative;width:{_W}px;height:{_H}px;overflow:hidden}}
{body_css}
</style></head><body><div class="slide">{body_html}</div></body></html>"""
    return html

def _render_themed(html_doc: str, name: str) -> Optional[str]:
    try:
        from renderers.html_render import render_html_to_png
    except Exception as e:
        logger.debug("hero: html_render unavailable: %s", e)
        return None
    png = render_html_to_png(html_doc, width_px=_W, height_px=_H, device_scale=2.0)
    return _save_png(png, name)

def render_title_hero_themed(
    title: str,
    subtitle: str = "",
    theme: Optional[PptCreativeTheme] = None,
    accent: str = "#2B579A",
    meta: str = "",
) -> Optional[str]:
    """Themed wrapper around hero_slides.render_title_hero."""
    if theme is None:
        from renderers.hero_slides import render_title_hero
        return render_title_hero(title, subtitle, accent, meta)

    # Blueprint: inject SVG schematic panel on the right
    extra_html = ""
    if theme.name == "blueprint":
        extra_html = f'<div class="bp-schematic">{_blueprint_schematic_svg()}</div><div class="dim-h"></div>'
    elif hasattr(theme, "algorithmic_generator") and theme.algorithmic_generator is not None:
        extra_html = theme.algorithmic_generator()

    body = f"""
{extra_html}
<div class="wrap">
  <div class="kicker">{_e(subtitle) if subtitle else 'Technical Documentation'}</div>
  <div class="title">{_e(title)}</div>
  <div class="rule"></div>
  {f'<div class="sub">{_e(subtitle)}</div>' if subtitle else ''}
</div>
{f'<div class="meta">{_e(meta)}</div>' if meta else ''}
"""
    css = theme.title_hero_css_override
    if not css:
        css = _DEFAULT_TITLE_CSS
    return _render_themed(_themed_page(theme, css, body), f"hero_title_{theme.name}.png")

def render_section_hero_themed(
    title: str,
    index: int = 0,
    theme: Optional[PptCreativeTheme] = None,
    accent: str = "#2B579A",
) -> Optional[str]:
    """Themed wrapper around hero_slides.render_section_hero."""
    if theme is None:
        from renderers.hero_slides import render_section_hero
        return render_section_hero(title, index, accent)

    num = f"{index:02d}" if index else ""
    extra_html = ""
    if theme.name == "blueprint":
        extra_html = f'<div class="bp-section-geo">{_blueprint_geo_svg()}</div>'
    elif hasattr(theme, "algorithmic_generator") and theme.algorithmic_generator is not None:
        extra_html = theme.algorithmic_generator()

    body = f"""
{extra_html}
<div class="num">{_e(num)}</div>
<div class="wrap">
  <div class="kicker">Section{f' {index:02d}' if index else ''}</div>
  <div class="title">{_e(title)}</div>
</div>
"""
    css = theme.section_hero_css_override
    if not css:
        css = _DEFAULT_SECTION_CSS
    return _render_themed(_themed_page(theme, css, body), f"hero_section_{index or 0}_{theme.name}.png")

def render_closing_hero_themed(
    headline: str = "Thank You",
    stats: Optional[List[str]] = None,
    theme: Optional[PptCreativeTheme] = None,
    accent: str = "#2B579A",
) -> Optional[str]:
    """Themed wrapper around hero_slides.render_closing_hero."""
    if theme is None:
        from renderers.hero_slides import render_closing_hero
        return render_closing_hero(headline, stats, accent)

    chips = ""
    for s in (stats or [])[:4]:
        chips += f'<div class="chip">{_e(s)}</div>'

    extra_html = ""
    if theme.name == "blueprint":
        extra_html = f'{_blueprint_closing_html()}<div class="dim-h"></div>'
    elif hasattr(theme, "algorithmic_generator") and theme.algorithmic_generator is not None:
        extra_html = theme.algorithmic_generator()

    body = f"""
{extra_html}
<div class="head">{_e(headline)}</div>
<div class="rule"></div>
<div class="chips">{chips}</div>
"""
    css = theme.closing_hero_css_override
    if not css:
        css = _DEFAULT_CLOSING_CSS
    return _render_themed(_themed_page(theme, css, body), f"hero_closing_{theme.name}.png")

def _extract_slide_bg_css(full_css: str) -> str:
    """Extract only .slide and decorative CSS blocks from a full CSS override.
    
    Uses brace-counting to handle multi-line CSS blocks properly.
    Keeps .slide, .bp-*, .accent-bar rules. Strips layout rules like
    .title, .rule, .row, .card, .wrap etc.
    """
    import re
    # Parse CSS into blocks: selector { ... }
    result = []
    # Match each CSS rule block
    blocks = re.findall(r'(/\*.*?\*/|[^{}]+)\{([^{}]*)\}', full_css, re.DOTALL)
    
    skip_selectors = {'.title', '.rule', '.row', '.card', '.wrap', '.num',
                      '.kicker', '.sub', '.meta', '.head', '.chips', '.chip'}
    
    for selector_raw, body in blocks:
        selector = selector_raw.strip()
        # Check if this selector should be skipped
        base_sel = selector.split('::')[0].split(':')[0].strip()
        if base_sel in skip_selectors:
            continue
        result.append(f"{selector} {{{body}}}")
    
    return "\n".join(result)


def _blueprint_content_svg() -> str:
    """Subtle geometric SVG watermark for blueprint content slides."""
    return """<svg viewBox="0 0 1280 720" xmlns="http://www.w3.org/2000/svg" style="position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none">
  <defs><style>
    .cg{stroke:#4A90D9;fill:none;stroke-width:.4;opacity:.12}
    .cd{stroke:#4A90D9;fill:none;stroke-width:.3;stroke-dasharray:4,3;opacity:.1}
    .ct{fill:#4A90D9;font-family:'Courier New',monospace;font-size:8px;opacity:.15}
  </style></defs>
  <!-- Compass rose bottom-right -->
  <circle cx="1180" cy="620" r="50" class="cg"/>
  <circle cx="1180" cy="620" r="35" class="cg"/>
  <circle cx="1180" cy="620" r="12" class="cg"/>
  <line x1="1180" y1="565" x2="1180" y2="675" class="cd"/>
  <line x1="1125" y1="620" x2="1235" y2="620" class="cd"/>
  <line x1="1144" y1="584" x2="1216" y2="656" class="cd"/>
  <line x1="1216" y1="584" x2="1144" y2="656" class="cd"/>
  <text x="1178" y="562" class="ct">N</text>
  <!-- Corner tick marks -->
  <line x1="20" y1="20" x2="60" y2="20" class="cg"/>
  <line x1="20" y1="20" x2="20" y2="50" class="cg"/>
  <line x1="1260" y1="20" x2="1220" y2="20" class="cg"/>
  <line x1="1260" y1="20" x2="1260" y2="50" class="cg"/>
  <line x1="20" y1="700" x2="60" y2="700" class="cg"/>
  <line x1="20" y1="700" x2="20" y2="670" class="cg"/>
  <!-- Registration marks -->
  <circle cx="640" cy="10" r="4" class="cg"/>
  <line x1="640" y1="3" x2="640" y2="17" class="cg"/>
  <line x1="633" y1="10" x2="647" y2="10" class="cg"/>
</svg>"""


def render_content_bg_themed(
    theme: Optional[PptCreativeTheme] = None,
) -> Optional[str]:
    """Generates a rich decorative background for standard content slides.
    
    For Blueprint: renders the blueprint grid, corner brackets, side accent,
    header bar, compass rose watermark, and bottom footer — all via HTML/CSS/SVG.
    
    For other themes: renders the theme atmosphere with an accent bar.
    """
    if theme is None:
        return None

    source_css = theme.content_header_css_override or theme.title_hero_css_override
    if not source_css:
        return None

    bg_css = _extract_slide_bg_css(source_css)
    accent = theme.accent_color or "#2563EB"

    if theme.name == "blueprint":
        # Full blueprint atmosphere with SVG watermark
        bg_css += """
.bp-side { position: absolute; top: 0; left: 0; bottom: 0; width: 5px;
    background: linear-gradient(180deg, #4A90D9 0%, rgba(74,144,217,0.1) 100%); }
.bp-header { position: absolute; top: 0; left: 0; right: 0; height: 4px;
    background: linear-gradient(90deg, #4A90D9 0%, rgba(74,144,217,0.15) 40%, transparent 100%); }
.bp-footer { position: absolute; bottom: 0; left: 0; right: 0; height: 24px;
    border-top: 1px solid rgba(74,144,217,0.2);
    background: rgba(10,22,40,0.5); }
.bp-ftxt { position: absolute; bottom: 5px; left: 12px;
    font-size: 8px; color: rgba(74,144,217,0.4);
    font-family: 'Courier New', monospace; letter-spacing: 3px; }
"""
        body = f"""
<div class="bp-side"></div>
<div class="bp-header"></div>
<div class="bp-footer"></div>
<div class="bp-ftxt">CONFIDENTIAL · INTERNAL USE ONLY</div>
{_blueprint_content_svg()}
"""
    elif hasattr(theme, "algorithmic_generator") and theme.algorithmic_generator is not None:
        body = theme.algorithmic_generator()
    else:
        bg_css += f"""
.accent-bar {{
    position: absolute;
    bottom: 0; left: 0; right: 0;
    height: 6px;
    background: {accent};
}}
"""
        body = """<div class="accent-bar"></div>"""

    return _render_themed(_themed_page(theme, bg_css, body), f"content_bg_{theme.name}.png")
