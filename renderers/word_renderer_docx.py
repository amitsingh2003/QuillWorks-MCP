"""
renderers/word_renderer_docx.py – Professional Word renderer using python-docx.

Uses the Document Design System (agents/doc_design_agent.py) to enforce
consistent, professional formatting inspired by MS Word premium templates.

Design principles:
  - Tight content blocks, generous section separation
  - Consistent spacing rhythm (no random large gaps)
  - Visual hierarchy through font size AND weight, not just color
  - Section endings: clean stop (no trailing whitespace/separators)
  - Max 2 font families, max 3 colors
  - Every empty line is intentional, not accidental
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from docx import Document
from docx.shared import Pt, Cm, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import nsdecls
from docx.oxml import parse_xml

from models.document_models import DocumentSection, DocumentSpec, DocumentStyle
from agents.doc_design_agent import (
    SpacingRules, TypographyRules, ColorHarmony,
    check_content_quality,
)
from renderers.diagram_gen import (
    build_architecture_diagram_from_spec,
    build_pipeline_diagram,
    build_tool_flow_diagram,
)

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# CONTENT SANITIZER — catches ALL formatting artifacts before rendering
# ══════════════════════════════════════════════════════════════════════════════

def _strip_html(text: str) -> str:
    """
    Strip HTML tags from content and convert common HTML to markdown equivalents.

    Handles:
      - Block elements (<p>, <div>, <h1>-<h6>) → newlines
      - Inline formatting (<strong>, <b>, <em>, <i>) → markdown equivalents
      - Self-closing tags (<br>, <hr>)
      - HTML entities (&amp;, &lt;, &gt;, &nbsp;, &middot;)
      - Removes all other tags (attributes, align, style, etc.)
    """
    import html as html_module

    if not text or "<" not in text:
        return text

    # Convert <strong>/<b> to **bold**
    text = re.sub(r'<strong[^>]*>(.*?)</strong>', r'**\1**', text, flags=re.DOTALL)
    text = re.sub(r'<b[^>]*>(.*?)</b>', r'**\1**', text, flags=re.DOTALL)

    # Convert <em>/<i> to *italic*
    text = re.sub(r'<em[^>]*>(.*?)</em>', r'*\1*', text, flags=re.DOTALL)
    text = re.sub(r'<i[^>]*>(.*?)</i>', r'*\1*', text, flags=re.DOTALL)

    # Convert <code> to `code`
    text = re.sub(r'<code[^>]*>(.*?)</code>', r'`\1`', text, flags=re.DOTALL)

    # Block elements → newlines
    text = re.sub(r'<br\s*/?\s*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<hr\s*/?\s*>', '\n---\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</(?:p|div|h[1-6]|li|tr|blockquote)>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<(?:p|div|h[1-6]|li|tr|blockquote)[^>]*>', '\n', text, flags=re.IGNORECASE)

    # List items
    text = re.sub(r'<ul[^>]*>', '', text, flags=re.IGNORECASE)
    text = re.sub(r'</ul>', '', text, flags=re.IGNORECASE)
    text = re.sub(r'<ol[^>]*>', '', text, flags=re.IGNORECASE)
    text = re.sub(r'</ol>', '', text, flags=re.IGNORECASE)

    # Remove all remaining HTML tags
    text = re.sub(r'<[^>]+>', '', text)

    # Decode HTML entities
    text = html_module.unescape(text)

    # Clean up excessive blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)

    return text.strip()


def _sanitize_content(text: str) -> str:
    """
    Clean all formatting artifacts from content before rendering.

    Handles:
      - HTML tags → stripped/converted to markdown
      - Empty bold markers (****)
      - Empty backtick references (``)
      - Empty parentheses: (extends ), ( ), ()
      - Double/triple spaces from stripped words
      - Incomplete sentences ending with articles/prepositions
      - Stray markdown that shouldn't be in output
      - Orphan punctuation from stripped text
      - Empty list items
      - Raw escape sequences
    """
    if not text:
        return text

    # Remove BOM characters
    text = text.replace('\ufeff', '')

    # Remove markdown horizontal rules (---, ===, ___)
    text = re.sub(r'^[-=_]{3,}\s*$', '', text, flags=re.MULTILINE)

    # First pass: strip HTML tags and convert to markdown
    text = _strip_html(text)

    lines = text.splitlines()
    cleaned = []
    in_code_block = False  # Track code fence state — skip sanitization inside

    for line in lines:
        # ── CODE FENCE DETECTION (must run BEFORE any sanitization) ──────────
        # Triple-backtick fence toggles code-block mode. Fence lines AND
        # everything between them are preserved verbatim — no regex mangling,
        # no indentation collapse, no "punctuation only" filter.
        if line.lstrip().startswith("```"):
            cleaned.append(line.rstrip())
            in_code_block = not in_code_block
            continue

        if in_code_block:
            # Inside a code block — preserve original line exactly
            # (including leading whitespace for indentation)
            cleaned.append(line.rstrip())
            continue

        # ── Normal prose sanitization below ──────────────────────────────────
        # 1. Remove empty bold markers: **** or ** ** (but NOT adjacent bold text like **word1** **word2**)
        line = re.sub(r'\*{4,}', '', line)
        line = re.sub(r'\*\*\*\*', '', line)  # exactly 4 asterisks (empty bold)

        # 2. Remove empty backtick references: `` or ` ` or `()`
        line = re.sub(r'`\s*`', '', line)
        line = re.sub(r'`\(\)`', '', line)
        line = re.sub(r'`\s*\(\)\s*`', '', line)

        # 3. Clean empty/incomplete function refs in backticks: `()`, `_impl()`, `__impl()`
        line = re.sub(r'`\w*_*\(\)`', '', line)
        line = re.sub(r'`_+\w*\(\)`', '', line)
        line = re.sub(r'- `\(\)`\s*—[^.]*\.?', '', line)  # full bullet with empty func ref

        # 4. Clean empty parentheses: (extends ), ( ), etc.
        line = re.sub(r'\(extends\s*\)', '', line)
        line = re.sub(r'\(\s*\)', '', line)

        # 5. Clean orphan " — " at start (from stripped list items)
        line = re.sub(r'^-\s*$', '', line)
        line = re.sub(r'^-\s+—\s*$', '', line)

        # 6. Collapse multiple spaces into one
        line = re.sub(r'  +', ' ', line)

        # 7. Clean dangling prepositions at end: "Renders a  to" → skip
        # Remove trailing isolated articles/prepositions after cleanup
        line = re.sub(r'\s+(a|an|the|to|for|in|of|from|with|via|by)\s*$', '', line)

        # 8. Clean leading/trailing spaces around punctuation
        line = re.sub(r'\s+([.,;:!?])', r'\1', line)
        line = re.sub(r'([(\[])\s+', r'\1', line)
        line = re.sub(r'\s+([)\]])', r'\1', line)

        # 9. Remove orphan "—" with nothing after
        line = re.sub(r'\s*—\s*$', '', line)

        # 10. Remove lines that are now just a bullet with no content
        stripped = line.strip()
        if stripped in ('- ', '* ', '-', '*', '1.', '- —', '•'):
            continue

        # 11. Remove lines that are only punctuation/formatting
        if stripped and all(c in ' -*`_()[]|' for c in stripped):
            continue

        # 12. Remove escape sequences
        line = line.replace('\\n', ' ').replace('\\t', ' ')

        # 13. Strip absolute Windows paths → just filename or relative path
        line = re.sub(r'[A-Z]:\\(?:Users\\[^\\]+\\[^\\]+\\)*(?:[^\\]+\\)*([^\\)]+)', r'\1', line)

        # Final trim
        line = line.strip()

        # Only keep non-empty lines (or truly empty ones for paragraph breaks)
        if line or not cleaned or cleaned[-1] != '':
            cleaned.append(line)

    return '\n'.join(cleaned)


def _hex_to_rgb(hex_str: str) -> RGBColor:
    """Convert '#RRGGBB' to RGBColor."""
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return RGBColor(0x2B, 0x57, 0x9A)
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


class WordDocxRenderer:
    """
    Renders a DocumentSpec to a professional .docx file using python-docx.

    Enforces design rules from the Document Design System for consistent,
    publish-ready output.
    """

    def __init__(self) -> None:
        self._doc: Optional[Document] = None
        self._style: DocumentStyle = DocumentStyle()
        self._spacing = SpacingRules()
        self._typo = TypographyRules()
        self._colors = ColorHarmony()

    def render(
        self,
        spec: DocumentSpec,
        output_path: Path,
        template_path: Optional[Path] = None,
    ) -> Path:
        """Render spec to output_path. Returns the resolved path."""
        from core.hooks import get_hook_registry
        hooks = get_hook_registry()

        if not spec.sections and not spec.executive_summary:
            raise RuntimeError("DocumentSpec has no content")

        # ── Jinja2 template detection: route to docxtpl renderer if applicable
        if template_path and template_path.exists() and template_path.suffix.lower() == ".docx":
            from renderers.template_renderer import is_jinja2_template, render_with_template
            if is_jinja2_template(template_path):
                hooks.emit_sync("before_render", spec=spec, app_type="word", output_path=output_path)
                result = render_with_template(spec, output_path, template_path)
                hooks.emit_sync("after_render", spec=spec, app_type="word", output_path=output_path, result_path=result)
                return result

        hooks.emit_sync("before_render", spec=spec, app_type="word", output_path=output_path)
        logger.info("WordDocxRenderer: starting → %s", output_path.name)

        try:
            # Apply design system from spec style
            self._style = spec.style
            self._apply_colors_from_style()

            # Run content quality check (log issues but don't block)
            issues = check_content_quality(spec.model_dump())
            for issue in issues:
                if issue.severity == "error":
                    logger.warning("Content issue [%s]: %s", issue.location, issue.message)

            # Build document
            self._doc = Document(str(template_path)) if template_path and template_path.exists() else Document()

            self._setup_styles()
            self._setup_page()
            self._add_header_footer(spec)
            self._add_cover_page(spec)

            if spec.include_toc:
                self._add_toc(spec)

            if spec.executive_summary.strip():
                self._add_heading("Executive Summary", level=1)
                self._add_callout(spec.executive_summary)

            for i, section in enumerate(spec.sections):
                self._add_section(section, is_first=(i == 0))

            # Add architecture & flow diagrams
            self._add_diagrams(spec)

            output_path.parent.mkdir(parents=True, exist_ok=True)
            self._doc.save(str(output_path))
            result = output_path.resolve()

            logger.info("WordDocxRenderer: saved → %s (%d KB)", result, result.stat().st_size // 1024)
            hooks.emit_sync("after_render", spec=spec, app_type="word", output_path=output_path, result_path=result)
            return result
        except Exception as exc:
            hooks.emit_sync("on_render_error", spec=spec, app_type="word", output_path=output_path, error=exc)
            raise

    def _apply_colors_from_style(self) -> None:
        """Map DocumentStyle fields to the design system ColorHarmony."""
        self._colors.primary = self._style.accent_color
        if self._style.subheading_color:
            self._colors.secondary = self._style.subheading_color
        if self._style.body_text_color:
            self._colors.body = self._style.body_text_color
        self._colors.muted = self._style.cover_subtitle_color
        self._colors.light = self._style.header_footer_color

        # Typography from style
        self._typo.heading_font = self._style.heading_font
        self._typo.body_font = self._style.body_font
        self._typo.h1_size = self._style.h1_size
        self._typo.h2_size = self._style.h2_size
        self._typo.h3_size = self._style.h3_size
        self._typo.body_size = self._style.body_size

        # Advisory WCAG contrast audit of the resolved text colors against the
        # white page (parity with the PPT renderer). Body is small text → AA 4.5.
        # Logs regressions (e.g. from a custom accent/body color); never mutates.
        try:
            from core.design_quality import audit_palette_contrast, WCAG_AA_NORMAL
            _audit = audit_palette_contrast({
                "body_on_page": (self._colors.body, "#FFFFFF"),
                "heading_on_page": (self._colors.primary, "#FFFFFF"),
                "subheading_on_page": (self._colors.secondary, "#FFFFFF"),
            }, min_ratio=WCAG_AA_NORMAL)
            if not _audit["passed"]:
                logger.warning("Word contrast audit: %d low-contrast pair(s): %s",
                               len(_audit["failures"]), _audit["failures"])
        except Exception as _ca_exc:
            logger.debug("Word contrast audit skipped: %s", _ca_exc)

    # ══════════════════════════════════════════════════════════════════════════
    # PAGE SETUP
    # ══════════════════════════════════════════════════════════════════════════

    def _setup_page(self) -> None:
        """Set page margins per design rules."""
        sp = self._spacing
        for section in self._doc.sections:
            section.top_margin = Cm(sp.margin_top)
            section.bottom_margin = Cm(sp.margin_bottom)
            section.left_margin = Cm(sp.margin_left)
            section.right_margin = Cm(sp.margin_right)
            section.header_distance = Cm(1.27)
            section.footer_distance = Cm(1.27)

    # ══════════════════════════════════════════════════════════════════════════
    # STYLES
    # ══════════════════════════════════════════════════════════════════════════

    def _setup_styles(self) -> None:
        """Configure all styles per design system rules."""
        primary = _hex_to_rgb(self._colors.primary)
        secondary = _hex_to_rgb(self._colors.secondary)
        body_color = _hex_to_rgb(self._colors.body)
        sp = self._spacing
        tp = self._typo
        styles = self._doc.styles

        # ── Normal (body text) ────────────────────────────────────────────────
        normal = styles["Normal"]
        normal.font.name = tp.body_font
        normal.font.size = Pt(tp.body_size)
        normal.font.color.rgb = body_color
        normal.paragraph_format.space_before = Pt(0)
        normal.paragraph_format.space_after = Pt(sp.body_after)
        normal.paragraph_format.line_spacing = sp.body_line_spacing
        normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

        # ── Heading 1 — Primary color with bottom border ─────────────────────
        h1 = styles["Heading 1"]
        h1.font.name = tp.heading_font
        h1.font.size = Pt(tp.h1_size)
        h1.font.color.rgb = primary
        h1.font.bold = True
        h1.paragraph_format.space_before = Pt(sp.h1_before)
        h1.paragraph_format.space_after = Pt(sp.h1_after)
        h1.paragraph_format.keep_with_next = True
        self._add_bottom_border(h1, primary)

        # ── Heading 2 — Secondary color (red) ────────────────────────────────
        h2 = styles["Heading 2"]
        h2.font.name = tp.heading_font
        h2.font.size = Pt(tp.h2_size)
        h2.font.color.rgb = secondary
        h2.font.bold = True
        h2.paragraph_format.space_before = Pt(sp.h2_before)
        h2.paragraph_format.space_after = Pt(sp.h2_after)
        h2.paragraph_format.keep_with_next = True

        # ── Heading 3 — Secondary color, slightly smaller ────────────────────
        h3 = styles["Heading 3"]
        h3.font.name = tp.heading_font
        h3.font.size = Pt(tp.h3_size)
        h3.font.color.rgb = secondary
        h3.font.bold = True
        h3.paragraph_format.space_before = Pt(sp.h3_before)
        h3.paragraph_format.space_after = Pt(sp.h3_after)
        h3.paragraph_format.keep_with_next = True

        # ── Title (cover page) ───────────────────────────────────────────────
        title_s = styles["Title"]
        # Cover title uses cover_font (falls back to heading_font). Previously the
        # cover_font style field was defined but never applied anywhere.
        title_s.font.name = self._style.cover_font or tp.heading_font
        title_s.font.size = Pt(tp.title_size)
        title_s.font.color.rgb = primary
        title_s.font.bold = True
        title_s.paragraph_format.space_after = Pt(sp.cover_title_after)

        # ── Subtitle (cover page) ────────────────────────────────────────────
        sub_s = styles["Subtitle"]
        sub_s.font.name = tp.heading_font
        sub_s.font.size = Pt(tp.subtitle_size)
        sub_s.font.color.rgb = _hex_to_rgb(self._colors.muted)
        sub_s.font.italic = False
        sub_s.paragraph_format.space_after = Pt(sp.cover_subtitle_after)

    def _add_bottom_border(self, style, color: RGBColor) -> None:
        """Add a bold accent-colored rule beneath H1 — a strong, visible
        hierarchy cue (sz is in eighths of a point: 20 = 2.5pt) sitting a few
        points below the heading text."""
        try:
            color_hex = f"{color[0]:02X}{color[1]:02X}{color[2]:02X}"
            pPr = style.element.get_or_add_pPr()
            pBdr = parse_xml(
                f'<w:pBdr {nsdecls("w")}>'
                f'  <w:bottom w:val="single" w:sz="20" w:space="6" '
                f'   w:color="{color_hex}"/>'
                f'</w:pBdr>'
            )
            pPr.append(pBdr)
        except Exception:
            pass

    @staticmethod
    def _tint(hex_color: str, frac: float) -> str:
        """Blend a hex color toward white by `frac` (0..1). Returns 'RRGGBB'."""
        h = hex_color.lstrip("#")
        if len(h) != 6:
            return "F2F2F2"
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        r = int(r + (255 - r) * frac)
        g = int(g + (255 - g) * frac)
        b = int(b + (255 - b) * frac)
        return f"{r:02X}{g:02X}{b:02X}"

    def _add_callout(self, text: str, title: Optional[str] = None) -> None:
        """
        Render `text` in a shaded callout box with a bold accent left-border —
        a highlighted panel that breaks up plain prose (used for the executive
        summary / key takeaways). Light markdown (**bold**, leading bullets) is
        stripped for clean display.
        """
        try:
            primary_hex = self._colors.primary.lstrip("#")
            bg_hex = self._tint(self._colors.primary, 0.90)  # very light accent tint

            table = self._doc.add_table(rows=1, cols=1)
            table.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cell = table.cell(0, 0)
            tcPr = cell._tc.get_or_add_tcPr()
            tcPr.append(parse_xml(
                f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{bg_hex}"/>'
            ))
            tcPr.append(parse_xml(
                f'<w:tcBorders {nsdecls("w")}>'
                f'<w:left w:val="single" w:sz="28" w:space="0" w:color="{primary_hex}"/>'
                f'<w:top w:val="single" w:sz="2" w:space="0" w:color="{bg_hex}"/>'
                f'<w:bottom w:val="single" w:sz="2" w:space="0" w:color="{bg_hex}"/>'
                f'<w:right w:val="single" w:sz="2" w:space="0" w:color="{bg_hex}"/>'
                f'</w:tcBorders>'
            ))
            tcPr.append(parse_xml(
                f'<w:tcMar {nsdecls("w")}>'
                f'<w:top w:w="120" w:type="dxa"/><w:bottom w:w="120" w:type="dxa"/>'
                f'<w:left w:w="180" w:type="dxa"/><w:right w:w="160" w:type="dxa"/>'
                f'</w:tcMar>'
            ))

            def _clean(s: str) -> str:
                s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)   # **bold** → bold
                s = re.sub(r"(?<!\*)\*(?!\*)", "", s)     # stray *
                return s.lstrip("-• ").strip()

            paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
            first = True
            if title:
                tp = cell.paragraphs[0]
                tr = tp.add_run(title)
                tr.font.bold = True
                tr.font.size = Pt(self._typo.body_size)
                tr.font.color.rgb = _hex_to_rgb(self._colors.primary)
                first = False
            for para in paras:
                p = cell.paragraphs[0] if first else cell.add_paragraph()
                first = False
                p.paragraph_format.space_after = Pt(4)
                run = p.add_run(_clean(para))
                run.font.size = Pt(self._typo.body_size)
                run.font.color.rgb = _hex_to_rgb(self._colors.body)

            # breathing room after the callout
            after = self._doc.add_paragraph()
            after.paragraph_format.space_before = Pt(0)
            after.paragraph_format.space_after = Pt(self._spacing.body_after)
        except Exception as exc:
            logger.debug("Callout render failed, falling back to plain text: %s", exc)
            self._add_content(text)

    # ══════════════════════════════════════════════════════════════════════════
    # HEADER & FOOTER
    # ══════════════════════════════════════════════════════════════════════════

    def _add_header_footer(self, spec: DocumentSpec) -> None:
        """Minimal footer with page number. No header clutter."""
        for section in self._doc.sections:
            # Header: clear
            header = section.header
            header.is_linked_to_previous = False
            for p in header.paragraphs:
                p.text = ""

            # Footer: centered page number
            footer = section.footer
            footer.is_linked_to_previous = False
            p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run()
            run.font.size = Pt(self._typo.small_size)
            run.font.color.rgb = _hex_to_rgb(self._colors.light)
            fld_xml = (
                '<w:fldSimple {} w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
            ).format(nsdecls("w"))
            p._element.append(parse_xml(fld_xml))

    # ══════════════════════════════════════════════════════════════════════════
    # COVER PAGE
    # ══════════════════════════════════════════════════════════════════════════

    def _add_cover_page(self, spec: DocumentSpec) -> None:
        """Clean, structured cover page with tight spacing."""
        primary = _hex_to_rgb(self._colors.primary)
        muted = _hex_to_rgb(self._colors.muted)
        sp = self._spacing

        # Top accent bar
        bar = self._doc.add_paragraph()
        bar.paragraph_format.space_before = Pt(0)
        bar.paragraph_format.space_after = Pt(0)
        self._set_paragraph_border(bar, "bottom", primary, size=20)

        # Spacer
        spacer = self._doc.add_paragraph()
        spacer.paragraph_format.space_before = Pt(sp.cover_spacer_height)
        spacer.paragraph_format.space_after = Pt(0)

        # Document type label
        doc_type = getattr(spec, "doc_type", "")
        if doc_type:
            p = self._doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2)
            run = p.add_run(doc_type.upper())
            run.font.size = Pt(10)
            run.font.bold = True
            run.font.color.rgb = muted
            run.font.name = self._typo.body_font

        # Title
        self._doc.add_paragraph(spec.title, style="Title")

        # Subtitle
        if spec.subtitle.strip():
            self._doc.add_paragraph(spec.subtitle, style="Subtitle")

        # Thin separator
        sep = self._doc.add_paragraph()
        sep.paragraph_format.space_before = Pt(sp.cover_separator_before)
        sep.paragraph_format.space_after = Pt(sp.cover_separator_after)
        self._set_paragraph_border(sep, "bottom", primary, size=4)

        # Status badge
        status = getattr(spec, "status", "Final")
        if status == "Draft":
            p = self._doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(6)
            run = p.add_run("\u25cf  DRAFT")
            run.font.size = Pt(11)
            run.font.bold = True
            run.font.color.rgb = _hex_to_rgb(self._colors.secondary)
        elif status == "Final":
            p = self._doc.add_paragraph()
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(6)
            run = p.add_run("\u2713  FINAL")
            run.font.size = Pt(11)
            run.font.bold = True
            run.font.color.rgb = RGBColor(0x21, 0x73, 0x46)

        # Author
        p = self._doc.add_paragraph()
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(sp.cover_meta_gap)
        r = p.add_run("Author:  ")
        r.font.size = Pt(10)
        r.font.bold = True
        r.font.color.rgb = muted
        r = p.add_run(spec.author)
        r.font.size = Pt(10)
        r.font.color.rgb = _hex_to_rgb(self._colors.body)

        # Date
        p = self._doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(sp.cover_meta_gap)
        r = p.add_run("Date:  ")
        r.font.size = Pt(10)
        r.font.bold = True
        r.font.color.rgb = muted
        r = p.add_run(spec.date)
        r.font.size = Pt(10)
        r.font.color.rgb = _hex_to_rgb(self._colors.body)

        # Confidentiality
        conf = getattr(spec, "confidentiality", "Internal Use Only")
        if conf != "Public":
            p = self._doc.add_paragraph()
            p.paragraph_format.space_before = Pt(10)
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(conf.upper())
            run.font.size = Pt(8)
            run.font.bold = True
            run.font.color.rgb = muted

        # Page break
        self._doc.add_page_break()

    # ══════════════════════════════════════════════════════════════════════════
    # TABLE OF CONTENTS
    # ══════════════════════════════════════════════════════════════════════════

    def _add_toc(self, spec: DocumentSpec) -> None:
        """Insert a single, updatable Table of Contents.

        Emits ONE Word TOC field (``TOC \\o "1-3" \\h \\z \\u``) whose *cached
        result* is a styled outline of the document's headings:
          - Executive Summary (if present)
          - All H1 sections with their H2/H3 subsections indented
          - Hierarchy styling (bold H1, normal H2, italic H3)

        Viewers that don't refresh fields show the outline immediately; Word —
        and the COM-based PDF export — replace it in place with real, page-
        numbered entries on field update (Ctrl+A → F9).

        Previously this emitted a hand-built static list *and* a separate live
        field, so updating in Word stacked a second, generated TOC beneath the
        static one. Wrapping the outline as the field's cached result keeps it to
        exactly one table of contents.
        """
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn

        primary = _hex_to_rgb(self._colors.primary)
        muted = _hex_to_rgb(self._colors.muted)
        body_color = _hex_to_rgb(self._colors.body)

        self._add_heading("Table of Contents", level=1)

        # Hint line — sits outside the field so a field update never wipes it.
        note = self._doc.add_paragraph()
        note.paragraph_format.space_after = Pt(6)
        nrun = note.add_run(
            "Page numbers fill in automatically when opened in Microsoft Word "
            "or exported to PDF."
        )
        nrun.font.size = Pt(8)
        nrun.font.italic = True
        nrun.font.color.rgb = muted

        toc_paras: list = []

        # Executive Summary entry
        if spec.executive_summary.strip():
            p = self._doc.add_paragraph()
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            run = p.add_run("Executive Summary")
            run.font.bold = True
            run.font.size = Pt(self._typo.body_size)
            run.font.color.rgb = primary
            toc_paras.append(p)

        # Section entries (recursive)
        def _add_toc_entry(heading: str, level: int, subsections: list):
            p = self._doc.add_paragraph()
            indent = Cm(0.6 * (level - 1))
            p.paragraph_format.left_indent = indent
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)

            run = p.add_run(heading)
            run.font.size = Pt(self._typo.body_size)

            if level == 1:
                run.font.bold = True
                run.font.color.rgb = primary
            elif level == 2:
                run.font.color.rgb = body_color
            else:
                run.font.italic = True
                run.font.color.rgb = muted

            # Add dot leader (visual separator)
            leader = p.add_run("  " + "·" * max(2, 40 - len(heading)))
            leader.font.size = Pt(self._typo.body_size)
            leader.font.color.rgb = _hex_to_rgb("#D1D5DB")
            toc_paras.append(p)

            for sub in (subsections or []):
                sub_heading = sub.heading if hasattr(sub, "heading") else sub.get("heading", "")
                sub_subs = sub.subsections if hasattr(sub, "subsections") else sub.get("subsections", [])
                if sub_heading:
                    _add_toc_entry(sub_heading, level + 1, sub_subs)

        for section in spec.sections:
            _add_toc_entry(section.heading, 1, section.subsections)

        # Wrap the outline in a single TOC field. begin/instr/separate go at the
        # very start of the first outline paragraph; end at the very end of the
        # last — so every outline paragraph between them is the field's cached
        # result, which Word swaps for a generated TOC on update.
        if toc_paras:
            instr = ' TOC \\o "1-3" \\h \\z \\u '
            begin = parse_xml(f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="begin"/></w:r>')
            instr_el = parse_xml(
                f'<w:r {nsdecls("w")}><w:instrText xml:space="preserve">{instr}</w:instrText></w:r>'
            )
            sep = parse_xml(f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="separate"/></w:r>')
            end = parse_xml(f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="end"/></w:r>')

            first_el = toc_paras[0]._element
            pPr = first_el.find(qn("w:pPr"))
            idx = (list(first_el).index(pPr) + 1) if pPr is not None else 0
            for offset, el in enumerate((begin, instr_el, sep)):
                first_el.insert(idx + offset, el)
            toc_paras[-1]._element.append(end)
        else:
            # No headings to outline — emit a bare updatable field instead.
            p = self._doc.add_paragraph()
            fld = parse_xml(
                f'<w:fldSimple {nsdecls("w")} w:instr=" TOC \\o &quot;1-3&quot; \\h \\z \\u ">'
                '<w:r><w:rPr><w:i/><w:sz w:val="18"/></w:rPr>'
                '<w:t xml:space="preserve">Update this field to build the table of contents.</w:t></w:r>'
                '</w:fldSimple>'
            )
            p._element.append(fld)

        self._doc.add_page_break()

    # ══════════════════════════════════════════════════════════════════════════
    # SECTIONS
    # ══════════════════════════════════════════════════════════════════════════

    def _add_section(self, section: DocumentSection, depth: int = 0, is_first: bool = False) -> None:
        """Add a section with proper spacing rhythm."""
        level = min(section.level + depth, 3)

        # Subtle separator between top-level sections (not before the first)
        if level == 1 and depth == 0 and not is_first:
            self._add_section_break()

        self._add_heading(section.heading, level=level)

        if section.content.strip():
            self._add_content(section.content)

        # Render structured tables (from SectionTable model)
        tables = getattr(section, "tables", None) or []
        for tbl in tables:
            self._add_structured_table(tbl)

        # Embed any Mermaid diagrams declared on this section
        mermaids = getattr(section, "mermaid_diagrams", None) or []
        if mermaids:
            self._add_mermaid_diagrams(mermaids)

        # Embed any caller-supplied figures (images) declared on this section
        figures = getattr(section, "figures", None) or []
        if figures:
            self._add_figures(figures)

        for sub in section.subsections:
            self._add_section(sub, depth + 1)

    def _add_mermaid_diagrams(self, mermaids) -> None:
        """Parse each Mermaid block, render to PNG, embed inline with caption."""
        try:
            from .mermaid import parse as mermaid_parse, render_to_docx as mermaid_to_docx
            from .mermaid.ir import Palette
        except Exception:  # pragma: no cover — defensive
            return
        # Build palette from the active document style
        try:
            accent = self._style.accent_color
        except Exception:
            accent = "#2563EB"
        palette = Palette.from_hex(accent)
        # Track figure number across the document
        if not hasattr(self, "_figure_counter"):
            self._figure_counter = 0
        for md in mermaids:
            try:
                diagram = mermaid_parse(md.code)
                self._figure_counter += 1
                mermaid_to_docx(
                    diagram,
                    self._doc,
                    palette=palette,
                    width_inches=getattr(md, "width_inches", 6.5),
                    caption=md.caption or None,
                    figure_number=self._figure_counter,
                    raw_code=md.code,
                )
            except Exception as e:  # surface a small inline note rather than crashing
                p = self._doc.add_paragraph()
                r = p.add_run(f"[diagram render failed: {e}]")
                r.italic = True

    def _add_figures(self, figures) -> None:
        """Embed caller-supplied images inline, centered, each with a caption."""
        from pathlib import Path as _Path
        from docx.shared import Inches as _Inches
        from docx.enum.text import WD_ALIGN_PARAGRAPH as _ALIGN

        if not hasattr(self, "_figure_counter"):
            self._figure_counter = 0
        for fig in figures:
            img_path = _Path(getattr(fig, "image_path", "") or "")
            if not img_path.exists():
                p = self._doc.add_paragraph()
                r = p.add_run(f"[figure not found: {img_path}]")
                r.italic = True
                continue
            try:
                width = float(getattr(fig, "width_inches", 6.0) or 6.0)
                p = self._doc.add_paragraph()
                p.alignment = _ALIGN.CENTER
                p.add_run().add_picture(str(img_path), width=_Inches(width))
                self._figure_counter += 1
                caption = getattr(fig, "caption", "") or ""
                if caption:
                    cap = self._doc.add_paragraph()
                    cap.alignment = _ALIGN.CENTER
                    cr = cap.add_run(f"Figure {self._figure_counter}: {caption}")
                    cr.italic = True
                    cr.font.size = Pt(9)
                    cr.font.color.rgb = _hex_to_rgb(self._colors.muted)
            except Exception as e:  # surface a small inline note rather than crashing
                p = self._doc.add_paragraph()
                r = p.add_run(f"[figure embed failed: {e}]")
                r.italic = True

    # ══════════════════════════════════════════════════════════════════════════
    # DIAGRAMS
    # ══════════════════════════════════════════════════════════════════════════

    def _add_diagrams(self, spec: DocumentSpec) -> None:
        """Add architecture and flow diagrams based on spec.diagrams selection."""
        diagrams = getattr(spec, "diagrams", ["auto"])
        if not diagrams:
            diagrams = ["auto"]

        # Normalize to lowercase
        diagrams = [d.lower().strip() for d in diagrams]

        # "none" → skip entirely
        if "none" in diagrams:
            return

        # "auto" → analyze the scanned content and decide which diagrams are relevant
        if "auto" in diagrams:
            diagrams = self._auto_detect_diagrams(spec)
            if not diagrams:
                return

        # "all" → expand to everything
        if "all" in diagrams:
            diagrams = ["architecture", "pipeline", "component", "tool_flow"]

        # Nothing to render
        if not diagrams:
            return

        accent = self._style.accent_color or "#1B4F9B"
        muted = _hex_to_rgb(self._colors.muted)

        # Page break before diagrams
        self._doc.add_page_break()

        # Section heading
        self._add_heading("Architecture & Flow Diagrams", level=1)

        fig_num = 0

        # Caption style helper
        def _add_caption(text: str):
            p = self._doc.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(12)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(text)
            run.font.italic = True
            run.font.size = Pt(9)
            run.font.color.rgb = muted

        # 1. System Architecture
        if "architecture" in diagrams:
            fig_num += 1
            self._add_heading("System Architecture", level=2)
            p = self._doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            self._add_rich_runs(p, "Layered architecture showing the major subsystems and their relationships.")
            try:
                arch_buf = build_architecture_diagram_from_spec(spec.model_dump(), accent_color=accent)
                self._doc.add_picture(arch_buf, width=Inches(6.5))
                _add_caption(f"Figure {fig_num} — System Architecture")
            except Exception as e:
                logger.warning("Failed to generate architecture diagram: %s", e)
                self._add_paragraph(f"[Architecture diagram could not be generated: {e}]")

        # 2. Document Generation Pipeline
        if "pipeline" in diagrams:
            fig_num += 1
            self._add_heading("Document Generation Pipeline", level=2)
            p = self._doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            self._add_rich_runs(p, "End-to-end flow from workspace scan to final document output.")
            try:
                pipe_buf = build_pipeline_diagram(accent_color=accent)
                self._doc.add_picture(pipe_buf, width=Inches(6.5))
                _add_caption(f"Figure {fig_num} — Document Generation Pipeline")
            except Exception as e:
                logger.warning("Failed to generate pipeline diagram: %s", e)
                self._add_paragraph(f"[Pipeline diagram could not be generated: {e}]")

        # 3. Component Relationships
        if "component" in diagrams:
            fig_num += 1
            from renderers.diagram_gen import DiagramBox, generate_component_diagram
            self._add_heading("Component Relationships", level=2)
            p = self._doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            self._add_rich_runs(p, "Key components and how they interact within the system.")
            try:
                # Derive components from spec sections rather than hardcoding
                components, connections = self._derive_components_from_spec(spec)
                comp_buf = generate_component_diagram(
                    components=components,
                    connections=connections,
                    title="Component Relationships",
                    accent_color=accent,
                )
                self._doc.add_picture(comp_buf, width=Inches(6.0))
                _add_caption(f"Figure {fig_num} — Component Relationships")
            except Exception as e:
                logger.warning("Failed to generate component diagram: %s", e)
                self._add_paragraph(f"[Component diagram could not be generated: {e}]")

        # 4. MCP Tool Request Flow
        if "tool_flow" in diagrams:
            fig_num += 1
            self._add_heading("MCP Tool Request Flow", level=2)
            p = self._doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            self._add_rich_runs(p, "How a user request flows through the MCP server to produce a document.")
            try:
                flow_buf = build_tool_flow_diagram(accent_color=accent)
                self._doc.add_picture(flow_buf, width=Inches(6.5))
                _add_caption(f"Figure {fig_num} — Request Flow")
            except Exception as e:
                logger.warning("Failed to generate tool flow diagram: %s", e)
                self._add_paragraph(f"[Tool flow diagram could not be generated: {e}]")

    def _auto_detect_diagrams(self, spec: DocumentSpec) -> list:
        """
        Analyze the scanned spec content to decide which diagrams are relevant.

        Looks at section headings and content to detect:
          - Architecture patterns → architecture diagram
          - Pipeline/flow/workflow patterns → pipeline diagram
          - Multiple components/modules/services → component diagram
          - API/tool/endpoint patterns → tool_flow diagram
          - HLD/LLD doc types → always get architecture + component + pipeline

        Returns a list of diagram types to generate, or empty if nothing matches.
        """
        # HLD/LLD doc types always get full diagrams
        _dt = spec.doc_type.lower()
        if any(kw in _dt for kw in ("hld", "lld", "high-level design", "low-level design",
                                     "high level design", "low level design")):
            if "lld" in _dt or "low" in _dt:
                return ["architecture", "pipeline", "component", "tool_flow"]
            else:
                return ["architecture", "pipeline", "component"]

        # Gather all text for analysis
        all_text = ""
        headings = []
        for section in spec.sections:
            headings.append(section.heading.lower())
            all_text += f" {section.heading} {section.content or ''}"
        all_text = all_text.lower()

        detected = []

        # Architecture: modules, layers, components, services, packages
        arch_signals = (
            "architecture", "module", "layer", "component", "service",
            "subsystem", "package", "infrastructure", "system design",
            "renderer", "agent", "engine", "handler", "middleware",
        )
        arch_score = sum(1 for s in arch_signals if s in all_text)
        if arch_score >= 3:
            detected.append("architecture")

        # Pipeline/flow: workflow, pipeline, flow, process, step, stage
        flow_signals = (
            "pipeline", "workflow", "flow", "process", "stage",
            "step 1", "step 2", "ingestion", "transformation",
            "scan", "build", "render", "generate", "output",
        )
        flow_score = sum(1 for s in flow_signals if s in all_text)
        if flow_score >= 3:
            detected.append("pipeline")

        # Component: multiple distinct components, classes, relationships
        comp_signals = (
            "component", "relationship", "dependency", "import",
            "connects to", "communicates", "integrates", "interacts",
            "class ", "interface", "model", "schema",
        )
        comp_score = sum(1 for s in comp_signals if s in all_text)
        if comp_score >= 4:
            detected.append("component")

        # Tool/API flow: endpoints, tools, requests, API surface
        tool_signals = (
            "api", "endpoint", "tool", "request", "response",
            "mcp", "rpc", "rest", "handler", "route",
        )
        tool_score = sum(1 for s in tool_signals if s in all_text)
        if tool_score >= 3:
            detected.append("tool_flow")

        # If nothing detected but we have 3+ sections with real content, include architecture
        if not detected and len(spec.sections) >= 3:
            total_content = sum(len(s.content or "") for s in spec.sections)
            if total_content > 500:
                detected.append("architecture")

        return detected

    def _add_section_break(self) -> None:
        """Subtle visual break between sections — light rule, tight spacing."""
        p = self._doc.add_paragraph()
        p.paragraph_format.space_before = Pt(self._spacing.section_gap_before)
        p.paragraph_format.space_after = Pt(self._spacing.section_gap_after)
        self._set_paragraph_border(p, "bottom", _hex_to_rgb(self._colors.light), size=2)

    def _derive_components_from_spec(self, spec) -> tuple:
        """Derive component boxes and connections from the spec's sections."""
        from renderers.diagram_gen import DiagramBox

        sections = getattr(spec, "sections", []) or []
        headings = [s.heading for s in sections if hasattr(s, "heading") and s.heading]

        # Use section headings as component names (up to 8)
        if len(headings) >= 3:
            components = [DiagramBox(h[:25], "") for h in headings[:8]]
            # Create a linear connection chain
            connections = [(i, i + 1, "") for i in range(len(components) - 1)]
        else:
            # Fallback: generic project components
            components = [
                DiagramBox("Input", "data source"),
                DiagramBox("Processing", "business logic"),
                DiagramBox("Output", "results"),
            ]
            connections = [(0, 1, "feeds"), (1, 2, "produces")]

        return components, connections

    def _add_heading(self, text: str, level: int = 1) -> None:
        """Add heading — spacing controlled by style definitions."""
        self._doc.add_heading(text, level=min(max(level, 1), 3))

    # ══════════════════════════════════════════════════════════════════════════
    # CONTENT RENDERING
    # ══════════════════════════════════════════════════════════════════════════

    def _add_content(self, content: str) -> None:
        """
        Render content with proper formatting.

        Rules enforced:
          - Sanitize all formatting artifacts before processing
          - Empty lines → paragraph break (NO visible spacer paragraph)
          - Bullets/numbers → tight list spacing (1pt before/after)
          - Code blocks → monospace, indented
          - Key-value pairs → bold key, muted value
          - Regular text → justified, 6pt after
          - No double-spacing anywhere
        """
        # Sanitize content before rendering (catches **, empty parens, etc.)
        content = _sanitize_content(content)

        in_code_block = False
        code_block_lines: list = []
        code_block_lang: str = "python"
        lines = content.splitlines()
        prev_was_empty = False
        i = 0

        while i < len(lines):
            line = lines[i]
            stripped = line.strip()

            # Code block toggle
            if stripped.startswith("```"):
                if in_code_block:
                    # End of code block — render collected lines as styled block
                    self._add_code_block(code_block_lines, language=code_block_lang)
                    code_block_lines = []
                    code_block_lang = "python"
                else:
                    # Start of code block — extract language hint
                    lang_hint = stripped[3:].strip()
                    code_block_lang = lang_hint if lang_hint else "python"
                in_code_block = not in_code_block
                prev_was_empty = False
                i += 1
                continue

            # Empty line — just note it for paragraph spacing
            if not stripped:
                if in_code_block:
                    code_block_lines.append("")
                else:
                    prev_was_empty = True
                i += 1
                continue

            # Code line — collect into block
            if in_code_block:
                code_block_lines.append(line.rstrip())
                prev_was_empty = False
                i += 1
                continue

            # Markdown table detection (|col1|col2| lines)
            if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 3:
                table_lines = [stripped]
                j = i + 1
                while j < len(lines):
                    ns = lines[j].strip()
                    if ns.startswith("|") and ns.endswith("|"):
                        table_lines.append(ns)
                        j += 1
                    else:
                        break
                if len(table_lines) >= 2:
                    self._add_markdown_table(table_lines)
                    i = j
                    prev_was_empty = False
                    continue

            # Markdown headings
            if stripped.startswith("### "):
                self._add_heading(stripped[4:], level=3)
                prev_was_empty = False
                i += 1
                continue
            if stripped.startswith("## "):
                self._add_heading(stripped[3:], level=2)
                prev_was_empty = False
                i += 1
                continue

            # Bullet lists
            if stripped[:2] in ("- ", "* ", "\u2022 "):
                self._add_bullet(stripped[2:])
                prev_was_empty = False
                i += 1
                continue

            # Sub-bullets
            if stripped.startswith("  - ") or stripped.startswith("  * "):
                self._add_bullet(stripped.lstrip()[2:], indent=2)
                prev_was_empty = False
                i += 1
                continue

            # Numbered lists
            if self._is_numbered_item(stripped):
                self._add_numbered(self._extract_numbered_text(stripped))
                prev_was_empty = False
                i += 1
                continue

            # Key-value pairs
            kv = self._try_key_value(stripped)
            if kv:
                self._add_key_value(*kv)
                prev_was_empty = False
                i += 1
                continue

            # Regular paragraph (extra top space if after blank line)
            self._add_paragraph(stripped, extra_space=prev_was_empty)
            prev_was_empty = False
            i += 1

        # Flush any unclosed code block
        if code_block_lines:
            self._add_code_block(code_block_lines, language=code_block_lang)

    # ── Content element renderers ─────────────────────────────────────────────

    def _add_bullet(self, text: str, indent: int = 1) -> None:
        """Bullet — tight spacing for visual grouping."""
        p = self._doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_before = Pt(self._spacing.bullet_before)
        p.paragraph_format.space_after = Pt(self._spacing.bullet_after)
        if indent > 1:
            p.paragraph_format.left_indent = Cm(self._spacing.list_indent_cm * 2)
        self._add_rich_runs(p, text)

    def _add_numbered(self, text: str) -> None:
        """Numbered item — tight spacing."""
        p = self._doc.add_paragraph(style="List Number")
        p.paragraph_format.space_before = Pt(self._spacing.bullet_before)
        p.paragraph_format.space_after = Pt(self._spacing.bullet_after)
        self._add_rich_runs(p, text)

    def _add_key_value(self, key: str, value: str) -> None:
        """Key: Value — bold key, muted value."""
        p = self._doc.add_paragraph()
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(self._spacing.key_value_after)

        r = p.add_run(f"{key}: ")
        r.font.bold = True
        r.font.size = Pt(self._typo.body_size)
        r.font.color.rgb = _hex_to_rgb(self._colors.body)

        r = p.add_run(value)
        r.font.size = Pt(self._typo.body_size)
        r.font.color.rgb = _hex_to_rgb(self._colors.muted)

    def _add_code_block(self, lines: list, language: str = "python") -> None:
        """
        Render a syntax-highlighted code block using Pygments + single-cell table.

        Visual treatment (GitHub light style — blends with document body):
        - Light gray background (#F6F8FA) with subtle border — readable when printed
        - Thick left border in accent color
        - Pygments tokenization with dark-on-light colors (GitHub Light inspired)
        - Consolas monospace font
        - Unmistakably different from body text without clashing
        """
        if not lines:
            return

        code_text = "\n".join(lines)

        # ── Pygments syntax highlighting ─────────────────────────────────────
        try:
            from pygments.lexers import get_lexer_by_name, guess_lexer, TextLexer
            from pygments.token import Token
            try:
                lexer = get_lexer_by_name(language, stripall=False)
            except Exception:
                try:
                    lexer = guess_lexer(code_text)
                except Exception:
                    lexer = TextLexer()
            tokens = list(lexer.get_tokens(code_text))
        except Exception:
            tokens = [(None, code_text)]

        # Token → color mapping (GitHub Light inspired — dark on light background)
        TOKEN_COLORS = {
            Token.Keyword:            "D73A49",  # red
            Token.Keyword.Namespace:  "D73A49",  # red
            Token.Keyword.Type:       "005CC5",  # blue
            Token.Name.Function:      "6F42C1",  # purple
            Token.Name.Class:         "6F42C1",  # purple
            Token.Name.Decorator:     "6F42C1",  # purple
            Token.Name.Builtin:       "E36209",  # orange
            Token.String:             "032F62",  # dark blue
            Token.Literal.String:     "032F62",  # dark blue
            Token.Number:             "005CC5",  # blue
            Token.Literal.Number:     "005CC5",  # blue
            Token.Comment:            "6A737D",  # muted gray
            Token.Operator:           "24292E",  # near-black
            Token.Punctuation:        "24292E",  # near-black
            Token.Name:               "24292E",  # near-black
            Token.Text:               "24292E",  # near-black (default)
        }

        def _get_token_color(ttype):
            while ttype:
                if ttype in TOKEN_COLORS:
                    return TOKEN_COLORS[ttype]
                ttype = ttype.parent
            return "24292E"  # default near-black

        # ── Create 1×1 table ─────────────────────────────────────────────────
        table = self._doc.add_table(rows=1, cols=1)
        table.style = "Table Grid"

        tbl = table._tbl
        tblPr = tbl.tblPr if tbl.tblPr is not None else parse_xml(f'<w:tblPr {nsdecls("w")}/>')
        if tbl.tblPr is None:
            tbl.insert(0, tblPr)

        tblW = parse_xml(f'<w:tblW {nsdecls("w")} w:w="0" w:type="auto"/>')
        tblPr.append(tblW)

        tblInd = parse_xml(f'<w:tblInd {nsdecls("w")} w:w="120" w:type="dxa"/>')
        tblPr.append(tblInd)

        # Borders: thick accent left, light gray on other sides
        accent_hex = self._colors.primary.lstrip("#") if self._colors.primary else "2B579A"
        tbl_borders = parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            f'  <w:top    w:val="single" w:sz="4"  w:space="0" w:color="D0D7DE"/>'
            f'  <w:left   w:val="single" w:sz="24" w:space="0" w:color="{accent_hex}"/>'
            f'  <w:bottom w:val="single" w:sz="4"  w:space="0" w:color="D0D7DE"/>'
            f'  <w:right  w:val="single" w:sz="4"  w:space="0" w:color="D0D7DE"/>'
            f'  <w:insideH w:val="none"/>'
            f'  <w:insideV w:val="none"/>'
            f'</w:tblBorders>'
        )
        tblPr.append(tbl_borders)

        # ── Cell: light gray background (GitHub #F6F8FA) ──────────────────────
        cell = table.cell(0, 0)
        tcPr = cell._tc.get_or_add_tcPr()

        cell_shd = parse_xml(
            f'<w:shd {nsdecls("w")} w:fill="F6F8FA" w:val="clear" w:color="auto"/>'
        )
        tcPr.append(cell_shd)

        cell_mar = parse_xml(
            f'<w:tcMar {nsdecls("w")}>'
            f'  <w:top    w:w="120" w:type="dxa"/>'
            f'  <w:left   w:w="200" w:type="dxa"/>'
            f'  <w:bottom w:w="120" w:type="dxa"/>'
            f'  <w:right  w:w="200" w:type="dxa"/>'
            f'</w:tcMar>'
        )
        tcPr.append(cell_mar)

        # ── Write syntax-highlighted tokens ───────────────────────────────────
        cell_paragraphs = cell.paragraphs
        current_para = cell_paragraphs[0] if cell_paragraphs else None

        if current_para is not None:
            current_para.paragraph_format.space_before = Pt(0)
            current_para.paragraph_format.space_after = Pt(0)
            current_para.paragraph_format.line_spacing = Pt(15)

        for ttype, value in tokens:
            if not value:
                continue
            parts = value.split("\n")
            color_hex = _get_token_color(ttype)

            for i, part in enumerate(parts):
                if i > 0:
                    current_para = cell.add_paragraph()
                    current_para.paragraph_format.space_before = Pt(0)
                    current_para.paragraph_format.space_after = Pt(0)
                    current_para.paragraph_format.line_spacing = Pt(15)
                if part:
                    run = current_para.add_run(part)
                    run.font.name = self._typo.code_font
                    run.font.size = Pt(self._typo.code_size)
                    run.font.color.rgb = RGBColor(
                        int(color_hex[0:2], 16),
                        int(color_hex[2:4], 16),
                        int(color_hex[4:6], 16),
                    )

        # ── Spacing after block ───────────────────────────────────────────────
        after = self._doc.add_paragraph()
        after.paragraph_format.space_before = Pt(6)
        after.paragraph_format.space_after = Pt(2)

    def _add_code_line(self, text: str) -> None:
        """Single monospace code line (legacy, used for inline detection)."""
        self._add_code_block([text])

    def _add_markdown_table(self, table_lines: list) -> None:
        """
        Parse markdown table syntax and render as a proper Word table.

        Input format:
            | Header1 | Header2 | Header3 |
            |---------|---------|---------|
            | cell1   | cell2   | cell3   |

        Renders with:
        - Colored header row (accent background, white text)
        - Alternating row shading
        - Proper borders
        """
        if len(table_lines) < 2:
            return

        # Parse cells from each row
        rows_data: list = []
        for line in table_lines:
            cells = [c.strip() for c in line.strip("|").split("|")]
            # Skip separator rows (|---|---|---|)
            if cells and all(set(c.strip()) <= set("-: ") for c in cells):
                continue
            if cells:
                rows_data.append(cells)

        if len(rows_data) < 1:
            return

        # Determine column count from header
        num_cols = len(rows_data[0])
        num_rows = len(rows_data)

        # Create Word table
        table = self._doc.add_table(rows=num_rows, cols=num_cols)
        table.style = "Table Grid"

        # Style the table
        accent_hex = self._colors.primary.lstrip("#") if self._colors.primary else "2B579A"

        for row_idx, row_data in enumerate(rows_data):
            row = table.rows[row_idx]
            for col_idx, cell_text in enumerate(row_data[:num_cols]):
                cell = row.cells[col_idx]
                cell.text = ""  # Clear default paragraph
                p = cell.paragraphs[0]
                run = p.add_run(cell_text.strip())
                run.font.size = Pt(self._typo.body_size - 1)
                run.font.name = self._typo.body_font

                if row_idx == 0:
                    # Header row: bold white text on accent background
                    run.font.bold = True
                    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                    tc = cell._tc
                    tcPr = tc.get_or_add_tcPr()
                    shd = parse_xml(
                        f'<w:shd {nsdecls("w")} w:fill="{accent_hex}" w:val="clear" w:color="auto"/>'
                    )
                    tcPr.append(shd)
                elif row_idx % 2 == 0:
                    # Alternating row: light gray background
                    tc = cell._tc
                    tcPr = tc.get_or_add_tcPr()
                    shd = parse_xml(
                        f'<w:shd {nsdecls("w")} w:fill="F9FAFB" w:val="clear" w:color="auto"/>'
                    )
                    tcPr.append(shd)

        # Add small space after table
        after = self._doc.add_paragraph()
        after.paragraph_format.space_before = Pt(6)
        after.paragraph_format.space_after = Pt(0)

    def _add_structured_table(self, tbl) -> None:
        """
        Render a SectionTable model object as a proper Word table.

        Features:
        - Optional caption above the table
        - Colored header row (accent background, white bold text)
        - Alternating row shading for readability
        - Auto-sized columns
        """
        headers = tbl.headers if hasattr(tbl, "headers") else tbl.get("headers", [])
        rows = tbl.rows if hasattr(tbl, "rows") else tbl.get("rows", [])
        caption = tbl.caption if hasattr(tbl, "caption") else tbl.get("caption", "")

        if not headers:
            return

        num_cols = len(headers)
        num_rows = len(rows) + 1  # +1 for header

        # Optional caption
        if caption:
            cap_p = self._doc.add_paragraph()
            cap_p.paragraph_format.space_before = Pt(6)
            cap_p.paragraph_format.space_after = Pt(3)
            cap_run = cap_p.add_run(caption)
            cap_run.font.bold = True
            cap_run.font.size = Pt(self._typo.body_size)
            cap_run.font.color.rgb = _hex_to_rgb(self._colors.primary)

        # Create table
        table = self._doc.add_table(rows=num_rows, cols=num_cols)
        table.style = "Table Grid"

        accent_hex = self._colors.primary.lstrip("#") if self._colors.primary else "2B579A"

        # Header row
        for col_idx, header_text in enumerate(headers):
            cell = table.rows[0].cells[col_idx]
            cell.text = ""
            p = cell.paragraphs[0]
            run = p.add_run(str(header_text))
            run.font.bold = True
            run.font.size = Pt(self._typo.body_size - 1)
            run.font.name = self._typo.body_font
            run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            tc = cell._tc
            tcPr = tc.get_or_add_tcPr()
            shd = parse_xml(
                f'<w:shd {nsdecls("w")} w:fill="{accent_hex}" w:val="clear" w:color="auto"/>'
            )
            tcPr.append(shd)

        # Data rows
        for row_idx, row_data in enumerate(rows):
            row_obj = table.rows[row_idx + 1]
            for col_idx in range(num_cols):
                cell = row_obj.cells[col_idx]
                cell_text = str(row_data[col_idx]) if col_idx < len(row_data) else ""
                cell.text = ""
                p = cell.paragraphs[0]
                run = p.add_run(cell_text)
                run.font.size = Pt(self._typo.body_size - 1)
                run.font.name = self._typo.body_font

                # Alternating row shading
                if row_idx % 2 == 1:
                    tc = cell._tc
                    tcPr = tc.get_or_add_tcPr()
                    shd = parse_xml(
                        f'<w:shd {nsdecls("w")} w:fill="F9FAFB" w:val="clear" w:color="auto"/>'
                    )
                    tcPr.append(shd)

        # Space after table
        after = self._doc.add_paragraph()
        after.paragraph_format.space_before = Pt(6)
        after.paragraph_format.space_after = Pt(0)

    def _add_paragraph(self, text: str, extra_space: bool = False) -> None:
        """Regular justified paragraph."""
        p = self._doc.add_paragraph()
        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_before = Pt(3 if extra_space else 0)
        p.paragraph_format.space_after = Pt(self._spacing.body_after)
        self._add_rich_runs(p, text)

    # ── Rich text parsing ─────────────────────────────────────────────────────

    def _add_rich_runs(self, paragraph, text: str) -> None:
        """Parse ***bold-italic***, **bold**, *italic*, and `code` into styled runs.

        Also strips stray asterisks (e.g. '****' from empty bold markers).
        """
        # Strip empty bold markers (no content between): **** or ** **
        text = re.sub(r'\*{4,}', '', text)
        text = re.sub(r'\*\*\s+\*\*', '', text)

        # Pattern: ***bold-italic*** | **bold** | *italic* | `code`
        # Allow non-asterisk content including punctuation immediately after closing markers
        pattern = re.compile(
            r'(\*\*\*[^*]+\*\*\*'   # ***bold-italic***
            r'|\*\*[^*]+\*\*'        # **bold**
            r'|\*[^*]+\*'            # *italic*
            r'|`[^`]+`)'             # `code`
        )
        parts = pattern.split(text)

        for part in parts:
            if not part:
                continue
            if part.startswith("***") and part.endswith("***") and len(part) > 6:
                run = paragraph.add_run(part[3:-3])
                run.font.bold = True
                run.font.italic = True
            elif part.startswith("**") and part.endswith("**") and len(part) > 4:
                run = paragraph.add_run(part[2:-2])
                run.font.bold = True
            elif part.startswith("*") and part.endswith("*") and len(part) > 2:
                run = paragraph.add_run(part[1:-1])
                run.font.italic = True
            elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                run = paragraph.add_run(part[1:-1])
                run.font.name = self._typo.code_font
                run.font.size = Pt(self._typo.code_size)
                run.font.color.rgb = _hex_to_rgb(self._colors.muted)
            else:
                # Remove orphan asterisk sequences (unpaired ** or *)
                clean = re.sub(r'\*{2,}', '', part)
                clean = clean.strip()
                if clean:
                    paragraph.add_run(clean)

    # ── Parsing helpers ───────────────────────────────────────────────────────

    def _is_numbered_item(self, text: str) -> bool:
        """Check '1. text' pattern."""
        if len(text) < 3:
            return False
        for i in range(min(3, len(text))):
            if text[i] == ".":
                return i > 0 and text[:i].isdigit() and i + 1 < len(text) and text[i + 1] == " "
        return False

    def _extract_numbered_text(self, text: str) -> str:
        """Get text after '1. '."""
        dot_pos = text.index(".")
        return text[dot_pos + 2:]

    def _try_key_value(self, text: str) -> Optional[tuple]:
        """Parse 'Key: Value'. Returns (key, value) or None."""
        if ":" not in text or text.startswith("http"):
            return None
        colon_pos = text.index(":")
        if not (2 < colon_pos < 30):
            return None
        key = text[:colon_pos]
        value = text[colon_pos + 1:].strip()
        if not key or not value:
            return None
        if not key[0].isupper():
            return None
        if key.count(" ") > 3:
            return None
        # Avoid matching sentences as key-value
        if key.count(" ") > 1 and any(w[0].islower() for w in key.split()[1:] if w):
            return None
        return (key, value)

    # ── Border helper ─────────────────────────────────────────────────────────

    def _set_paragraph_border(self, paragraph, position: str, color: RGBColor, size: int = 4) -> None:
        """Set a colored border on a paragraph."""
        try:
            color_hex = f"{color[0]:02X}{color[1]:02X}{color[2]:02X}"
            pPr = paragraph._element.get_or_add_pPr()
            pBdr = parse_xml(
                f'<w:pBdr {nsdecls("w")}>'
                f'  <w:{position} w:val="single" w:sz="{size}" w:space="1" '
                f'   w:color="{color_hex}"/>'
                f'</w:pBdr>'
            )
            pPr.append(pBdr)
        except Exception:
            pass
