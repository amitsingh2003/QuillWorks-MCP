"""
tools/ppt_tools.py – PowerPoint creation and preview tools.

Provides the same approval workflow as Word tools:
  - create_ppt_document    → direct render to Downloads
  - preview_ppt_document   → render to temp for review
  - scan_and_preview_ppt   → scan workspace + auto-build spec + preview

Integrations:
  - RAG engine: retrieves relevant content chunks for slide building
  - Code Intel: AST-extracted structure for architecture slides
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from config import settings
from core.hooks import get_hook_registry
from core.progress import emit, fail_job, finish_job, new_job
from models.presentation_models import (
    ComparisonColumn,
    IconItem,
    MetricItem,
    PresentationSpec,
    ProcessStep,
    SlideContent,
    TableData,
    TimelineEntry,
)
# PptRenderer imported lazily in _get_ppt_renderer() to defer win32com load
from tools.workspace_tools import scan_workspace_impl

from core.constants import PREVIEW_DIR as _PREVIEW_DIR, SOURCE_EXTS as _SOURCE_EXTS, CONFIG_EXTS as _CONFIG_EXTS, DOC_EXTS as _DOC_EXTS
from core.constants import derive_secondary as _derive_secondary, derive_tertiary as _derive_tertiary

logger = logging.getLogger(__name__)


def _get_ppt_renderer():
    """Import python-pptx based renderer (no COM dependency)."""
    from renderers.ppt_renderer_pptx import PptxRenderer
    return PptxRenderer()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _spec_to_preview_summary(spec: PresentationSpec, file_path: Path) -> dict[str, Any]:
    """Build a human-readable preview summary dict."""
    return {
        "preview_ready": True,
        "temp_path": str(file_path),
        "file_size_kb": round(file_path.stat().st_size / 1024, 1),
        "file_type": "pptx",
        "document": {
            "title": spec.title,
            "subtitle": spec.subtitle,
            "author": spec.author,
            "date": spec.date,
            "doc_type": spec.doc_type,
            "status": spec.status,
            "confidentiality": spec.confidentiality,
            "total_slides": len(spec.slides),
            "slides": [
                {"title": s.title, "layout": s.layout}
                for s in spec.slides
            ],
        },
        "style": {
            "accent_color": spec.style.accent_color,
            "title_font": spec.style.title_font,
            "body_font": spec.style.body_font,
            "title_size_pt": spec.style.title_size,
            "body_size_pt": spec.style.body_size,
        },
        "instructions": (
            "Review the details above. "
            "✓ To SAVE: call approve_document(temp_path, output_filename). "
            "✗ To CHANGE: modify the spec and call preview_ppt_document again."
        ),
    }


async def _render_ppt_to_temp(spec: PresentationSpec) -> Path:
    """Render spec to a uniquely-named temp file and return its path."""
    _PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    # Pre-flight: ensure disk has enough space
    from core.sandbox import check_disk_space
    check_disk_space(_PREVIEW_DIR)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_path = _PREVIEW_DIR / f"preview_{ts}.pptx"

    renderer = _get_ppt_renderer()
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(
        None, lambda: renderer.render(spec, temp_path, None)
    )


def _log_ppt_diff(new_spec_dict: dict) -> None:
    """Log diff between previous and current PPT spec (non-fatal)."""
    try:
        if _last_ppt_spec is None:
            logger.debug("First PPT preview — no diff available")
            return
        from renderers.diff_renderer import compute_spec_diff
        diff = compute_spec_diff(_last_ppt_spec, new_spec_dict, "slides")
        if diff.is_no_change:
            logger.info("PPT re-render: no changes detected")
        else:
            logger.info("PPT re-render: %s", diff.change_summary)
    except Exception as exc:
        logger.debug("PPT diff logging failed (non-fatal): %s", exc)


def _parse_style_hints(hints: str) -> dict:
    """
    Parse a free-form style_hints string into structured overrides.

    Recognises patterns like:
      "green theme, Arial font"
      "use red, Segoe UI, executive"
      "#FF5733 accent, modern theme"
      "dark theme"
      "client audience"

    Returns a dict with optional keys:
      accent_color, theme_name, audience, font, secondary_color, tertiary_color
    """
    if not hints:
        return {}

    overrides: dict = {}
    text = hints.lower().strip()

    import re

    # Named color → hex
    _COLOR_NAMES = {
        "red": "#DC2626", "green": "#059669", "blue": "#2563EB",
        "purple": "#7C3AED", "orange": "#EA580C", "teal": "#0D9488",
        "pink": "#DB2777", "amber": "#D97706", "indigo": "#4F46E5",
        "cyan": "#06B6D4", "navy": "#1B365D", "black": "#18181B",
        "dark blue": "#1E3A5F", "dark green": "#065F46",
    }

    # Check for hex color
    hex_match = re.search(r"#([0-9a-fA-F]{6})", hints)
    if hex_match:
        overrides["accent_color"] = f"#{hex_match.group(1).upper()}"

    # Check for named colors
    for name, hex_val in _COLOR_NAMES.items():
        if name in text:
            overrides.setdefault("accent_color", hex_val)
            break

    # Theme names (map to palette keys)
    _THEME_MAP = {
        "executive": "executive",
        "corporate": "corporate",
        "modern": "modern",
        "minimal": "minimal",
        "warm": "warm",
        "client": "client",
        "dark": "executive",
    }
    for keyword, theme_key in _THEME_MAP.items():
        if keyword in text:
            overrides["theme_name"] = theme_key
            break

    # Audience
    _AUDIENCE_MAP = {
        "executive": "executive",
        "leadership": "executive",
        "c-suite": "executive",
        "client": "client",
        "developer": "development",
        "development": "development",
        "technical": "development",
        "cross-functional": "cross_functional",
        "mixed": "cross_functional",
        "auditor": "auditors",
        "compliance": "auditors",
        "onboarding": "onboarding",
        "new team": "onboarding",
    }
    for keyword, aud_key in _AUDIENCE_MAP.items():
        if keyword in text:
            overrides["audience"] = aud_key
            break

    # Font detection
    _KNOWN_FONTS = [
        "Arial", "Calibri", "Calibri Light", "Segoe UI", "Segoe UI Light",
        "Georgia", "Garamond", "Consolas", "Cascadia Code", "Verdana",
        "Tahoma", "Helvetica", "Times New Roman", "Roboto",
    ]
    for font in _KNOWN_FONTS:
        if font.lower() in text:
            overrides["font"] = font
            break

    # Creative theme gallery detection — allow callers to type any of the
    # 47+ theme names (e.g. "blueprint", "madhubani", "glassmorphism").
    try:
        from themes import get_theme

        theme = get_theme(text)
        if theme is None:
            for token in re.split(r"[,/;|]+", text):
                token = token.strip()
                if len(token) < 3:
                    continue
                theme = get_theme(token)
                if theme is not None:
                    break
        if theme is not None:
            overrides["creative_theme"] = theme.name
    except Exception:
        pass

    return overrides


def _normalize_hex_color(value: str | None, fallback: str = "#FFFFFF") -> str:
    if not value:
        return fallback
    text = str(value).strip()
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", text)
    if not match:
        return fallback
    return f"#{match.group(1).upper()}"


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    hex_color = _normalize_hex_color(hex_color)
    return tuple(int(hex_color[i : i + 2], 16) for i in (1, 3, 5))


def _relative_luminance(hex_color: str) -> float:
    def _channel(value: int) -> float:
        normalized = value / 255.0
        return normalized / 12.92 if normalized <= 0.03928 else ((normalized + 0.055) / 1.055) ** 2.4

    red, green, blue = _hex_to_rgb(hex_color)
    return 0.2126 * _channel(red) + 0.7152 * _channel(green) + 0.0722 * _channel(blue)


def _contrast_ratio(first: str, second: str) -> float:
    lighter = max(_relative_luminance(first), _relative_luminance(second))
    darker = min(_relative_luminance(first), _relative_luminance(second))
    return (lighter + 0.05) / (darker + 0.05)


def _pick_foreground_for_background(background_hex: str) -> str:
    return "#FFFFFF" if _relative_luminance(background_hex) < 0.45 else "#111827"


def _audit_ppt_contrast(spec: PresentationSpec) -> dict[str, Any]:
    """Validate that the chosen theme colors remain readable on the slide background."""

    theme_obj = None
    if getattr(spec, "creative_theme_name", ""):
        try:
            from themes import get_theme

            theme_obj = get_theme(spec.creative_theme_name)
        except Exception:
            theme_obj = None

    background_hex = _normalize_hex_color(
        getattr(theme_obj, "background_color", None) or spec.style.background_color,
        fallback="#FFFFFF",
    )

    candidate_foregrounds = []
    if theme_obj and getattr(theme_obj, "text_color", ""):
        candidate_foregrounds.append(_normalize_hex_color(theme_obj.text_color, background_hex))
    candidate_foregrounds.append(_pick_foreground_for_background(background_hex))

    foreground_hex = candidate_foregrounds[0]
    if len(candidate_foregrounds) > 1:
        foreground_hex = max(candidate_foregrounds, key=lambda color: _contrast_ratio(color, background_hex))

    title_ratio = _contrast_ratio(foreground_hex, background_hex)
    accent_hex = _normalize_hex_color(spec.style.accent_color, foreground_hex)
    accent_ratio = _contrast_ratio(accent_hex, background_hex)

    issues: list[str] = []
    if title_ratio < 3.0:
        issues.append(
            f"Title text contrast is {title_ratio:.2f}:1 against {background_hex}, below the 3.0:1 large-text threshold."
        )
    if title_ratio < 4.5:
        issues.append(
            f"Body text contrast is {title_ratio:.2f}:1 against {background_hex}, below the 4.5:1 readable-text threshold."
        )
    if accent_ratio < 3.0:
        issues.append(
            f"Accent color contrast is {accent_ratio:.2f}:1 against {background_hex}; the theme may look washed out."
        )

    return {
        "passed": not issues,
        "background_color": background_hex,
        "foreground_color": foreground_hex,
        "accent_color": accent_hex,
        "title_contrast_ratio": round(title_ratio, 2),
        "body_contrast_ratio": round(title_ratio, 2),
        "accent_contrast_ratio": round(accent_ratio, 2),
        "issues": issues,
    }


def _get_adaptive_workflow(profile) -> list:
    """Generate workflow steps adaptive to the detected project type."""
    if profile and profile.project_type == "api_server":
        return [
            ProcessStep(title="Design", description="Define API contracts and schemas"),
            ProcessStep(title="Implement", description="Build endpoints and business logic"),
            ProcessStep(title="Test", description="Unit + integration + API tests"),
            ProcessStep(title="Review", description="Code review and security audit"),
            ProcessStep(title="Deploy", description="Container build and deployment"),
        ]
    elif profile and profile.project_type == "web_app":
        return [
            ProcessStep(title="Design", description="UI/UX wireframes and component design"),
            ProcessStep(title="Develop", description="Build components and pages"),
            ProcessStep(title="Test", description="Unit, E2E, and accessibility tests"),
            ProcessStep(title="Review", description="Code review and QA"),
            ProcessStep(title="Ship", description="Build, deploy, and monitor"),
        ]
    elif profile and profile.project_type == "library":
        return [
            ProcessStep(title="Design", description="Define public API surface"),
            ProcessStep(title="Implement", description="Build core functionality"),
            ProcessStep(title="Test", description="Unit tests and property-based tests"),
            ProcessStep(title="Document", description="API docs and usage examples"),
            ProcessStep(title="Publish", description="Version, package, and release"),
        ]
    elif profile and profile.project_type == "mcp_server":
        return [
            ProcessStep(title="Define", description="Design tool schemas and capabilities"),
            ProcessStep(title="Implement", description="Build tool handlers and renderers"),
            ProcessStep(title="Validate", description="Test with MCP client integration"),
            ProcessStep(title="Polish", description="Error handling and edge cases"),
            ProcessStep(title="Deploy", description="Configure and serve"),
        ]
    elif profile and profile.project_type == "data_pipeline":
        return [
            ProcessStep(title="Ingest", description="Extract data from sources"),
            ProcessStep(title="Transform", description="Clean, validate, and enrich"),
            ProcessStep(title="Validate", description="Schema validation and quality checks"),
            ProcessStep(title="Load", description="Write to target systems"),
            ProcessStep(title="Monitor", description="Alerting and observability"),
        ]
    else:
        return [
            ProcessStep(title="Analyze", description="Understand requirements and codebase"),
            ProcessStep(title="Develop", description="Implement features and fixes"),
            ProcessStep(title="Test", description="Run test suite and validate"),
            ProcessStep(title="Review", description="Code review and quality checks"),
            ProcessStep(title="Deploy", description="Build and release"),
        ]


def _get_adaptive_roadmap(profile) -> list:
    """Generate roadmap timeline entries adaptive to project characteristics."""
    entries = []

    if profile and profile.project_type == "api_server":
        entries = [
            TimelineEntry(label="Phase 1", title="API Hardening", description="Input validation, rate limiting, error responses"),
            TimelineEntry(label="Phase 2", title="Observability", description="Structured logging, metrics, and tracing"),
            TimelineEntry(label="Phase 3", title="Performance", description="Caching, connection pooling, load testing"),
            TimelineEntry(label="Phase 4", title="Scale", description="Horizontal scaling and high availability"),
        ]
    elif profile and profile.project_type == "web_app":
        entries = [
            TimelineEntry(label="Phase 1", title="Core Features", description="Complete primary user flows"),
            TimelineEntry(label="Phase 2", title="Polish", description="Accessibility, responsive design, animations"),
            TimelineEntry(label="Phase 3", title="Performance", description="Bundle optimization, lazy loading, caching"),
            TimelineEntry(label="Phase 4", title="Launch", description="Production deployment and monitoring"),
        ]
    elif profile and profile.project_type == "mcp_server":
        entries = [
            TimelineEntry(label="Phase 1", title="Core Tools", description="Implement primary tool set"),
            TimelineEntry(label="Phase 2", title="Quality", description="Error handling, validation, edge cases"),
            TimelineEntry(label="Phase 3", title="Integration", description="Test with multiple MCP clients"),
            TimelineEntry(label="Phase 4", title="Release", description="Documentation and distribution"),
        ]
    else:
        # Adaptive based on detected gaps
        if profile and not profile.has_tests:
            entries.append(TimelineEntry(label="Phase 1", title="Test Coverage", description="Add unit and integration tests"))
        else:
            entries.append(TimelineEntry(label="Phase 1", title="Assessment", description="Review architecture and identify improvements"))

        if profile and not profile.has_ci_cd:
            entries.append(TimelineEntry(label="Phase 2", title="CI/CD Setup", description="Automated build, test, and deploy pipeline"))
        else:
            entries.append(TimelineEntry(label="Phase 2", title="Refactoring", description="Code quality improvements and tech debt"))

        entries.append(TimelineEntry(label="Phase 3", title="Optimization", description="Performance tuning and scaling"))
        entries.append(TimelineEntry(label="Phase 4", title="Release", description="Production deployment and monitoring"))

    return entries


def _extract_dependencies_content(files: list, max_bullets: int = 4) -> str:
    """
    Extract key dependency info by directly parsing requirements.txt / pyproject.toml.

    RAG code-chunk retrieval for dependencies is noisy (it matches import
    statements and __init__.py files). This parser is more reliable.

    Returns a curated bullet list like:
        - Document Generation: pywin32, python-pptx, python-docx
        - Web Framework: fastmcp, mcp
        - Data Validation: pydantic>=2.7
        - Testing: pytest, pytest-asyncio
    """
    import re

    # Find requirements.txt and pyproject.toml in file list
    req_content = ""
    pyproject_content = ""
    for f in files:
        fname = f.get("name", f.get("path", "")).lower()
        content = f.get("content", "") or ""
        if fname == "requirements.txt" and content:
            req_content = content
        elif fname == "pyproject.toml" and content:
            pyproject_content = content

    # Parse raw dependencies from both sources
    raw_deps: list[str] = []

    if req_content:
        for line in req_content.split("\n"):
            line = line.strip()
            if line and not line.startswith("#") and not line.startswith("-"):
                # Extract package name (strip version spec)
                pkg = re.split(r"[>=<!~\[;]", line)[0].strip().lower()
                if pkg:
                    raw_deps.append(pkg)

    if pyproject_content and not raw_deps:
        # Parse [project.dependencies] or [tool.poetry.dependencies]
        in_deps = False
        for line in pyproject_content.split("\n"):
            stripped = line.strip()
            if stripped in ("[project.dependencies]", "[tool.poetry.dependencies]"):
                in_deps = True
                continue
            if in_deps:
                if stripped.startswith("["):
                    in_deps = False
                    continue
                if stripped and not stripped.startswith("#"):
                    pkg = re.split(r"[>=<!~\[;\"']", stripped)[0].strip().lower()
                    if pkg and pkg != "python":
                        raw_deps.append(pkg)

    if not raw_deps:
        return ""

    # Group packages into meaningful categories for slide display
    _CAT_KEYWORDS = {
        "Document Generation": {"pywin32", "python-pptx", "python-docx", "openpyxl", "xlwt", "xlrd"},
        "Web Framework": {"fastapi", "flask", "django", "fastmcp", "mcp", "starlette", "uvicorn"},
        "Data Validation": {"pydantic", "marshmallow", "cerberus", "voluptuous"},
        "AI / Embeddings": {"openai", "anthropic", "sentence-transformers", "transformers", "torch"},
        "Database": {"sqlalchemy", "alembic", "motor", "pymongo", "redis", "psycopg2"},
        "Testing": {"pytest", "pytest-asyncio", "pytest-cov", "hypothesis", "mock"},
        "Utilities": {"httpx", "requests", "aiohttp", "click", "typer", "rich", "loguru"},
    }

    pkg_set = set(raw_deps)
    categorized: dict[str, list[str]] = {}
    uncategorized: list[str] = []

    for pkg in raw_deps:
        placed = False
        for cat_label, keywords in _CAT_KEYWORDS.items():
            if pkg in keywords or any(pkg.startswith(k) for k in keywords):
                categorized.setdefault(cat_label, []).append(pkg)
                placed = True
                break
        if not placed:
            uncategorized.append(pkg)

    bullets: list[str] = []
    for label, pkgs in categorized.items():
        if len(bullets) >= max_bullets:
            break
        bullet = f"- {label}: {', '.join(pkgs[:3])}"
        if len(pkgs) > 3:
            bullet += f" +{len(pkgs)-3} more"
        bullets.append(bullet)

    # Fill remaining with uncategorized notable packages
    if len(bullets) < max_bullets and uncategorized:
        notable = [p for p in uncategorized if len(p) > 3][:max_bullets - len(bullets)]
        if notable:
            bullets.append(f"- Other: {', '.join(notable[:4])}")

    return "\n".join(bullets)


def _curate_for_slide(content: str, max_bullets: int = 4) -> str:
    """
    Extract the most important content from a section for a single slide.

    Strategy (presentation = highlights, not documentation):
      1. If content has section headers (###), pick ONE bullet from each
         category to give breadth overview (max_bullets categories shown)
      2. If content is a flat list, take the first max_bullets items
      3. Strip markdown formatting (**, `, etc.)
      4. Keep intro prose (1 line max) as context

    This ensures each section gets ONE focused slide, not many fragments.
    """
    import re

    def _strip_md(text: str) -> str:
        """Remove markdown bold, italic, backticks."""
        text = re.sub(r'\*{1,3}([^*]+)\*{1,3}', r'\1', text)
        text = re.sub(r'`([^`]+)`', r'\1', text)
        text = re.sub(r'\*{1,3}', '', text)
        return text.strip()

    lines = [l for l in content.split("\n") if l.strip()]
    if not lines:
        return ""

    # Separate intro prose from bullets/headers
    prose_lines = []
    structured_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(("### ", "## ", "- ", "* ", "• ")):
            structured_lines.append(stripped)
        elif not structured_lines:
            prose_lines.append(stripped)

    # Keep at most 1 concise intro line (~100 chars)
    intro = ""
    for pl in prose_lines[:1]:
        clean = _strip_md(pl)
        if len(clean) > 100:
            clean = clean[:97] + "…"
        if clean:
            intro = clean

    has_headers = any(l.startswith(("### ", "## ")) for l in structured_lines)
    result_bullets: list[str] = []

    if has_headers:
        # One-representative-bullet-per-category strategy
        current_header = ""
        current_items: list[str] = []

        def flush(header: str, items: list[str]) -> None:
            if len(result_bullets) >= max_bullets:
                return
            if items:
                first = _strip_md(items[0].lstrip("-*• ").strip())
                # Keep it short: "Category: first key point"
                if header:
                    label = f"{header}: {first}"
                else:
                    label = first
                if len(label) > 85:
                    label = label[:82] + "…"
                result_bullets.append(f"- {label}")
            elif header:
                # Category with no bullets — just list the category name
                result_bullets.append(f"- {header}")

        for line in structured_lines:
            if line.startswith(("### ", "## ")):
                if current_header or current_items:
                    flush(current_header, current_items)
                current_header = _strip_md(line.lstrip("# ").strip())
                current_items = []
            elif line.startswith(("- ", "* ", "• ")):
                text = line.lstrip("-*• ").strip()
                if text and not text.startswith(("- ", "* ")):
                    current_items.append(text)
            if len(result_bullets) >= max_bullets:
                break

        if len(result_bullets) < max_bullets and (current_header or current_items):
            flush(current_header, current_items)

    else:
        # Flat list: take first max_bullets bullets, clean and truncate
        for line in structured_lines:
            if line.startswith(("- ", "* ", "• ")):
                text = _strip_md(line.lstrip("-*• ").strip())
                if text.startswith(("- ", "* ")):
                    continue  # skip sub-bullets
                if len(text) > 85:
                    text = text[:82] + "…"
                result_bullets.append(f"- {text}")
                if len(result_bullets) >= max_bullets:
                    break

    parts = []
    if intro:
        parts.append(intro)
    parts.extend(result_bullets)
    return "\n".join(parts)


# ══════════════════════════════════════════════════════════════════════════════
# PER-DOC-TYPE SLIDE TEMPLATES
#
# Each slide is built with a stable "key" (see _build_ppt_spec_from_scan).
# Templates list keys in render order. Keys not in the template are dropped.
# Special tokens:
#   "*"  → include every key not already listed (preserves source order)
# ══════════════════════════════════════════════════════════════════════════════
_PPT_DOC_TYPE_TEMPLATES: dict[str, list[str]] = {
    # Full project tour (default)
    "project overview deck": ["metrics", "overview", "tech_stack",
                              "architecture", "api_surface", "data_models",
                              "dependencies", "testing", "configuration",
                              "key_modules", "structure", "workflow",
                              "roadmap", "closing"],
    # Deep technical dive
    "technical architecture presentation": ["metrics", "overview", "tech_stack",
                                            "architecture", "api_surface",
                                            "data_models", "key_modules",
                                            "structure", "dependencies",
                                            "configuration", "closing"],
    # Leadership view: outcomes, no code
    "executive briefing": ["metrics", "overview", "tech_stack",
                           "key_modules", "roadmap", "closing"],
    # Sprint review: what's done, what's next
    "sprint / release review": ["metrics", "overview", "key_modules",
                                 "workflow", "roadmap", "closing"],
    "sprint review": ["metrics", "overview", "key_modules",
                       "workflow", "roadmap", "closing"],
    # Client demo: simple narrative
    "client demo deck": ["overview", "tech_stack", "architecture",
                          "workflow", "roadmap", "closing"],
    "client demo": ["overview", "tech_stack", "architecture",
                     "workflow", "roadmap", "closing"],
    # Training: structured learning path
    "training material": ["overview", "tech_stack", "architecture",
                           "api_surface", "key_modules", "workflow",
                           "configuration", "roadmap", "closing"],
    # HLD / LLD: design-focused
    "high-level design (hld)": ["overview", "architecture", "api_surface",
                                 "data_models", "dependencies", "closing"],
    "low-level design (lld)": ["overview", "architecture", "api_surface",
                                "data_models", "key_modules", "structure",
                                "configuration", "closing"],
}

# Audience → max bullets per RAG slide. C-suite wants short, devs want depth.
_AUDIENCE_BULLET_SCALE: dict[str, float] = {
    "c-suite / leadership": 0.5,
    "clients / external partners": 0.7,
    "development team": 1.0,
    "cross-functional / mixed team": 0.8,
    "auditors / compliance": 0.9,
    "new team members / onboarding": 1.2,  # extra context for newcomers
}


def _resolve_template(doc_type: str) -> list[str] | None:
    """Return template key list for a doc_type, or None for full default."""
    if not doc_type:
        return None
    key = doc_type.lower().strip()
    if key in _PPT_DOC_TYPE_TEMPLATES:
        return _PPT_DOC_TYPE_TEMPLATES[key]
    # Fuzzy: partial match on prefix
    for tk, tv in _PPT_DOC_TYPE_TEMPLATES.items():
        if tk.startswith(key) or key.startswith(tk):
            return tv
    return None


def _audience_bullet_scale(audience: str) -> float:
    if not audience:
        return 1.0
    return _AUDIENCE_BULLET_SCALE.get(audience.lower().strip(), 1.0)


def _build_ppt_spec_from_scan(
    workspace_data: dict,
    style_hints: str = "",
    doc_type: str = "",
    audience: str = "",
    creative_theme: str = "",
) -> tuple:
    """
    Build a rich PresentationSpec from workspace scan data.

    Uses build_enriched_content (same pipeline as Word docs) to produce
    meaningful, content-rich slides. Converts enriched sections into
    appropriate slide layouts with proper visual variety.

    Args:
        workspace_data: Result of scan_workspace.
        style_hints:    User free-text style preference string.
        doc_type:       Determines which slides are included and titles.
        audience:       Adjusts bullet density and tone.

    Returns (PresentationSpec, profile) tuple.
    """
    template_keys = _resolve_template(doc_type)
    bullet_scale = _audience_bullet_scale(audience)
    slide_keys: list[str] = []  # parallel to `slides`, populated as we build
    project_name = workspace_data.get("project_name", "Unknown Project")
    files = workspace_data.get("files", [])

    source_files = [f for f in files if f.get("extension", "").lower() in _SOURCE_EXTS]
    config_files = [f for f in files if f.get("extension", "").lower() in _CONFIG_EXTS]
    doc_files    = [f for f in files if f.get("extension", "").lower() in _DOC_EXTS]

    total = workspace_data.get("total_files", 0)
    scanned = workspace_data.get("scanned_files", 0)

    # ── Content retrieval via Hybrid Search Engine ─────────────────────────
    # The hybrid engine (vector + BM25 + graph) is the sole retrieval path.
    # It produces higher-specificity content (literal file names, symbol names,
    # call-graph traversal) which scores much better on quality gate.
    profile = None
    rag_blocks: dict = {}   # category → List[ContentBlock], sorted by relevance
    exec_summary = ""

    _SLIDE_CATEGORIES = ["architecture", "api_surface", "data_models",
                         "dependencies", "testing", "configuration"]

    workspace_path = workspace_data.get("workspace_path", ".")

    from cache.hybrid_search import get_hybrid_engine
    from cache.interactive_retrieval import (
        InteractiveContentBuilder,
        build_retrieval_plan,
    )
    from cache.smart_content import (
        detect_project_profile,
        ContentBlock,
    )

    profile = detect_project_profile(files, workspace_data)

    hybrid_engine = get_hybrid_engine(workspace_path)

    # If the index isn't ready, a background build (launched by the scan) is
    # likely already in progress. Wait a BOUNDED time for it rather than kicking
    # off our own blocking rebuild: on AV/cloud-synced disks a cold engine
    # rebuild can take several MINUTES (observed 356s), which would hang the MCP
    # client until it times out. If it doesn't become ready in time, fall back to
    # non-hybrid content — the deck still builds from the (already complete) scan.
    if not hybrid_engine.is_indexed:
        import time as _t
        _wait_s = float(getattr(settings, "hybrid_index_wait_s", 30) or 30)
        if hybrid_engine.indexing_in_progress:
            _deadline = _t.monotonic() + _wait_s
            while not hybrid_engine.is_indexed and _t.monotonic() < _deadline:
                _t.sleep(0.5)
        if not hybrid_engine.is_indexed:
            logger.warning(
                "Hybrid index not ready after %.0fs — building deck from "
                "non-hybrid scan content (cold-start degrade).", _wait_s,
            )

    if hybrid_engine.is_indexed:
        # Build retrieval plan from slide categories
        _CAT_HEADINGS = {
            "architecture": "Architecture & Components",
            "api_surface": "API Surface & Interfaces",
            "data_models": "Data Models & Schemas",
            "dependencies": "Dependencies & Requirements",
            "testing": "Testing & Quality",
            "configuration": "Configuration & Settings",
        }
        section_specs = [
            {"heading": _CAT_HEADINGS.get(cat, cat.replace("_", " ").title()), "category": cat}
            for cat in _SLIDE_CATEGORIES
        ]
        plan = build_retrieval_plan(
            workspace_path=workspace_path,
            sections=section_specs,
            workspace_data=workspace_data,
            total_budget=len(_SLIDE_CATEGORIES) * 2500,
        )
        plan.project_profile = profile

        # Execute interactive retrieval loop
        builder = InteractiveContentBuilder(workspace_path)
        hybrid_sections = builder.build_content(plan, workspace_data=workspace_data)

        # Convert to ContentBlocks for compatibility with slide builder
        for section in hybrid_sections:
            cat = section.category
            blocks = []
            for r in section.source_results:
                blocks.append(ContentBlock(
                    file_path=r.file_path,
                    file_name=r.file_name,
                    text=r.text,
                    relevance=r.score,
                    category=cat,
                    chunk_index=0,
                ))
            if blocks:
                rag_blocks[cat] = blocks

        # Extract exec summary from overview retrieval
        overview_results = hybrid_engine.search(
            "project purpose description README overview what it does",
            top_k=5,
        )
        _infra = {"smart_content.py", "rag_engine.py", "code_intel.py",
                  "graph_rag.py", "embedding_engine.py", "workspace_cache.py"}
        for r in overview_results:
            if r.file_name in _infra:
                continue
            # Extract first meaningful sentence
            text = r.text.strip()
            sentences = re.split(r'(?<=[.!?])\s+', text)
            for sent in sentences:
                sent = sent.strip()
                if len(sent) > 25 and sent[0].isupper():
                    exec_summary = sent[:250]
                    break
            if exec_summary:
                break

        stats = hybrid_engine.get_stats()
        logger.info(
            "PPT hybrid search: %d files, %d chunks indexed. "
            "Retrieved content for %d/%d slide categories.",
            stats.total_files, stats.total_chunks,
            len(rag_blocks), len(_SLIDE_CATEGORIES),
        )

    # ── Parse user style preferences ─────────────────────────────────────────
    user_overrides = _parse_style_hints(style_hints)
    if not creative_theme:
        creative_theme = user_overrides.get("creative_theme", "")

    # ── Apply professional template ──────────────────────────────────────────
    try:
        from templates.professional_themes import get_ppt_theme, apply_theme_to_ppt_style
        theme_name = user_overrides.get("theme_name", "default")
        audience = user_overrides.get("audience", "")
        theme = get_ppt_theme(theme_name, audience)
        style_dict = apply_theme_to_ppt_style(theme)
    except Exception:
        style_dict = {
            "accent_color": "#1E3A5F",
            "secondary_color": "#2E74B5",
            "tertiary_color": "#5B9BD5",
            "background_color": "#FFFFFF",
            "surface_color": "#F2F7FC",
            "title_font": "Calibri Light",
            "body_font": "Calibri",
            "title_size": 32,
            "body_size": 18,
            "subtitle_size": 22,
        }

    # Layer explicit user overrides
    if "font" in user_overrides:
        style_dict["title_font"] = user_overrides["font"]
        style_dict["body_font"] = user_overrides["font"]
    if "accent_color" in user_overrides:
        custom_accent = user_overrides["accent_color"]
        style_dict["accent_color"] = custom_accent
        style_dict["secondary_color"] = _derive_secondary(custom_accent)
        style_dict["tertiary_color"] = _derive_tertiary(custom_accent)

    slides: list[SlideContent] = []

    # ═══════════════════════════════════════════════════════════════════════════
    # SLIDE 1: Key Metrics (visual KPI cards)
    # ═══════════════════════════════════════════════════════════════════════════
    ext_counts: dict[str, int] = {}
    for f in files:
        ext = f.get("extension", "").lower()
        if ext:
            ext_counts[ext] = ext_counts.get(ext, 0) + 1

    # Count modules/packages
    module_dirs = set()
    for f in source_files:
        path = f.get("path", "")
        if "/" in path:
            module_dirs.add(path.split("/")[0])

    slides.append(SlideContent(
        title="Project at a Glance",
        layout="metrics",
        metrics=[
            MetricItem(label="Total Files", value=str(total), subtitle="in workspace"),
            MetricItem(label="Source Files", value=str(len(source_files)), subtitle="code files"),
            MetricItem(label="Modules", value=str(len(module_dirs)), subtitle="packages"),
            MetricItem(label="Configs", value=str(len(config_files)), subtitle="settings files"),
        ],
        notes="High-level project metrics.",
    ))
    slide_keys.append("metrics")

    # ═══════════════════════════════════════════════════════════════════════════
    # SLIDE 2: Executive Summary / Project Overview
    # ═══════════════════════════════════════════════════════════════════════════
    # Overview slide: use structured project profile — always reliable.
    # RAG exec_summary is used as a supplementary intro line ONLY if it's
    # clearly prose (starts with capital letter, describes the project).
    tech_parts = []
    if profile and profile.frameworks:
        tech_parts.extend(profile.frameworks[:3])
    if profile and profile.languages:
        tech_parts.extend(profile.languages[:2])
    tech_str = ", ".join(tech_parts) if tech_parts else "Python"

    proj_type = _describe_project_type(profile) if profile else "software project"
    overview_lines = [
        f"{project_name} — {proj_type}.",
        "",
        f"- Source files: {len(source_files)} ({', '.join(list(ext_counts.keys())[:4])})",
        f"- Configuration: {len(config_files)} files",
        f"- Documentation: {len(doc_files)} files",
        f"- Built with: {tech_str}",
    ]
    overview_content = "\n".join(overview_lines)

    slides.append(SlideContent(
        title="Project Overview",
        layout="title_content",
        content=overview_content,
    ))
    slide_keys.append("overview")

    # ═══════════════════════════════════════════════════════════════════════════
    # SLIDE 3: Technology Stack (icon grid)
    # ═══════════════════════════════════════════════════════════════════════════
    tech_items: list[IconItem] = []
    ext_set = set(ext_counts.keys())

    # Detect from extensions
    tech_map = [
        ({".py"}, "Python", "circle", "Core language"),
        ({".js", ".jsx"}, "JavaScript", "rounded_rect", "Frontend / scripting"),
        ({".ts", ".tsx"}, "TypeScript", "rounded_rect", "Type-safe code"),
        ({".cs"}, "C#", "hexagon", ".NET ecosystem"),
        ({".java", ".kt"}, "Java / Kotlin", "diamond", "JVM platform"),
        ({".go"}, "Go", "circle", "Systems / cloud"),
        ({".rs"}, "Rust", "hexagon", "Systems programming"),
    ]
    for exts, name, shape, desc in tech_map:
        if exts & ext_set:
            tech_items.append(IconItem(label=name, icon_shape=shape, description=desc))

    # Detect from frameworks (profile)
    if profile and profile.frameworks:
        framework_map = {
            "fastmcp": ("FastMCP", "rounded_rect", "MCP server framework"),
            "pydantic": ("Pydantic", "rounded_rect", "Data validation"),
            "python-docx": ("python-docx", "rectangle", "Word automation"),
            "python-pptx": ("python-pptx", "rectangle", "PPT automation"),
            "openpyxl": ("openpyxl", "rectangle", "Excel automation"),
            "pywin32": ("pywin32", "diamond", "COM automation"),
            "pillow": ("Pillow", "circle", "Image processing"),
            "sqlite": ("SQLite", "hexagon", "Embedded database"),
            "fastapi": ("FastAPI", "rounded_rect", "API framework"),
            "flask": ("Flask", "circle", "Web framework"),
            "django": ("Django", "hexagon", "Web framework"),
            "react": ("React", "circle", "UI library"),
            "vue": ("Vue.js", "rounded_rect", "UI framework"),
        }
        for fw in profile.frameworks:
            fw_lower = fw.lower()
            if fw_lower in framework_map:
                name, shape, desc = framework_map[fw_lower]
                if not any(t.label == name for t in tech_items):
                    tech_items.append(IconItem(label=name, icon_shape=shape, description=desc))

    if tech_items:
        slides.append(SlideContent(
            title="Technology Stack",
            layout="icon_grid",
            icon_items=tech_items[:8],
            notes="Technologies and frameworks used in this project.",
        ))
        slide_keys.append("tech_stack")

    # ═══════════════════════════════════════════════════════════════════════════
    # SLIDES FROM RAG-RANKED BLOCKS
    #
    # ARCHITECTURE: RAG (TF-IDF cosine similarity) scores each content block
    # against focused category queries. The top-scoring blocks for each
    # category become the bullets on that slide. This means:
    #
    #   • WHAT: determined by relevance score (highest-signal blocks win)
    #   • HOW MUCH: top-4 above min_relevance floor; fewer if not enough signal
    #   • WHERE: category determines slide heading and layout
    #   • SKIPPED: blocks with relevance < 0.05 never appear
    #
    # Result: 1 slide per category, populated by the RAG "mind".
    # ═══════════════════════════════════════════════════════════════════════════

    _SECTION_HEADINGS = {
        "architecture":  "Architecture & Components",
        "api_surface":   "API Surface & Interfaces",
        "data_models":   "Data Models & Schemas",
        "testing":       "Testing & Quality",
        "dependencies":  "Dependencies & Requirements",
        "configuration": "Configuration & Settings",
    }
    _SECTION_MAX_BULLETS = {
        "architecture":  max(2, int(round(4 * bullet_scale))),
        "api_surface":   max(2, int(round(4 * bullet_scale))),
        "data_models":   max(2, int(round(4 * bullet_scale))),
        "testing":       max(2, int(round(4 * bullet_scale))),
        "dependencies":  max(2, int(round(4 * bullet_scale))),
        "configuration": max(2, int(round(3 * bullet_scale))),
    }

    try:
        from cache.smart_content import build_rag_slide_content
    except Exception:
        build_rag_slide_content = None  # type: ignore

    for category, heading in _SECTION_HEADINGS.items():
        blocks = rag_blocks.get(category, [])
        if not blocks:
            continue

        max_b = _SECTION_MAX_BULLETS.get(category, 4)

        # Dependencies: parse requirements.txt / pyproject.toml directly.
        # RAG on code chunks is unreliable for structured dep declarations —
        # it matches import statements and __init__.py files instead of the
        # actual declared dependencies. Direct parsing is more accurate.
        if category == "dependencies":
            content = _extract_dependencies_content(files, max_bullets=max_b)
        elif build_rag_slide_content:
            content = build_rag_slide_content(blocks, heading, max_bullets=max_b, category=category)
        else:
            # Fallback: first max_b blocks' first line
            lines = []
            for b in blocks[:max_b]:
                first = b.text.strip().split("\n")[0][:80]
                lines.append(f"- {first}")
            content = "\n".join(lines)

        if not content or len(content.strip()) < 20:
            continue

        # Log what RAG chose and why (relevance scores visible in dev logs)
        top_scores = [f"{b.relevance:.2f}" for b in blocks[:max_b]]
        logger.debug(
            "Slide '%s': %d blocks, top relevance scores: [%s]",
            heading, len(blocks), ", ".join(top_scores),
        )

        slides.append(SlideContent(
            title=heading,
            layout="title_content",
            content=content,
            notes=(
                f"RAG-selected content for {category}. "
                f"Top block relevance: {blocks[0].relevance:.3f}. "
                f"Source files: {', '.join({b.file_name for b in blocks[:max_b]})}."
            ),
        ))
        slide_keys.append(category)

    # ═══════════════════════════════════════════════════════════════════════════
    # KEY COMPONENTS TABLE (from code intel)
    # ═══════════════════════════════════════════════════════════════════════════
    key_modules = []
    try:
        from cache.code_intel import extract_workspace_intel
        file_dicts = [
            {"path": f.get("path", ""), "name": f.get("name", ""), "content": f.get("content", "")}
            for f in files if f.get("content")
        ]
        intel = extract_workspace_intel(file_dicts)
        if intel:
            for path, structure in list(intel.items())[:12]:
                parts = []
                if structure.classes:
                    class_names = [c.name for c in structure.classes[:3] if c.name]
                    if class_names:
                        parts.append(f"Classes: {', '.join(class_names)}")
                if structure.functions:
                    fn_names = [fn.name for fn in structure.functions[:3] if fn.name and not fn.name.startswith("_")]
                    if fn_names:
                        parts.append(f"Functions: {', '.join(fn_names)}")
                if parts:
                    key_modules.append([structure.file_name, " | ".join(parts)])
    except Exception:
        pass

    if key_modules:
        slides.append(SlideContent(
            title="Key Modules & Components",
            layout="table",
            table_data=TableData(
                headers=["Module", "Key Exports"],
                rows=key_modules[:10],
            ),
        ))
        slide_keys.append("key_modules")

    # ═══════════════════════════════════════════════════════════════════════════
    # SOURCE FILES BREAKDOWN (comparison columns)
    # ═══════════════════════════════════════════════════════════════════════════
    if source_files and len(module_dirs) > 1:
        # Group by top-level directory
        by_dir: dict[str, list[str]] = {}
        for f in source_files:
            path = f.get("path", "")
            dirname = path.split("/")[0] if "/" in path else "root"
            by_dir.setdefault(dirname, []).append(f.get("name", ""))

        comp_cols = []
        for dirname, names in sorted(by_dir.items(), key=lambda x: -len(x[1]))[:4]:
            comp_cols.append(ComparisonColumn(
                heading=f"{dirname}/ ({len(names)})",
                items=names[:8],
            ))

        if comp_cols and len(comp_cols) > 1:
            slides.append(SlideContent(
                title="Project Structure",
                layout="comparison",
                comparison_columns=comp_cols,
            ))
            slide_keys.append("structure")

    # ═══════════════════════════════════════════════════════════════════════════
    # DEVELOPMENT WORKFLOW (process flow)
    # ═══════════════════════════════════════════════════════════════════════════
    workflow_steps = _get_adaptive_workflow(profile)
    slides.append(SlideContent(
        title="Development Workflow",
        layout="process_flow",
        process_steps=workflow_steps,
        notes="Lifecycle adapted to detected project characteristics.",
    ))
    slide_keys.append("workflow")

    # ═══════════════════════════════════════════════════════════════════════════
    # ROADMAP & NEXT STEPS (timeline)
    # ═══════════════════════════════════════════════════════════════════════════
    roadmap_entries = _get_adaptive_roadmap(profile)
    slides.append(SlideContent(
        title="Roadmap & Next Steps",
        layout="timeline",
        timeline_entries=roadmap_entries,
        notes="Suggested roadmap based on workspace analysis.",
    ))
    slide_keys.append("roadmap")

    # ═══════════════════════════════════════════════════════════════════════════
    # CLOSING SLIDE
    # ═══════════════════════════════════════════════════════════════════════════
    close_lines = [
        f"{total} files analyzed  \u2022  {len(source_files)} source files  \u2022  {len(module_dirs)} modules",
    ]
    if profile and profile.frameworks:
        close_lines.append(f"Built with: {', '.join(profile.frameworks[:5])}")
    slides.append(SlideContent(
        title="Thank You",
        layout="section_header",
        content="\n".join(close_lines),
    ))
    slide_keys.append("closing")

    # ── Apply per-doc_type template (filter + reorder) ───────────────────────
    if template_keys is not None:
        wanted = list(template_keys)
        # Always keep a closing slide
        if "closing" not in wanted:
            wanted.append("closing")
        # Map slide_key -> slide for selection
        by_key: dict[str, list[SlideContent]] = {}
        for k, s in zip(slide_keys, slides):
            by_key.setdefault(k, []).append(s)
        filtered: list[SlideContent] = []
        for k in wanted:
            if k == "*":
                # wildcard: include any slides not already taken, in source order
                for sk, sl in zip(slide_keys, slides):
                    if sl not in filtered and sk not in wanted:
                        filtered.append(sl)
                continue
            for s in by_key.get(k, []):
                if s not in filtered:
                    filtered.append(s)
        if filtered:
            logger.info(
                "PPT template '%s' selected %d/%d slides (keys=%s)",
                doc_type, len(filtered), len(slides), wanted,
            )
            slides = filtered

    # ── Build final spec ─────────────────────────────────────────────────────
    spec = PresentationSpec(
        title=f"{project_name} \u2014 {doc_type or 'Project Overview'}",
        subtitle="Technical Documentation & Analysis",
        author="Automated Project Analysis",
        date=datetime.now().strftime("%B %d, %Y"),
        slides=slides,
    )

    if style_dict:
        from models.presentation_models import SlideStyle
        spec.style = SlideStyle(**style_dict)

    if creative_theme and str(creative_theme).lower() != "none":
        try:
            from themes import apply_creative_theme_to_spec
            spec = apply_creative_theme_to_spec(spec, creative_theme)
        except ImportError:
            pass

    # Post-build sanity check: warn loudly if a majority of content slides have
    # no body text. This usually indicates RAG returned nothing for this
    # workspace (non-Python, empty repo, missing embedding model, etc.) and the
    # caller should be aware before rendering.
    try:
        content_slides = [
            sl for sl in spec.slides
            if sl.layout in ("title_content", "two_content", "", None)
        ]
        if content_slides:
            empty = sum(1 for sl in content_slides if not (sl.content or "").strip())
            if empty * 2 > len(content_slides):
                logger.warning(
                    "PPT spec built with %d/%d empty-content slides \u2014 "
                    "workspace likely returned no RAG data. Slides will show "
                    "placeholder text.",
                    empty, len(content_slides),
                )
    except Exception:  # pragma: no cover - diagnostic only
        pass

    return spec, profile


def _describe_project_type(profile) -> str:
    """Return a human-friendly description of the project type."""
    if not profile:
        return "software project"
    type_map = {
        "mcp_server": "Model Context Protocol (MCP) server",
        "api_server": "API server application",
        "web_app": "web application",
        "library": "library / package",
        "data_pipeline": "data processing pipeline",
        "cli_tool": "command-line tool",
    }
    return type_map.get(profile.project_type, "software project")


# ── Public implementations ────────────────────────────────────────────────────

async def create_ppt_document_impl(
    content_json: str,
    output_filename: str = "presentation.pptx",
    template_path: str = "",
) -> str:
    """
    Create a PowerPoint file from a PresentationSpec JSON string.

    Saves directly to the Downloads folder (skips approval).
    """
    import time as _time
    _t0 = _time.time()
    def _ck(label: str) -> None:
        logger.info("create_ppt_document [timing] %s: %.2fs", label, _time.time() - _t0)

    logger.info("create_ppt_document: output=%s", output_filename)

    try:
        spec = PresentationSpec.model_validate_json(content_json)
    except Exception as exc:
        logger.error("Invalid PresentationSpec JSON: %s", exc)
        return json.dumps({"success": False, "error": f"Invalid spec: {exc}"})
    _ck("spec validated")

    # Security: sanitize filename + validate spec limits
    from core.sandbox import (
        sanitize_filename, validate_spec_size, validate_spec_limits,
        validate_template_path, SecurityError,
    )
    output_filename = sanitize_filename(output_filename)
    if not output_filename.endswith(".pptx"):
        output_filename += ".pptx"

    size_err = validate_spec_size(content_json)
    if size_err:
        return json.dumps({"success": False, "error": size_err})
    limits_err = validate_spec_limits(spec.model_dump(), "ppt")
    if limits_err:
        return json.dumps({"success": False, "error": limits_err})
    _ck("sandbox checks done")

    contrast_audit = _audit_ppt_contrast(spec)
    if not contrast_audit["passed"]:
        return json.dumps(
            {
                "success": False,
                "error": "Contrast audit failed: " + " ".join(contrast_audit["issues"]),
                "contrast_audit": contrast_audit,
            }
        )
    _ck("contrast audit passed")

    output_path = settings.output_dir / output_filename
    output_path.parent.mkdir(parents=True, exist_ok=True)

    template: Path | None = None
    if template_path:
        try:
            template = validate_template_path(template_path)
        except SecurityError as sec_err:
            logger.warning("Template blocked: %s", sec_err)
            return json.dumps({"success": False, "error": str(sec_err)})

    renderer = _get_ppt_renderer()
    _ck("renderer created")
    loop = asyncio.get_running_loop()

    try:
        result_path = await loop.run_in_executor(
            None, lambda: renderer.render(spec, output_path, template)
        )
        _ck("render complete")
        return json.dumps(
            {
                "success": True,
                "output_path": str(result_path),
                "filename": output_filename,
                "contrast_audit": contrast_audit,
            },
            indent=2,
        )
    except RuntimeError as exc:
        return json.dumps({"success": False, "error": str(exc)})


# Last spec cache for diff tracking
_last_ppt_spec: dict | None = None
_ppt_spec_lock = __import__('threading').Lock()


async def preview_ppt_document_impl(content_json: str) -> str:
    """Render a PresentationSpec to a temp file for user review."""
    global _last_ppt_spec
    logger.info("preview_ppt_document: rendering to temp…")

    # Security: validate spec size before parsing
    from core.sandbox import validate_spec_size, validate_spec_limits
    size_err = validate_spec_size(content_json)
    if size_err:
        return json.dumps({"error": size_err})

    try:
        spec = PresentationSpec.model_validate_json(content_json)
    except Exception as exc:
        return json.dumps({"error": f"Invalid PresentationSpec JSON: {exc}"})

    # Security: validate structural limits
    limits_err = validate_spec_limits(spec.model_dump(), "ppt")
    if limits_err:
        return json.dumps({"error": limits_err})

    contrast_audit = _audit_ppt_contrast(spec)
    if not contrast_audit["passed"]:
        return json.dumps({"error": "Contrast audit failed: " + " ".join(contrast_audit["issues"]), "contrast_audit": contrast_audit})

    # Diff tracking (thread-safe)
    new_spec_dict = spec.model_dump()
    with _ppt_spec_lock:
        old_ppt_spec = _last_ppt_spec
    _log_ppt_diff(new_spec_dict)

    # Emit revision hook if this is a re-render
    if old_ppt_spec is not None:
        try:
            from renderers.diff_renderer import compute_spec_diff
            diff = compute_spec_diff(old_ppt_spec, new_spec_dict, "slides")
            hooks = get_hook_registry()
            await hooks.emit(
                "on_preview_revised",
                old_spec=old_ppt_spec,
                new_spec=new_spec_dict,
                diff=diff,
                doc_type="pptx",
            )
        except Exception as exc:
            logger.debug("PPT revision hook failed (non-fatal): %s", exc)

    with _ppt_spec_lock:
        _last_ppt_spec = new_spec_dict

    try:
        result_path = await _render_ppt_to_temp(spec)
    except RuntimeError as exc:
        return json.dumps({"error": str(exc)})

    summary = _spec_to_preview_summary(spec, result_path)
    summary["contrast_audit"] = contrast_audit

    # Emit lifecycle hook
    hooks = get_hook_registry()
    await hooks.emit("on_preview_created", spec=spec, temp_path=result_path, doc_type="pptx")

    logger.info("PPT Preview ready: %s  (%.1f KB)", result_path.name, summary["file_size_kb"])
    return json.dumps(summary, indent=2)


async def scan_and_preview_ppt_impl(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "Project Overview Deck",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "Auto",
    creative_theme: str = "",
) -> str:
    """Scan workspace → auto-build PresentationSpec → render preview."""
    logger.info("scan_and_preview_ppt: workspace=%s doc_type=%s", workspace_path, doc_type)

    job_id = new_job("scan_and_preview_ppt", workspace_path)
    emit(job_id, "init", "Starting PowerPoint preview…", 5)

    try:
        emit(job_id, "scan", "Scanning workspace files…", 10)
        scan_json = await scan_workspace_impl(workspace_path, _internal=True)
        workspace_data = json.loads(scan_json)
        if "error" in workspace_data:
            fail_job(job_id, workspace_data["error"])
            return json.dumps({"error": workspace_data["error"]})

        emit(job_id, "scan", f"Found {len(workspace_data.get('files', []))} files", 20)
        spec, profile = _build_ppt_spec_from_scan(
            workspace_data, style_hints,
            doc_type=doc_type, audience=audience,
            creative_theme=creative_theme,
        )

        # Apply user's selections from Step 0 questions
        project_name = workspace_data.get("project_name", "Project")
        spec.title = f"{project_name} — {doc_type}"
        if audience:
            spec.subtitle = f"For {audience}"
        if hasattr(spec, 'status'):
            spec.status = status
        if hasattr(spec, 'confidentiality'):
            spec.confidentiality = confidentiality
        if hasattr(spec, 'doc_type'):
            spec.doc_type = doc_type

        # ── Auto-generate Mermaid diagram slides from hybrid graph ─────────────
        # Collected here, inserted into the FINAL spec AFTER the quality gate
        # (the gate's retry rebuilds the spec and would otherwise discard them).
        _diagram_slides: list = []
        try:
            from cache.diagram_builder import generate_diagrams_from_hybrid
            from models.presentation_models import MermaidDiagram

            # Parse diagram preference string (same logic as Word pipeline)
            _diag_lower = (diagrams or "").lower().strip()
            if _diag_lower == "none":
                _diagram_prefs = ["none"]
            elif _diag_lower in ("all", "all of the above"):
                _diagram_prefs = ["all"]
            elif _diag_lower in ("auto", ""):
                _diagram_prefs = ["auto"]
            else:
                _diag_map = {
                    "system architecture": "architecture",
                    "architecture": "architecture",
                    "pipeline flow": "pipeline",
                    "pipeline": "pipeline",
                    "component relationships": "component",
                    "component": "component",
                    "tool flow": "tool_flow",
                }
                _diagram_prefs = []
                for part in _diag_lower.replace(";", ",").split(","):
                    part = part.strip()
                    if part in _diag_map:
                        _diagram_prefs.append(_diag_map[part])
                    elif part in ("architecture", "pipeline", "component", "tool_flow"):
                        _diagram_prefs.append(part)
                if not _diagram_prefs:
                    _diagram_prefs = ["auto"]

            # Primary path: hybrid engine (if indexed)
            gen_diagrams = generate_diagrams_from_hybrid(
                workspace_path,
                diagram_prefs=_diagram_prefs,
            )

            # Secondary path: CodeGraph (always available after scan)
            if not gen_diagrams and _diagram_prefs != ["none"]:
                try:
                    from cache.diagram_builder import generate_diagrams_from_graph
                    from cache.graph_rag import get_code_graph, rebuild_code_graph
                    _cg = get_code_graph(workspace_path)
                    # get_code_graph() returns a process-global singleton that is
                    # built only on its FIRST call. In a long-running server it can
                    # be a stale/empty instance left by an earlier operation (or the
                    # hybrid engine may simply never have indexed in-process). When
                    # it's empty, force a rebuild straight from the workspace AST so
                    # diagrams are reliable regardless of singleton state — this is
                    # what makes PPT diagrams match the Word pipeline.
                    if not _cg or _cg._graph.number_of_nodes() == 0:
                        _cg = rebuild_code_graph(workspace_path)
                    if _cg and _cg._graph.number_of_nodes() > 0:
                        gen_diagrams = generate_diagrams_from_graph(
                            _cg, diagram_prefs=_diagram_prefs
                        )
                        if gen_diagrams:
                            logger.info(
                                "PPT: %d diagram(s) from CodeGraph (rebuilt; hybrid engine not indexed)",
                                len(gen_diagrams),
                            )
                except Exception as _cg_exc:
                    logger.debug("CodeGraph diagram fallback failed: %s", _cg_exc)

            # Collect the diagram slides but DON'T insert them yet — the quality
            # gate below rebuilds the whole spec on retry via _build_ppt_spec_from_scan,
            # which would wipe any slides inserted here. We insert _diagram_slides
            # into the FINAL spec after the quality gate completes.
            if gen_diagrams:
                for gd in gen_diagrams:
                    _diagram_slides.append(SlideContent(
                        title=gd.caption or f"{gd.kind.title()} Diagram",
                        layout="diagram",
                        mermaid_diagrams=[MermaidDiagram(
                            code=gd.code,
                            caption=gd.caption,
                        )],
                    ))
                logger.info("PPT: auto-generated %d diagram slides total", len(gen_diagrams))
            elif _diagram_prefs != ["none"]:
                # Last resort: generate diagrams from scanned content
                _auto_diagrams = _auto_detect_ppt_diagrams(spec, workspace_data, profile)
                if _auto_diagrams:
                    _diagram_slides.extend(_auto_diagrams)
                    logger.info("PPT: content-based fallback generated %d diagram slides", len(_auto_diagrams))
                else:
                    logger.warning(
                        "PPT: user requested diagrams (%s) but neither hybrid graph "
                        "nor content-based fallback produced any. Deck will have no diagrams.",
                        _diagram_prefs,
                    )
        except Exception as exc:
            # Surface diagram failures — previously logged at debug, so silent.
            logger.warning("PPT diagram auto-generation FAILED: %s", exc, exc_info=True)

        emit(job_id, "build", f"Built spec: {len(spec.slides)} slides", 35)

        # ── Quality gate for PPT slide content (with retries) ─────────────────
        quality_report = None
        try:
            from cache.quality_gate import run_quality_gate, build_project_context, generate_md_preview

            emit(job_id, "quality", "Running quality gate…", 50)
            files = workspace_data.get("files", [])
            project_context = build_project_context(files, profile)

            # Convert slides to sections for quality check
            slide_sections = [
                {"heading": s.title, "content": s.content or _slide_to_text(s)}
                for s in spec.slides
            ]

            # Rebuild function for PPT retries
            def _rebuild_ppt_sections(retry_params: dict, current_sections: list[dict], **kwargs):
                """Rebuild PPT by regenerating the full spec with wider params."""
                nonlocal spec
                spec, _ = _build_ppt_spec_from_scan(
                    workspace_data, style_hints,
                    doc_type=doc_type, audience=audience,
                    creative_theme=creative_theme,
                )
                return [
                    {"heading": s.title, "content": s.content or _slide_to_text(s)}
                    for s in spec.slides
                ]

            # Run quality gate with retries (max 3)
            final_slide_sections, quality_report = run_quality_gate(
                sections=slide_sections,
                project_context=project_context,
                doc_type="ppt",
                rebuild_fn=_rebuild_ppt_sections,
            )
            logger.info("PPT quality gate: %.0f/100 (attempt %d)", quality_report.overall_score, quality_report.attempt)
            emit(job_id, "quality", f"Quality gate: {quality_report.overall_score:.0f}/100", 65)
        except Exception as exc:
            logger.debug("PPT quality gate skipped (non-fatal): %s", exc)
            emit(job_id, "quality", "Quality gate skipped (non-fatal)", 65)
            quality_report = None

        # ── Insert diagram slides into the FINAL spec ─────────────────────────
        # Done here (after the quality gate, which may have rebuilt `spec` and
        # dropped any pre-gate insertions) so the diagrams always survive into
        # the rendered deck.
        if _diagram_slides:
            insert_idx = max(0, len(spec.slides) - 1)  # before the closing slide
            for _ds in _diagram_slides:
                spec.slides.insert(insert_idx, _ds)
                insert_idx += 1
            logger.info("PPT: inserted %d diagram slide(s) into final spec", len(_diagram_slides))

        # ── HTML/CSS hero slides (Part C — magazine-grade title/section/closing) ──
        # Render full-bleed backgrounds for the high-impact slides via the offline
        # browser path. Best-effort: if Playwright is unavailable each helper returns
        # None and the original native slide is kept. All renders run off the event
        # loop (each spawns a Chromium subprocess) and in parallel to bound latency.
        try:
            import re as _re_h
            import asyncio as _aio_h
            from concurrent.futures import ThreadPoolExecutor as _TPE
            from renderers.hero_slides import (
                render_metrics_slide, render_icon_grid_slide,
                render_timeline_slide, render_process_flow_slide,
                render_comparison_slide, render_stats_highlight_slide,
            )
            from themes.themed_hero_slides import (
                render_title_hero_themed,
                render_section_hero_themed,
                render_closing_hero_themed,
                render_content_bg_themed,
            )
            from themes import get_theme

            _accent_h = getattr(spec.style, "accent_color", "#2B579A")

            def _is_divider(sl) -> bool:
                if sl.layout == "section_header":
                    return True
                if sl.layout == "big_statement":
                    c = (sl.content or "").strip().lower()
                    return not c or c == (sl.title or "").strip().lower()
                return False

            # Identify divider slides; the LAST one is treated as the closing slide.
            _divider_idxs = [i for i, sl in enumerate(spec.slides) if _is_divider(sl)]
            _closing_idx = _divider_idxs[-1] if _divider_idxs else None
            # Visual-heavy content layouts that look far better as HTML/CSS than as
            # native pptx shapes (proper card proportions, gradient icon tiles).
            _metrics_idxs = [i for i, sl in enumerate(spec.slides) if sl.layout == "metrics" and sl.metrics]
            _icon_idxs = [i for i, sl in enumerate(spec.slides) if sl.layout == "icon_grid" and sl.icon_items]
            _timeline_idxs = [i for i, sl in enumerate(spec.slides) if sl.layout == "timeline" and sl.timeline_entries]
            _process_idxs = [i for i, sl in enumerate(spec.slides) if sl.layout == "process_flow" and sl.process_steps]
            _compare_idxs = [i for i, sl in enumerate(spec.slides) if sl.layout == "comparison" and sl.comparison_columns]
            _stats_idxs = [i for i, sl in enumerate(spec.slides) if sl.layout == "stats_highlight" and sl.metrics]

            def _gen_heroes() -> dict:
                out: dict = {}
                with _TPE(max_workers=4) as ex:
                    futs = {}
                    _meta = "  •  ".join(
                        x for x in (spec.author, spec.date, spec.confidentiality) if x
                    )
                    
                    _theme_name = getattr(spec, "creative_theme_name", None)
                    theme_obj = get_theme(_theme_name) if _theme_name and str(_theme_name).lower() != "none" else None

                    futs["cover"] = ex.submit(
                        render_title_hero_themed, spec.title, spec.subtitle or doc_type,
                        theme_obj, _accent_h, _meta,
                    )
                    if theme_obj:
                        futs["content_bg"] = ex.submit(render_content_bg_themed, theme_obj)

                    _sec_n = 0
                    for i in _divider_idxs:
                        sl = spec.slides[i]
                        if i == _closing_idx:
                            chips = [c.strip() for c in _re_h.split(r"[•\n]", sl.content or "") if c.strip()][:4]
                            futs[i] = ex.submit(render_closing_hero_themed, sl.title or "Thank You", chips, theme_obj, _accent_h)
                        else:
                            _sec_n += 1
                            futs[i] = ex.submit(render_section_hero_themed, sl.title, _sec_n, theme_obj, _accent_h)
                    for i in _metrics_idxs:
                        sl = spec.slides[i]
                        futs[i] = ex.submit(
                            render_metrics_slide, sl.title,
                            [m.model_dump() for m in sl.metrics], _accent_h,
                        )
                    for i in _icon_idxs:
                        sl = spec.slides[i]
                        futs[i] = ex.submit(
                            render_icon_grid_slide, sl.title,
                            [it.model_dump() for it in sl.icon_items], _accent_h,
                        )
                    for i in _timeline_idxs:
                        sl = spec.slides[i]
                        futs[i] = ex.submit(
                            render_timeline_slide, sl.title,
                            [e.model_dump() for e in sl.timeline_entries], _accent_h,
                        )
                    for i in _process_idxs:
                        sl = spec.slides[i]
                        futs[i] = ex.submit(
                            render_process_flow_slide, sl.title,
                            [p.model_dump() for p in sl.process_steps], _accent_h,
                        )
                    for i in _compare_idxs:
                        sl = spec.slides[i]
                        futs[i] = ex.submit(
                            render_comparison_slide, sl.title,
                            [c.model_dump() for c in sl.comparison_columns], _accent_h,
                        )
                    for i in _stats_idxs:
                        sl = spec.slides[i]
                        m0 = sl.metrics[0]
                        futs[i] = ex.submit(
                            render_stats_highlight_slide, sl.title,
                            str(m0.value), m0.label, m0.subtitle, _accent_h,
                        )
                    for k, f in futs.items():
                        try:
                            out[k] = f.result()
                        except Exception:
                            out[k] = None
                return out

            emit(job_id, "render", "Rendering hero slides (HTML/CSS)…", 72)
            # Hard wall-clock cap on the whole hero phase. Each render spawns a
            # Chromium subprocess; on a flaky/AV-scanned host these can stall.
            # If the budget is blown we skip heroes entirely and keep the native
            # slides — heroes are a visual nicety, never worth hanging the tool.
            try:
                _heroes = await _aio_h.wait_for(_aio_h.to_thread(_gen_heroes), timeout=90)
            except _aio_h.TimeoutError:
                logger.warning("PPT hero generation exceeded 90s budget — skipping heroes")
                _heroes = {}

            # Apply cover and background.
            if _heroes.get("cover"):
                spec.cover_image_path = _heroes["cover"]
            if _heroes.get("content_bg"):
                spec.content_bg_image_path = _heroes["content_bg"]
            # Replace divider + metrics + icon_grid slides with full-bleed HTML
            # image slides. (Title is kept for outline/accessibility; the visual
            # is the rendered image.)
            for i in (_divider_idxs + _metrics_idxs + _icon_idxs
                      + _timeline_idxs + _process_idxs + _compare_idxs + _stats_idxs):
                png = _heroes.get(i)
                if not png:
                    continue
                old = spec.slides[i]
                spec.slides[i] = SlideContent(
                    title=old.title, layout="image", image_path=png, full_bleed=True,
                    notes=old.notes, speaker_notes=old.speaker_notes,
                )
            _n_hero = sum(1 for v in _heroes.values() if v)
            logger.info("PPT: generated %d hero slide(s)", _n_hero)
        except Exception as exc:
            logger.debug("PPT hero slides skipped (non-fatal): %s", exc)

        # ── Data-viz chart slide (Wave 2 — visual parity with the Word path) ──
        # Render a 'files per module' bar chart from the scan and add it as an
        # image slide. Best-effort: skipped silently if matplotlib is unavailable
        # or the chart can't be built. Honors the user's diagram opt-out.
        if _diagram_prefs != ["none"]:
            try:
                from cache.chart_helper import build_module_bar_chart
                _accent = getattr(spec.style, "accent_color", "#2B579A")
                _chart_path = build_module_bar_chart(workspace_data, _accent)
                if _chart_path:
                    insert_idx = max(0, len(spec.slides) - 1)  # before closing slide
                    spec.slides.insert(insert_idx, SlideContent(
                        title="Files per Module",
                        layout="image",
                        image_path=_chart_path,
                        content="Distribution of source files across top-level packages",
                        notes="Auto-generated bar chart from workspace scan.",
                    ))
                    logger.info("PPT: inserted data-viz chart slide")
            except Exception as exc:
                logger.debug("PPT chart slide skipped (non-fatal): %s", exc)

        # ── Per-slide validation ──────────────────────────────────────────────
        try:
            from cache.quality_gate import validate_ppt_slides
            slide_results = validate_ppt_slides(spec)
            failed_slides = [r for r in slide_results if not r.passed]
            if failed_slides:
                logger.warning(
                    "PPT slide validation: %d/%d slides have issues: %s",
                    len(failed_slides), len(slide_results),
                    "; ".join(f"Slide {r.slide_index+1} ({r.title}): {r.issues}" for r in failed_slides),
                )
            emit(job_id, "validate", f"Slide validation: {len(slide_results)-len(failed_slides)}/{len(slide_results)} OK", 70)
        except Exception as exc:
            logger.debug("Slide validation skipped: %s", exc)

        contrast_audit = _audit_ppt_contrast(spec)
        if not contrast_audit["passed"]:
            fail_job(job_id, "Contrast audit failed")
            return json.dumps(
                {
                    "error": "Contrast audit failed: " + " ".join(contrast_audit["issues"]),
                    "contrast_audit": contrast_audit,
                }
            )

        emit(job_id, "render", "Rendering presentation to temp file…", 75)
        try:
            result_path = await _render_ppt_to_temp(spec)
        except RuntimeError as exc:
            fail_job(job_id, str(exc))
            return json.dumps({"error": str(exc)})

        summary = _spec_to_preview_summary(spec, result_path)
        summary["spec_json"] = spec.model_dump_json()
        summary["job_id"] = job_id
        summary["contrast_audit"] = contrast_audit

        # ── Geometry aesthetic GATE (Harrington heuristics on the rendered deck) ──
        # Reads the actual shape boxes from the .pptx and scores alignment / overlap /
        # margins / balance / whitespace, combined nonlinearly. Unlike a pure log,
        # this is a gate: decks scoring below `design_score_threshold` are flagged
        # (design_passed=False) with the offending slides, surfaced in the result so
        # the caller/user is told prominently instead of it being buried in a log.
        try:
            from core.design_quality import score_pptx_aesthetics
            from config import settings as _cfg
            _threshold = getattr(_cfg, "design_score_threshold", 55)

            aesthetic = score_pptx_aesthetics(str(result_path), margin_in=0.3)
            score = aesthetic["overall"]
            worst = aesthetic.get("worst_slide") or {}
            # Slides that individually fall below the threshold (actionable list).
            flagged = [
                {"index": s["slide_index"], "score": s["score"], "issues": s["issues"]}
                for s in aesthetic.get("per_slide", [])
                if s["score"] < _threshold
            ]
            design_passed = score >= _threshold
            summary["design_score"] = score
            summary["design_passed"] = design_passed
            summary["design_threshold"] = _threshold
            summary["design_worst_slide"] = worst
            summary["design_flagged_slides"] = flagged
            if not design_passed:
                logger.warning(
                    "PPT design GATE FAILED: %.1f/100 < %d — %d slide(s) flagged "
                    "(worst: slide #%s %s). Review layout before finalizing.",
                    score, _threshold, len(flagged),
                    worst.get("index"), worst.get("issues"),
                )
            else:
                logger.info("PPT design gate passed: %.1f/100 (threshold %d)", score, _threshold)

            # Surface a design note in the user-facing summary when the gate fails.
            if not design_passed:
                _wi = worst.get("index")
                summary["design_summary"] = (
                    f"[!] Design score {score:.0f}/100 (below {_threshold}). "
                    f"{len(flagged)} slide(s) need a layout pass; worst is slide "
                    f"{_wi} ({', '.join(worst.get('issues', [])) or 'see subscores'})."
                )
                summary["instructions"] = (
                    summary["design_summary"] + "  " + summary.get("instructions", "")
                )
        except Exception as _aes_exc:
            logger.debug("PPT aesthetic scoring skipped (non-fatal): %s", _aes_exc)

        # Emit lifecycle hook
        hooks = get_hook_registry()
        await hooks.emit("on_preview_created", spec=spec, temp_path=result_path, doc_type="pptx")

        # Add quality info and .md preview path
        if quality_report:
            summary["quality_score"] = round(quality_report.overall_score, 1)
            summary["quality_passed"] = quality_report.passed
            summary["quality_summary"] = quality_report.summary

            # Generate .md preview for PPT content
            emit(job_id, "preview", "Generating markdown preview…", 88)
            try:
                md_sections = [
                    {"heading": s.title, "content": s.content or _slide_to_text(s), "level": 1}
                    for s in spec.slides
                ]
                import tempfile as _tf
                from pathlib import Path as _P
                md_dir = _P(_tf.gettempdir()) / "ms-word-mcp" / "md-previews"
                md_dir.mkdir(parents=True, exist_ok=True)
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                md_path = md_dir / f"preview_ppt_{ts}.md"
                md_content = generate_md_preview(
                    sections=md_sections,
                    title=spec.title,
                    subtitle=spec.subtitle,
                    quality_report=quality_report,
                    doc_type="ppt",
                    metadata={"status": spec.status, "doc_type": spec.doc_type},
                )
                md_path.write_text(md_content, encoding="utf-8")
                summary["md_preview_path"] = str(md_path)
            except Exception as exc:
                logger.debug("PPT .md preview generation failed (non-fatal): %s", exc)

        finish_job(job_id, f"Preview ready: {result_path.name}")
        emit(job_id, "done", "Preview ready", 100)
        logger.info("scan_and_preview_ppt ready: %s", result_path.name)
        return json.dumps(summary, indent=2)

    except Exception as _outer_exc:
        fail_job(job_id, str(_outer_exc))
        raise


def _auto_detect_ppt_diagrams(
    spec,
    workspace_data: dict,
    profile=None,
) -> list:
    """
    Content-based fallback: analyze scanned slides/workspace to generate
    relevant Mermaid diagram slides when the hybrid graph is empty.

    Looks at slide content, project structure, and profile to determine
    which diagrams would add value. Generates actual Mermaid code.

    Returns list of SlideContent objects with layout="diagram".
    """
    from models.presentation_models import SlideContent, MermaidDiagram

    # Gather all slide text for signal detection
    all_text = ""
    for slide in spec.slides:
        all_text += f" {slide.title} {slide.content or ''}"
    all_text = all_text.lower()

    files = workspace_data.get("files", [])
    project_name = workspace_data.get("project_name", "Project")

    # HLD/LLD doc types → always generate full diagram set
    _title = spec.title.lower() if spec.title else ""
    _subtitle = (spec.subtitle or "").lower()
    _all_meta = f"{_title} {_subtitle} {all_text}"
    _is_hld_lld = any(kw in _all_meta for kw in ("hld", "lld", "high-level design",
                                                   "low-level design", "high level design",
                                                   "low level design"))

    diagram_slides: list = []

    # ── Detect what's in the workspace ──────────────────────────────────────
    # Group files by directory to understand module structure
    dir_counts: dict = {}
    for f in files:
        path = f.get("path", "")
        parts = path.replace("\\", "/").split("/")
        if len(parts) > 1:
            top_dir = parts[0] if parts[0] != "." else (parts[1] if len(parts) > 1 else "root")
        else:
            top_dir = "root"
        dir_counts[top_dir] = dir_counts.get(top_dir, 0) + 1

    # Filter to meaningful directories (not hidden, not single-file)
    meaningful_dirs = [d for d, c in dir_counts.items()
                       if c >= 2 and not d.startswith(".") and d not in ("__pycache__", "node_modules", ".git")]

    # ── Architecture diagram: if 3+ modules detected ────────────────────────
    arch_signals = ("architecture", "module", "layer", "component", "service",
                    "renderer", "agent", "engine", "handler")
    arch_score = sum(1 for s in arch_signals if s in all_text)

    if len(meaningful_dirs) >= 3 or arch_score >= 3 or _is_hld_lld:
        # Build architecture flowchart from actual directory structure
        nodes = []
        for d in sorted(meaningful_dirs)[:10]:
            clean = d.replace("_", " ").title()
            nodes.append(f'    {d.upper().replace("-","_")}["{clean}"]')

        # Create connections based on common patterns
        edges = []
        dir_set = set(meaningful_dirs)
        # Common dependency patterns
        _dep_patterns = [
            ("tools", "renderers"), ("tools", "models"), ("tools", "cache"),
            ("agents", "cache"), ("agents", "models"), ("renderers", "models"),
            ("core", "renderers"), ("core", "cache"), ("server", "tools"),
            ("src", "lib"), ("api", "services"), ("services", "models"),
            ("controllers", "services"), ("routes", "controllers"),
        ]
        for src, dst in _dep_patterns:
            if src in dir_set and dst in dir_set:
                edges.append(f'    {src.upper().replace("-","_")} --> {dst.upper().replace("-","_")}')

        if nodes:
            mermaid_code = "flowchart TD\n" + "\n".join(nodes)
            if edges:
                mermaid_code += "\n" + "\n".join(edges[:8])

            diagram_slides.append(SlideContent(
                title="System Architecture",
                layout="diagram",
                mermaid_diagrams=[MermaidDiagram(
                    code=mermaid_code,
                    caption=f"{project_name} — Module Architecture",
                )],
            ))

    # ── Class/Data diagram: if classes detected ─────────────────────────────
    class_signals = ("class ", "model", "schema", "pydantic", "dataclass", "interface")
    class_score = sum(1 for s in class_signals if s in all_text)

    if class_score >= 2 or (profile and profile.has_database) or _is_hld_lld:
        # Extract class names from file content
        class_names = []
        for f in files:
            content = f.get("content", "")
            if not content:
                continue
            import re
            for match in re.finditer(r'class\s+(\w+)(?:\(([^)]*)\))?:', content):
                name = match.group(1)
                if not name.startswith("_") and name not in ("Meta", "Config"):
                    parent = match.group(2) or ""
                    class_names.append((name, parent.split(",")[0].strip() if parent else ""))
                    if len(class_names) >= 8:
                        break
            if len(class_names) >= 8:
                break

        if len(class_names) >= 2:
            lines = ["classDiagram"]
            seen = set()
            for name, parent in class_names[:8]:
                if name not in seen:
                    lines.append(f"    class {name}")
                    seen.add(name)
                if parent and parent not in ("object", "BaseModel", "ABC") and parent in seen:
                    lines.append(f"    {parent} <|-- {name}")

            diagram_slides.append(SlideContent(
                title="Data Model Overview",
                layout="diagram",
                mermaid_diagrams=[MermaidDiagram(
                    code="\n".join(lines),
                    caption="Core Data Models & Relationships",
                )],
            ))

    # ── Pipeline/Flow diagram: if workflow signals detected ──────────────────
    flow_signals = ("pipeline", "workflow", "flow", "process", "stage",
                    "scan", "build", "render", "generate", "transform")
    flow_score = sum(1 for s in flow_signals if s in all_text)

    if flow_score >= 3 or _is_hld_lld:
        # Build a generic flow from detected patterns
        flow_steps = []
        _flow_patterns = [
            ("scan", "Scan Input"),
            ("parse", "Parse"),
            ("build", "Build"),
            ("transform", "Transform"),
            ("validate", "Validate"),
            ("render", "Render"),
            ("generate", "Generate"),
            ("output", "Output"),
            ("deploy", "Deploy"),
        ]
        for keyword, label in _flow_patterns:
            if keyword in all_text:
                flow_steps.append(label)

        if len(flow_steps) >= 3:
            nodes_code = []
            edges_code = []
            for i, step in enumerate(flow_steps[:6]):
                node_id = f"S{i}"
                nodes_code.append(f'    {node_id}["{step}"]')
                if i > 0:
                    edges_code.append(f"    S{i-1} --> {node_id}")

            mermaid_code = "flowchart LR\n" + "\n".join(nodes_code) + "\n" + "\n".join(edges_code)
            diagram_slides.append(SlideContent(
                title="Processing Pipeline",
                layout="diagram",
                mermaid_diagrams=[MermaidDiagram(
                    code=mermaid_code,
                    caption=f"{project_name} — Data Flow",
                )],
            ))

    return diagram_slides


def _slide_to_text(slide: SlideContent) -> str:
    """Convert a slide's structured data to readable text for quality scoring."""
    parts = []
    if slide.content:
        parts.append(slide.content)
    if slide.metrics:
        parts.append("Metrics: " + ", ".join(f"{m.label}: {m.value}" for m in slide.metrics))
    if slide.process_steps:
        parts.append("Process: " + " → ".join(s.title for s in slide.process_steps))
    if slide.timeline_entries:
        parts.append("Timeline: " + ", ".join(f"{t.label}: {t.title}" for t in slide.timeline_entries))
    if slide.icon_items:
        parts.append("Tech: " + ", ".join(i.label for i in slide.icon_items))
    if slide.table_data:
        parts.append(f"Table: {len(slide.table_data.rows)} rows")
    if slide.comparison_columns:
        parts.append("Comparison: " + ", ".join(c.heading for c in slide.comparison_columns))
    return "\n".join(parts) if parts else slide.title
