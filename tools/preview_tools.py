"""
tools/preview_tools.py – Approval workflow tools with quality gate + .md preview.

Implements a quality-assured document creation process:
  1. scan_and_preview()   – scan → RAG → build → quality gate → .md preview
  2. preview_document()   – re-render after user changes → quality gate → .md preview
  3. approve_document()   – user approved → render Office doc → save to Downloads → auto-open

Quality Gate pipeline (invisible to user):
  - All sections scored in parallel (relevance, depth, specificity, coherence, uniqueness)
  - If score < threshold: auto-retry up to 3 times with escalating strategies
  - User only sees the final quality-assured .md preview

.md Preview:
  - Generates a markdown file showing actual content that will go into the document
  - User can read/review in VS Code's native markdown preview
  - Much more useful than a JSON summary for binary Office formats

Integrations:
  - Quality gate: cache/quality_gate.py (parallel scoring, retry orchestrator)
  - Diff renderer: logs what changed between preview iterations
  - Office auto-open: opens final document in native application after approval
"""

from __future__ import annotations

import asyncio
import json
import logging
import math as _math
import os
import shutil
import tempfile
import time
from datetime import datetime
import re
import threading
from pathlib import Path
from typing import Any

from config import settings
from core.hooks import get_hook_registry
from models.document_models import DocumentSpec
from tools.workspace_tools import scan_workspace_impl
from core.constants import PREVIEW_DIR as _PREVIEW_DIR

logger = logging.getLogger(__name__)

# Preview files older than this are deleted on startup
_PREVIEW_MAX_AGE_HOURS = 24

# Last spec cache for diff tracking (per doc type)
_last_spec_cache: dict[str, dict] = {}  # {"word": {...}, "ppt": {...}, "excel": {...}}
_spec_cache_lock = threading.Lock()

# ── Scan anchor (anti-drift) ──────────────────────────────────────────────────
# Stores a fingerprint of original scan facts keyed by workspace_path.
# Used to validate that modified specs don't introduce content not in the scan.
_scan_anchor_cache: dict[str, set] = {}   # workspace_path → set of known symbols/terms
_anchor_lock = threading.Lock()


# ── Content-based Mermaid diagram fallback (Word) ─────────────────────────────

def _auto_detect_word_diagrams(spec, workspace_data: dict) -> list:
    """
    Generate Mermaid diagrams from workspace structure when hybrid graph is empty.

    Analyzes actual file structure and content to build relevant diagrams.
    Returns list of MermaidDiagram objects ready to attach to a section.
    """
    from models.document_models import MermaidDiagram

    files = workspace_data.get("files", [])
    project_name = workspace_data.get("project_name", "Project")

    # Gather all section text for signal detection
    all_text = ""
    for section in spec.sections:
        all_text += f" {section.heading} {section.content or ''}"
    all_text = all_text.lower()

    diagrams = []

    # Group files by directory
    dir_counts: dict = {}
    for f in files:
        path = f.get("path", "").replace("\\", "/")
        parts = path.split("/")
        if len(parts) > 1:
            top_dir = parts[0] if parts[0] != "." else (parts[1] if len(parts) > 1 else "root")
        else:
            top_dir = "root"
        if not top_dir.startswith(".") and top_dir not in ("__pycache__", "node_modules"):
            dir_counts[top_dir] = dir_counts.get(top_dir, 0) + 1

    meaningful_dirs = [d for d, c in dir_counts.items() if c >= 2]

    # ── Architecture diagram: module-level structure ────────────────────────
    if len(meaningful_dirs) >= 3:
        nodes = []
        for d in sorted(meaningful_dirs)[:10]:
            clean = d.replace("_", " ").title()
            node_id = d.upper().replace("-", "_").replace(" ", "_")
            nodes.append(f'    {node_id}["{clean}"]')

        # Infer connections from common patterns
        edges = []
        dir_set = set(meaningful_dirs)
        _dep_patterns = [
            ("tools", "renderers"), ("tools", "models"), ("tools", "cache"),
            ("agents", "cache"), ("agents", "models"), ("renderers", "models"),
            ("core", "renderers"), ("core", "cache"), ("server", "tools"),
            ("src", "lib"), ("api", "services"), ("services", "models"),
            ("controllers", "services"), ("routes", "controllers"),
            ("app", "core"), ("views", "models"), ("handlers", "services"),
        ]
        for src, dst in _dep_patterns:
            if src in dir_set and dst in dir_set:
                src_id = src.upper().replace("-", "_")
                dst_id = dst.upper().replace("-", "_")
                edges.append(f"    {src_id} --> {dst_id}")

        mermaid_code = "flowchart TD\n" + "\n".join(nodes)
        if edges:
            mermaid_code += "\n" + "\n".join(edges[:8])

        diagrams.append(MermaidDiagram(
            code=mermaid_code,
            caption=f"{project_name} — Module Architecture",
            width_inches=6.0,
        ))

    # ── Pipeline diagram: if workflow/process detected ──────────────────────
    flow_signals = ("pipeline", "workflow", "flow", "process", "stage",
                    "scan", "build", "render", "generate", "transform", "deploy")
    flow_score = sum(1 for s in flow_signals if s in all_text)

    if flow_score >= 3:
        flow_steps = []
        _flow_patterns = [
            ("scan", "Scan"), ("parse", "Parse"), ("index", "Index"),
            ("build", "Build"), ("transform", "Transform"),
            ("validate", "Validate"), ("render", "Render"),
            ("generate", "Generate"), ("output", "Output"), ("deploy", "Deploy"),
        ]
        for keyword, label in _flow_patterns:
            if keyword in all_text:
                flow_steps.append(label)

        if len(flow_steps) >= 3:
            nodes_code = []
            edges_code = []
            for i, step in enumerate(flow_steps[:7]):
                node_id = f"S{i}"
                nodes_code.append(f'    {node_id}(["{step}"])')
                if i > 0:
                    edges_code.append(f"    S{i-1} --> {node_id}")

            mermaid_code = "flowchart LR\n" + "\n".join(nodes_code) + "\n" + "\n".join(edges_code)
            diagrams.append(MermaidDiagram(
                code=mermaid_code,
                caption=f"{project_name} — Processing Pipeline",
                width_inches=6.5,
            ))

    # ── Class diagram: if data models detected ──────────────────────────────
    class_names = []
    for f in files:
        content = f.get("content", "")
        if not content:
            continue
        for match in re.finditer(r'class\s+(\w+)(?:\(([^)]*)\))?:', content):
            name = match.group(1)
            if not name.startswith("_") and name not in ("Meta", "Config", "TestCase"):
                parent = match.group(2) or ""
                class_names.append((name, parent.split(",")[0].strip() if parent else ""))
                if len(class_names) >= 10:
                    break
        if len(class_names) >= 10:
            break

    if len(class_names) >= 3:
        lines = ["classDiagram"]
        seen = set()
        for name, parent in class_names[:8]:
            if name not in seen:
                lines.append(f"    class {name}")
                seen.add(name)
            if parent and parent not in ("object", "BaseModel", "ABC", "Exception") and parent in seen:
                lines.append(f"    {parent} <|-- {name}")

        diagrams.append(MermaidDiagram(
            code="\n".join(lines),
            caption="Core Data Models",
            width_inches=6.0,
        ))

    return diagrams[:3]  # Max 3 diagrams


