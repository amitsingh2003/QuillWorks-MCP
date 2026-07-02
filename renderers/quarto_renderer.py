"""
renderers/quarto_renderer.py – Cross-platform .docx / .pptx via Quarto.

Quarto (https://quarto.org) is an open-source scientific publishing
system built on Pandoc. It compiles Markdown into native Office files
(.docx, .pptx) on Windows / macOS / Linux WITHOUT needing Microsoft
Office or COM. We use it as a "lite" fallback renderer for hosts that
can't (or don't want to) drive COM automation.

Pipeline:
    DocumentSpec / PresentationSpec  ──►  Markdown + YAML front matter
                                     ──►  `quarto render`
                                     ──►  .docx / .pptx

If the `quarto` binary is missing we raise a clear error pointing the
user to https://quarto.org/docs/get-started/.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable, Optional

from models.document_models import DocumentSection, DocumentSpec
from models.presentation_models import PresentationSpec, SlideContent

logger = logging.getLogger(__name__)


# ── Public API ────────────────────────────────────────────────────────────────

_INSTALL_HINT = (
    "Neither Quarto nor Pandoc is available. Install Quarto "
    "(https://quarto.org/docs/get-started/) or `pip install pypandoc-binary` "
    "(bundled Pandoc, cross-platform)."
)


def quarto_available() -> bool:
    """Renderable via the Quarto CLI, or via the bundled Pandoc fallback."""
    if shutil.which("quarto") is not None:
        return True
    try:
        import pypandoc  # noqa: F401
        return True
    except ImportError:
        return False


def render_spec_to_docx(spec: DocumentSpec, output_docx: Path) -> Path:
    """Render a DocumentSpec to .docx via Quarto/Pandoc. Cross-platform."""
    if not quarto_available():
        raise RuntimeError(_INSTALL_HINT)
    return _render_via_quarto(
        markup=_spec_to_quarto_md(spec, fmt="docx"),
        output_path=output_docx,
        fmt="docx",
    )


def render_presentation_to_pptx(spec: PresentationSpec, output_pptx: Path) -> Path:
    """Render a PresentationSpec to .pptx via Quarto/Pandoc. Cross-platform."""
    if not quarto_available():
        raise RuntimeError(_INSTALL_HINT)
    return _render_via_quarto(
        markup=_presentation_to_quarto_md(spec),
        output_path=output_pptx,
        fmt="pptx",
    )


# ── Renderer plumbing ─────────────────────────────────────────────────────────

def _render_via_quarto(markup: str, output_path: Path, fmt: str) -> Path:
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # No Quarto CLI → fall back to Pandoc directly (Quarto is built on Pandoc;
    # for a spec→.docx/.pptx "lite" render the markdown converts cleanly).
    if shutil.which("quarto") is None:
        return _render_via_pandoc(markup, output_path, fmt)

    with tempfile.TemporaryDirectory(prefix="msmcp_quarto_") as tmpdir:
        qmd_path = Path(tmpdir) / "doc.qmd"
        qmd_path.write_text(markup, encoding="utf-8")
        cmd = [
            "quarto", "render", str(qmd_path),
            "--to", fmt,
            "--output", output_path.name,
            "--output-dir", str(output_path.parent),
        ]
        logger.info("quarto render %s → %s", qmd_path.name, output_path.name)
        try:
            res = subprocess.run(
                cmd, capture_output=True, text=True, timeout=120, check=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("Quarto render timed out after 120s")

    if res.returncode != 0 or not output_path.exists():
        tail = (res.stderr or res.stdout or "").strip().splitlines()[-15:]
        raise RuntimeError("Quarto render failed: " + " | ".join(tail))
    return output_path


def _render_via_pandoc(markup: str, output_path: Path, fmt: str) -> Path:
    """Quarto-free fallback: convert the markdown to .docx/.pptx via Pandoc."""
    try:
        import pypandoc
    except ImportError as e:
        raise RuntimeError(_INSTALL_HINT) from e

    with tempfile.TemporaryDirectory(prefix="msmcp_pandoc_") as tmpdir:
        md_path = Path(tmpdir) / "doc.md"
        md_path.write_text(markup, encoding="utf-8")
        logger.info("pandoc render (quarto fallback) → %s", output_path.name)
        extra = ["--standalone"]
        if fmt == "pptx":
            # Pandoc makes a new slide at each top slide-level header.
            extra += ["--slide-level=2"]
        try:
            pypandoc.convert_file(
                str(md_path), to=fmt, format="markdown",
                outputfile=str(output_path), extra_args=extra,
            )
        except Exception as e:
            raise RuntimeError(f"Pandoc render failed: {e}") from e

    if not output_path.exists():
        raise RuntimeError("Pandoc produced no output file")
    return output_path


# ── Markdown emitters ─────────────────────────────────────────────────────────

_MD_SPECIALS = re.compile(r"([\\`*_{}\[\]()#+\-.!|])")


def _md_escape(text: Optional[str]) -> str:
    if not text:
        return ""
    return _MD_SPECIALS.sub(r"\\\1", text)


def _yaml_str(value: Any) -> str:
    """Quote a value for YAML front matter."""
    if value is None:
        return "\"\""
    s = str(value).replace("\"", "\\\"")
    return f"\"{s}\""


def _bullet_or_para(content: str) -> Iterable[str]:
    """Yield Markdown lines from raw content. Preserves '- ' bullets."""
    for raw in (content or "").splitlines():
        line = raw.rstrip()
        if not line:
            yield ""
            continue
        stripped = line.lstrip()
        if stripped.startswith(("- ", "* ")):
            yield "- " + stripped[2:]
        else:
            yield line


def _section_to_md(sec: DocumentSection, depth: int = 1) -> str:
    parts: list[str] = []
    level = min(max(sec.level or depth, 1), 6)
    parts.append(f"{'#' * level} {sec.heading}")
    parts.append("")
    for ln in _bullet_or_para(sec.content):
        parts.append(ln)
    parts.append("")
    for sub in sec.subsections or []:
        parts.append(_section_to_md(sub, depth=depth + 1))
    return "\n".join(parts)


def _spec_to_quarto_md(spec: DocumentSpec, fmt: str = "docx") -> str:
    """Build the .qmd source for a DocumentSpec."""
    style = spec.style
    yaml_lines = [
        "---",
        f"title: {_yaml_str(spec.title)}",
    ]
    if spec.subtitle:
        yaml_lines.append(f"subtitle: {_yaml_str(spec.subtitle)}")
    if spec.author:
        yaml_lines.append(f"author: {_yaml_str(spec.author)}")
    if spec.date:
        yaml_lines.append(f"date: {_yaml_str(spec.date)}")
    yaml_lines += [
        "format:",
        f"  {fmt}:",
        f"    toc: {'true' if spec.include_toc else 'false'}",
        "    number-sections: true",
        f"    fontfamily: {_yaml_str(style.body_font or 'Calibri')}",
        "---",
        "",
    ]

    body: list[str] = []
    # Status / confidentiality badge
    body.append(
        f"> **{spec.status.upper()}** · {spec.confidentiality} · {spec.doc_type}"
    )
    body.append("")

    if spec.executive_summary:
        body.append("# Executive Summary")
        body.append("")
        for ln in _bullet_or_para(spec.executive_summary):
            body.append(ln)
        body.append("")

    for sec in spec.sections or []:
        body.append(_section_to_md(sec))
        body.append("")

    return "\n".join(yaml_lines) + "\n".join(body)


def _slide_to_md(slide: SlideContent) -> str:
    """Convert a single slide to Quarto/RevealJS-style Markdown."""
    parts: list[str] = []
    parts.append(f"## {slide.title}" if slide.title else "## ")
    parts.append("")
    body = getattr(slide, "body", "") or getattr(slide, "content", "")
    bullets = getattr(slide, "bullets", None) or []
    if bullets:
        for b in bullets:
            parts.append(f"- {b}")
        parts.append("")
    elif body:
        for ln in _bullet_or_para(body):
            parts.append(ln)
        parts.append("")
    notes = getattr(slide, "speaker_notes", "") or getattr(slide, "notes", "")
    if notes:
        parts.append("::: {.notes}")
        parts.append(notes)
        parts.append(":::")
        parts.append("")
    return "\n".join(parts)


def _presentation_to_quarto_md(spec: PresentationSpec) -> str:
    """Build the .qmd source for a PresentationSpec."""
    yaml_lines = [
        "---",
        f"title: {_yaml_str(spec.title)}",
    ]
    if getattr(spec, "subtitle", ""):
        yaml_lines.append(f"subtitle: {_yaml_str(spec.subtitle)}")
    if getattr(spec, "author", ""):
        yaml_lines.append(f"author: {_yaml_str(spec.author)}")
    yaml_lines += [
        "format:",
        "  pptx:",
        "    slide-level: 2",
        "---",
        "",
    ]

    body: list[str] = []
    status = getattr(spec, "status", "Draft")
    conf = getattr(spec, "confidentiality", "Internal Use Only")
    body.append(f"> **{status.upper()}** · {conf}")
    body.append("")

    slides = getattr(spec, "slides", None) or []
    for slide in slides:
        body.append(_slide_to_md(slide))
        body.append("")

    return "\n".join(yaml_lines) + "\n".join(body)
