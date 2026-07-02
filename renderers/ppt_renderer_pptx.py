"""
renderers/ppt_renderer_pptx.py – Professional PowerPoint renderer using python-pptx.

Design principles (Senior UI/UX):
  1. GRID-SNAPPED — All positions use the 12-column grid system
  2. TOKEN-BASED — Only spacing/radius/color tokens, no magic numbers
  3. VERTICALLY CENTERED — Element groups center in available space
  4. MINIMAL DECORATION — Clean accents, no random geometric shapes
  5. SHADOW DEPTH — Subtle elevation creates visual hierarchy
  6. SEMANTIC COLOR — Colors encode meaning, not just variety
  7. READABLE — Font floor at 16pt for content, 14pt for captions

Supports slide layouts:
  - title_slide: elegant dark title + subtle accent line
  - title_content: heading + bullet/text content
  - metrics: KPI cards with elevation and icon initials
  - process_flow: numbered steps with thin chevron connectors
  - timeline: horizontal timeline with balanced cards
  - comparison: multi-column with consistent header bands
  - table: data tables with proper cell padding
  - icon_grid: technology/icon cards with letter icons
  - section_header: clean full-width divider slide
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn

from models.presentation_models import (
    PresentationSpec,
    SlideContent,
    SlideStyle,
)
from agents.ppt_design_agent import (
    PptDesignEnhancer,
    PptDesignReviewer,
    PptColorPalette,
    PptTypography,
    SlideGridSystem,
    SpacingTokens,
    RadiusTokens,
    get_palette,
    get_ppt_design_enhancer,
    get_ppt_design_reviewer,
)

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# COLOR HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _hex_to_rgb(hex_str: str) -> RGBColor:
    """Convert '#RRGGBB' to RGBColor."""
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return RGBColor(0x1E, 0x3A, 0x5F)
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _lighten(hex_str: str, factor: float = 0.85) -> RGBColor:
    """Lighten a color by mixing with white."""
    h = hex_str.lstrip("#")
    if len(h) != 6:
        h = "1E3A5F"
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    r = int(r + (255 - r) * factor)
    g = int(g + (255 - g) * factor)
    b = int(b + (255 - b) * factor)
    return RGBColor(r, g, b)


def _darken(hex_str: str, factor: float = 0.2) -> RGBColor:
    """Darken a color."""
    h = hex_str.lstrip("#")
    if len(h) != 6:
        h = "1E3A5F"
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    r = int(r * (1 - factor))
    g = int(g * (1 - factor))
    b = int(b * (1 - factor))
    return RGBColor(r, g, b)


def _luminance(hex_str: str) -> float:
    """Compute relative luminance per WCAG 2.1 (0=black, 1=white)."""
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return 0.0
    r, g, b = int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255
    r = r / 12.92 if r <= 0.04045 else ((r + 0.055) / 1.055) ** 2.4
    g = g / 12.92 if g <= 0.04045 else ((g + 0.055) / 1.055) ** 2.4
    b = b / 12.92 if b <= 0.04045 else ((b + 0.055) / 1.055) ** 2.4
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _is_dark(hex_str: str) -> bool:
    """Returns True if color is perceptually dark (luminance < 0.35)."""
    return _luminance(hex_str) < 0.35


def _hex_blend(hex_a: str, hex_b: str, t: float = 0.5) -> str:
    """Blend two hex colors. t=0 → a, t=1 → b. Returns '#RRGGBB'."""
    ha, hb = hex_a.lstrip("#"), hex_b.lstrip("#")
    if len(ha) != 6:
        ha = "000000"
    if len(hb) != 6:
        hb = "FFFFFF"
    ra, ga, ba = int(ha[0:2], 16), int(ha[2:4], 16), int(ha[4:6], 16)
    rb, gb, bb = int(hb[0:2], 16), int(hb[2:4], 16), int(hb[4:6], 16)
    r = int(ra + (rb - ra) * t)
    g = int(ga + (gb - ga) * t)
    b = int(ba + (bb - ba) * t)
    return f"#{r:02X}{g:02X}{b:02X}"


def _palette_from_accent(accent_hex: str) -> "PptColorPalette":
    """Derive the closest named palette from an accent hex color using RGB heuristics."""
    h = accent_hex.lstrip("#")
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        return get_palette("corporate_blue")
    if g > r and g > b and g > 80:
        return get_palette("tailwind_emerald")   # green dominant
    if r > 100 and b > 100 and g < min(r, b) * 0.85:
        return get_palette("radix_violet")        # red+blue → purple
    if r > g * 1.4 and r > b * 1.4 and r > 140:
        return get_palette("tailwind_rose")       # red dominant
    if r > 160 and g > 100 and b < 80:
        return get_palette("tailwind_amber")      # amber/orange
    return get_palette("corporate_blue")


def _sanitize_text(text: str) -> str:
    """Strip markdown formatting from slide text."""
    text = re.sub(r'\*\*\*([^*]+)\*\*\*', r'\1', text)
    text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)
    text = re.sub(r'\*([^*]+)\*', r'\1', text)
    text = re.sub(r'`([^`]+)`', r'\1', text)
    text = re.sub(r'\*{2,}', '', text)
    text = re.sub(r'  +', ' ', text)
    return text.strip()


def _add_shadow(shape, blur_pt: float = 6, offset_pt: float = 3, alpha: int = 40):
    """
    Add a subtle drop shadow to a shape via python-pptx XML.
    Creates a professional floating/elevated look.
    """
    spPr = shape._element.spPr
    effectLst = spPr.find(qn('a:effectLst'))
    if effectLst is None:
        effectLst = spPr.makeelement(qn('a:effectLst'), {})
        spPr.append(effectLst)

    blur_emu = int(blur_pt * 12700)
    offset_emu = int(offset_pt * 12700)
    alpha_val = str(alpha * 1000)

    outerShdw = effectLst.makeelement(qn('a:outerShdw'), {
        'blurRad': str(blur_emu),
        'dist': str(offset_emu),
        'dir': '5400000',
        'algn': 'tl',
        'rotWithShape': '0',
    })

    srgbClr = outerShdw.makeelement(qn('a:srgbClr'), {'val': '000000'})
    alphaElem = srgbClr.makeelement(qn('a:alpha'), {'val': alpha_val})
    srgbClr.append(alphaElem)
    outerShdw.append(srgbClr)
    effectLst.append(outerShdw)


# ══════════════════════════════════════════════════════════════════════════════
# RENDERER
# ══════════════════════════════════════════════════════════════════════════════

_BLUEPRINT_MERMAID_CSS = """
* { font-family: "Courier New", monospace !important; }
.node rect, .node circle, .node ellipse, .node polygon, .node path { fill: rgba(74,144,217,0.1) !important; stroke: #4A90D9 !important; stroke-width: 2px !important; }
.edgePath .path { stroke: #4A90D9 !important; stroke-width: 2px !important; }
.edgeLabel { background-color: #0a1628 !important; color: #4A90D9 !important; font-weight: bold; }
.nodeLabel { color: #4A90D9 !important; font-weight: bold; }
.cluster rect { fill: rgba(74,144,217,0.05) !important; stroke: #4A90D9 !important; stroke-dasharray: 4,4 !important; stroke-width: 1px !important; }
.cluster-label { fill: rgba(74,144,217,0.8) !important; font-weight: bold; }
.marker { fill: #4A90D9 !important; stroke: #4A90D9 !important; }
"""

class PptxRenderer:
    """
    Renders a PresentationSpec to a .pptx file using python-pptx.

    Uses the full design token system:
      - Grid: 12-column with col_x() / span() for all X positioning
      - Spacing: SpacingTokens (xs/sm/md/lg/xl/xxl) for all gaps
      - Radius: RadiusTokens (sm/md/lg) for all corner rounding
      - Typography: PptTypography with enforced minimums
      - Color: PptColorPalette with semantic assignment

    No COM, no PowerPoint installation needed.
    """

    def __init__(self) -> None:
        self._prs: Optional[Presentation] = None
        self._style: SlideStyle = SlideStyle()
        self._slide_width: int = 0
        self._slide_height: int = 0
        self._grid: SlideGridSystem = SlideGridSystem()
        self._palette: PptColorPalette = PptColorPalette()
        self._typo: PptTypography = PptTypography()
        self._spacing: SpacingTokens = SpacingTokens()
        self._radius: RadiusTokens = RadiusTokens()

    def render(
        self,
        spec: PresentationSpec,
        output_path: Path,
        template_path: Optional[Path] = None,
    ) -> Path:
        """Render spec to output_path. Returns the resolved path."""
        self._spec = spec
        from core.hooks import get_hook_registry
        hooks = get_hook_registry()

        if not spec.slides:
            raise RuntimeError("PresentationSpec has no slides")

        # Apply design system enhancements
        try:
            enhancer = get_ppt_design_enhancer()
            enhancer.enhance(spec)
            logger.info("PptxRenderer: design system applied")
        except Exception as exc:
            logger.debug("Design enhancer skipped: %s", exc)

        # Apply smart layout auto-routing (content → best layout mapping)
        try:
            from agents.ppt_design_agent import apply_auto_routing, apply_slide_rhythm, apply_alternating_backgrounds
            apply_auto_routing(spec)
            apply_slide_rhythm(spec)
            apply_alternating_backgrounds(spec)
            logger.info("PptxRenderer: auto-routing + rhythm + alt-bg applied")
        except Exception as exc:
            logger.debug("Auto-routing skipped: %s", exc)

        # Run design review (logs but doesn't block)
        try:
            reviewer = get_ppt_design_reviewer()
            review = reviewer.review(spec)
            logger.info("PptxRenderer: design review — %s", review.summary)
        except Exception as exc:
            logger.debug("Design review skipped: %s", exc)

        hooks.emit_sync("before_render", spec=spec, app_type="pptx", output_path=output_path)
        logger.info("PptxRenderer: starting → %s", output_path.name)

        try:
            self._style = spec.style
            
            from themes import PptCreativeTheme
            from themes import get_theme
            
            theme_val = getattr(spec, "_creative_theme", None) or getattr(spec, "creative_theme_name", None)
            if isinstance(theme_val, PptCreativeTheme):
                theme_obj = theme_val
            else:
                theme_obj = get_theme(theme_val) if theme_val and str(theme_val).lower() != "none" else None
            
            if theme_obj:
                self._style.accent_color = theme_obj.accent_color
                self._style.background_color = theme_obj.background_color
                if theme_obj.heading_font:
                    self._style.title_font = theme_obj.heading_font
                if theme_obj.body_font:
                    self._style.body_font = theme_obj.body_font

            self._grid = SlideGridSystem()
            self._palette = _palette_from_accent(self._style.accent_color or "")
            
            if theme_obj:
                bg_hex = theme_obj.background_color
                if not bg_hex:
                    import re
                    css = theme_obj.content_header_css_override or theme_obj.title_hero_css_override or ""
                    m = re.search(r'background(?:-color)?\s*:\s*(#[0-9a-fA-F]{6})', css)
                    bg_hex = m.group(1).upper() if m else "#FFFFFF"
                
                txt_hex = theme_obj.text_color
                dark_bg = _is_dark(bg_hex)
                if not txt_hex:
                    txt_hex = "#FFFFFF" if dark_bg else "#1E293B"

                acc_hex = theme_obj.accent_color or "#2563EB"

                self._palette.background = bg_hex
                self._palette.surface = _hex_blend(bg_hex, "#808080", 0.08) if dark_bg else _hex_blend(bg_hex, "#FFFFFF", 0.3)
                self._palette.accent = acc_hex

                # ── Text colors: always ensure contrast against background ───
                print(f"DEBUG_THEME: overriding text_primary with {txt_hex}, theme_obj.text_color={theme_obj.text_color}")
                self._palette.text_primary = txt_hex
                self._palette.primary = txt_hex  # ensure title fonts also use the correct color
                # text_secondary: blend text_primary toward the background by 35%
                self._palette.text_secondary = _hex_blend(txt_hex, bg_hex, 0.35)
                # text_muted: blend even further (55%)
                self._palette.text_muted = _hex_blend(txt_hex, bg_hex, 0.55)
                # text_on_dark: for gradient/accent backgrounds on title/section slides
                if dark_bg:
                    # Dark theme → light text on dark
                    self._palette.text_on_dark = "#F1F5F9"
                else:
                    # Light theme → dark text on light (title slide bg will also be light)
                    self._palette.text_on_dark = txt_hex

                # ── Gradients: use background shades (NOT accent) ────────────
                if dark_bg:
                    self._palette.gradient_start = _hex_blend(bg_hex, "#000000", 0.15)
                    self._palette.gradient_end = bg_hex
                else:
                    self._palette.gradient_start = bg_hex
                    self._palette.gradient_end = _hex_blend(bg_hex, "#000000", 0.05)

                # ── Card accent colors: monochromatic tints of the accent ────
                self._palette.card_colors = [
                    acc_hex,
                    _hex_blend(acc_hex, "#000000", 0.20),
                    _hex_blend(acc_hex, "#FFFFFF", 0.25),
                    _hex_blend(acc_hex, "#000000", 0.35),
                    _hex_blend(acc_hex, "#FFFFFF", 0.45),
                    _hex_blend(acc_hex, "#000000", 0.50),
                ]

            self._typo = PptTypography()
            
            if theme_obj:
                if theme_obj.heading_font:
                    self._typo.heading_font = theme_obj.heading_font
                if theme_obj.body_font:
                    self._typo.body_font = theme_obj.body_font

            self._spacing = SpacingTokens()
            self._radius = RadiusTokens()

            # Advisory WCAG contrast audit of the key text/background pairs
            # (does not mutate the curated palette — just flags regressions, e.g.
            # from a custom accent). Large-text AA threshold (slide text is big).
            try:
                from core.design_quality import audit_palette_contrast
                p = self._palette
                _audit = audit_palette_contrast({
                    "text_primary_on_bg": (p.text_primary, p.background),
                    "text_secondary_on_surface": (p.text_secondary, p.surface),
                    "text_on_dark_on_gradient": (p.text_on_dark, p.gradient_end),
                    "white_on_accent": ("#FFFFFF", p.accent),
                })
                if not _audit["passed"]:
                    logger.warning("PPT contrast audit: %d low-contrast pair(s): %s",
                                   len(_audit["failures"]), _audit["failures"])
            except Exception as _ca_exc:
                logger.debug("Contrast audit skipped: %s", _ca_exc)

            # Override typography from spec style (so MCP tool font choices propagate)
            if spec.style.title_font:
                self._typo.title_font = spec.style.title_font
            if spec.style.body_font:
                self._typo.body_font = spec.style.body_font

            self._prs = Presentation(str(template_path)) if template_path and template_path.exists() else Presentation()

            # Set widescreen 16:9
            self._prs.slide_width = Inches(13.333)
            self._prs.slide_height = Inches(7.5)
            self._slide_width = self._prs.slide_width
            self._slide_height = self._prs.slide_height

            # Title slide
            self._add_title_slide(spec)

            # Content slides
            for slide_spec in spec.slides:
                self._add_slide(slide_spec)

            output_path.parent.mkdir(parents=True, exist_ok=True)
            self._prs.save(str(output_path))
            result = output_path.resolve()

            logger.info("PptxRenderer: saved → %s (%d KB)", result, result.stat().st_size // 1024)
            hooks.emit_sync("after_render", spec=spec, app_type="pptx", output_path=output_path, result_path=result)
            return result
        except Exception as exc:
            hooks.emit_sync("on_render_error", spec=spec, app_type="pptx", output_path=output_path, error=exc)
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # TITLE SLIDE — Elegant, minimal, dark
    # ══════════════════════════════════════════════════════════════════════════

    def _create_blank_slide(self):
        """Creates a blank slide (layout 6) and injects the HTML/CSS content background if it exists."""
        slide = self._prs.slides.add_slide(self._prs.slide_layouts[6])
        # Always set solid background fill so theme color shows even without the HTML image
        bg_fill = slide.background.fill
        bg_fill.solid()
        bg_fill.fore_color.rgb = _hex_to_rgb(self._palette.background)
        
        bg = getattr(self._spec, "content_bg_image_path", "")
        if bg:
            from pathlib import Path as _Path
            if _Path(bg).is_file():
                try:
                    slide.shapes.add_picture(bg, 0, 0, self._slide_width, self._slide_height)
                except Exception as e:
                    logger.warning("Failed to add content background image: %s", e)
        return slide


    def _add_title_slide(self, spec: PresentationSpec) -> None:
        """
        Premium title slide — minimal chrome:
          - Dark background
          - SINGLE left vertical accent bar (the only decoration)
          - Large bold title + subtitle
          - Author/date metadata
          - Optional draft badge
        Senior UI/UX principle: one decorative element max. Trust whitespace.
        """
        slide = self._create_blank_slide()
        sp = self._spacing
        grid = self._grid

        # ── Full-bleed HTML/CSS hero cover, if one was rendered upstream ───────
        cover = (getattr(spec, "cover_image_path", "") or "").strip()
        if cover:
            from pathlib import Path as _Path
            if _Path(cover).is_file():
                try:
                    slide.shapes.add_picture(
                        cover, 0, 0, self._slide_width, self._slide_height
                    )
                    return
                except Exception as e:  # pragma: no cover - defensive
                    logger.warning("Cover hero failed, using native title slide: %s", e)

        # Dark background
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.gradient_start)

        # Left vertical accent bar — the SINGLE decorative element
        bar_x = Inches(grid.col_x(0))
        bar_top = Inches(grid.content_zone_top + 0.2)
        bar_height = Inches(2.0)
        self._add_rect(
            slide, bar_x, bar_top, Inches(sp.xs * 0.7), bar_height,
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Title text — starts after the accent bar
        title_left = Inches(grid.col_x(0) + sp.md)
        title_top = Inches(grid.content_zone_top + 0.3)
        title_width = Inches(grid.span(10))
        txBox = slide.shapes.add_textbox(title_left, title_top, title_width, Inches(1.5))
        tf = txBox.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = spec.title
        p.font.name = self._typo.title_font
        p.font.size = Pt(self._typo.hero_title)
        p.font.bold = True
        p.font.color.rgb = _hex_to_rgb(self._palette.text_on_dark)
        p.alignment = PP_ALIGN.LEFT

        # Subtitle
        sub_top = title_top + Inches(1.7)
        if spec.subtitle:
            txBox2 = slide.shapes.add_textbox(title_left, sub_top, title_width, Inches(0.8))
            tf2 = txBox2.text_frame
            tf2.word_wrap = True
            p = tf2.paragraphs[0]
            p.text = spec.subtitle
            p.font.name = self._typo.body_font
            p.font.size = Pt(self._typo.subtitle)
            p.font.color.rgb = _hex_to_rgb(self._palette.text_secondary)

        # Author & Date (no separator line — let whitespace do the work)
        meta_top = sub_top + Inches(1.2)
        meta_box = slide.shapes.add_textbox(title_left, meta_top, title_width, Inches(0.8))
        tf3 = meta_box.text_frame
        tf3.word_wrap = True
        p = tf3.paragraphs[0]
        p.text = f"{spec.author}  •  {spec.date}"
        p.font.name = self._typo.body_font
        p.font.size = Pt(self._typo.caption)
        p.font.color.rgb = _hex_to_rgb(self._palette.text_muted)

        # Confidentiality
        if spec.confidentiality and spec.confidentiality != "Public":
            p2 = tf3.add_paragraph()
            p2.text = spec.confidentiality.upper()
            p2.font.size = Pt(self._typo.footnote)
            p2.font.color.rgb = _hex_to_rgb(self._palette.text_muted)

        # Status badge (Draft)
        if spec.status == "Draft":
            badge_x = self._slide_width - Inches(2.2)
            badge_y = Inches(sp.lg)
            self._add_rect(
                slide, badge_x, badge_y, Inches(1.6), Inches(0.35),
                fill=RGBColor(0xDC, 0x26, 0x26),
                radius=Inches(self._radius.sm),
            )
            badge_txt = slide.shapes.add_textbox(badge_x, badge_y, Inches(1.6), Inches(0.35))
            tf = badge_txt.text_frame
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.text = "DRAFT"
            p.font.name = self._typo.body_font
            p.font.size = Pt(11)
            p.font.bold = True
            p.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            p.alignment = PP_ALIGN.CENTER

    # ══════════════════════════════════════════════════════════════════════════
    # SLIDE DISPATCHER
    # ══════════════════════════════════════════════════════════════════════════

    def _add_slide(self, s: SlideContent) -> None:
        dispatch = {
            "metrics": self._add_metrics_slide,
            "process_flow": self._add_process_flow_slide,
            "timeline": self._add_timeline_slide,
            "comparison": self._add_comparison_slide,
            "table": self._add_table_slide,
            "icon_grid": self._add_icon_grid_slide,
            "section_header": self._add_section_header_slide,
            "diagram": self._add_diagram_slide,
            "image": self._add_image_slide,
            "big_statement": self._add_big_statement_slide,
            "stats_highlight": self._add_stats_highlight_slide,
            "split_visual": self._add_split_visual_slide,
            # Explicit two-column layout — routes to split_visual which handles
            # right_content as text fallback when no mermaid diagram is present.
            "two_content": self._add_split_visual_slide,
            "title_only": self._add_title_only_slide,
            "blank": self._add_blank_slide,
        }
        fn = dispatch.get(s.layout)
        # Redirect big_statement → section_header when content is empty or repeats the title
        if fn is self._add_big_statement_slide:
            _content = (s.content or "").strip()
            _title = (s.title or "").strip()
            if not _content or _content.lower() == _title.lower():
                fn = self._add_section_header_slide
        if fn:
            fn(s)
        else:
            self._add_content_slide(s)
            # Inline diagrams below content for any non-diagram layout
            if getattr(s, "mermaid_diagrams", None):
                # Re-use the diagram slide path for each additional diagram so each
                # gets a full slide; this is the cleanest UX in PPT.
                for md in s.mermaid_diagrams:
                    self._add_diagram_slide(SlideContent(
                        title=md.caption or s.title,
                        layout="diagram",
                        mermaid_diagrams=[md],
                    ))

        # Write speaker_notes to the Notes pane for ANY slide that has them.
        # Individual layout methods that already call _add_speaker_notes internally
        # are idempotent (notes pane just gets set twice to the same value).
        last_slide = self._prs.slides[-1] if self._prs.slides else None
        if last_slide and (s.speaker_notes or s.notes):
            self._add_speaker_notes(last_slide, s)

    # ══════════════════════════════════════════════════════════════════════════
    # CONTENT SLIDE (title + bullets/text)
    # ══════════════════════════════════════════════════════════════════════════

    def _add_image_slide(self, s: SlideContent) -> None:
        """Full-slide image layout: title on top, a PNG/JPG centered in the body.

        Used for generated charts (e.g. the 'files per module' bar chart). Places
        the image preserving aspect ratio with an optional caption from `content`.
        Degrades to a visible placeholder if the path is missing/unreadable —
        never aborts the render.
        """
        from pathlib import Path as _Path

        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        img_path0 = (s.image_path or "").strip()

        # ── Full-bleed hero image: cover the whole slide, no title/caption ─────
        if getattr(s, "full_bleed", False) and img_path0 and _Path(img_path0).is_file():
            try:
                slide.shapes.add_picture(
                    img_path0, 0, 0, self._slide_width, self._slide_height
                )
            except Exception as e:  # pragma: no cover - defensive
                logger.warning("Full-bleed image slide failed: %s", e)
            return

        # Background + brand strip (mirrors the diagram slide).
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.5),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Title + divider.
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))
        divider_y = Inches(grid.title_zone_top + grid.title_zone_height - 0.1)
        self._add_rect(
            slide, Inches(grid.col_x(0)), divider_y,
            Inches(grid.span(3)), Pt(3),
            fill=_hex_to_rgb(self._palette.accent),
        )

        img_path = (s.image_path or "").strip()
        if not img_path or not _Path(img_path).is_file():
            self._add_text_body(
                slide,
                "•  Image unavailable: source file not found.",
                top=Inches(grid.content_zone_top),
            )
            self._add_slide_number(slide)
            return

        try:
            from io import BytesIO
            from PIL import Image as _PILImage

            caption = (s.content or "").strip()
            body_left = Inches(grid.col_x(0))
            body_top = Inches(grid.content_zone_top)
            body_width = Inches(grid.span(grid.columns))
            cap_h = Inches(0.5) if caption else Inches(0.1)
            body_height = Inches(grid.content_height) - cap_h

            with _PILImage.open(img_path) as _im:
                nat_w, nat_h = _im.size
            bw, bh = int(body_width), int(body_height)
            if nat_w > 0 and nat_h > 0:
                aspect = nat_w / nat_h
                draw_w = bw
                draw_h = int(draw_w / aspect)
                if draw_h > bh:
                    draw_h = bh
                    draw_w = int(draw_h * aspect)
            else:
                draw_w, draw_h = bw, bh
            off_x = int(body_left) + (bw - draw_w) // 2
            off_y = int(body_top) + (bh - draw_h) // 2
            slide.shapes.add_picture(img_path, off_x, off_y, draw_w, draw_h)

            if caption:
                from pptx.util import Inches as _I
                cap_top = body_top + body_height + _I(0.05)
                tb = slide.shapes.add_textbox(body_left, cap_top, body_width, cap_h)
                tf = tb.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.CENTER
                r = p.add_run()
                r.text = caption
                r.font.size = Pt(10)
                r.font.italic = True
                r.font.color.rgb = _hex_to_rgb(self._palette.text_secondary)
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("Image slide render failed: %s", e)

        self._add_slide_number(slide)

    def _add_diagram_slide(self, s: SlideContent) -> None:
        """Full-slide diagram layout: title on top, Mermaid diagram fills body.

        Uses native python-pptx shapes (editable in PowerPoint). Falls back to
        embedded PNG for diagram types not yet supported by the shape backend.

        If the Mermaid subpackage is missing (stale wheel, missing Pillow, etc.)
        the slide degrades to a visible placeholder rather than aborting the
        entire render.
        """
        try:
            from .mermaid import parse as mermaid_parse, render_to_pptx_shapes
            from .mermaid.ir import Palette
            mermaid_available = True
            mermaid_error: Optional[str] = None
        except Exception as _imp_err:  # pragma: no cover - environment-specific
            mermaid_available = False
            mermaid_error = str(_imp_err)
            logger.warning(
                "Mermaid backend unavailable (%s) \u2014 diagram slide will show placeholder.",
                mermaid_error,
            )

        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        # Background + brand strip
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.5),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Title
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))
        divider_y = Inches(grid.title_zone_top + grid.title_zone_height - 0.1)
        self._add_rect(
            slide, Inches(grid.col_x(0)), divider_y,
            Inches(grid.span(3)), Pt(3),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # If Mermaid backend is unavailable, render a clear placeholder so the
        # failure mode is visible (no silent empty slide).
        if not mermaid_available:
            placeholder = (
                "\u2022  Diagram unavailable: Mermaid renderer not installed.\n"
                f"\u2022  Reason: {mermaid_error}\n"
                "\u2022  Fix: reinstall the MCP server wheel and reload VS Code."
            )
            self._add_text_body(slide, placeholder, top=Inches(grid.content_zone_top))
            self._add_slide_number(slide)
            return

        # Diagram body region
        palette = Palette.from_hex(self._palette.accent, primary=self._palette.text_primary)
        diagrams = getattr(s, "mermaid_diagrams", None) or []
        if not diagrams:
            self._add_slide_number(slide)
            return

        # Use first diagram for full body; remaining diagrams get their own slides
        md = diagrams[0]
        try:
            body_left = Inches(grid.col_x(0))
            body_top = Inches(grid.content_zone_top)
            body_width = Inches(grid.span(grid.columns))
            # Reserve space at bottom for caption + slide number
            cap_h = Inches(0.5) if md.caption else Inches(0.1)
            body_height = Inches(grid.content_height) - cap_h

            # Attempt 1: Playwright → real Mermaid.js (dagre layout, clean edge
            # routing, no overlap). This is the same high-quality path Word and the
            # split-slide region renderer use — keeping diagram quality consistent
            # across the whole deck instead of falling back to the hand-rolled
            # shape layout for the main diagram slides.
            rendered = False
            try:
                from .mermaid.render_playwright import render_mermaid_assets
                from io import BytesIO
                from PIL import Image as _PILImage

                box_w_px = int(int(body_width) / 914400 * 96)
                box_h_px = int(int(body_height) / 914400 * 96)
                # Render at 3× device scale and a generous viewport so even small
                # diagrams have plenty of pixels — prevents the upscaling blur.
                is_bp = hasattr(self, "_style") and self._style and getattr(self._style, "theme_id", "") == "blueprint"
                if not is_bp and getattr(self, "_theme_name", "") == "blueprint":
                    is_bp = True
                
                _assets = render_mermaid_assets(
                    md.code,
                    width_px=max(box_w_px, 1600),
                    height_px=max(box_h_px, 1000),
                    theme="dark" if _is_dark(self._palette.background) else "default",
                    background="transparent",
                    device_scale=3.0,
                    css=_BLUEPRINT_MERMAID_CSS if is_bp else "",
                )
                png_bytes = _assets.get("png") if _assets else None
                _svg = _assets.get("svg") if _assets else None
                if png_bytes:
                    # Place the image PRESERVING ASPECT RATIO (no stretch) and
                    # centered in the body box. Forcing both width+height (the old
                    # behaviour) distorted and upscaled diagrams → blur.
                    with _PILImage.open(BytesIO(png_bytes)) as _im:
                        nat_w, nat_h = _im.size
                    bw, bh = int(body_width), int(body_height)
                    if nat_w > 0 and nat_h > 0:
                        aspect = nat_w / nat_h
                        draw_w = bw
                        draw_h = int(draw_w / aspect)
                        if draw_h > bh:
                            draw_h = bh
                            draw_w = int(draw_h * aspect)
                    else:
                        draw_w, draw_h = bw, bh
                    off_x = int(body_left) + (bw - draw_w) // 2
                    off_y = int(body_top) + (bh - draw_h) // 2
                    _pic = slide.shapes.add_picture(BytesIO(png_bytes), off_x, off_y, draw_w, draw_h)
                    if _svg:
                        from .pptx_svg_embed import add_svg_to_picture
                        add_svg_to_picture(_pic, _svg.encode("utf-8"), slide.part)
                    rendered = True
            except ImportError:
                pass  # Playwright not installed — use native shapes below
            except Exception as _pw_exc:
                logger.debug("PPT Playwright mermaid render failed, using shapes: %s", _pw_exc)

            # Attempt 2: native editable python-pptx shapes (offline fallback)
            if not rendered:
                diagram = mermaid_parse(md.code)
                render_to_pptx_shapes(
                    diagram, slide,
                    int(body_left), int(body_top),
                    int(body_width), int(body_height),
                    palette=palette,
                )
            if md.caption:
                from pptx.util import Inches as _I
                cap_top = body_top + body_height + _I(0.05)
                tb = slide.shapes.add_textbox(body_left, cap_top, body_width, cap_h)
                tf = tb.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.alignment = PP_ALIGN.CENTER
                r = p.add_run()
                r.text = md.caption
                r.font.size = Pt(10)
                r.font.italic = True
                r.font.color.rgb = _hex_to_rgb(self._palette.text_secondary)
        except Exception as e:
            logger.warning("Mermaid render failed: %s", e)

        self._add_slide_number(slide)

        # Additional diagrams → new slides
        for extra in diagrams[1:]:
            self._add_diagram_slide(SlideContent(
                title=extra.caption or s.title,
                layout="diagram",
                mermaid_diagrams=[extra],
            ))

    # ══════════════════════════════════════════════════════════════════════════
    # BIG STATEMENT SLIDE — One bold sentence, maximum impact
    # ══════════════════════════════════════════════════════════════════════════

    def _add_big_statement_slide(self, s: SlideContent) -> None:
        """
        Full-slide statement: one sentence fills the visual field.
          - Dark background for dramatic contrast
          - Single centered statement at 36-44pt
          - Thin accent bar below text
          - Speaker notes hold the detailed context
        Design principle: Apple keynote — one idea, maximum retention.
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        # Dark background
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.gradient_start)

        # Thin top accent line
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.5),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Statement text — centered vertically and horizontally
        statement = _sanitize_text(s.content or s.title)
        # Enforce brevity: max ~18 words on slide
        words = statement.split()
        if len(words) > 18:
            statement = " ".join(words[:18]) + "\u2026"

        text_h = 2.5
        text_y = grid.center_y(text_h)
        txBox = slide.shapes.add_textbox(
            Inches(grid.col_x(1)), Inches(text_y),
            Inches(grid.span(10)), Inches(text_h),
        )
        tf = txBox.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.text = statement
        # Shorter text → bigger font
        font_size = self._typo.hero_title if len(statement) < 60 else self._typo.slide_title + 4
        self._style_paragraph(
            p, self._typo.title_font, font_size,
            _hex_to_rgb(self._palette.text_on_dark), bold=True,
            align=PP_ALIGN.CENTER,
            line_spacing=1.3,
        )

        # Centered accent bar below text
        bar_w = Inches(4.0)
        bar_x = (self._slide_width - bar_w) // 2
        bar_y = Inches(text_y + text_h + sp.sm)
        self._add_rect(
            slide, bar_x, bar_y, bar_w, Pt(4),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Attribution line (title as source/context if different from content)
        if s.title and s.content and s.title.lower() != _sanitize_text(s.content).lower():
            attr_y = bar_y + Inches(sp.lg)
            attr_box = slide.shapes.add_textbox(
                Inches(grid.col_x(2)), attr_y,
                Inches(grid.span(8)), Inches(0.5),
            )
            tf = attr_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = s.title
            self._style_paragraph(
                p, self._typo.body_font, self._typo.caption,
                _hex_to_rgb(self._palette.text_muted),
                align=PP_ALIGN.CENTER,
            )

        self._add_speaker_notes(slide, s)
        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # STATS HIGHLIGHT SLIDE — One massive number, maximum visual punch
    # ══════════════════════════════════════════════════════════════════════════

    def _add_stats_highlight_slide(self, s: SlideContent) -> None:
        """
        Single hero statistic:
          - Massive centered number (48-72pt)
          - Label below in accent color
          - Optional subtitle / context line
          - Light background with surface tint
        Design principle: The number IS the slide.
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.surface)

        # Top accent strip
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.5),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Extract stat from metrics or content
        stat_value = ""
        stat_label = ""
        stat_subtitle = ""
        if s.metrics:
            m = s.metrics[0]
            stat_value = str(m.value)
            stat_label = m.label
            stat_subtitle = m.subtitle
        elif s.content:
            parts = s.content.split("|")
            stat_value = parts[0].strip() if parts else s.content
            stat_label = parts[1].strip() if len(parts) > 1 else s.title
            stat_subtitle = parts[2].strip() if len(parts) > 2 else ""
        else:
            stat_value = s.title
            stat_label = ""

        # Vertically centered group
        total_h = 3.5
        start_y = grid.center_y(total_h)

        # Hero number
        val_box = slide.shapes.add_textbox(
            Inches(grid.col_x(0)), Inches(start_y),
            Inches(grid.span(12)), Inches(2.0),
        )
        tf = val_box.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.text = stat_value
        hero_size = 72 if len(stat_value) <= 6 else (60 if len(stat_value) <= 10 else 48)
        self._style_paragraph(
            p, self._typo.title_font, hero_size,
            _hex_to_rgb(self._palette.accent), bold=True,
            align=PP_ALIGN.CENTER,
            line_spacing=1.0,
        )

        # Label
        if stat_label:
            lbl_y = start_y + 2.2
            lbl_box = slide.shapes.add_textbox(
                Inches(grid.col_x(2)), Inches(lbl_y),
                Inches(grid.span(8)), Inches(0.7),
            )
            tf = lbl_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = stat_label.upper()
            self._style_paragraph(
                p, self._typo.body_font, self._typo.body_large,
                _hex_to_rgb(self._palette.text_primary), bold=True,
                align=PP_ALIGN.CENTER,
            )

        # Subtitle
        if stat_subtitle:
            sub_y = start_y + 2.9
            sub_box = slide.shapes.add_textbox(
                Inches(grid.col_x(3)), Inches(sub_y),
                Inches(grid.span(6)), Inches(0.5),
            )
            tf = sub_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = stat_subtitle
            self._style_paragraph(
                p, self._typo.body_font, self._typo.body,
                _hex_to_rgb(self._palette.text_secondary),
                align=PP_ALIGN.CENTER,
            )

        self._add_speaker_notes(slide, s)
        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # SPLIT VISUAL SLIDE — Text left, diagram/image right (50/50)
    # ══════════════════════════════════════════════════════════════════════════

    def _add_split_visual_slide(self, s: SlideContent) -> None:
        """
        Split layout: text on left (5 cols), visual on right (6 cols).
          - Left: title + bullet content (concise, 6 bullets max)
          - Right: Mermaid diagram rendered via Playwright PNG or native shapes
          - Clean vertical divider between halves
        Design principle: Show AND tell.
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        # White background
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)

        # Top accent strip
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.5),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Title (full width)
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))
        divider_y = Inches(grid.title_zone_top + grid.title_zone_height - 0.1)
        self._add_rect(
            slide, Inches(grid.col_x(0)), divider_y,
            Inches(grid.span(3)), Pt(3),
            fill=_hex_to_rgb(self._palette.accent),
        )

        content_top = Inches(grid.content_zone_top)
        content_height = Inches(grid.content_height)

        # ── LEFT HALF: Text content (columns 0-5) ──
        left_x = Inches(grid.col_x(0))
        left_w = Inches(grid.span(5))

        if s.content:
            content_clean = _sanitize_text(s.content)
            lines = [l.strip() for l in content_clean.split("\n") if l.strip()]
            # Enforce 6×6: max 6 bullets on slide
            display_lines = lines[:6]
            overflow_lines = lines[6:]

            txBox = slide.shapes.add_textbox(left_x, content_top, left_w, content_height)
            tf = txBox.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.TOP

            first = True
            for line in display_lines:
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                is_bullet = line[:2] in ("- ", "* ", "\u2022 ")
                if is_bullet:
                    p.text = "\u2022  " + line[2:]
                else:
                    p.text = line
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body,
                    _hex_to_rgb(self._palette.text_primary),
                    space_before=4, space_after=6,
                    line_spacing=self._typo.bullet_line_spacing,
                )

            # Overflow → speaker notes
            if overflow_lines:
                overflow_text = "\n".join(overflow_lines)
                existing = s.speaker_notes or s.notes or ""
                combined = (existing + "\n\n[Overflow]\n" + overflow_text).strip()
                notes_frame = slide.notes_slide.notes_text_frame
                notes_frame.text = combined

        # ── Vertical divider ──
        div_x = Inches(grid.col_x(5) + grid.column_width + grid.gutter / 2)
        self._add_rect(
            slide, div_x, content_top, Pt(1.5), content_height,
            fill=_lighten(self._palette.accent, 0.7),
        )

        # ── RIGHT HALF: Diagram (columns 6-11) ──
        right_x = Inches(grid.col_x(6))
        right_w = Inches(grid.span(6))

        diagrams = getattr(s, "mermaid_diagrams", None) or []
        if diagrams:
            md = diagrams[0]
            self._render_mermaid_to_region(
                slide, md, right_x, content_top, right_w, content_height,
            )
        elif s.right_content:
            # Fallback: render right_content as text
            txBox = slide.shapes.add_textbox(right_x, content_top, right_w, content_height)
            tf = txBox.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.TOP
            for i, line in enumerate(_sanitize_text(s.right_content).split("\n")[:8]):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.text = line.strip()
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body,
                    _hex_to_rgb(self._palette.text_primary),
                    space_before=4, space_after=4,
                    line_spacing=self._typo.body_line_spacing,
                )

        self._add_speaker_notes(slide, s)
        self._add_slide_number(slide)

    def _add_content_slide(self, s: SlideContent) -> None:
        """
        Content slide with clean layout:
          - White or surface_alt background (alternating)
          - Top accent line (brand continuity)
          - Title aligned to grid
          - Short accent underline below title
          - Body text with proper hierarchy
          - No random decorative elements
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        # Background: alternate between white and surface_alt for rhythm
        bg = slide.background.fill
        bg.solid()
        use_alt = getattr(s, "_bg_alt", False)
        bg.fore_color.rgb = _hex_to_rgb(
            self._palette.surface_alt if use_alt else self._palette.background
        )

        # Top accent line
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.5),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Title
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))

        # Short accent underline below title
        divider_y = Inches(grid.title_zone_top + grid.title_zone_height - 0.1)
        self._add_rect(
            slide, Inches(grid.col_x(0)), divider_y,
            Inches(grid.span(3)), Pt(3),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Content body
        content_top = Inches(grid.content_zone_top)
        content = s.content or ""

        if not content.strip():
            # Make empty-content failure visible instead of silently emitting a
            # title-only slide that looks broken to the user.
            logger.warning(
                "Slide '%s' has empty content \u2014 emitting placeholder bullet.",
                s.title,
            )
            content = (
                "\u2022  No content available for this section.\n"
                "\u2022  The source workspace may have returned no relevant data."
            )

        lines = [l for l in content.split("\n") if l.strip()]
        n_lines = len(lines)
        content_len = len(content.strip())

        if n_lines <= 2 and content_len < 120:
            self._add_sparse_content(slide, s, content, content_top)
        elif n_lines > 5:
            self._add_dense_content(slide, content, content_top)
        else:
            self._add_text_body(slide, content, top=content_top)

        self._add_slide_number(slide)

    def _add_sparse_content(self, slide, s: SlideContent, content: str, content_top) -> None:
        """
        Sparse content: use larger font centered in available space.
        No random accent cards — just make the text prominent.
        """
        grid = self._grid
        sp = self._spacing
        content_text = _sanitize_text(content)

        # Full-width text with larger font, vertically offset to center feel
        left = Inches(grid.col_x(0))
        width = Inches(grid.span(10))
        max_height = Inches(grid.content_zone_bottom) - content_top - Inches(sp.lg)

        txBox = slide.shapes.add_textbox(left, content_top + Inches(sp.md), width, max_height)
        tf = txBox.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.TOP

        first = True
        for raw in content_text.splitlines():
            line = raw.strip()
            if not line:
                continue
            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False

            is_bullet = line[:2] in ("- ", "* ", "\u2022 ")
            if is_bullet:
                p.text = "\u2022  " + line[2:]
            else:
                p.text = line

            self._style_paragraph(
                p, self._typo.body_font, self._typo.body_large,
                _hex_to_rgb(self._palette.text_primary),
                space_before=6, space_after=8,
                line_spacing=self._typo.body_line_spacing,
            )

    def _add_dense_content(self, slide, content: str, content_top) -> None:
        """
        Dense content: two-column split with consistent spacing.
        Uses grid columns for alignment.
        """
        grid = self._grid
        sp = self._spacing

        content_clean = _sanitize_text(content)
        lines = [l for l in content_clean.splitlines() if l.strip()]

        # Split into sections or flat bullets
        sections = []
        current_header = ""
        current_items = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith(("### ", "## ")):
                if current_header or current_items:
                    sections.append((current_header, current_items))
                current_header = stripped.lstrip("# ").strip()
                current_items = []
            elif stripped.startswith(("- ", "* ", "\u2022 ")):
                current_items.append(stripped.lstrip("-* \u2022").strip())
            elif stripped:
                current_items.append(stripped)
        if current_header or current_items:
            sections.append((current_header, current_items))

        max_height = Inches(grid.content_zone_bottom) - content_top - Inches(sp.md)

        # Two columns using grid: col 0-5 and col 6-11
        left_x = Inches(grid.col_x(0))
        left_w = Inches(grid.span(5))
        right_x = Inches(grid.col_x(6))
        right_w = Inches(grid.span(6))

        # Distribute sections across columns
        total_items = sum(len(items) + (1 if hdr else 0) for hdr, items in sections)
        target = total_items // 2
        left_sections, right_sections = [], []
        count = 0
        for sec in sections:
            (left_sections if count < target else right_sections).append(sec)
            count += len(sec[1]) + (1 if sec[0] else 0)

        if not right_sections:
            all_items = []
            for hdr, items in left_sections:
                all_items.extend(items)
            mid = len(all_items) // 2
            left_sections = [("", all_items[:mid])]
            right_sections = [("", all_items[mid:])]

        self._render_column(slide, left_x, content_top, left_w, max_height, left_sections)
        self._render_column(slide, right_x, content_top, right_w, max_height, right_sections)

    def _render_column(self, slide, x, top, width, max_height, sections: list) -> None:
        """Render a column of categorized content with proper text rhythm."""
        txBox = slide.shapes.add_textbox(x, top, width, max_height)
        tf = txBox.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.TOP

        accent_clr = _hex_to_rgb(self._palette.accent)
        text_clr = _hex_to_rgb(self._palette.text_primary)

        first = True
        for header, items in sections:
            if header:
                is_first = first
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                p.text = header
                self._style_paragraph(
                    p, self._typo.title_font, self._typo.body,
                    accent_clr, bold=True,
                    space_before=0 if is_first else 10, space_after=4,
                    line_spacing=self._typo.title_line_spacing,
                )

            for item in items:
                p = tf.paragraphs[0] if first else tf.add_paragraph()
                first = False
                p.text = f"\u2022  {item}"
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body_small,
                    text_clr,
                    space_before=3, space_after=3,
                    line_spacing=self._typo.bullet_line_spacing,
                )

    # ══════════════════════════════════════════════════════════════════════════
    # METRICS SLIDE (KPI cards with elevation)
    # ══════════════════════════════════════════════════════════════════════════

    def _add_metrics_slide(self, s: SlideContent) -> None:
        """
        Metric KPI cards:
          - Cards on surface background with shadow elevation
          - Colored top accent strip (semantic)
          - Large centered value
          - Icon with first letter of label
          - Vertically centered card group
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.surface)

        # Top accent strip removed — cleaner, less news-ticker feel.
        # Title color + slide number footer carry brand presence.
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))

        metrics = s.metrics
        if not metrics:
            return

        # Single accent color for ALL cards (monochromatic discipline).
        # Per-metric color override only when explicitly set in spec (semantic).
        n = min(len(metrics), 4)

        # Calculate card dimensions using grid
        total_gaps = (n - 1) * sp.lg
        avail_w = grid.content_width - total_gaps
        card_w = avail_w / n

        # Card height — sized to the content (value + label + subtitle) so the
        # card hugs its text instead of leaving a large empty lower half, then
        # vertically centered in the content zone.
        card_h = min(grid.content_height - 0.4, 3.2)
        start_y = grid.center_y(card_h)

        for i, m in enumerate(metrics[:n]):
            x = Inches(grid.col_x(0) + i * (card_w + sp.lg))
            y = Inches(start_y)
            w = Inches(card_w)
            h = Inches(card_h)
            # Only honor explicit per-metric color; otherwise use single accent.
            clr = m.color or self._palette.accent

            # Card with shadow
            card = self._add_rect(
                slide, x, y, w, h,
                fill=_hex_to_rgb("#FFFFFF"),
                radius=Inches(self._radius.md),
            )
            _add_shadow(card, blur_pt=8, offset_pt=4, alpha=25)

            # Thin LEFT vertical accent bar — refined, McKinsey-style card edge
            self._add_rect(
                slide, x, y, Inches(sp.xs * 0.6), h,
                fill=_hex_to_rgb(clr),
            )

            # Value (large, vertically centered in upper portion)
            val_y = y + Inches(sp.lg)
            val_box = slide.shapes.add_textbox(
                x + Inches(sp.md), val_y,
                w - Inches(sp.md * 2), Inches(1.6),
            )
            tf = val_box.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.text = str(m.value)
            self._style_paragraph(
                p, self._typo.title_font, self._typo.hero_title,
                _hex_to_rgb(clr), bold=True, align=PP_ALIGN.CENTER,
                line_spacing=self._typo.title_line_spacing,
            )

            # Label (below value)
            lbl_y = val_y + Inches(1.7)
            lbl_box = slide.shapes.add_textbox(
                x + Inches(sp.md), lbl_y,
                w - Inches(sp.md * 2), Inches(0.6),
            )
            tf = lbl_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = m.label
            self._style_paragraph(
                p, self._typo.body_font, self._typo.body,
                _hex_to_rgb(self._palette.text_primary), bold=True,
                align=PP_ALIGN.CENTER,
                line_spacing=self._typo.body_line_spacing,
            )

            # Subtitle
            if m.subtitle:
                sub_y = lbl_y + Inches(0.55)
                sub_box = slide.shapes.add_textbox(
                    x + Inches(sp.md), sub_y,
                    w - Inches(sp.md * 2), Inches(0.4),
                )
                tf = sub_box.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.text = m.subtitle
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.caption,
                    _hex_to_rgb(self._palette.text_secondary),
                    align=PP_ALIGN.CENTER,
                    line_spacing=self._typo.body_line_spacing,
                )

        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # PROCESS FLOW SLIDE (clean numbered steps)
    # ══════════════════════════════════════════════════════════════════════════

    def _add_process_flow_slide(self, s: SlideContent) -> None:
        """
        Process flow with:
          - Numbered step cards (all same accent color for cohesion)
          - Thin chevron connectors (not chunky arrows)
          - Vertically centered in content zone
          - Step number in white circle
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)

        # Top accent strip removed — cleaner, less news-ticker feel.
        # Title color + slide number footer carry brand presence.
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))

        steps = s.process_steps
        if not steps:
            return

        n = min(len(steps), 5)
        connector_w = sp.lg

        # Calculate dimensions
        total_connectors = (n - 1) * connector_w
        avail_w = grid.content_width - total_connectors
        step_w = avail_w / n

        # Vertically center
        step_h = min(grid.content_height - 0.5, 3.2)
        start_y = grid.center_y(step_h)

        # Use primary accent for all cards (cohesive, not rainbow)
        card_color = self._palette.accent

        for i, step in enumerate(steps[:n]):
            x = Inches(grid.col_x(0) + i * (step_w + connector_w))
            y = Inches(start_y)
            w = Inches(step_w)
            h = Inches(step_h)

            # Step card
            card = self._add_rect(
                slide, x, y, w, h,
                fill=_hex_to_rgb(card_color),
                radius=Inches(self._radius.md),
            )
            _add_shadow(card, blur_pt=6, offset_pt=3, alpha=20)

            # Step number circle (white background)
            num_size = Inches(0.45)
            num_x = x + (w - num_size) // 2
            num_y = y + Inches(sp.md)
            circ = slide.shapes.add_shape(MSO_SHAPE.OVAL, num_x, num_y, num_size, num_size)
            circ.fill.solid()
            circ.fill.fore_color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            circ.line.fill.background()
            tf = circ.text_frame
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.text = str(i + 1)
            p.font.size = Pt(14)
            p.font.bold = True
            p.font.color.rgb = _hex_to_rgb(card_color)
            p.alignment = PP_ALIGN.CENTER

            # Step title
            title_y = num_y + num_size + Inches(sp.sm)
            title_box = slide.shapes.add_textbox(
                x + Inches(sp.sm), title_y,
                w - Inches(sp.sm * 2), Inches(0.6),
            )
            tf = title_box.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.text = step.title
            self._style_paragraph(
                p, self._typo.body_font, self._typo.body,
                _hex_to_rgb(self._palette.text_on_dark), bold=True,
                align=PP_ALIGN.CENTER,
                line_spacing=self._typo.title_line_spacing,
            )

            # Step description
            if step.description:
                desc_y = title_y + Inches(0.65)
                desc_box = slide.shapes.add_textbox(
                    x + Inches(sp.sm), desc_y,
                    w - Inches(sp.sm * 2), Inches(1.2),
                )
                tf = desc_box.text_frame
                tf.word_wrap = True
                tf.vertical_anchor = MSO_ANCHOR.TOP
                p = tf.paragraphs[0]
                p.text = step.description
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body_small,
                    _hex_to_rgb(self._palette.text_secondary),
                    align=PP_ALIGN.CENTER,
                    line_spacing=self._typo.body_line_spacing,
                )

            # Connector: thin chevron (modern, not chunky)
            if i < n - 1:
                conn_x = x + w + Inches(connector_w * 0.15)
                conn_y = Inches(start_y + step_h / 2) - Inches(0.15)
                conn_w_px = Inches(connector_w * 0.7)
                conn_h_px = Inches(0.30)
                chevron = slide.shapes.add_shape(
                    MSO_SHAPE.CHEVRON, conn_x, conn_y, conn_w_px, conn_h_px,
                )
                chevron.fill.solid()
                chevron.fill.fore_color.rgb = _hex_to_rgb(self._palette.primary_muted)
                chevron.line.fill.background()

        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # TIMELINE SLIDE
    # ══════════════════════════════════════════════════════════════════════════

    def _add_timeline_slide(self, s: SlideContent) -> None:
        """
        Timeline with:
          - Horizontal line centered in content zone
          - Uniform dots (accent color)
          - Labels above in subtle badges
          - Titles + descriptions below
          - Grid-snapped spacing
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)

        # Top accent strip removed — cleaner, less news-ticker feel.
        # Title color + slide number footer carry brand presence.
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))

        entries = s.timeline_entries
        if not entries:
            return

        n = min(len(entries), 6)
        margin_x = Inches(grid.col_x(0))
        avail_w = Inches(grid.content_width)
        entry_w = (avail_w - Inches(sp.md * (n - 1))) // n

        # Timeline line — vertically centered
        line_y = Inches(grid.center_y(0))

        # Horizontal line
        self._add_rect(
            slide, margin_x, line_y,
            avail_w, Pt(3),
            fill=_hex_to_rgb(self._palette.accent),
        )

        for i, entry in enumerate(entries[:n]):
            x = margin_x + i * (entry_w + Inches(sp.md))

            # Timeline dot (consistent accent color)
            dot_size = Inches(0.30)
            dot_x = x + entry_w // 2 - dot_size // 2
            dot = slide.shapes.add_shape(MSO_SHAPE.OVAL, dot_x, line_y - dot_size // 2, dot_size, dot_size)
            dot.fill.solid()
            dot.fill.fore_color.rgb = _hex_to_rgb(self._palette.accent)
            dot.line.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            dot.line.width = Pt(2)

            # Label ABOVE the dot — plain text, no badge (less chrome)
            lbl_y = line_y - Inches(0.55)
            lbl_box = slide.shapes.add_textbox(
                x, lbl_y, entry_w, Inches(0.35),
            )
            tf = lbl_box.text_frame
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.text = entry.label
            self._style_paragraph(
                p, self._typo.body_font, self._typo.caption,
                _hex_to_rgb(self._palette.accent), bold=True,
                align=PP_ALIGN.CENTER,
            )

            # Title below line
            title_y = line_y + Inches(sp.lg)
            title_box = slide.shapes.add_textbox(x, title_y, entry_w, Inches(0.5))
            tf = title_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = entry.title
            self._style_paragraph(
                p, self._typo.body_font, self._typo.body,
                _hex_to_rgb(self._palette.text_primary), bold=True,
                align=PP_ALIGN.CENTER,
                line_spacing=self._typo.title_line_spacing,
            )

            # Description below title
            if entry.description:
                desc_y = title_y + Inches(0.55)
                desc_box = slide.shapes.add_textbox(x, desc_y, entry_w, Inches(1.2))
                tf = desc_box.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.text = entry.description
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body_small,
                    _hex_to_rgb(self._palette.text_secondary),
                    align=PP_ALIGN.CENTER,
                    line_spacing=self._typo.body_line_spacing,
                )

        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # COMPARISON SLIDE (multi-column)
    # ══════════════════════════════════════════════════════════════════════════

    def _add_comparison_slide(self, s: SlideContent) -> None:
        """
        Comparison columns:
          - White cards with shadow elevation
          - Colored header band per column
          - Consistent card sizing with grid alignment
          - Bullets with proper spacing
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.surface)

        # Top accent strip removed — cleaner, less news-ticker feel.
        # Title color + slide number footer carry brand presence.
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))

        cols = s.comparison_columns
        if not cols:
            return

        # Single accent for ALL column headers — cohesive, not rainbow.
        clr = self._palette.accent
        n = min(len(cols), 4)

        # Grid-based column widths
        total_gaps = (n - 1) * sp.lg
        avail_w = grid.content_width - total_gaps
        col_w = avail_w / n

        # Fill content zone height
        y = Inches(grid.content_zone_top)
        col_h = Inches(grid.content_height - 0.3)

        for i, col in enumerate(cols[:n]):
            x = Inches(grid.col_x(0) + i * (col_w + sp.lg))
            w = Inches(col_w)

            # Column card with shadow
            card = self._add_rect(
                slide, x, y, w, col_h,
                fill=_hex_to_rgb("#FFFFFF"),
                radius=Inches(self._radius.md),
            )
            _add_shadow(card, blur_pt=6, offset_pt=3, alpha=20)

            # Header band (rounded top, colored)
            hdr_h = Inches(0.5)
            self._add_rect(
                slide, x, y, w, hdr_h,
                fill=_hex_to_rgb(clr),
                radius=Inches(self._radius.md),
            )
            # Square off bottom of header
            self._add_rect(
                slide, x, y + Inches(0.25), w, Inches(0.25),
                fill=_hex_to_rgb(clr),
            )

            # Header text
            hdr_box = slide.shapes.add_textbox(
                x + Inches(sp.sm), y + Inches(sp.xs),
                w - Inches(sp.sm * 2), hdr_h,
            )
            tf = hdr_box.text_frame
            tf.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = tf.paragraphs[0]
            p.text = col.heading
            self._style_paragraph(
                p, self._typo.body_font, self._typo.body,
                RGBColor(0xFF, 0xFF, 0xFF), bold=True,
                align=PP_ALIGN.CENTER,
            )

            # Items
            items_top = y + hdr_h + Inches(sp.md)
            items_h = col_h - hdr_h - Inches(sp.lg)
            items_box = slide.shapes.add_textbox(
                x + Inches(sp.md), items_top,
                w - Inches(sp.md * 2), items_h,
            )
            tf = items_box.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.TOP
            for j, item in enumerate(col.items[:7]):
                p = tf.paragraphs[0] if j == 0 else tf.add_paragraph()
                p.text = f"\u2022  {item}"
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body_small,
                    _hex_to_rgb(self._palette.text_primary),
                    space_before=4, space_after=6,
                    line_spacing=self._typo.bullet_line_spacing,
                )

        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # TABLE SLIDE
    # ══════════════════════════════════════════════════════════════════════════

    def _add_table_slide(self, s: SlideContent) -> None:
        """Table with proper styling, cell padding, and no duplicate slide numbers."""
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)

        # Top accent strip removed — cleaner, less news-ticker feel.
        # Title color + slide number footer carry brand presence.
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))

        td = s.table_data
        if not td or not td.rows:
            self._add_slide_number(slide)
            return

        headers = td.headers or []
        rows = td.rows[:10]
        n_cols = len(headers) if headers else (len(rows[0]) if rows else 0)
        n_rows = len(rows) + (1 if headers else 0)

        if n_cols == 0:
            self._add_slide_number(slide)
            return

        left = Inches(grid.col_x(0))
        top = Inches(grid.content_zone_top)
        width = Inches(grid.content_width)
        avail_height = Inches(grid.content_height - 0.4)
        row_height = avail_height // n_rows
        max_row_h = Inches(0.55)
        if row_height > max_row_h:
            row_height = max_row_h
        height = n_rows * row_height

        table_shape = slide.shapes.add_table(n_rows, n_cols, left, top, width, height)
        table = table_shape.table

        # Header row
        if headers:
            for c, hdr in enumerate(headers):
                cell = table.cell(0, c)
                cell.text = str(hdr)
                cell.fill.solid()
                cell.fill.fore_color.rgb = _hex_to_rgb(self._palette.primary)
                p = cell.text_frame.paragraphs[0]
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body_small,
                    _hex_to_rgb(self._palette.text_on_dark), bold=True,
                )
                cell.margin_left = Inches(sp.sm)
                cell.margin_right = Inches(sp.sm)
                cell.margin_top = Inches(sp.xs)
                cell.margin_bottom = Inches(sp.xs)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE

        # Data rows
        for r_idx, row in enumerate(rows):
            row_offset = 1 if headers else 0
            for c_idx, val in enumerate(row[:n_cols]):
                cell = table.cell(r_idx + row_offset, c_idx)
                text = _sanitize_text(str(val))
                if len(text) > 50:
                    text = text[:47] + "\u2026"
                cell.text = text
                p = cell.text_frame.paragraphs[0]
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body_small,
                    _hex_to_rgb(self._palette.text_primary),
                )
                cell.margin_left = Inches(sp.sm)
                cell.margin_right = Inches(sp.sm)
                cell.margin_top = Inches(sp.xs)
                cell.margin_bottom = Inches(sp.xs)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE

                if r_idx % 2 == 0:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = _lighten(self._palette.accent, 0.95)

        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # ICON GRID SLIDE (tech stack / features)
    # ══════════════════════════════════════════════════════════════════════════

    def _add_icon_grid_slide(self, s: SlideContent) -> None:
        """
        Icon grid with:
          - White cards with shadow on surface background
          - Letter-based icon (first letter in colored circle)
          - Label and description below
          - Grid-snapped positioning
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.surface)

        # Top accent strip removed — cleaner, less news-ticker feel.
        # Title color + slide number footer carry brand presence.
        self._add_title(slide, s.title, top=Inches(grid.title_zone_top))

        items = s.icon_items
        if not items:
            return

        # Single accent color — no rainbow.
        accent = self._palette.accent
        n = min(len(items), 8)
        cols = min(4, n)
        rows = (n + cols - 1) // cols

        # Grid-based sizing
        h_gaps = (cols - 1) * sp.lg
        cell_w = (grid.content_width - h_gaps) / cols

        v_gaps = (rows - 1) * sp.md
        avail_h = grid.content_height - 0.3
        cell_h = min((avail_h - v_gaps) / rows, 2.8)

        # Center the grid vertically
        total_h = rows * cell_h + v_gaps
        start_y = grid.center_y(total_h)

        for i, item in enumerate(items[:n]):
            row = i // cols
            col = i % cols
            x = Inches(grid.col_x(0) + col * (cell_w + sp.lg))
            y = Inches(start_y + row * (cell_h + sp.md))
            w = Inches(cell_w)
            h = Inches(cell_h)

            # Card with shadow
            card = self._add_rect(
                slide, x, y, w, h,
                fill=_hex_to_rgb("#FFFFFF"),
                radius=Inches(self._radius.md),
            )
            _add_shadow(card, blur_pt=6, offset_pt=3, alpha=20)

            # Icon tile: an accent rounded square with the label's first letter
            # in white — a real lettermark instead of a tiny meaningless dot.
            tile = Inches(0.82)
            tile_x = x + (w - tile) // 2
            tile_y = y + Inches(sp.md)
            self._add_rect(
                slide, tile_x, tile_y, tile, tile,
                fill=_hex_to_rgb(accent),
                radius=Inches(self._radius.md),
            )
            glyph = slide.shapes.add_textbox(tile_x, tile_y, tile, tile)
            gtf = glyph.text_frame
            gtf.word_wrap = True
            gtf.vertical_anchor = MSO_ANCHOR.MIDDLE
            gp = gtf.paragraphs[0]
            gp.text = (item.label or "?").strip()[:1].upper()
            self._style_paragraph(
                gp, self._typo.title_font, 24,
                _hex_to_rgb("#FFFFFF"), bold=True, align=PP_ALIGN.CENTER,
            )

            # Label
            lbl_y = tile_y + tile + Inches(sp.sm)
            lbl_box = slide.shapes.add_textbox(
                x + Inches(sp.sm), lbl_y,
                w - Inches(sp.sm * 2), Inches(0.5),
            )
            tf = lbl_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = item.label
            self._style_paragraph(
                p, self._typo.body_font, self._typo.body,
                _hex_to_rgb(self._palette.text_primary), bold=True,
                align=PP_ALIGN.CENTER,
                line_spacing=self._typo.title_line_spacing,
            )

            # Description
            if item.description:
                desc_y = lbl_y + Inches(0.5)
                desc_box = slide.shapes.add_textbox(
                    x + Inches(sp.sm), desc_y,
                    w - Inches(sp.sm * 2), Inches(0.7),
                )
                tf = desc_box.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.text = item.description
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.caption,
                    _hex_to_rgb(self._palette.text_secondary),
                    align=PP_ALIGN.CENTER,
                    line_spacing=self._typo.body_line_spacing,
                )

        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # SECTION HEADER SLIDE — Clean, bold, minimal
    # ══════════════════════════════════════════════════════════════════════════

    def _add_section_header_slide(self, s: SlideContent) -> None:
        """
        Section divider:
          - Dark background (solid, clean)
          - Large centered title
          - Accent underline centered below title
          - Optional subtitle in muted color
          - NO random geometric rectangles
        """
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        # Dark background
        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.gradient_end)

        # Top accent line
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.6),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Large centered title
        title_h = 1.5
        title_y = grid.center_y(title_h) - 0.5
        txBox = slide.shapes.add_textbox(
            Inches(grid.col_x(1)), Inches(title_y),
            Inches(grid.span(10)), Inches(title_h),
        )
        tf = txBox.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.text = s.title
        p.font.name = self._typo.title_font
        p.font.size = Pt(self._typo.hero_title)
        p.font.bold = True
        p.font.color.rgb = _hex_to_rgb(self._palette.text_on_dark)
        p.alignment = PP_ALIGN.CENTER

        # Centered accent underline
        line_w = Inches(3.5)
        line_x = (self._slide_width - line_w) // 2
        line_y = Inches(title_y + title_h + sp.sm)
        self._add_rect(
            slide, line_x, line_y, line_w, Pt(4),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Subtitle
        if s.content and s.content.strip():
            sub_y = line_y + Inches(sp.lg)
            sub_box = slide.shapes.add_textbox(
                Inches(grid.col_x(2)), sub_y,
                Inches(grid.span(8)), Inches(1.2),
            )
            tf = sub_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = _sanitize_text(s.content)[:150]
            p.font.name = self._typo.body_font
            p.font.size = Pt(self._typo.subtitle)
            p.font.color.rgb = _hex_to_rgb(self._palette.text_secondary)
            p.alignment = PP_ALIGN.CENTER

    def _add_title_only_slide(self, s: SlideContent) -> None:
        """Large centered title with no body content. Useful for transition slides."""
        slide = self._create_blank_slide()
        grid = self._grid
        sp = self._spacing

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)

        # Top accent band
        self._add_rect(
            slide, 0, 0, self._slide_width, Inches(sp.xs * 0.5),
            fill=_hex_to_rgb(self._palette.accent),
        )

        # Large centered title
        title_h = 1.6
        title_y = grid.center_y(title_h)
        txBox = slide.shapes.add_textbox(
            Inches(grid.col_x(1)), Inches(title_y),
            Inches(grid.span(10)), Inches(title_h),
        )
        tf = txBox.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = tf.paragraphs[0]
        p.text = s.title
        p.font.name = self._typo.title_font
        p.font.size = Pt(self._typo.slide_title)
        p.font.bold = True
        p.font.color.rgb = _hex_to_rgb(self._palette.text_primary)
        p.alignment = PP_ALIGN.CENTER

        self._add_speaker_notes(slide, s)
        self._add_slide_number(slide)

    def _add_blank_slide(self, s: SlideContent) -> None:
        """Blank slide: background color only, no title, no decorative elements."""
        slide = self._create_blank_slide()

        bg = slide.background.fill
        bg.solid()
        bg.fore_color.rgb = _hex_to_rgb(self._palette.background)

        self._add_slide_number(slide)

    # ══════════════════════════════════════════════════════════════════════════
    # SHARED HELPERS
    # ══════════════════════════════════════════════════════════════════════════

    def _style_paragraph(self, p, font_name: str, size_pt: int,
                         color: RGBColor, bold: bool = False,
                         align=PP_ALIGN.LEFT,
                         space_before: int = 0, space_after: int = 0,
                         line_spacing: float = 0) -> None:
        """
        Apply consistent paragraph formatting — the same precision as the Word renderer.
        This ensures every text element has proper font, spacing, and rhythm.
        """
        p.font.name = font_name
        p.font.size = Pt(size_pt)
        p.font.color.rgb = color
        print(f"Applying color {color} to '{p.text[:30]}...'")
        p.font.bold = bold
        p.alignment = align
        if space_before:
            p.space_before = Pt(space_before)
        if space_after:
            p.space_after = Pt(space_after)
        if line_spacing:
            p.line_spacing = line_spacing

    def _add_title(self, slide, text: str, top=Inches(0.3)) -> None:
        """Add slide title using grid alignment and typography tokens."""
        grid = self._grid
        txBox = slide.shapes.add_textbox(
            Inches(grid.col_x(0)), top,
            Inches(grid.span(10)), Inches(0.85),
        )
        tf = txBox.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = text
        self._style_paragraph(
            p, self._typo.title_font, self._typo.slide_title,
            _hex_to_rgb(self._palette.primary), bold=True,
            space_after=self._typo.title_after,
            line_spacing=self._typo.title_line_spacing,
        )

    def _add_text_body(self, slide, content: str, top=Inches(1.15)) -> None:
        """
        Body text with hierarchical formatting — matches Word renderer quality.
        Uses grid for width, respects bottom margin.
        Applies line spacing, color hierarchy, and consistent rhythm.
        """
        content = _sanitize_text(content)
        grid = self._grid
        sp = self._spacing

        left = Inches(grid.col_x(0))
        width = Inches(grid.span(11))
        max_height = Inches(grid.content_zone_bottom) - top - Inches(sp.md)

        txBox = slide.shapes.add_textbox(left, top, width, max_height)
        tf = txBox.text_frame
        tf.word_wrap = True

        primary_clr = _hex_to_rgb(self._palette.primary)
        accent_clr = _hex_to_rgb(self._palette.accent)
        text_clr = _hex_to_rgb(self._palette.text_primary)
        secondary_clr = _hex_to_rgb(self._palette.text_secondary)

        first = True
        for raw in content.splitlines():
            line = raw.strip()
            if not line:
                continue

            p = tf.paragraphs[0] if first else tf.add_paragraph()
            first = False

            is_bullet = line[:2] in ("- ", "* ", "\u2022 ")
            # raw has original indentation; line is stripped \u2014 sub-bullets have leading spaces
            is_sub = (raw != line) and line[:2] in ("- ", "* ", "\u2022 ")
            is_heading = line.startswith("### ") or line.startswith("## ")
            is_number = len(line) >= 3 and line[0].isdigit() and "." in line[:3]

            if is_heading:
                p.text = line.lstrip("#").strip()
                self._style_paragraph(
                    p, self._typo.title_font, self._typo.body_large,
                    accent_clr, bold=True,
                    space_before=12, space_after=6,
                    line_spacing=self._typo.title_line_spacing,
                )
            elif is_sub:
                p.text = "    \u2022  " + line.strip().lstrip("-* ").strip()
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body_small,
                    secondary_clr,
                    space_before=3, space_after=3,
                    line_spacing=self._typo.body_line_spacing,
                )
            elif is_bullet:
                p.text = "\u2022  " + line[2:]
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body,
                    text_clr,
                    space_before=4, space_after=4,
                    line_spacing=self._typo.bullet_line_spacing,
                )
            elif is_number:
                dot_pos = line.index(".")
                p.text = line[dot_pos + 1:].strip()
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body,
                    text_clr,
                    space_before=4, space_after=4,
                    line_spacing=self._typo.body_line_spacing,
                )
            else:
                p.text = line
                self._style_paragraph(
                    p, self._typo.body_font, self._typo.body,
                    text_clr,
                    space_before=self._typo.body_after, space_after=self._typo.body_after,
                    line_spacing=self._typo.body_line_spacing,
                )

    def _add_slide_number(self, slide) -> None:
        """Slide number at bottom right."""
        num = len(self._prs.slides)
        grid = self._grid
        txBox = slide.shapes.add_textbox(
            self._slide_width - Inches(1.2), Inches(grid.footer_zone_top),
            Inches(0.9), Inches(0.3),
        )
        tf = txBox.text_frame
        p = tf.paragraphs[0]
        p.text = str(num)
        p.font.name = self._typo.body_font
        p.font.size = Pt(self._typo.footnote)
        p.font.color.rgb = _hex_to_rgb(self._palette.text_muted)
        p.alignment = PP_ALIGN.RIGHT

    def _add_rect(self, slide, left, top, width, height,
                  fill=None, outline=None, radius=None):
        """
        Add a rectangle shape. Uses ROUNDED_RECTANGLE only when radius is set.
        No outline by default (clean, modern).

        The OOXML adj value controls corner radius as a fraction of the shorter
        dimension: radius_EMU = adj * shorter_EMU / 100000.  By back-computing
        adj = radius * 100000 / shorter we guarantee the same physical corner
        radius on every shape regardless of its size (fixes "random shapes").
        """
        shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
        shape = slide.shapes.add_shape(shape_type, left, top, width, height)

        if radius and shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
            shorter = min(abs(int(width)), abs(int(height)))
            if shorter > 0:
                adj_val = min(int(int(radius) * 100000 // shorter), 50000)
                try:
                    spPr = shape._element.spPr
                    prstGeom = spPr.find(qn("a:prstGeom"))
                    if prstGeom is not None:
                        avLst = prstGeom.find(qn("a:avLst"))
                        if avLst is not None:
                            gd = avLst.find(qn("a:gd"))
                            if gd is not None:
                                gd.set("fmla", f"val {adj_val}")
                except Exception:
                    pass

        if fill:
            shape.fill.solid()
            shape.fill.fore_color.rgb = fill
        else:
            shape.fill.background()

        if outline:
            shape.line.color.rgb = outline
            shape.line.width = Pt(1)
        else:
            shape.line.fill.background()

        return shape

    def _add_speaker_notes(self, slide, s: SlideContent) -> None:
        """Write speaker_notes (and legacy notes field) into the Notes pane."""
        text = s.speaker_notes or s.notes or ""
        if not text.strip():
            return
        notes_slide = slide.notes_slide
        notes_slide.notes_text_frame.text = text

    def _render_mermaid_to_region(self, slide, md, left, top, width, height) -> None:
        """Render a Mermaid diagram into a bounded region on the slide.

        Strategy:
          1. Try Playwright renderer (pixel-perfect PNG)
          2. Fall back to native python-pptx shapes
          3. If both fail, show placeholder text
        """
        # Attempt 1: Playwright (high-quality PNG)
        try:
            from .mermaid.render_playwright import render_mermaid_assets
            from io import BytesIO
            from PIL import Image as _PILImage

            box_w_px = int(width / 914400 * 96)
            box_h_px = int(height / 914400 * 96)
            is_bp = hasattr(self, "_style") and self._style and getattr(self._style, "theme_id", "") == "blueprint"
            if not is_bp and getattr(self, "_theme_name", "") == "blueprint":
                is_bp = True

            _assets = render_mermaid_assets(
                md.code,
                width_px=max(box_w_px, 1400),
                height_px=max(box_h_px, 900),
                theme="dark" if _is_dark(self._palette.background) else "default",
                background="transparent",
                device_scale=3.0,
                css=_BLUEPRINT_MERMAID_CSS if is_bp else "",
            )
            png_bytes = _assets.get("png") if _assets else None
            _svg = _assets.get("svg") if _assets else None
            if png_bytes:
                # Preserve aspect ratio (no stretch), center within the region.
                with _PILImage.open(BytesIO(png_bytes)) as _im:
                    nat_w, nat_h = _im.size
                if nat_w > 0 and nat_h > 0:
                    aspect = nat_w / nat_h
                    draw_w = int(width)
                    draw_h = int(draw_w / aspect)
                    if draw_h > int(height):
                        draw_h = int(height)
                        draw_w = int(draw_h * aspect)
                else:
                    draw_w, draw_h = int(width), int(height)
                off_x = int(left) + (int(width) - draw_w) // 2
                off_y = int(top) + (int(height) - draw_h) // 2
                _pic = slide.shapes.add_picture(BytesIO(png_bytes), off_x, off_y, draw_w, draw_h)
                if _svg:
                    from .pptx_svg_embed import add_svg_to_picture
                    add_svg_to_picture(_pic, _svg.encode("utf-8"), slide.part)
                return
        except ImportError:
            pass
        except Exception as e:
            logger.debug("Playwright mermaid render failed, falling back: %s", e)

        # Attempt 2: Native shapes
        try:
            from .mermaid import parse as mermaid_parse, render_to_pptx_shapes
            from .mermaid.ir import Palette
            diagram = mermaid_parse(md.code)
            palette = Palette.from_hex(self._palette.accent, primary=self._palette.text_primary)
            render_to_pptx_shapes(
                diagram, slide,
                int(left), int(top), int(width), int(height),
                palette=palette,
            )
            return
        except Exception as e:
            logger.debug("Native mermaid render failed: %s", e)

        # Attempt 3: Placeholder
        tb = slide.shapes.add_textbox(left, top, width, Inches(1.0))
        tf = tb.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = "[Diagram: rendering unavailable]"
        p.font.size = Pt(12)
        p.font.italic = True
        p.font.color.rgb = _hex_to_rgb(self._palette.text_muted)