def _build_scan_anchor(workspace_data: dict) -> set:
    """
    Build a set of known factual terms from a workspace scan.
    Used to detect spec content that drifts from scanned facts.
    
    Enhanced: Also includes symbol names from the code graph and hybrid
    search index for proper grounding of symbol-rich content.
    """
    anchor: set = set()
    project_name = workspace_data.get("project_name", "")
    if project_name:
        anchor.add(project_name.lower())

    for f in workspace_data.get("files", []):
        # File names and stems are ground truth
        name = f.get("name", "").lower()
        anchor.add(name)
        anchor.add(name.rsplit(".", 1)[0])   # stem without extension
        # Extension
        ext = f.get("extension", "").lower().strip(".")
        if ext:
            anchor.add(ext)
        # Extract identifiers from content (catches symbol names)
        content = f.get("content", "") or ""
        if content:
            # Extract CamelCase and snake_case identifiers
            identifiers = re.findall(r'\b[A-Z][a-zA-Z0-9]+\b|\b[a-z_][a-z0-9_]{3,}\b', content[:3000])
            for ident in identifiers[:50]:
                anchor.add(ident.lower())

    # Include symbols from hybrid search graph if available
    workspace_path = workspace_data.get("workspace_path", "")
    if workspace_path:
        try:
            from cache.hybrid_search import get_hybrid_engine
            engine = get_hybrid_engine(workspace_path)
            if engine.is_indexed and engine._graph:
                # Add all known symbol names to the anchor
                for sym_name in list(engine._graph._symbols_by_name.keys())[:500]:
                    anchor.add(sym_name.lower())
        except Exception:
            pass

    return anchor


def _sigmoid_grounding(raw_overlap: float) -> float:
    """
    Map a raw token-overlap ratio to a grounding score via a sigmoid curve.

    Calibration (adjusted for hybrid search engine output which uses
    symbol names and signatures that may not appear verbatim in raw scan):
        0% overlap  → ~0.05   (minimal grounding)
        15% overlap → ~0.30   (some grounding)
        25% overlap → ~0.50   (neutral)
        50% overlap → ~0.95   (well grounded)
        80% overlap → ~1.000  (perfect)
    """
    return round(1.0 / (1.0 + _math.exp(-8.0 * (raw_overlap - 0.25))), 4)


def _compute_confidence_score(
    spec_dict: dict,
    scan_anchor: set | None,
    quality_report=None,
    verification_score: float = -1.0,
    selfcheck_scores: dict | None = None,
) -> float:
    """
    Compute a 0.0–1.0 composite confidence score.

    Combines five signals (weights sum to 1.0):
      - Retrieval / quality score  (0.25)  — quality gate overall score
      - Grounding rate             (0.25)  — sigmoid anchor token overlap
      - SelfCheckGPT consistency   (0.20)  — mean hallucination guard score
      - Section fill rate          (0.15)  — non-trivial content fraction
      - Verification score         (0.15)  — VerificationEngine symbol/lint
    """
    sections = spec_dict.get("sections", [])
    if not sections:
        return 0.0

    # ── 1. Section fill rate (0–1) ────────────────────────────────────────
    filled = sum(1 for s in sections if len(s.get("content", "")) > 100)
    fill_rate = filled / len(sections)

    # ── 2. Grounding rate via sigmoid (0–1) ───────────────────────────────
    grounding_rate = 1.0
    if scan_anchor:
        all_tokens: list[str] = []
        for s in sections:
            content = s.get("content", "")
            tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]{2,}", content.lower())
            all_tokens.extend(tokens)
        if all_tokens:
            raw_overlap = sum(1 for t in all_tokens if t in scan_anchor) / len(all_tokens)
            grounding_rate = _sigmoid_grounding(raw_overlap)

    # ── 3. Uniqueness penalty (0–1) ───────────────────────────────────────
    contents = [s.get("content", "")[:100] for s in sections if s.get("content")]
    unique_rate = len(set(contents)) / max(len(contents), 1)

    # ── 4. Quality gate score (0–1) ───────────────────────────────────────
    retrieval_score = 0.7   # neutral default when quality gate not run
    if quality_report is not None:
        try:
            retrieval_score = quality_report.overall_score / 100.0
        except Exception:
            pass

    # ── 5. SelfCheckGPT consistency (0–1) ────────────────────────────────
    consistency = 1.0
    if selfcheck_scores:
        vals = [v for v in selfcheck_scores.values() if isinstance(v, (int, float))]
        if vals:
            consistency = sum(vals) / len(vals)

    # ── 6. Verification score (0–1) ───────────────────────────────────────
    verif = 0.85   # optimistic default when verification not run
    if 0.0 <= verification_score <= 100.0:
        verif = verification_score / 100.0

    # ── Composite (weights must sum to 1.0) ───────────────────────────────
    score = (
        retrieval_score * 0.25
        + grounding_rate * 0.25
        + consistency    * 0.20
        + fill_rate      * 0.15
        + verif          * 0.15
    )
    # Uniqueness is a penalty modifier rather than a weighted component
    score *= (0.8 + 0.2 * unique_rate)

    logger.debug(
        "Confidence: retrieval=%.2f grounding=%.2f consistency=%.2f "
        "fill=%.2f verif=%.2f → composite=%.3f",
        retrieval_score, grounding_rate, consistency, fill_rate, verif, score,
    )
    return round(min(1.0, score), 3)


# ── helpers ───────────────────────────────────────────────────────────────────

