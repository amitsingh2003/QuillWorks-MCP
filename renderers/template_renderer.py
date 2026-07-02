"""
renderers/template_renderer.py – Jinja2-in-Word template rendering via docxtpl.

When a user provides a .docx template containing Jinja2 placeholders like
{{title}}, {{sections}}, {% for section in sections %}, etc., this renderer
populates the template with data from the DocumentSpec instead of building
the document from scratch.

Supported template variables:
    {{title}}                  - Document title
    {{subtitle}}               - Document subtitle
    {{author}}                 - Author name
    {{date}}                   - Document date
    {{status}}                 - Draft / Final
    {{confidentiality}}        - Sensitivity label
    {{doc_type}}               - Document type
    {{executive_summary}}      - Executive summary text
    {{sections}}               - List of section dicts (heading, content, bullet_points)
    {{toc}}                    - Boolean: include TOC marker

Loop example in template:
    {% for section in sections %}
    {{ section.heading }}
    {{ section.content }}
    {% for bullet in section.bullet_points %}
    • {{ bullet }}
    {% endfor %}
    {% endfor %}

Falls back to standard WordDocxRenderer if:
  - Template doesn't contain any Jinja2 placeholders
  - docxtpl is not installed
  - Template is a .dotx (style template, not Jinja2 template)
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, Optional

from models.document_models import DocumentSpec

logger = logging.getLogger(__name__)

# Regex to detect Jinja2 placeholders in a .docx
_JINJA2_PATTERN = re.compile(r"\{\{.*?\}\}|\{%.*?%\}")


def is_jinja2_template(template_path: Path) -> bool:
    """
    Check if a .docx file contains Jinja2 placeholders.

    Opens the docx as a zip and scans document.xml for {{ }} or {% %} markers.
    Returns False if the file is a .dotx or doesn't have Jinja2 syntax.
    """
    if not template_path.exists():
        return False

    # .dotx files are style templates, not Jinja2 templates
    if template_path.suffix.lower() == ".dotx":
        return False

    try:
        import zipfile
        with zipfile.ZipFile(str(template_path), "r") as zf:
            # Check main document body
            if "word/document.xml" in zf.namelist():
                content = zf.read("word/document.xml").decode("utf-8", errors="ignore")
                return bool(_JINJA2_PATTERN.search(content))
    except Exception as exc:
        logger.debug("Template check failed for %s: %s", template_path, exc)

    return False


def render_with_template(
    spec: DocumentSpec,
    output_path: Path,
    template_path: Path,
) -> Path:
    """
    Render a DocumentSpec into a Jinja2-templated .docx file using docxtpl.

    The template file should contain Jinja2 placeholders that will be
    populated with data from the spec.

    Args:
        spec: The document specification with all content.
        output_path: Where to save the rendered document.
        template_path: Path to the .docx template with Jinja2 placeholders.

    Returns:
        The resolved output path.

    Raises:
        ImportError: If docxtpl is not installed.
        RuntimeError: If template rendering fails.
    """
    try:
        from docxtpl import DocxTemplate
    except ImportError:
        raise ImportError(
            "docxtpl is required for Jinja2 template rendering. "
            "Install with: pip install docxtpl"
        )

    logger.info("TemplateRenderer: rendering with template %s", template_path.name)

    # Build the context dict from DocumentSpec
    context = _build_template_context(spec)

    try:
        doc = DocxTemplate(str(template_path))
        doc.render(context)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(output_path))

        result = output_path.resolve()
        logger.info(
            "TemplateRenderer: saved → %s (%d KB)",
            result, result.stat().st_size // 1024,
        )
        return result
    except Exception as exc:
        raise RuntimeError(f"Template rendering failed: {exc}") from exc


def _build_template_context(spec: DocumentSpec) -> Dict[str, Any]:
    """
    Convert a DocumentSpec into a flat context dict for Jinja2 rendering.

    Provides both individual fields and structured lists that templates
    can iterate over.
    """
    # Section dicts for template loops
    sections = []
    for section in spec.sections:
        sections.append({
            "heading": section.heading,
            "content": section.content,
            "bullet_points": section.bullet_points if section.bullet_points else [],
            "level": section.level,
            "subsections": [
                {
                    "heading": sub.heading,
                    "content": sub.content,
                    "bullet_points": sub.bullet_points if sub.bullet_points else [],
                }
                for sub in (section.subsections or [])
            ],
        })

    context: Dict[str, Any] = {
        # Core fields
        "title": spec.title,
        "subtitle": spec.subtitle or "",
        "author": spec.author or "",
        "date": spec.date or "",
        "status": spec.status or "Draft",
        "confidentiality": spec.confidentiality or "Internal Use Only",
        "doc_type": spec.doc_type or "",
        "executive_summary": spec.executive_summary or "",
        "version": spec.version or "1.0",

        # Structured data
        "sections": sections,
        "toc": spec.include_toc,

        # Style info (for conditional formatting in templates)
        "accent_color": spec.style.accent_color if spec.style else "#1B4F72",
        "heading_font": spec.style.heading_font if spec.style else "Calibri",
        "body_font": spec.style.body_font if spec.style else "Calibri",

        # Convenience
        "section_count": len(sections),
        "has_executive_summary": bool(spec.executive_summary and spec.executive_summary.strip()),
        "is_draft": spec.status == "Draft",
        "is_final": spec.status == "Final",
    }

    return context
