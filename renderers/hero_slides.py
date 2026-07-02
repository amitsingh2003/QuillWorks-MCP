"""
renderers/hero_slides.py — magazine-grade "hero" slides via HTML/CSS → PNG.

Builds full-bleed background images for the high-impact slides (title, section
dividers, closing) using real CSS — gradients, layered shadows, big typography,
decorative blur shapes — then renders them to PNG through the offline Playwright
path (renderers/html_render.py). The PNG is dropped onto a slide as a full-bleed
image, giving a look python-pptx shapes can't reach.

Every function returns a PNG file path, or None if rendering is unavailable
(Playwright/Chromium missing) — callers then keep the native shape-based slide.
Fonts are a Windows/cross-platform system stack so nothing needs to be fetched.
"""

from __future__ import annotations

import html as _html
import logging
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

# 16:9 logical canvas; rendered at 2× for crisp slides (2560×1440).
_W, _H = 1280, 720
_FONT_STACK = "'Segoe UI', 'Helvetica Neue', Roboto, Arial, sans-serif"


def _clamp(v: int) -> int:
    return max(0, min(255, v))


def _hex_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = (hex_color or "#2B579A").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 0x2B, 0x57, 0x9A


def _shade(hex_color: str, factor: float) -> str:
    """factor < 1 darkens, > 1 lightens."""
    r, g, b = _hex_rgb(hex_color)
    return "#{:02X}{:02X}{:02X}".format(
        _clamp(int(r * factor)), _clamp(int(g * factor)), _clamp(int(b * factor))
    )


def _e(text: str) -> str:
    return _html.escape(str(text or ""))


def _save_png(png: Optional[bytes], name: str) -> Optional[str]:
    if not png:
        return None
    out_dir = Path(tempfile.gettempdir()) / "ms-word-mcp" / "hero"
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / name
    try:
        p.write_bytes(png)
        return str(p)
    except OSError as e:
        logger.debug("hero: could not save %s: %s", name, e)
        return None


def _page(body_css: str, body_html: str) -> str:
    """Wrap a body fragment in a full-canvas HTML document."""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
*{{margin:0;padding:0;box-sizing:border-box}}
html,body{{width:{_W}px;height:{_H}px;overflow:hidden;font-family:{_FONT_STACK};
  -webkit-font-smoothing:antialiased}}
.slide{{position:relative;width:{_W}px;height:{_H}px;overflow:hidden}}
{body_css}
</style></head><body><div class="slide">{body_html}</div></body></html>"""


def _render(html_doc: str, name: str) -> Optional[str]:
    try:
        from renderers.html_render import render_html_to_png
    except Exception as e:
        logger.debug("hero: html_render unavailable: %s", e)
        return None
    png = render_html_to_png(html_doc, width_px=_W, height_px=_H, device_scale=2.0)
    return _save_png(png, name)


def render_title_hero(
    title: str,
    subtitle: str = "",
    accent: str = "#2B579A",
    meta: str = "",
) -> Optional[str]:
    """Title slide: diagonal gradient, oversized title, accent rule, meta footer."""
    a = accent
    a_dark = _shade(a, 0.55)
    a_light = _shade(a, 1.35)
    css = f"""
.slide{{background:linear-gradient(135deg,{a_dark} 0%,{a} 55%,{a_light} 130%)}}
.blur1{{position:absolute;width:560px;height:560px;border-radius:50%;
  top:-220px;right:-160px;background:rgba(255,255,255,.10);filter:blur(8px)}}
.blur2{{position:absolute;width:380px;height:380px;border-radius:50%;
  bottom:-180px;left:-120px;background:rgba(255,255,255,.07)}}
.wrap{{position:absolute;left:96px;right:96px;top:50%;transform:translateY(-50%)}}
.kicker{{font-size:20px;letter-spacing:6px;text-transform:uppercase;
  color:rgba(255,255,255,.78);font-weight:600;margin-bottom:26px}}
.title{{font-size:74px;line-height:1.05;color:#fff;font-weight:700;
  letter-spacing:-1.5px;max-width:1000px;text-shadow:0 2px 18px rgba(0,0,0,.18)}}