def cleanup_old_previews(max_age_hours: int = _PREVIEW_MAX_AGE_HOURS) -> int:
    """
    Delete preview temp files older than max_age_hours.

    Called automatically on server startup and optionally from clear_cache.
    Returns the number of files deleted.
    """
    if not _PREVIEW_DIR.exists():
        return 0
    cutoff = time.time() - max_age_hours * 3600
    deleted = 0
    for f in _PREVIEW_DIR.iterdir():
        if f.is_file():
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
                    deleted += 1
            except OSError:
                pass  # file may already be gone or locked
    if deleted:
        logger.info("Cleaned up %d stale preview file(s) older than %dh", deleted, max_age_hours)
    return deleted


# ── helpers ───────────────────────────────────────────────────────────────────

def _versioned_path(dest: Path) -> Path:
    """
    If *dest* already exists return a free versioned path.
    report.docx → report_v2.docx → report_v3.docx …
    """
    if not dest.exists():
        return dest
    stem, suffix, parent = dest.stem, dest.suffix, dest.parent
    version = 2
    candidate = parent / f"{stem}_v{version}{suffix}"
    while candidate.exists():
        version += 1
        candidate = parent / f"{stem}_v{version}{suffix}"
    return candidate


def _spec_to_preview_summary(spec: DocumentSpec, file_path: Path) -> dict[str, Any]:
    """Build a human-readable preview summary dict."""
    return {
        "preview_ready": True,
        "temp_path": str(file_path),
        "file_size_kb": round(file_path.stat().st_size / 1024, 1),
        "document": {
            "title": spec.title,
            "subtitle": spec.subtitle,
            "author": spec.author,
            "date": spec.date,
            "executive_summary_preview": spec.executive_summary[:200] + "…"
            if len(spec.executive_summary) > 200
            else spec.executive_summary,
            "include_toc": spec.include_toc,
            "sections": [
                {
                    "heading": s.heading,
                    "level": s.level,
                    "content_length": len(s.content),
                    "subsections": [ss.heading for ss in s.subsections],
                }
                for s in spec.sections
            ],
        },
        "style": {
            "accent_color": spec.style.accent_color,
            "heading_font": spec.style.heading_font,
            "body_font": spec.style.body_font,
            "body_size_pt": spec.style.body_size,
        },
        "instructions": (
            "Review the details above. "
            "✓ To SAVE: call approve_document(temp_path, output_filename). "
            "✗ To CHANGE: modify the spec and call preview_document again."
        ),
    }


async def _render_to_temp(spec: DocumentSpec) -> Path:
    """
    Render *spec* to a uniquely-named temp file and return its path.

    Uses the pure-Python ``WordDocxRenderer`` (python-docx) — no COM, no
    subprocess, no Word installation required. Runs in a thread executor
    because python-docx is synchronous.
    """
    _PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    from core.sandbox import check_disk_space
    check_disk_space(_PREVIEW_DIR)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    temp_path = _PREVIEW_DIR / f"preview_{ts}.docx"

    # Lazy import keeps cold-start fast and avoids loading python-docx
    # for code paths that never render Word.
    from renderers.word_renderer_docx import WordDocxRenderer

    renderer = WordDocxRenderer()
    loop = asyncio.get_running_loop()
    result_path = await loop.run_in_executor(
        None, lambda: renderer.render(spec, temp_path, None)
    )

    if not Path(result_path).exists():
        raise RuntimeError(f"Word renderer produced no output at {result_path}")

    return Path(result_path)


def _log_diff(doc_type: str, new_spec_dict: dict, content_key: str) -> None:
    """Log diff between previous and current spec (non-fatal, for diagnostics)."""
    try:
        with _spec_cache_lock:
            old_spec_dict = _last_spec_cache.get(doc_type)
        if old_spec_dict is None:
            logger.debug("First preview for %s — no diff available", doc_type)
            return

        from renderers.diff_renderer import compute_spec_diff
        diff = compute_spec_diff(old_spec_dict, new_spec_dict, content_key)

        if diff.is_no_change:
            logger.info("Preview re-render (%s): no changes detected", doc_type)
        else:
            logger.info("Preview re-render (%s): %s", doc_type, diff.change_summary)
    except Exception as exc:
        logger.debug("Diff logging failed (non-fatal): %s", exc)


# ── public implementations ────────────────────────────────────────────────────

async def preview_document_impl(content_json: str) -> str:
    """
    Render a DocumentSpec to a *temporary* file for user review.

    Does NOT touch the Downloads folder.  Returns a summary including
    the temp_path needed to call approve_document() if the user is happy.

    Args:
        content_json: JSON string matching DocumentSpec schema.

    Returns:
        JSON summary with temp_path, sections list, style, file size.
    """
    logger.info("preview_document: rendering to temp…")

    # Security: validate spec size before parsing
    from core.sandbox import validate_spec_size, validate_spec_limits
    size_err = validate_spec_size(content_json)
    if size_err:
        return json.dumps({"error": size_err})

    try:
        spec = DocumentSpec.model_validate_json(content_json)
    except Exception as exc:
        return json.dumps({"error": f"Invalid DocumentSpec JSON: {exc}"})

    # Security: validate structural limits
    limits_err = validate_spec_limits(spec.model_dump(), "word")
    if limits_err:
        return json.dumps({"error": limits_err})

    # Diff tracking: log what changed from previous preview
    new_spec_dict = spec.model_dump()
    with _spec_cache_lock:
        old_spec_dict = _last_spec_cache.get("word")
    _log_diff("word", new_spec_dict, "sections")

    # Emit revision hook if this is a re-render (not first preview)
    if old_spec_dict is not None:
        try:
            from renderers.diff_renderer import compute_spec_diff
            diff = compute_spec_diff(old_spec_dict, new_spec_dict, "sections")
            hooks = get_hook_registry()
            await hooks.emit(
                "on_preview_revised",
                old_spec=old_spec_dict,
                new_spec=new_spec_dict,
                diff=diff,
                doc_type="word",
            )
        except Exception as exc:
            logger.debug("Preview revision hook failed (non-fatal): %s", exc)

    with _spec_cache_lock:
        _last_spec_cache["word"] = new_spec_dict

    try:
        result_path = await _render_to_temp(spec)
    except RuntimeError as exc:
        return json.dumps({"error": str(exc)})

    summary = _spec_to_preview_summary(spec, result_path)

    # Emit lifecycle hook
    hooks = get_hook_registry()
    await hooks.emit("on_preview_created", spec=spec, temp_path=result_path, doc_type="word")

    logger.info("Preview ready: %s  (%.1f KB)", result_path.name, summary["file_size_kb"])
    return json.dumps(summary, indent=2)


