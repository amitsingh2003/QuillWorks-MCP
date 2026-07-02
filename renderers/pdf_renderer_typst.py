"""
renderers/pdf_renderer_typst.py – Native PDF generation via Typst.

Typst (https://typst.app) is a modern Rust-based typesetting system. We
use it to render a `DocumentSpec` straight to a polished PDF — no
Microsoft Office, no LibreOffice, no COM dependency. This gives us a
cross-platform "lite" output path and a 4th supported format alongside
.docx / .pptx / .xlsx.

Pipeline:
    DocumentSpec  ──►  .typ markup  ──►  `typst compile` ──►  .pdf

If the `typst` binary is not on PATH we surface a clear error pointing
the user to the install instructions; we do NOT silently fall back to a
worse renderer.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, Optional

from models.document_models import DocumentSection, DocumentSpec

logger = logging.getLogger(__name__)


# ── Public API ────────────────────────────────────────────────────────────────

_INSTALL_HINT = (
    "Typst is not installed. `pip install typst` (bundled binary, cross-platform), "
    "or install the CLI from https://github.com/typst/typst/releases / "
    "`winget install --id Typst.Typst`."
)


def typst_available() -> bool:
    """Typst is usable either as a CLI on PATH or via the bundled Python package."""
    if shutil.which("typst") is not None:
        return True
    try:
        import typst  # noqa: F401
        return True
    except ImportError:
        return False


def _compile_typst(typ_path: Path, output_pdf: Path) -> None:
    """Compile a .typ file to PDF — prefer the CLI, fall back to the Python pkg."""
    if shutil.which("typst") is not None:
        cmd = ["typst", "compile", str(typ_path), str(output_pdf)]
        logger.info("typst compile (cli) %s → %s", typ_path.name, output_pdf.name)
        try:
            res = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60, check=False
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("Typst compile timed out after 60s")
        if res.returncode != 0 or not output_pdf.exists():
            tail = (res.stderr or res.stdout or "").strip().splitlines()[-15:]
            raise RuntimeError("Typst compile failed: " + " | ".join(tail))
        return

    # No CLI — use the pip-installed `typst` package (bundles the compiler).
    try:
        import typst
    except ImportError as e:
        raise RuntimeError(_INSTALL_HINT) from e
    logger.info("typst compile (python) %s → %s", typ_path.name, output_pdf.name)
    try:
        typst.compile(str(typ_path), output=str(output_pdf))
    except Exception as e:
        raise RuntimeError(f"Typst compile failed: {e}") from e
    if not output_pdf.exists():
        raise RuntimeError("Typst compile produced no output PDF")


def render_spec_to_pdf(spec: DocumentSpec, output_pdf: Path) -> Path:
    """
    Render a DocumentSpec to a PDF file using Typst.

    Raises:
        RuntimeError: if Typst is not installed or compilation fails.

    Returns:
        The output PDF path.
    """
    if not typst_available():
        raise RuntimeError(_INSTALL_HINT)

    output_pdf = Path(output_pdf).resolve()
    output_pdf.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="msmcp_typst_") as tmpdir:
        # Build markup *inside* the tmpdir so diagrams/figures can be written as
        # sibling asset files and referenced by relative path from the .typ.
        markup = _spec_to_typst(spec, asset_dir=Path(tmpdir))
        typ_path = Path(tmpdir) / "doc.typ"
        typ_path.write_text(markup, encoding="utf-8")
        _compile_typst(typ_path, output_pdf)
    return output_pdf


# ── Typst markup builder ──────────────────────────────────────────────────────

def _escape(text: str) -> str:
    """Escape Typst metacharacters in plain text content."""
    if text is None:
        return ""
    # Order matters: backslash first.
    out = text.replace("\\", "\\\\")
    for ch in ("#", "$", "*", "_", "`", "<", ">", "@", "=", "~"):
        out = out.replace(ch, "\\" + ch)
    return out


def _hex_to_rgb(hex_color: str) -> str:
    """Convert '#RRGGBB' to a Typst `rgb(...)` literal."""
    s = (hex_color or "#2B579A").lstrip("#")
    if len(s) != 6:
        s = "2B579A"
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        r, g, b = 0x2B, 0x57, 0x9A
    return f"rgb({r}, {g}, {b})"


def _bullet_lines(content: str) -> Iterable[str]:
    for raw in (content or "").splitlines():
        line = raw.rstrip()
        if not line:
            yield ""
            continue
        stripped = line.lstrip()
        if stripped.startswith(("- ", "* ")):
            yield "- " + _escape(stripped[2:])
        else:
            yield _escape(line)


def _write_mermaid_asset(code: str, asset_dir: Path, counter: list) -> Optional[str]:
    """Render a Mermaid diagram into asset_dir; return its relative filename.

    Prefers SVG (vector — stays sharp in the PDF); falls back to PNG, then to the
    pure-Python Pillow backend if Playwright is unavailable.
    """
    if not (code or "").strip():
        return None
    try:
        from renderers.mermaid.render_playwright import render_mermaid_assets
        assets = render_mermaid_assets(code, theme="default", background="white")
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Typst: Playwright mermaid render failed: %s", e)
        assets = None

    counter[0] += 1
    if assets and assets.get("svg"):
        name = f"diagram_{counter[0]}.svg"
        (asset_dir / name).write_text(assets["svg"], encoding="utf-8")
        return name
    if assets and assets.get("png"):
        name = f"diagram_{counter[0]}.png"
        (asset_dir / name).write_bytes(assets["png"])
        return name
    try:  # Pillow fallback
        from renderers.mermaid import parse as _mparse
        from renderers.mermaid.ir import Palette as _Palette
        from renderers.mermaid.render_image import ImageBackend as _ImageBackend
        buf = _ImageBackend(_Palette()).render(_mparse(code))
        name = f"diagram_{counter[0]}.png"
        (asset_dir / name).write_bytes(buf.getvalue())
        return name
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Typst: mermaid fallback failed: %s", e)
        return None


def _copy_figure_asset(image_path: str, asset_dir: Path, counter: list) -> Optional[str]:
    """Copy a caller-supplied image into asset_dir; return its relative filename."""
    import shutil
    src = Path(image_path or "")
    if not src.exists():
        return None
    counter[0] += 1
    name = f"figure_{counter[0]}{src.suffix.lower() or '.png'}"
    try:
        shutil.copyfile(src, asset_dir / name)
        return name
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Typst: figure copy failed: %s", e)
        return None


def _render_section(
    sec: DocumentSection,
    depth: int = 1,
    asset_dir: Optional[Path] = None,
    counter: Optional[list] = None,
) -> str:
    """Render a DocumentSection (recursive), including diagrams and figures."""
    parts: list[str] = []
    hashes = "=" * min(max(sec.level or depth, 1), 5)
    parts.append(f"{hashes} {_escape(sec.heading)}")
    parts.append("")
    body_lines = list(_bullet_lines(sec.content))
    parts.extend(body_lines)
    if body_lines:
        parts.append("")

    # Diagrams + figures as #image() (SVG renders as true vector in the PDF).
    if asset_dir is not None and counter is not None:
        for md in getattr(sec, "mermaid_diagrams", None) or []:
            rel = _write_mermaid_asset(getattr(md, "code", ""), asset_dir, counter)
            if rel:
                cap = _escape(getattr(md, "caption", "") or "")
                # width 100% + bounded height + fit:contain → scales to fit the
                # page (preserving aspect) so tall flowcharts never clip/overflow.
                img = f'image("{rel}", width: 100%, height: 16cm, fit: "contain")'
                if cap:
                    parts.append(f'#figure({img}, caption: [{cap}])')
                else:
                    parts.append(f'#align(center, {img})')
                parts.append("")
        for fig in getattr(sec, "figures", None) or []:
            rel = _copy_figure_asset(getattr(fig, "image_path", ""), asset_dir, counter)
            if rel:
                w = getattr(fig, "width_inches", 6.0) or 6.0
                cap = _escape(getattr(fig, "caption", "") or "")
                if cap:
                    parts.append(f'#figure(image("{rel}", width: {w}in), caption: [{cap}])')
                else:
                    parts.append(f'#align(center, image("{rel}", width: {w}in))')
                parts.append("")

    for sub in sec.subsections or []:
        parts.append(_render_section(sub, depth=depth + 1, asset_dir=asset_dir, counter=counter))
    return "\n".join(parts)


def _spec_to_typst(spec: DocumentSpec, asset_dir: Optional[Path] = None) -> str:
    counter = [0]  # shared figure/diagram filename counter across all sections
    style = spec.style
    accent = _hex_to_rgb(style.accent_color)
    body_color = _hex_to_rgb(style.body_text_color or "#1F2937")
    body_font = style.body_font or "Calibri"
    heading_font = style.heading_font or "Calibri Light"
    body_size = max(8, int(style.body_size or 11))
    h1_size = max(12, int(style.h1_size or 20))

    title = _escape(spec.title or "Untitled")
    subtitle = _escape(spec.subtitle or "")
    author = _escape(spec.author or "")
    date = _escape(spec.date or "")
    doc_type = _escape(spec.doc_type or "")
    status = _escape(spec.status or "Draft")
    conf = _escape(spec.confidentiality or "Internal Use Only")
    exec_summary = (spec.executive_summary or "").strip()

    lines: list[str] = []
    lines.append('// Generated by ms-office-automation-mcp / Typst renderer')
    lines.append(f'#set page(paper: "us-letter", margin: 1in)')
    lines.append(f'#set text(font: "{body_font}", size: {body_size}pt, fill: {body_color})')
    lines.append(
        f'#set heading(numbering: "1.1")'
    )
    lines.append(
        f'#show heading: it => block(text(font: "{heading_font}", '
        f'fill: {accent}, weight: "bold")[#it])'
    )
    lines.append('')

    # ── Cover page ────────────────────────────────────────────────────────────
    lines.append('#align(center)[')
    lines.append(f'  #text(size: {h1_size + 8}pt, font: "{heading_font}", '
                 f'fill: {accent}, weight: "bold")[{title}]')
    if subtitle:
        lines.append(f'  #v(0.5em)')
        lines.append(f'  #text(size: {h1_size - 6}pt)[{subtitle}]')
    lines.append('  #v(2em)')
    badge_color = "rgb(192, 57, 43)" if status.lower() == "draft" else "rgb(34, 139, 34)"
    lines.append(
        f'  #box(fill: {badge_color}, inset: 8pt, radius: 4pt)'
        f'[#text(white, weight: "bold")[{status.upper()}]]'
    )
    lines.append('  #v(0.5em)')
    lines.append(f'  #text(size: 10pt)[{conf}]')
    lines.append('  #v(3em)')
    if doc_type:
        lines.append(f'  #text(size: 12pt, style: "italic")[{doc_type}]')
    if author:
        lines.append(f'  #v(0.5em)')
        lines.append(f'  #text(size: 11pt)[{author}]')
    if date:
        lines.append(f'  #v(0.25em)')
        lines.append(f'  #text(size: 10pt)[{date}]')
    lines.append(']')
    lines.append('#pagebreak()')
    lines.append('')

    # ── Table of contents ─────────────────────────────────────────────────────
    if spec.include_toc:
        lines.append('#outline(title: [Table of Contents], depth: 3)')
        lines.append('#pagebreak()')
        lines.append('')

    # ── Executive summary ─────────────────────────────────────────────────────
    if exec_summary:
        lines.append('= Executive Summary')
        lines.append('')
        for ln in _bullet_lines(exec_summary):
            lines.append(ln)
        lines.append('')
        lines.append('#pagebreak()')
        lines.append('')

    # ── Sections ──────────────────────────────────────────────────────────────
    for sec in spec.sections or []:
        lines.append(_render_section(sec, asset_dir=asset_dir, counter=counter))
        lines.append('')

    # ── Footer with page numbers ──────────────────────────────────────────────
    footer_color = _hex_to_rgb(style.header_footer_color or "#6B7280")
    # Inject a page setup that puts a footer on every page (re-set after cover).
    footer = (
        # `context` is required (Typst 0.11+) before counter().display()/.final().
        f'#set page(footer: context align(center)[#text(size: 8pt, fill: {footer_color})'
        f'[{conf} · Page #counter(page).display() of '
        '#counter(page).final().last()]])'
    )
    # Place footer setup at the top so it applies from page 1
    lines.insert(4, footer)
    return "\n".join(lines)