.rule{{width:120px;height:6px;background:#fff;border-radius:3px;margin:34px 0 26px}}
.sub{{font-size:30px;color:rgba(255,255,255,.92);font-weight:300;max-width:880px}}
.meta{{position:absolute;left:96px;bottom:54px;font-size:19px;
  color:rgba(255,255,255,.72);letter-spacing:.5px}}
"""
    body = f"""
<div class="blur1"></div><div class="blur2"></div>
<div class="wrap">
  <div class="kicker">{_e(subtitle) if subtitle else 'Project Documentation'}</div>
  <div class="title">{_e(title)}</div>
  <div class="rule"></div>
  {f'<div class="sub">{_e(subtitle)}</div>' if subtitle else ''}
</div>
{f'<div class="meta">{_e(meta)}</div>' if meta else ''}
"""
    return _render(_page(css, body), "hero_title.png")


def render_section_hero(
    title: str,
    index: int = 0,
    accent: str = "#2B579A",
) -> Optional[str]:
    """Section divider: dark panel, oversized ghost number, section title."""
    a = accent
    a_dark = _shade(a, 0.42)
    css = f"""
.slide{{background:linear-gradient(120deg,#11151c 0%,{a_dark} 100%)}}
.num{{position:absolute;right:40px;bottom:-90px;font-size:420px;font-weight:800;
  color:rgba(255,255,255,.06);line-height:1}}
.bar{{position:absolute;left:96px;top:50%;transform:translateY(-50%);
  width:8px;height:200px;background:{a};border-radius:4px}}
.wrap{{position:absolute;left:140px;right:96px;top:50%;transform:translateY(-50%)}}
.kicker{{font-size:20px;letter-spacing:6px;text-transform:uppercase;
  color:{_shade(a,1.5)};font-weight:600;margin-bottom:20px}}
.title{{font-size:64px;line-height:1.08;color:#fff;font-weight:700;
  letter-spacing:-1px;max-width:920px}}
"""
    num = f"{index:02d}" if index else ""
    body = f"""
<div class="num">{_e(num)}</div>
<div class="bar"></div>
<div class="wrap">
  <div class="kicker">Section{f' {index:02d}' if index else ''}</div>
  <div class="title">{_e(title)}</div>
</div>
"""
    return _render(_page(css, body), f"hero_section_{index or 0}.png")


def _content_header_css(accent: str) -> str:
    """Shared title + light surface styling for HTML content slides."""
    return f"""
.slide{{background:#F5F3FB}}
.title{{position:absolute;left:74px;top:52px;font-size:40px;font-weight:600;
  color:#1A1526;letter-spacing:-.3px}}
.rule{{position:absolute;left:76px;top:112px;width:210px;height:5px;
  background:{accent};border-radius:3px}}
.row{{position:absolute;left:74px;right:74px;top:54%;transform:translateY(-50%);
  display:flex;gap:30px;justify-content:center;align-items:stretch}}
.card{{flex:1;background:#fff;border-radius:20px;
  box-shadow:0 12px 34px rgba(70,40,140,.12);text-align:center;
  display:flex;flex-direction:column;align-items:center;justify-content:center}}
"""


# Real brand logos (vendored offline from Simple Icons, CC0 — see
# assets/tech_logos/NOTICE.md). Maps normalized tech labels onto the simple-icons
# slug filenames. Anything not found falls back to a clean lettermark.
_LOGO_DIR = Path(__file__).parent / "assets" / "tech_logos"
_LOGO_ALIASES = {
    "nodejs": "nodedotjs", "node": "nodedotjs",
    "vue": "vuedotjs", "vuejs": "vuedotjs",
    "nextjs": "nextdotjs", "next": "nextdotjs",
    "nuxt": "nuxtdotjs", "nuxtjs": "nuxtdotjs",
    "cpp": "cplusplus", "cplus": "cplusplus",
    "csharp": "dotnet", "cs": "dotnet", "net": "dotnet", "dotnetcore": "dotnet",
    "aws": "amazonwebservices", "amazonaws": "amazonwebservices",
    "gcp": "googlecloud", "googlecloudplatform": "googlecloud",
    "azure": "microsoftazure",
    "postgres": "postgresql", "postgre": "postgresql",
    "rails": "rubyonrails",
    "k8s": "kubernetes",
    "sklearn": "scikitlearn",
    "ghactions": "githubactions",
    "tf": "tensorflow",
    "html": "html5", "css": "css3",
    "kafka": "apachekafka", "cassandra": "apachecassandra",
    "bash": "gnubash", "shell": "gnubash", "sh": "gnubash",
    "dynamodb": "amazondynamodb",
    "fastmcp": "", "mcp": "",  # no brand mark — force lettermark
}


def _logo_svg(label: str) -> Optional[str]:
    """Return inline white SVG for a technology label, or None (→ lettermark)."""
    import re as _re
    norm = _re.sub(r"[^a-z0-9]", "", (label or "").lower())
    if not norm:
        return None
    slug = _LOGO_ALIASES.get(norm, norm)
    if not slug:
        return None
    p = _LOGO_DIR / f"{slug}.svg"
    if not p.is_file():
        return None
    try:
        svg = p.read_text(encoding="utf-8")
    except OSError:
        return None
    # Drop the tooltip <title> and force white fill so the mark reads on the tile.
    svg = _re.sub(r"<title>.*?</title>", "", svg, flags=_re.S)
    svg = svg.replace("<svg ", '<svg fill="#ffffff" ', 1)
    return svg


def render_metrics_slide(
    title: str,
    metrics: List[dict],
    accent: str = "#2B579A",
) -> Optional[str]:
    """Metrics slide: a row of well-proportioned stat cards (number/label/sub)."""
    items = [m for m in (metrics or []) if (m.get("value") or m.get("label"))][:4]
    if not items:
        return None
    a_light = _shade(accent, 1.3)
    cards = ""
    for m in items:
        cards += f"""
<div class="card">
  <div class="accentbar"></div>
  <div class="num">{_e(m.get('value',''))}</div>
  <div class="label">{_e(m.get('label',''))}</div>
  {f'<div class="sub">{_e(m.get("subtitle",""))}</div>' if m.get('subtitle') else ''}
</div>"""
    css = _content_header_css(accent) + f"""
.card{{position:relative;padding:54px 26px;min-height:300px;overflow:hidden}}
.accentbar{{position:absolute;top:0;left:0;right:0;height:6px;
  background:linear-gradient(90deg,{accent},{a_light})}}
.num{{font-size:72px;font-weight:800;line-height:1;
  background:linear-gradient(135deg,{accent},{a_light});
  -webkit-background-clip:text;-webkit-text-fill-color:transparent}}
.label{{font-size:25px;font-weight:700;color:#1A1526;margin-top:22px}}
.sub{{font-size:18px;color:#6B6580;margin-top:10px}}
"""
    body = f'<div class="title">{_e(title)}</div><div class="rule"></div><div class="row">{cards}</div>'
    return _render(_page(css, body), "html_metrics.png")


def render_icon_grid_slide(
    title: str,
    items: List[dict],
    accent: str = "#2B579A",
) -> Optional[str]:
    """Icon-grid slide: cards with gradient icon tiles (emoji glyph or lettermark)."""
    its = [i for i in (items or []) if i.get("label")][:4]
    if not its:
        return None
    a_dark = _shade(accent, 0.7)
    a_light = _shade(accent, 1.3)
    cards = ""
    for it in its:
        label = it.get("label", "")
        # Real brand logo when we have one; otherwise a clean lettermark.
        logo = _logo_svg(label)
        inner = logo if logo else (_e(label.strip()[:1].upper()) if label.strip() else "•")
        cards += f"""
<div class="card">
  <div class="icon">{inner}</div>
  <div class="label">{_e(label)}</div>
  {f'<div class="desc">{_e(it.get("description",""))}</div>' if it.get('description') else ''}
</div>"""
    css = _content_header_css(accent) + f"""
.card{{padding:46px 24px;min-height:300px}}
.icon{{width:96px;height:96px;border-radius:24px;margin-bottom:26px;
  background:linear-gradient(135deg,{a_dark},{a_light});
  display:flex;align-items:center;justify-content:center;font-size:46px;
  color:#fff;font-weight:700;box-shadow:0 10px 24px {_shade(accent,0.9)}66}}
.icon svg{{width:52px;height:52px}}
.label{{font-size:26px;font-weight:700;color:#1A1526}}
.desc{{font-size:18px;color:#6B6580;margin-top:10px;max-width:230px}}
"""
    body = f'<div class="title">{_e(title)}</div><div class="rule"></div><div class="row">{cards}</div>'
    return _render(_page(css, body), "html_icongrid.png")


def render_timeline_slide(
    title: str,
    entries: List[dict],
    accent: str = "#2B579A",
) -> Optional[str]:
    """Horizontal timeline: numbered gradient nodes on a connecting rail."""
    its = [e for e in (entries or []) if (e.get("title") or e.get("label"))][:5]
    if not its:
        return None
    a_dark = _shade(accent, 0.7)
    a_light = _shade(accent, 1.3)
    nodes = ""
    for n, e in enumerate(its, 1):
        nodes += f"""
<div class="node">
  <div class="dot">{n}</div>
  <div class="lab">{_e(e.get('label',''))}</div>
  <div class="ttl">{_e(e.get('title',''))}</div>
  {f'<div class="desc">{_e(e.get("description",""))}</div>' if e.get('description') else ''}
</div>"""
    css = _content_header_css(accent) + f"""
.row{{align-items:flex-start}}
.rail{{position:absolute;left:12%;right:12%;top:calc(54% - 60px);height:5px;
  background:linear-gradient(90deg,{a_dark},{a_light});border-radius:3px;z-index:0}}
.node{{flex:1;display:flex;flex-direction:column;align-items:center;text-align:center;
  position:relative;z-index:1;padding:0 8px}}
.dot{{width:96px;height:96px;border-radius:50%;font-size:38px;font-weight:800;color:#fff;
  background:linear-gradient(135deg,{a_dark},{a_light});display:flex;align-items:center;
  justify-content:center;box-shadow:0 10px 24px {_shade(accent,0.9)}55}}
.lab{{font-size:17px;font-weight:700;color:{accent};margin-top:18px;
  letter-spacing:1.5px;text-transform:uppercase}}
.ttl{{font-size:23px;font-weight:700;color:#1A1526;margin-top:6px}}
.desc{{font-size:16px;color:#6B6580;margin-top:8px;max-width:220px}}
"""
    body = (f'<div class="title">{_e(title)}</div><div class="rule"></div>'
            f'<div class="rail"></div><div class="row">{nodes}</div>')
    return _render(_page(css, body), "html_timeline.png")


def render_process_flow_slide(
    title: str,
    steps: List[dict],
    accent: str = "#2B579A",
) -> Optional[str]:
    """Process flow: numbered step cards joined by arrows."""
    its = [s for s in (steps or []) if s.get("title")][:5]
    if not its:
        return None
    a_dark = _shade(accent, 0.7)
    a_light = _shade(accent, 1.3)
    parts = []
    for n, st in enumerate(its, 1):
        parts.append(f"""
<div class="step">
  <div class="badge">{n}</div>
  <div class="ttl">{_e(st.get('title',''))}</div>
  {f'<div class="desc">{_e(st.get("description",""))}</div>' if st.get('description') else ''}
</div>""")
    cards = '<div class="arrow">→</div>'.join(parts)
    css = _content_header_css(accent) + f"""
.step{{flex:1;background:#fff;border-radius:18px;padding:34px 20px;min-height:240px;
  box-shadow:0 12px 30px rgba(70,40,140,.10);text-align:center;
  display:flex;flex-direction:column;align-items:center;justify-content:flex-start}}
.badge{{width:62px;height:62px;border-radius:50%;font-size:26px;font-weight:800;color:#fff;
  background:linear-gradient(135deg,{a_dark},{a_light});display:flex;align-items:center;
  justify-content:center;margin-bottom:18px;box-shadow:0 8px 18px {_shade(accent,0.9)}55}}
.ttl{{font-size:22px;font-weight:700;color:#1A1526}}
.desc{{font-size:16px;color:#6B6580;margin-top:10px}}
.arrow{{flex:0 0 auto;display:flex;align-items:center;font-size:40px;font-weight:700;
  color:{accent};padding:0 4px}}
"""
    body = (f'<div class="title">{_e(title)}</div><div class="rule"></div>'
            f'<div class="row">{cards}</div>')
    return _render(_page(css, body), "html_process.png")


def render_comparison_slide(
    title: str,
    columns: List[dict],
    accent: str = "#2B579A",
) -> Optional[str]:
    """Comparison: side-by-side columns with a gradient header and checked items."""
    cols = [c for c in (columns or []) if c.get("heading")][:4]
    if not cols:
        return None
    a_dark = _shade(accent, 0.7)
    a_light = _shade(accent, 1.3)
    blocks = ""
    for c in cols:
        items = ""
        for it in (c.get("items") or [])[:6]:
            items += f'<div class="item"><span class="ck">•</span><span>{_e(it)}</span></div>'
        blocks += f"""
<div class="col">
  <div class="head">{_e(c.get('heading',''))}</div>
  <div class="items">{items}</div>
</div>"""
    css = _content_header_css(accent) + f"""
.row{{align-items:stretch;gap:26px}}
.col{{flex:1;background:#fff;border-radius:18px;overflow:hidden;
  box-shadow:0 12px 30px rgba(70,40,140,.10)}}
.head{{background:linear-gradient(135deg,{a_dark},{a_light});color:#fff;
  font-size:22px;font-weight:700;padding:22px 18px;text-align:center}}
.items{{padding:24px 26px}}
.item{{display:flex;gap:12px;align-items:flex-start;font-size:18px;color:#2A2435;
  padding:11px 0;line-height:1.35}}
.ck{{color:{accent};font-weight:800;font-size:18px;flex:0 0 auto}}
"""
    body = (f'<div class="title">{_e(title)}</div><div class="rule"></div>'
            f'<div class="row">{blocks}</div>')
    return _render(_page(css, body), "html_comparison.png")


def render_stats_highlight_slide(
    title: str,
    value: str,
    label: str = "",
    subtitle: str = "",
    accent: str = "#2B579A",
) -> Optional[str]:
    """Single hero statistic: a massive gradient number is the slide."""
    if not value:
        return None
    a_light = _shade(accent, 1.3)
    css = _content_header_css(accent) + f"""
.wrap{{position:absolute;left:0;right:0;top:54%;transform:translateY(-50%);text-align:center}}
.big{{font-size:200px;font-weight:800;line-height:1;
  background:linear-gradient(135deg,{accent},{a_light});
  -webkit-background-clip:text;-webkit-text-fill-color:transparent}}
.lab{{font-size:36px;font-weight:700;color:#1A1526;margin-top:8px}}
.sub{{font-size:22px;color:#6B6580;margin-top:14px}}
"""
    body = (f'<div class="title">{_e(title)}</div><div class="rule"></div>'
            f'<div class="wrap"><div class="big">{_e(value)}</div>'
            f'{f"<div class=\"lab\">{_e(label)}</div>" if label else ""}'
            f'{f"<div class=\"sub\">{_e(subtitle)}</div>" if subtitle else ""}</div>')
    return _render(_page(css, body), "html_stats.png")


def render_closing_hero(
    headline: str = "Thank You",
    stats: Optional[List[str]] = None,
    accent: str = "#2B579A",
) -> Optional[str]:
    """Closing slide: gradient, big headline, a row of summary stat chips."""
    a = accent
    a_dark = _shade(a, 0.5)
    a_light = _shade(a, 1.3)
    chips = ""
    for s in (stats or [])[:4]:
        chips += f'<div class="chip">{_e(s)}</div>'
    css = f"""
.slide{{background:linear-gradient(135deg,{a} 0%,{a_dark} 100%);
  display:flex;flex-direction:column;align-items:center;justify-content:center}}
.blur1{{position:absolute;width:480px;height:480px;border-radius:50%;
  top:-200px;left:-140px;background:rgba(255,255,255,.08)}}
.head{{font-size:88px;color:#fff;font-weight:700;letter-spacing:-1.5px;
  text-shadow:0 2px 18px rgba(0,0,0,.18)}}
.rule{{width:140px;height:6px;background:rgba(255,255,255,.85);
  border-radius:3px;margin:30px 0 40px}}
.chips{{display:flex;gap:22px;flex-wrap:wrap;justify-content:center;max-width:1040px}}
.chip{{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.25);
  color:#fff;font-size:22px;font-weight:500;padding:16px 28px;border-radius:40px;
  backdrop-filter:blur(4px)}}
"""
    body = f"""
<div class="blur1"></div>
<div class="head">{_e(headline)}</div>
<div class="rule"></div>
<div class="chips">{chips}</div>
"""
    return _render(_page(css, body), "hero_closing.png")