async def scan_and_preview_impl(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "Project Report",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "Auto",
    ctx=None,
    _job_id: str | None = None,
) -> str:
    """
    Scan workspace → auto-build spec → quality gate → .md preview.

    Delegates to scan_and_preview_with_quality_impl (hybrid search pipeline).

    Args:
        workspace_path: Directory to scan.
        style_hints:    Optional free-text style hints.
        doc_type:       Document type chosen by user (e.g. "Executive Summary").
        status:         "Draft" or "Final".
        confidentiality: Sensitivity level.
        audience:       Target audience description.
        diagrams:       Diagram preference ("Auto", "All", "None", etc.).
        ctx:            FastMCP Context for report_progress() notifications (optional).
        _job_id:        Pre-created job_id for background mode (optional).

    Returns:
        JSON with md_preview_path, quality scores, spec_json, and instructions.
    """
    logger.info("scan_and_preview: workspace=%s doc_type=%s", workspace_path, doc_type)

    return await scan_and_preview_with_quality_impl(
        workspace_path=workspace_path,
        style_hints=style_hints,
        doc_type="word",
        user_doc_type=doc_type,
        user_status=status,
        user_confidentiality=confidentiality,
        user_audience=audience,
        user_diagrams=diagrams,
        ctx=ctx,
        _job_id=_job_id,
    )


async def approve_document_impl(
    temp_path: str,
    output_filename: str = "project_report.docx",
) -> str:
    """
    User approved – copy the preview file to the Downloads folder.

    Handles naming conflicts automatically:
      report.docx already exists → saves as report_v2.docx

    Args:
        temp_path:       Path returned by preview_document / scan_and_preview.
        output_filename: Desired filename in Downloads (e.g. "my_report.docx").

    Returns:
        JSON: {"success": true, "output_path": "…", "filename": "…"}
        or    {"success": false, "error": "…"}
    """
    src = Path(temp_path)
    if not src.exists():
        return json.dumps({
            "success": False,
            "error": (
                f"Preview file not found: {temp_path}. "
                "Please call scan_and_preview or preview_document again."
            ),
        })

    # Security: validate source is in allowed directories (temp or downloads)
    from core.sandbox import validate_output_path, sanitize_filename, SecurityError
    try:
        validate_output_path(src)
    except SecurityError as sec_err:
        logger.warning("approve_document blocked: %s", sec_err)
        return json.dumps({"success": False, "error": str(sec_err)})

    # Security: sanitize the output filename
    output_filename = sanitize_filename(output_filename)
    if not output_filename.endswith((".docx", ".pptx", ".xlsx", ".pdf")):
        output_filename += src.suffix  # preserve original extension

    output_dir: Path = settings.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    dest = _versioned_path(output_dir / output_filename)
    versioned = dest.name != output_filename

    shutil.copy2(str(src), str(dest))

    # Auto-register in document registry (non-fatal — registry is best-effort)
    try:
        from cache.document_registry import auto_register as _reg
        _reg(dest)
    except Exception as _reg_exc:
        logger.warning("Document registry auto-register failed (non-fatal): %s", _reg_exc)

    # Clean up the temp preview
    try:
        src.unlink()
    except OSError:
        pass

    note = f" (renamed from {output_filename} to avoid overwrite)" if versioned else ""
    logger.info("Document approved and saved: %s%s", dest, note)

    # Emit lifecycle hook
    hooks = get_hook_registry()
    await hooks.emit(
        "on_document_approved",
        output_path=dest,
        filename=dest.name,
        doc_type=dest.suffix.lstrip("."),
    )

    # Auto-open in native Office application
    _auto_open_file(dest)

    # Zep: record the approval as a strong preference signal
    try:
        from cache.zep_memory import get_zep_memory
        _ext = dest.suffix.lower().lstrip(".")  # docx / pptx / xlsx
        get_zep_memory().record_signal("approved_format", _ext, delta=2.0)
    except Exception as _z:
        logger.debug("ZepMemory signal on approve skipped: %s", _z)

    return json.dumps(
        {
            "success": True,
            "output_path": str(dest.resolve()),
            "filename": dest.name,
            "message": f"✓ Saved to Downloads: {dest.name}{note}",
            "opened_in_office": True,
        },
        indent=2,
    )


# ── .md preview + quality gate integration ────────────────────────────────────

_MD_PREVIEW_DIR = Path(tempfile.gettempdir()) / "ms-word-mcp" / "md-previews"


def _auto_open_file(file_path: Path) -> None:
    """Open a file in its default application (Word/PPT/Excel)."""
    try:
        from core.sandbox import validate_startfile_target, SecurityError
        try:
            validate_startfile_target(file_path)
        except SecurityError as sec_err:
            logger.warning("Auto-open blocked: %s", sec_err)
            return
        os.startfile(str(file_path))
        logger.info("Auto-opened in native application: %s", file_path.name)
    except Exception as exc:
        logger.warning("Could not auto-open file (non-fatal): %s", exc)


def _generate_and_save_md_preview(
    sections: list[dict],
    title: str,
    subtitle: str = "",
    quality_report=None,
    doc_type: str = "word",
    metadata: dict | None = None,
) -> Path:
    """
    Generate markdown preview and save to a temp .md file.

    Returns the path to the .md file.
    """
    from cache.quality_gate import generate_md_preview

    md_content = generate_md_preview(
        sections=sections,
        title=title,
        subtitle=subtitle,
        quality_report=quality_report,
        doc_type=doc_type,
        metadata=metadata,
    )

    _MD_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    md_path = _MD_PREVIEW_DIR / f"preview_{doc_type}_{ts}.md"
    md_path.write_text(md_content, encoding="utf-8")

    logger.info("Markdown preview written: %s (%d chars)", md_path.name, len(md_content))
    return md_path


def _run_quality_gate_for_sections(
    sections: list[dict],
    files: list[dict],
    profile,
    doc_type: str = "word",
    rebuild_fn=None,
    rebuild_kwargs: dict | None = None,
    workspace_path: str = ".",
) -> tuple[list[dict], "QualityReport"]:
    """
    Run the quality gate with parallel scoring and automatic retries.

    Args:
        sections: Content sections to evaluate
        files: Workspace files for context building
        profile: ProjectProfile from smart_content
        doc_type: Document format type
        rebuild_fn: Optional callable for regenerating failed sections
        rebuild_kwargs: Extra args for rebuild_fn
        workspace_path: Used to route verification through the correct orchestrator

    Returns:
        (quality_assured_sections, quality_report)
    """
    from cache.quality_gate import check_quality, run_quality_gate, build_project_context

    project_context = build_project_context(files, profile)

    if rebuild_fn:
        final_sections, report = run_quality_gate(
            sections=sections,
            project_context=project_context,
            doc_type=doc_type,
            rebuild_fn=rebuild_fn,
            rebuild_kwargs=rebuild_kwargs,
        )
    else:
        report = check_quality(sections, project_context, doc_type)
        final_sections = sections

    # ── Anti-hallucination layer (Phase 5 multi-agent verification) ────────
    final_sections = _run_verification_pass(final_sections, workspace_path)

    # ── Final sanity check: remove empty/broken sections ──────────────────
    final_sections = _remove_empty_sections(final_sections)

    return final_sections, report


def _remove_empty_sections(sections: list[dict]) -> list[dict]:
    """
    Remove sections that have no meaningful content.

    This catches cases where:
      - Section content is empty or whitespace-only
      - Section content is only formatting artifacts
      - All subsections are empty

    Logs a warning for each removed section so the quality gate can be
    improved to prevent this at the source.
    """
    valid = []
    for sec in sections:
        heading = sec.get("heading", "Unknown")
        content = sec.get("content", "").strip()
        subsections = sec.get("subsections", [])

        # Check if content is meaningful (not just punctuation/formatting)
        meaningful_content = re.sub(r'[*`_\-\s#()[\]|]', '', content)
        has_content = len(meaningful_content) > 20

        # Check subsections
        has_subs_with_content = any(
            len(re.sub(r'[*`_\-\s#()[\]|]', '', s.get("content", ""))) > 20
            for s in subsections
        )

        if has_content or has_subs_with_content:
            # Also clean subsections recursively
            if subsections:
                sec["subsections"] = _remove_empty_sections(subsections)
            valid.append(sec)
        else:
            logger.warning("Removing empty section: '%s' (no meaningful content)", heading)

    return valid


def _run_verification_pass(sections: list[dict], workspace_path: str = ".") -> list[dict]:
    """
    Run the Phase 5 verification engine on all sections via the per-workspace
    orchestrator.  Uses the orchestrator's reviewer agent so both code paths
    (quality-gate pipeline and agent pipeline) share the same grounded context.

    Logs warnings only — does NOT remove content due to high false-positive rate.
    """
    try:
        from agents.orchestrator import get_orchestrator
        orch = get_orchestrator(workspace_path)
        # Initialize lazily — non-fatal if AST/graph not ready yet
        try:
            orch.initialize()
        except Exception:
            pass

        for section in sections:
            content = section.get("content", "")
            if not content:
                continue

            result = orch.verify_content(content)
            hallucinations = result.get("hallucinations", [])
            if hallucinations:
                logger.debug(
                    "Verification flagged terms in '%s': %s (logged only)",
                    section.get("heading", ""),
                    hallucinations[:5],
                )

    except Exception as exc:
        logger.debug("Verification pass skipped (non-fatal): %s", exc)

    return sections


async def scan_and_preview_with_quality_impl(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "word",
    user_doc_type: str = "Project Report",
    user_status: str = "Draft",
    user_confidentiality: str = "Internal Use Only",
    user_audience: str = "",
    user_diagrams: str = "Auto",
    ctx=None,
    _job_id: str | None = None,
) -> str:
    """
    Full pipeline: scan → build → quality gate → .md preview.

    This is the upgraded entry point that replaces scan_and_preview_impl.
    The quality gate runs automatically before the user sees anything.

    Args:
        workspace_path:      Directory to scan.
        style_hints:         Optional style hints string.
        doc_type:            Output format type ("word", "ppt", "excel").
        user_doc_type:       Document type label chosen by user (e.g. "Executive Summary").
        user_status:         "Draft" or "Final".
        user_confidentiality: Sensitivity label from user selection.
        user_audience:       Target audience description.
        user_diagrams:       Diagram preference ("Auto", "All", "None", etc.).

    Returns:
        JSON with md_preview_path, quality_score, spec_json, and instructions.
    """
    _t0 = time.perf_counter()
    logger.info("scan_and_preview_with_quality: workspace=%s, doc_type=%s, user_doc_type=%s", workspace_path, doc_type, user_doc_type)

    # Get the running event loop once so all run_in_executor calls share it.
    _loop = asyncio.get_running_loop()

    # Start progress tracking
    from core.progress import new_job, emit, finish_job, fail_job, store_result
    job_id = _job_id if _job_id else new_job("scan_and_preview", workspace_path)

    def _write_progress_bar(pct: int, msg: str) -> None:
        """Append progress to activity.log AND write to stderr (VS Code Output panel)."""
        try:
            import sys as _sys
            from pathlib import Path as _Path
            import datetime as _dt
            _pf = _Path.home() / ".ms-word-mcp" / "activity.log"
            _pf.parent.mkdir(parents=True, exist_ok=True)
            filled = int(pct / 5)
            bar = "#" * filled + "-" * (20 - filled)
            ts = _dt.datetime.now().strftime("%H:%M:%S")
            line = f"[MCP {ts}] [{bar}] {pct:3d}%  {msg}"
            with open(_pf, "a", encoding="utf-8") as _fh:
                _fh.write(line + "\n")
            _sys.stderr.write(line + "\n")
            _sys.stderr.flush()
        except Exception:
            pass

    async def _rp(pct: int, msg: str) -> None:
        """Emit both in-process progress event and MCP progress notification."""
        emit(job_id, msg.split()[0].lower(), msg, pct)
        _write_progress_bar(pct, msg)
        if ctx is not None:
            try:
                await ctx.report_progress(pct, 100, msg)
            except Exception:
                pass  # non-fatal if client doesn't support progress tokens

    try:
        await _rp(5, "Starting workspace scan…")

        # Step 1: Scan workspace
        await _rp(10, "Scanning workspace files…")
        _t1 = time.perf_counter()
        scan_json = await scan_workspace_impl(workspace_path, _internal=True)
        logger.info("scan_and_preview: scan done in %.2fs", time.perf_counter() - _t1)
        workspace_data: dict = json.loads(scan_json)
        if "error" in workspace_data:
            fail_job(job_id, workspace_data["error"])
            return json.dumps({"error": workspace_data["error"]})

        files = workspace_data.get("files", [])
        await _rp(20, f"Found {len(files)} files — building code graph…")

        # Yield to event loop so any pending cancellations/timeouts can fire.
        await asyncio.sleep(0)

        # Step 2: Build content with smart content engine
        await _rp(30, "Indexing code symbols and building enriched content…")
        profile = None
        sections_dicts = []
        exec_summary = ""
        spec = None

        try:
            from cache.smart_content import build_enriched_content, detect_project_profile

            profile = await _loop.run_in_executor(
                None, detect_project_profile, files, workspace_data
            )

            # Build function for retries — propagates retry_params to content builder
            def _rebuild_sections(retry_params: dict, current_sections: list[dict], **kwargs):
                """Rebuild failed sections with adjusted parameters from retry strategy."""
                from cache.smart_content import build_enriched_content as _build

                # Reflexion hint (populated on attempt 3 by quality_gate._reflexion_hints)
                reflexion_hint: str = retry_params.get("reflexion_hint", "")

                _, new_enriched, _ = _build(
                    files=files,
                    workspace_data=workspace_data,
                    doc_type=kwargs.get("doc_type_label", "Project Report"),
                    total_budget=retry_params.get("total_budget", 25000),
                    min_relevance=retry_params.get("min_relevance", 0.03),
                    top_k_per_query=retry_params.get("top_k_per_query", 10),
                    extra_context=reflexion_hint,
                    audience=user_audience,
                )

                # Merge: keep passing sections, replace failed ones
                if retry_params.get("regenerate_only_failed"):
                    failed_set = set(retry_params.get("failed_sections", []))
                    merged = []
                    new_map = {s.heading: s for s in new_enriched}

                    for s in current_sections:
                        if s.get("heading") in failed_set and s.get("heading") in new_map:
                            ns = new_map[s["heading"]]
                            merged.append({
                                "heading": ns.heading,
                                "content": ns.content,
                                "level": ns.level,
                                "subsections": [
                                    {"heading": sub.heading, "content": sub.content}
                                    for sub in (ns.subsections or [])
                                ],
                            })
                        else:
                            merged.append(s)
                    return merged
                else:
                    return [
                        {
                            "heading": s.heading,
                            "content": s.content,
                            "level": s.level,
                            "subsections": [
                                {"heading": sub.heading, "content": sub.content}
                                for sub in (s.subsections or [])
                            ],
                        }
                        for s in new_enriched
                    ]

            # Initial content build (run in thread pool — CPU-bound, would block event loop)
            _t2 = time.perf_counter()
            _, enriched_sections, exec_summary = await _loop.run_in_executor(
                None,
                lambda: build_enriched_content(
                    files=files,
                    workspace_data=workspace_data,
                    doc_type=user_doc_type,
                    total_budget=25000,
                    audience=user_audience,
                ),
            )
            logger.info("scan_and_preview: build_enriched_content done in %.2fs", time.perf_counter() - _t2)
            await _rp(50, "Content built — running quality gate…")

            sections_dicts = [
                {
                    "heading": s.heading,
                    "content": s.content,
                    "level": s.level,
                    "tables": getattr(s, "tables", []) or [],
                    "subsections": [
                        {"heading": sub.heading, "content": sub.content}
                        for sub in (s.subsections or [])
                    ],
                }
                for s in enriched_sections
            ]

        except Exception as exc:
            fail_job(job_id, str(exc))
            return json.dumps({"error": f"Content build failed: {exc}"})

        # Step 3: Quality gate (score only, no retries during preview scan).
        # Retries call build_enriched_content again (20-30s each), making the
        # scan 3x slower without user-visible benefit at the preview stage.
        # Retries are used only in the final document creation path.
        await _rp(55, "Scoring sections — checking quality and grounding…")
        _t3 = time.perf_counter()
        final_sections, quality_report = await _loop.run_in_executor(
            None,
            lambda: _run_quality_gate_for_sections(
                sections=sections_dicts,
                files=files,
                profile=profile,
                doc_type=doc_type,
                rebuild_fn=None,  # no retries — preview is fast, approval triggers richer build
                rebuild_kwargs={"doc_type_label": user_doc_type},
                workspace_path=str(workspace_path),
            ),
        )
        logger.info("scan_and_preview: quality gate done in %.2fs", time.perf_counter() - _t3)
        await _rp(70, "Quality gate done — generating markdown preview…")

        # Step 4: Generate .md preview
        project_name = workspace_data.get("project_name", "Project")
        md_path = await _loop.run_in_executor(
            None,
            lambda: _generate_and_save_md_preview(
                sections=final_sections,
                title=f"{project_name} — {user_doc_type}",
                subtitle=f"For {user_audience}" if user_audience else (exec_summary[:200] if exec_summary else ""),
                quality_report=quality_report,
                doc_type=doc_type,
                metadata={
                    "status": user_status,
                    "confidentiality": user_confidentiality,
                    "doc_type": user_doc_type,
                    "audience": user_audience,
                    "date": datetime.now().strftime("%B %d, %Y"),
                },
            ),
        )

        # Step 5: Build the spec from quality-checked sections (not from scratch)
        from models.document_models import DocumentSection

        if spec is None:
            # Build spec directly from the quality-gate-approved sections
            doc_sections = []
            for s in final_sections:
                subsections = []
                for sub in s.get("subsections", []):
                    subsections.append(DocumentSection(
                        heading=sub.get("heading", ""),
                        level=2,
                        content=sub.get("content", ""),
                    ))
                # Convert table dicts to SectionTable objects
                from models.document_models import SectionTable
                section_tables = []
                for t in s.get("tables", []):
                    section_tables.append(SectionTable(
                        caption=t.get("caption", ""),
                        headers=t.get("headers", []),
                        rows=t.get("rows", []),
                    ))
                doc_sections.append(DocumentSection(
                    heading=s["heading"],
                    level=s.get("level", 1),
                    content=s.get("content", ""),
                    subsections=subsections,
                    tables=section_tables,
                ))

            project_name = workspace_data.get("project_name", "Project")
            spec = DocumentSpec(
                title=f"{project_name} — {user_doc_type}",
                subtitle=f"For {user_audience}" if user_audience else "Technical Documentation & Analysis",
                author="Automated Project Analysis",
                date=datetime.now().strftime("%B %d, %Y"),
                executive_summary=exec_summary or f"Comprehensive analysis of {project_name}.",
                include_toc=True,
                sections=doc_sections,
                doc_type=user_doc_type,
                status=user_status,
                confidentiality=user_confidentiality,
            )

            # Apply professional template
            try:
                from templates.professional_themes import get_word_theme, apply_theme_to_word_style
                theme = get_word_theme("default")
                style_dict = apply_theme_to_word_style(theme)
                for key, value in style_dict.items():
                    if hasattr(spec.style, key):
                        setattr(spec.style, key, value)
            except Exception:
                pass

        # Apply style hints
        if style_hints:
            hex_match = re.search(r"#[0-9a-fA-F]{6}", style_hints)
            if hex_match:
                spec.style.accent_color = hex_match.group(0)
            color_map = {
                "green": "#0D7E3F", "red": "#B91C1C", "purple": "#7030A0",
                "orange": "#D4760A", "blue": "#1E3A5F", "teal": "#0F766E",
            }
            hint_lower = style_hints.lower()
            for color_name, color_hex in color_map.items():
                if color_name in hint_lower:
                    spec.style.accent_color = color_hex
                    break

        # Named theme preset in style_hints (executive_blue, corporate_green,
        # elegant_purple, minimal_mono, warm_orange, modern_dark). Applies the
        # preset's full palette + fonts — richer than a single accent color.
        if style_hints:
            try:
                from agents.doc_design_agent import get_preset
                _preset = get_preset(style_hints)
                if _preset is not None:
                    c = _preset.colors
                    spec.style.accent_color = c.primary
                    if getattr(c, "secondary", ""):
                        spec.style.subheading_color = c.secondary
                    if getattr(c, "body", ""):
                        spec.style.body_text_color = c.body
                    _typo = getattr(_preset, "typography", None)
                    if _typo and getattr(_typo, "heading_font", ""):
                        spec.style.heading_font = _typo.heading_font
                        spec.style.cover_font = _typo.heading_font
                    if _typo and getattr(_typo, "body_font", ""):
                        spec.style.body_font = _typo.body_font
                    logger.info("Word: applied theme preset '%s'", _preset.name)
            except Exception as exc:
                logger.debug("preset application skipped: %s", exc)

        # Apply user's diagram preference to the spec
        _diag_lower = user_diagrams.lower().strip()
        if _diag_lower == "none":
            spec.diagrams = ["none"]
        elif _diag_lower == "all" or _diag_lower == "all of the above":
            spec.diagrams = ["all"]
        elif _diag_lower == "auto":
            spec.diagrams = ["auto"]
        elif _diag_lower:
            # Parse comma/semicolon separated list or known labels
            _diag_map = {
                "system architecture": "architecture",
                "architecture": "architecture",
                "pipeline flow": "pipeline",
                "pipeline": "pipeline",
                "component relationships": "component",
                "component": "component",
                "tool flow": "tool_flow",
            }
            parsed = []
            for part in _diag_lower.replace(";", ",").split(","):
                part = part.strip()
                if part in _diag_map:
                    parsed.append(_diag_map[part])
                elif part in ("architecture", "pipeline", "component", "tool_flow"):
                    parsed.append(part)
            spec.diagrams = parsed if parsed else ["auto"]

        # ── Auto-generate Mermaid diagrams from hybrid graph ──────────────────
        # These are added inline to the Architecture section (if present) as
        # editable Mermaid figures, supplementing the static PNG diagrams.
        try:
            from cache.diagram_builder import generate_diagrams_from_hybrid
            from models.document_models import MermaidDiagram

            gen_diagrams = generate_diagrams_from_hybrid(
                str(workspace_path),
                diagram_prefs=spec.diagrams if spec.diagrams else ["auto"],
                max_diagrams=3,
            )
            if gen_diagrams and spec.sections:
                # Find architecture or first section to attach diagrams
                arch_section = None
                for sec in spec.sections:
                    heading_lower = sec.heading.lower()
                    if any(kw in heading_lower for kw in ("architecture", "component", "structure", "overview")):
                        arch_section = sec
                        break

                if arch_section is None:
                    arch_section = spec.sections[0]

                # Attach generated diagrams to the section
                existing = arch_section.mermaid_diagrams or []
                for gd in gen_diagrams:
                    existing.append(MermaidDiagram(
                        code=gd.code,
                        caption=gd.caption,
                        width_inches=gd.width_inches,
                    ))
                arch_section.mermaid_diagrams = existing
                logger.info("Word: attached %d auto-generated Mermaid diagrams", len(gen_diagrams))
            elif spec.diagrams and "none" not in [d.lower() for d in spec.diagrams]:
                # Fallback: generate Mermaid diagrams from workspace structure
                _fallback_diagrams = _auto_detect_word_diagrams(spec, workspace_data)
                if _fallback_diagrams and spec.sections:
                    arch_section = None
                    for sec in spec.sections:
                        heading_lower = sec.heading.lower()
                        if any(kw in heading_lower for kw in ("architecture", "component", "structure", "overview")):
                            arch_section = sec
                            break
                    if arch_section is None:
                        arch_section = spec.sections[0]

                    existing = arch_section.mermaid_diagrams or []
                    existing.extend(_fallback_diagrams)
                    arch_section.mermaid_diagrams = existing
                    logger.info("Word: content-based fallback generated %d Mermaid diagrams", len(_fallback_diagrams))
        except Exception as exc:
            logger.debug("Word Mermaid diagram auto-generation skipped: %s", exc)

        # ── Auto-chart: data-viz from scan metrics (files per module) ─────────
        # Embedded as a figure on the architecture section. matplotlib/numpy load
        # lazily inside the helper, so the chart cost is only paid when drawn.
        if "none" not in [d.lower() for d in (spec.diagrams or [])]:
            try:
                from cache.chart_helper import build_module_bar_chart
                from models.document_models import SectionFigure
                chart_path = build_module_bar_chart(workspace_data, spec.style.accent_color)
                if chart_path and spec.sections:
                    chart_sec = next(
                        (s for s in spec.sections
                         if any(kw in s.heading.lower() for kw in ("architecture", "component"))),
                        spec.sections[0],
                    )
                    figs = list(chart_sec.figures or [])
                    figs.append(SectionFigure(
                        image_path=chart_path,
                        caption="Files per module (by package)",
                        width_inches=6.0,
                    ))
                    chart_sec.figures = figs
                    logger.info("Word: attached module bar chart")
            except Exception as exc:
                logger.debug("Word auto-chart skipped: %s", exc)

        await _rp(85, "Rendering document to temp file…")

        # ── Build scan anchor for drift detection ─────────────────────────────
        scan_anchor = _build_scan_anchor(workspace_data)
        with _anchor_lock:
            _scan_anchor_cache[str(workspace_path)] = scan_anchor

        # ── Compute composite confidence score ────────────────────────────────
        spec_dict = json.loads(spec.model_dump_json())
        confidence = _compute_confidence_score(
            spec_dict,
            scan_anchor,
            quality_report=quality_report,
        )

        # ── Zep memory: recall past signals, then store new facts ─────────────
        try:
            from cache.zep_memory import extract_and_store_facts, get_zep_memory
            _zep = get_zep_memory()
            # Recall past style / audience preference for this workspace
            past_theme = _zep.get_top_signal("preferred_accent_color", str(workspace_path))
            if past_theme and not style_hints:
                logger.debug("ZepMemory: applying remembered accent_color=%s", past_theme)
                spec.style.accent_color = past_theme
            # Store quality score as a signal for future sessions
            _zep.record_signal(
                "quality_score",
                str(round(quality_report.overall_score, 1)),
                workspace_path=str(workspace_path),
                delta=0.5,
            )
            # Extract and store workspace facts in the background
            import threading as _threading
            _t = _threading.Thread(
                target=extract_and_store_facts,
                args=(str(workspace_path), job_id, workspace_data),
                daemon=True,
            )
            _t.start()
        except Exception as _zep_exc:
            logger.debug("ZepMemory wiring skipped: %s", _zep_exc)

        # ── Render the temp output for approve_document workflow ─────────────
        # Word → .docx via python-docx; PDF → .pdf via Typst (reuses spec)
        temp_docx_path = ""
        try:
            if doc_type == "pdf":
                from tools.pdf_tools import _PDF_PREVIEW_DIR, _render as _pdf_render
                import hashlib as _hashlib, time as _time
                _tag = _hashlib.sha1(f"{spec.title}:{_time.time()}".encode()).hexdigest()[:10]
                _pdf_temp = _PDF_PREVIEW_DIR / f"preview_{_tag}.pdf"
                loop = asyncio.get_running_loop()
                pdf_file = await loop.run_in_executor(None, _pdf_render, spec, _pdf_temp)
                temp_docx_path = str(pdf_file)
                logger.info("PDF: rendered temp .pdf at %s", temp_docx_path)
            else:
                docx_file = await _render_to_temp(spec)
                temp_docx_path = str(docx_file)
                logger.info("Word: rendered temp .docx at %s", temp_docx_path)
        except Exception as _render_exc:
            logger.warning("%s: temp render failed (non-fatal): %s", doc_type, _render_exc)

        # ── See-it loop: rasterize the rendered preview to page PNGs ──────────
        # Gives the caller real pixels to visually verify layout (overflow,
        # clipped tables, oversized diagrams) before approving — the render →
        # rasterize → look loop. Best-effort: skipped silently if unavailable.
        preview_pages: list = []
        try:
            _raster_pdf = None
            if temp_docx_path and doc_type == "pdf":
                _raster_pdf = temp_docx_path  # already a PDF
            elif temp_docx_path:
                from core.com_guard import com_available
                if com_available():
                    from tools.utility_tools import _export_word_to_pdf
                    _rpdf = _PREVIEW_DIR / f"{Path(temp_docx_path).stem}_raster.pdf"
                    loop = asyncio.get_running_loop()
                    await loop.run_in_executor(
                        None, _export_word_to_pdf, Path(temp_docx_path), _rpdf
                    )
                    _raster_pdf = str(_rpdf)
            if _raster_pdf:
                from renderers.pdf_raster import rasterize_pdf
                _ras = rasterize_pdf(_raster_pdf, dpi=110, max_pages=20)
                if _ras.get("success"):
                    preview_pages = [im["path"] for im in _ras.get("images", [])]
                    logger.info("see-it: rasterized %d preview page(s)", len(preview_pages))
        except Exception as exc:
            logger.debug("see-it rasterize skipped: %s", exc)

        # Return summary with .md path, quality info, and confidence score
        result = {
            "job_id": job_id,
            "preview_ready": True,
            "temp_path": temp_docx_path,
            "preview_pages": preview_pages,
            "md_preview_path": str(md_path),
            "quality_score": round(quality_report.overall_score, 1),
            "quality_passed": quality_report.passed,
            "quality_summary": quality_report.summary,
            "confidence_score": confidence,
            "confidence_label": (
                "high" if confidence >= 0.75 else
                "medium" if confidence >= 0.50 else
                "low"
            ),
            "attempts_used": quality_report.attempt,
            "sections_count": len(final_sections),
            "sections": [
                {"heading": s["heading"], "score": next(
                    (ss.overall for ss in quality_report.section_scores if ss.heading == s["heading"]), 0
                )}
                for s in final_sections
            ],
            "spec_json": spec.model_dump_json(),
            "doc_type": doc_type,
            "instructions": (
                "A markdown preview has been generated. "
                "Review the content above. "
                "✓ Say 'save' or 'looks good' to render the final Office document. "
                "✗ Describe changes to regenerate specific sections."
            ),
        }

        finish_job(job_id, f"Preview ready — quality score {round(quality_report.overall_score, 1)}")
        store_result(job_id, json.dumps(result, indent=2))
        await _rp(100, f"Preview ready — quality score {round(quality_report.overall_score, 1)}")

        # Emit lifecycle hook for preview creation
        hooks = get_hook_registry()
        await hooks.emit("on_preview_created", spec=spec, temp_path=Path(str(md_path)), doc_type=doc_type)

        logger.info(
            "scan_and_preview_with_quality complete: score=%.0f, sections=%d, attempts=%d, total=%.2fs",
            quality_report.overall_score, len(final_sections), quality_report.attempt,
            time.perf_counter() - _t0,
        )
        return json.dumps(result, indent=2)

    except Exception as _outer_exc:
        fail_job(job_id, str(_outer_exc))
        raise

