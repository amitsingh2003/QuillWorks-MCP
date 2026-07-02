"""
main.py – MCP server entry point.

Tools registered (44 total):
  Word (.docx):
  • scan_and_preview        – scan + build spec + render to TEMP (no save yet)
  • preview_document        – render any DocumentSpec to TEMP (no save yet)
  • create_word_document    – render DocumentSpec → .docx (saves direct to Downloads)
  • generate_project_report – quick full pipeline (no approval)

  PowerPoint (.pptx):
  • scan_and_preview_ppt    – scan + build spec + render PPT to TEMP
  • preview_ppt_document    – render PresentationSpec to TEMP
  • create_ppt_document     – render PresentationSpec → .pptx direct to Downloads

  Excel (.xlsx):
  • scan_and_preview_excel  – scan + build spec + render Excel to TEMP
  • preview_excel_document  – render SpreadsheetSpec to TEMP
  • create_excel_document   – render SpreadsheetSpec → .xlsx direct to Downloads

  Shared:
  • scan_workspace          – list project files
  • approve_document        – user approved → copy temp file to Downloads

  Utility:
  • export_as_pdf           – convert .docx/.pptx/.xlsx to PDF via COM
  • rasterize_pdf           – PDF → per-page PNGs to visually verify layout
  • open_document           – open a document in its native Office app
  • list_recent_documents   – show pending previews + saved files
  • list_themes             – show all design themes and audience profiles
  • clear_cache             – delete workspace SQLite cache + RAG pickle
  • cancel_preview          – discard a pending temp preview file

  Charts & Data Provenance:
  • generate_chart          – generate a PNG chart from JSON data (matplotlib)
  • embed_chart_in_document – insert a chart image into Word/PPT/Excel via COM
  • annotate_excel_cells    – apply provenance color coding to Excel cells

  Native Diagrams:
  • create_diagram          – add fully editable native shapes diagram to Word/PPT

  Document Intelligence:
  • update_document_metadata – set BuiltInDocumentProperties (Title, Author, Company…)
  • add_related_documents    – append cross-linked related-docs section/slide from registry

  Document Registry:
  • search_documents        – full-text FTS5 search across generated documents
  • list_all_documents      – list all documents in the registry
  • register_document       – manually register/enrich a document record

  Infrastructure:
  • health_check            – full subsystem health report (SQLite, COM, disk, memory)
  • get_server_metrics      – internal counters/histograms/gauges (perf diagnostics)
  • get_progress            – poll progress of a long-running job by job_id
  • list_jobs               – list all active/recent jobs and their status

Run with:  python main.py
"""

from __future__ import annotations

import atexit
import logging

from mcp.server.fastmcp import FastMCP, Context

from config import settings, setup_logging
from core.hooks import get_hook_registry
from tools.preview_tools import (
    approve_document_impl,
    preview_document_impl,
    scan_and_preview_impl,
)
from tools.report_tools import generate_project_report_impl
from tools.word_tools import create_word_document_impl
from tools.ppt_tools import (
    create_ppt_document_impl,
    preview_ppt_document_impl,
    scan_and_preview_ppt_impl,
)
from tools.excel_tools import (
    create_excel_document_impl,
    preview_excel_document_impl,
    scan_and_preview_excel_impl,
)
from tools.workspace_tools import (
    scan_workspace_impl,
    query_workspace_impl,
    get_file_content_impl,
)
from tools.skeleton_tools import (
    get_workspace_skeleton_impl,
    generate_document_from_skeleton_impl,
)
from tools.utility_tools import (
    export_as_pdf_impl,
    open_document_impl,
    list_recent_documents_impl,
    list_themes_impl,
    clear_cache_impl,
    cancel_preview_impl,
)
from tools.raster_tools import rasterize_pdf_impl
from tools.chart_tools import (
    generate_chart_impl,
    embed_chart_in_document_impl,
    annotate_excel_cells_impl,
)
from cache.document_registry import (
    register_document_impl,
    search_documents_impl,
    list_all_documents_impl,
)
from tools.diagram_tools import create_diagram_impl
from tools.mermaid_tools import (
    render_mermaid_preview_impl,
    embed_mermaid_in_document_impl,
)
from tools.doc_tools import (
    update_document_metadata_impl,
    add_related_documents_impl,
)
from tools.remote_repo_tools import scan_remote_repo_impl
from tools.pdf_tools import (
    create_pdf_document_impl,
    preview_pdf_document_impl,
    scan_and_preview_pdf_impl,
)
from tools.agent_env_tools import check_agent_environment_impl
from tools.quarto_tools import (
    create_quarto_document_impl,
    create_quarto_presentation_impl,
)
from tools.agent_tools import generate_document_with_agents_impl
from core.offload import read_offloaded

# ── Logging ───────────────────────────────────────────────────────────────────
setup_logging(log_dir=settings.log_dir, log_level=settings.log_level)
logger = logging.getLogger(__name__)

# ── Crash handler (global exception diagnostics) ──────────────────────────────
from core.crash_handler import install_crash_handler
install_crash_handler()

# ── Security interceptor (runtime threat detection on every tool call) ────────
from core.security_interceptor import install_security_interceptor
install_security_interceptor()

# ── MCP server ────────────────────────────────────────────────────────────────
mcp = FastMCP(
    name="ms-office-automation",
    instructions=(
        "Word/PowerPoint/Excel generation MCP. No AI keys needed — caller is the intelligence.\n"
        "\n"
        "MANDATORY: Before ANY tool call, ask ALL questions via vscode_askQuestions (one call):\n"
        "  Q1 Output Format: Word (.docx) | PowerPoint (.pptx) | Excel (.xlsx) | Other\n"
        "  Q2 Document Type:\n"
        "     Word: Project Status Report|Technical Specification|Executive Summary|Architecture Overview|Onboarding Guide|PRD|Meeting Notes|Client Handover|Compliance Report\n"
        "     PPT:  Project Overview Deck|Technical Architecture|Executive Briefing|Sprint Review|Client Demo|Training Material\n"
        "     Excel: File Inventory|Test Case Summary|API Catalog|Dependency Matrix|Sprint Metrics|Config Audit\n"
        "  Q3 Audience: C-Suite/Leadership | Development Team | Clients/External | Cross-functional | Auditors/Compliance | New Team Members\n"
        "  Q4 Status: Draft (recommended) | Final  [no freeform]\n"
        "  Q5 Confidentiality: Internal Use Only (recommended) | Confidential | Restricted | Public  [no freeform]\n"
        "  Q6 File Name: suggest 2-3 smart names based on Q1+Q2, + Other (freeform)\n"
        "  Q7 Styling: Default Blue | Green | Red | Purple | Custom | Other (freeform)\n"
        "  Q8 Diagrams: Auto (recommended) | Architecture | Pipeline Flow | Component Relationships | All | None\n"
        "  Q9 Creative Theme: None (default) | Name or Number from (1. Neobrutalism, 2. Dark Academia, 3. Blueprint, 4. Glassmorphism, 5. Art Deco, 6. Swiss Style, 7. Memphis, 8. Synthwave, 9. Y2K, 10. Kawaii, 11. Warli, 12. Madhubani, 13. Pichwai, 14. Gond, 15. Tanjore, 16. Mughal, 17. Kalamkari, 18. Pattachitra, 19. Phad, 20. Rogan)\n"
        "All questions allow 'Other (specify)' unless noted. WAIT for answers. Never skip or guess.\n"
        "\n"
        "WORKFLOW:\n"
        "  Step 1 — Preview (RECOMMENDED): Use the ASYNC variant to keep user informed:\n"
        "    a) Call scan_and_preview_async (returns job_id immediately — does NOT block)\n"
        "    b) Tell user: 'Scan started, tracking progress…'\n"
        "    c) Loop: call get_progress(job_id) every 5-10s, show stage + percent in chat\n"
        "       e.g. '⏳ Indexing code symbols… 30%'  '⏳ Running quality gate… 55%'  '✅ Preview ready!'\n"
        "    d) When status='completed' → call get_scan_result(job_id) to get the preview JSON\n"
        "    PPT → scan_and_preview_ppt | Excel → scan_and_preview_excel  (sync only for now)\n"
        "  Step 1 — Preview (SYNC fallback): scan_and_preview / scan_and_preview_ppt / scan_and_preview_excel\n"
        "           Use when async isn't needed. Takes 30-120s with no intermediate feedback.\n"
        "           Show title/sections/style/status/size. Ask: 'Does this look good? Say save/change color/rename/etc.' Do NOT save yet.\n"
        "  Step 1b — Changes: re-call preview_document / preview_ppt_document / preview_excel_document with modified spec_json. Repeat until approved.\n"
        "  Step 2 — Approve: approve_document(temp_path, filename) → confirm '✅ Saved to Downloads: <filename>'\n"
        "  QUICK PATH: if user says 'just generate'/'skip review'/'no approval' → call create_word_document / create_ppt_document / create_excel_document / generate_project_report directly.\n"
        "\n"
        "TOOLS:\n"
        "  Preview workflow (async/visible): scan_and_preview_async → get_progress(job_id) loop → get_scan_result(job_id) → approve_document\n"
        "  Preview workflow (sync): scan_and_preview, preview_document, scan_and_preview_ppt, preview_ppt_document, scan_and_preview_excel, preview_excel_document, approve_document\n"
        "  Direct create: create_word_document, create_ppt_document, create_excel_document, generate_project_report\n"
        "  Workspace: scan_workspace | Convert: export_as_pdf, rasterize_pdf (PDF→PNG to visually verify), open_document\n"
        "  Charts: generate_chart, embed_chart_in_document, annotate_excel_cells\n"
        "  Diagrams: create_diagram (editable shapes in Word/PPT), embed_mermaid_in_document, render_mermaid_preview\n"
        "  Registry: search_documents, list_all_documents, register_document, update_document_metadata, add_related_documents\n"
        "  Lifecycle: list_recent_documents, list_themes, cancel_preview, clear_cache\n"
        "  Diagnostics: health_check, get_server_metrics, get_progress, list_jobs, search_health, security_audit_log"
    ),
)


# ── Tool middleware ───────────────────────────────────────────────────────────

def _log_activity(line: str) -> None:
    """Append a timestamped line to activity.log AND write to stderr (VS Code Output panel)."""
    try:
        import datetime as _dt
        import sys as _sys
        from pathlib import Path as _Path
        _pf = _Path.home() / ".ms-word-mcp" / "activity.log"
        _pf.parent.mkdir(parents=True, exist_ok=True)
        ts = _dt.datetime.now().strftime("%H:%M:%S")
        formatted = f"[MCP {ts}] {line}"
        with open(_pf, "a", encoding="utf-8") as _fh:
            _fh.write(formatted + "\n")
        _sys.stderr.write(formatted + "\n")
        _sys.stderr.flush()
    except Exception:
        pass


async def _with_tool_hooks(tool_name: str, impl, **kwargs) -> str:
    """Wrap a tool impl call with before/after/error hooks."""
    import time as _time
    hooks = get_hook_registry()
    await hooks.emit("before_tool", tool_name=tool_name, kwargs=kwargs)

    _log_activity(f">>> TOOL START: {tool_name}")

    # Surface any security warnings injected by the interceptor
    security_warnings = kwargs.pop("_security_warnings", None)

    _t0 = _time.monotonic()
    try:
        result = await impl(**kwargs)

        elapsed = _time.monotonic() - _t0
        _log_activity(f"<<< TOOL DONE:  {tool_name}  ({elapsed:.1f}s)")

        # If the interceptor flagged this call for review, prepend a warning
        if security_warnings:
            import json as _json
            try:
                data = _json.loads(result)
                data["_security_warnings"] = security_warnings
                result = _json.dumps(data, indent=2)
            except (ValueError, TypeError):
                pass  # result isn't JSON — skip injection

        await hooks.emit("after_tool", tool_name=tool_name, kwargs=kwargs, result=result)
        return result
    except Exception as exc:
        elapsed = _time.monotonic() - _t0
        _log_activity(f"!!! TOOL ERROR: {tool_name}  ({elapsed:.1f}s)  {type(exc).__name__}: {exc}")
        await hooks.emit("on_tool_error", tool_name=tool_name, kwargs=kwargs, error=exc)
        raise


# ── Tool: scan_workspace ──────────────────────────────────────────────────────
@mcp.tool()
async def scan_workspace(
    workspace_path: str = ".",
    query: str = "",
    compress: bool = True,
    scan_mode: str = "native",
    output_mode: str = "standard",
) -> str:
    """
    Scan a workspace directory and return file metadata.

    ── Token-efficient workflow ──────────────────────────────────────────────
    For most tasks, use output_mode='quick' first to orient yourself, then
    call query_workspace() or get_file_content() for the specific content
    you need — this pattern uses 10-50× fewer tokens than a full scan.

      1. scan_workspace(output_mode='quick')   →  file tree + stats (~500 tokens)
      2. query_workspace(query='auth logic')   →  relevant code chunks (~1K tokens)
      3. get_file_content(file_path='...')     →  specific file on demand (~500 tokens)

    For full document generation in one shot, use scan_and_preview instead.
    ─────────────────────────────────────────────────────────────────────────

    Args:
        workspace_path: Absolute or relative path to scan (default: cwd).
        query:          Optional topic/keyword to bias BM25 ranking
                        (e.g. "authentication", "database models").
        compress:       If False, skip compression and return raw WorkspaceData.
        scan_mode:      "native" (default) or "repomix" (Repomix CLI packing,
                        better for very large monorepos).
        output_mode:    Controls response token budget:
                        "quick"    — file tree + stats only (~400-800 tokens).
                                     Best first step for exploring a codebase.
                        "standard" — BM25-compressed content (~3-8K tokens).
                                     Default. Good for document generation.
                        "full"     — raw uncompressed content. Only when you
                                     need every detail with no truncation.

    Returns:
        JSON string with project metadata. Shape varies by output_mode.
    """
    logger.info("[tool] scan_workspace  path=%s  query=%r  compress=%s  mode=%s  output=%s",
                workspace_path, query, compress, scan_mode, output_mode)
    return await _with_tool_hooks(
        "scan_workspace", scan_workspace_impl,
        workspace_path=workspace_path, query=query,
        compress=compress, scan_mode=scan_mode, output_mode=output_mode,
    )


# ── Tool: query_workspace ─────────────────────────────────────────────────────
@mcp.tool()
async def query_workspace(
    workspace_path: str,
    query: str,
    top_k: int = 10,
    file_filter: str = "",
    kind_filter: str = "",
) -> str:
    """
    Search the indexed workspace for code, symbols, and documentation
    most relevant to a natural language query.

    Uses hybrid retrieval (vector similarity + BM25 + code graph) fused
    with Reciprocal Rank Fusion — the same engine used internally for
    document section generation. Results are returned as ranked content
    chunks with source attribution and relevance scores.

    TOKEN EFFICIENCY: Returns exactly the content relevant to your query
    — typically 10-50× fewer tokens than scan_workspace, with equal or
    better content relevance for the specific topic.

    PREREQUISITE: The workspace must have been scanned at least once
    (via scan_workspace or any scan_and_preview tool) for the hybrid
    index to exist. Falls back to DuckDB full-text search if not indexed.

    Args:
        workspace_path: Root directory of the workspace (same as scan).
        query:          Natural language or keyword query.
                        Examples: "JWT token validation", "database ORM models",
                        "error handling middleware", "React component state".
        top_k:          Number of results to return (default 10, max 50).
        file_filter:    Optional glob to restrict results (e.g. "*.py", "src/*").
        kind_filter:    Optional symbol kind: "function", "class", "method", "file".

    Returns:
        JSON with ranked chunks: file_path, text excerpt, symbol info,
        relevance score, and a _token_hint with usage guidance.
    """
    logger.info("[tool] query_workspace  path=%s  query=%r  top_k=%d",
                workspace_path, query, top_k)
    return await _with_tool_hooks(
        "query_workspace", query_workspace_impl,
        workspace_path=workspace_path, query=query,
        top_k=top_k, file_filter=file_filter, kind_filter=kind_filter,
    )


# ── Tool: get_file_content ────────────────────────────────────────────────────
@mcp.tool()
async def get_file_content(
    workspace_path: str,
    file_path: str,
    start_line: int = 0,
    end_line: int = 0,
    max_chars: int = 8000,
) -> str:
    """
    Read the content of a specific file within the workspace.

    The progressive disclosure pattern for token efficiency:
      1. scan_workspace(output_mode='quick')  →  learn what files exist
      2. query_workspace(query='...')         →  find relevant files
      3. get_file_content(file_path='...')    →  read exactly what you need

    Only pays tokens for files you actually need to read, versus scan_workspace
    which returns (compressed) content from every file in the workspace.

    SECURITY: Path traversal is blocked — file_path cannot escape workspace_path.
    Secrets files (.env, credentials.json, id_rsa, etc.) are blocked.
    File content is automatically redacted for known secrets patterns.

    Args:
        workspace_path: Root directory of the workspace.
        file_path:      File to read, relative to workspace_path.
                        E.g. "src/api/users.py" or "README.md".
        start_line:     First line to return, 1-indexed (0 = beginning).
        end_line:       Last line to return, inclusive (0 = end of file).
        max_chars:      Max characters to return (default 8000 ≈ 2000 tokens).
                        Use line range for targeted reads of large files.

    Returns:
        JSON with content, total_lines, line_range, and token estimate.
    """
    logger.info("[tool] get_file_content  workspace=%s  file=%s  lines=%s-%s",
                workspace_path, file_path, start_line or "start", end_line or "end")
    return await _with_tool_hooks(
        "get_file_content", get_file_content_impl,
        workspace_path=workspace_path, file_path=file_path,
        start_line=start_line, end_line=end_line, max_chars=max_chars,
    )


# ── Tool: search_health ──────────────────────────────────────────────────────
@mcp.tool()
async def search_health(workspace_path: str = ".") -> str:
    """
    Return a real-time diagnostic snapshot of the hybrid search engine
    for the given workspace.

    Reports:
      • Which backends are active (usearch/faiss, tantivy/python)
      • Which optional layers are enabled vs degraded (SCIP, GraphRAG,
        community, cross-encoder re-ranker, file watcher)
      • Index statistics (file count, chunk count, symbol count)
      • Per-layer latency from the most recent search() call

    Use this tool first when search quality or performance seems wrong.
    It will tell you exactly which layers are degraded and what to install
    to restore full performance.

    Returns:
        JSON with overall_health ('optimal' | 'degraded'), active_layers,
        degraded_layers, backends, index_stats, last_search_latency_ms.
    """
    import json as _json
    from pathlib import Path as _Path

    resolved = str(_Path(workspace_path).resolve())
    try:
        from cache.hybrid_search import get_hybrid_engine

        engine = get_hybrid_engine(resolved)
        diag = engine.get_diagnostics()

        # Annotate degraded layers with install hints
        install_map = {
            "usearch":      "pip install usearch>=2.9",
            "tantivy":      "pip install tantivy>=0.22.0",
            "rerankers":    "pip install 'rerankers[transformers]>=0.3.0'",
            "python-louvain":"pip install python-louvain>=0.16",
            "scip-python":  "pip install scip-python; cd <workspace> && scip-python index",
        }

        hints = {}
        for layer_msg in diag.get("degraded_layers", []):
            for pkg, cmd in install_map.items():
                if pkg.split("-")[0] in layer_msg.lower():
                    hints[pkg] = cmd
                    break

        diag["install_hints"] = hints
        diag["doc"] = (
            "Run `pip install ms-office-automation-mcp[search,community]` to activate "
            "all optional search layers at once."
        )
        return _json.dumps(diag, indent=2)
    except Exception as exc:
        return _json.dumps({
            "error": str(exc),
            "workspace_path": resolved,
            "overall_health": "unknown",
            "hint": "Workspace may not be indexed yet — call scan_workspace first.",
        }, indent=2)


# ── Tool: get_workspace_skeleton (agentic handoff) ────────────────────────────
@mcp.tool()
async def get_workspace_skeleton(
    workspace_path: str = ".",
    max_files: int = 80,
    include_symbols: bool = True,
) -> str:
    """
    Return a compressed structural map of a workspace (~5–15 KB JSON).

    USE THIS when you (the calling agent) need to reason about a codebase
    before generating a document — instead of opening dozens of source files
    yourself. Runs tree-sitter AST extraction + project triage locally and
    returns a token-efficient skeleton you can read in one shot.

    Returned payload:
      ecosystem, languages, frameworks, project_type, entry_points,
      file_tree, symbol_index (class/function names, no bodies),
      dependencies, quick_stats.

    Typical workflow:
      1) Call this tool to understand the codebase.
      2) Reason about what sections/slides/sheets the user needs.
      3) Call generate_document_from_skeleton(...) to render it.

    Do NOT use this if the user just said 'generate a doc for this project' —
    use scan_and_preview / scan_and_preview_ppt / scan_and_preview_excel
    instead; those run the full pipeline in one shot.

    Args:
        workspace_path:  Directory to analyse (default: cwd).
        max_files:       Cap on files included in the symbol index (default 80).
        include_symbols: Set False to skip per-file symbols (smaller payload).

    Returns:
        JSON string with the workspace skeleton, or {"error": "..."}.
    """
    logger.info("[tool] get_workspace_skeleton  path=%s  symbols=%s",
                workspace_path, include_symbols)
    return await _with_tool_hooks(
        "get_workspace_skeleton", get_workspace_skeleton_impl,
        workspace_path=workspace_path,
        max_files=max_files,
        include_symbols=include_symbols,
    )


# ── Tool: generate_document_from_skeleton (agentic handoff) ───────────────────
@mcp.tool()
async def generate_document_from_skeleton(
    skeleton_json: str,
    output_format: str = "word",
    doc_type: str = "Technical Specification",
    audience: str = "Development Team",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    style_hints: str = "",
    diagrams: str = "Auto",
) -> str:
    """
    Render a document using a workspace skeleton previously obtained from
    get_workspace_skeleton(). Runs the full design-agent + quality-gate
    pipeline server-side, so no source files have to flow through the
    calling agent's context.

    Use this AFTER get_workspace_skeleton when you have reasoned about
    what kind of document the user wants. The heavy lifting (RAG, smart
    content, reviewer agent) runs locally — you only pay for the small
    skeleton + final spec tokens.

    Args:
        skeleton_json:   JSON string previously returned by get_workspace_skeleton.
        output_format:   'word' | 'ppt' | 'excel' (default 'word').
        doc_type:        Document type label (e.g. 'Executive Summary',
                         'Architecture Overview', 'Sprint Review').
        audience:        Target audience (e.g. 'C-Suite / Leadership').
        status:          'Draft' or 'Final'.
        confidentiality: 'Public' | 'Internal Use Only' | 'Confidential' | 'Restricted'.
        style_hints:     Optional free-text (color/font) hints.
        diagrams:        Diagram preference ('Auto', 'All', 'None', etc.).

    Returns:
        Same preview-summary JSON as scan_and_preview*, including spec_json
        and a temp file path. The agent still needs to call approve_document
        when the user is happy.
    """
    logger.info("[tool] generate_document_from_skeleton  format=%s  doc_type=%s",
                output_format, doc_type)
    return await _with_tool_hooks(
        "generate_document_from_skeleton", generate_document_from_skeleton_impl,
        skeleton_json=skeleton_json,
        output_format=output_format,
        doc_type=doc_type,
        audience=audience,
        status=status,
        confidentiality=confidentiality,
        style_hints=style_hints,
        diagrams=diagrams,
    )


# ── Tool: create_word_document ────────────────────────────────────────────────
@mcp.tool()
async def create_word_document(
    content_json: str,
    output_filename: str = "document.docx",
    template_path: str = "",
    preset: str = "",
) -> str:
    """
    Create a professional Word document from a DocumentSpec JSON string.

    Generates a fully formatted .docx (python-docx) with cover page, a single
    auto-updating table of contents, headers/footers, page numbers, and styled
    body sections.

    Args:
        content_json:    JSON string matching the DocumentSpec schema
                         (output of generate_project_summary).
        output_filename: File name to save in the outputs/ directory.
        template_path:   Optional absolute path to a .dotx Word template.
        preset:          Optional theme preset name — one of: executive_blue,
                         modern_dark, corporate_green, elegant_purple,
                         minimal_mono, warm_orange. Sets colors/fonts; any
                         explicit `style` fields in content_json still win.

    Returns:
        JSON: {"success": true, "output_path": "…"} or {"success": false, "error": "…"}.
    """
    logger.info("[tool] create_word_document  output=%s", output_filename)
    return await _with_tool_hooks("create_word_document", create_word_document_impl, content_json=content_json, output_filename=output_filename, template_path=template_path, preset=preset)


# ── Tool: generate_project_report ─────────────────────────────────────────────
@mcp.tool()
async def generate_project_report(
    workspace_path: str = ".",
    output_filename: str = "project_report.docx",
) -> str:
    """
    Full pipeline: scan workspace → AI summary → Word document.

    This is the primary tool for generating a complete project report
    in a single step.  It chains scan_workspace, generate_project_summary,
    and create_word_document internally.

    Args:
        workspace_path:  Directory to analyse (default: current directory).
        output_filename: Name for the generated .docx file.

    Returns:
        JSON: {"success": true, "output_path": "…", "message": "…"}
        or    {"success": false, "error": "…"}.
    """
    logger.info(
        "[tool] generate_project_report  path=%s  output=%s",
        workspace_path,
        output_filename,
    )
    return await _with_tool_hooks("generate_project_report", generate_project_report_impl, workspace_path=workspace_path, output_filename=output_filename)


# ── Approval workflow tools ───────────────────────────────────────────────────

@mcp.tool()
async def scan_and_preview(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "Project Report",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "Auto",
    ctx: Context = None,
) -> str:
    """
    STEP 1 of Word approval workflow – scan workspace and render a preview.

    ⚠️ PRECONDITION (mandatory): Before calling this tool, you MUST have asked
    the user the 6 clarifying questions via vscode_askQuestions AND received
    their selections. Pass the selections as parameters below. If you have not
    asked the questions yet, STOP and ask them now.

    Scans the workspace, auto-builds a DocumentSpec using the user's choices,
    renders to a TEMPORARY file, and returns a full summary for review.

    Progress is reported via MCP progress notifications during execution.
    For user-visible progress in chat, prefer scan_and_preview_async instead —
    it returns a job_id immediately so you can poll get_progress(job_id).

    Args:
        workspace_path:  Directory to analyse.
        style_hints:     Gathered preferences, e.g. "green theme, Arial font".
        doc_type:        User's choice from Q2 (e.g. "Executive Summary",
                         "Technical Specification", "Architecture Overview").
        status:          "Draft" or "Final" (from Q4).
        confidentiality: Sensitivity level from Q5 (e.g. "Public", "Confidential").
        audience:        Target audience from Q3 (e.g. "C-Suite / Leadership").
        diagrams:        Diagram preference from Q8 (e.g. "Auto", "All", "None").

    Returns:
        JSON preview summary with spec_json, quality scores, and instructions.
    """
    logger.info("[tool] scan_and_preview  path=%s doc_type=%s status=%s", workspace_path, doc_type, status)
    return await _with_tool_hooks(
        "scan_and_preview", scan_and_preview_impl,
        workspace_path=workspace_path, style_hints=style_hints,
        doc_type=doc_type, status=status, confidentiality=confidentiality,
        audience=audience, diagrams=diagrams,
        ctx=ctx,
    )


@mcp.tool()
async def scan_and_preview_async(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "Project Report",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "Auto",
) -> str:
    """
    Background variant of scan_and_preview — returns job_id IMMEDIATELY.

    Use this instead of scan_and_preview when you want to show the user
    real-time progress in the chat while the scan runs.

    Workflow:
      1. Call scan_and_preview_async → get job_id instantly
      2. Tell user: "Scan started — tracking progress…"
      3. Loop: call get_progress(job_id) every 5-10 seconds, show each
         stage message and percentage to the user in the chat
      4. When status == "completed", call get_scan_result(job_id) to
         retrieve the full preview result (same JSON as scan_and_preview)
      5. Continue with approve_document / preview_document as normal

    Progress stages shown by get_progress():
      10% — Scanning workspace files
      20% — Found N files, building code graph
      30% — Indexing code symbols (AST + hybrid search)
      50% — Content built, running quality gate
      55% — Scoring sections
      70% — Quality gate done, generating preview
      85% — Rendering document
     100% — Preview ready

    Args: same as scan_and_preview.

    Returns:
        {"job_id": "...", "status": "started", "message": "...poll instructions..."}
    """
    import asyncio as _asyncio
    import json as _json
    from core.progress import new_job, fail_job
    from tools.preview_tools import scan_and_preview_with_quality_impl

    _log_activity(f">>> TOOL START: scan_and_preview_async  workspace={workspace_path!r}")
    job_id = new_job("scan_and_preview_async", str(workspace_path))

    async def _run() -> None:
        try:
            await scan_and_preview_with_quality_impl(
                workspace_path=workspace_path,
                style_hints=style_hints,
                doc_type="word",
                user_doc_type=doc_type,
                user_status=status,
                user_confidentiality=confidentiality,
                user_audience=audience,
                user_diagrams=diagrams,
                ctx=None,          # no ctx — background tasks can't use the request context
                _job_id=job_id,    # reuse pre-created job so poll returns progress
                creative_theme=creative_theme,
            )
        except Exception as exc:
            fail_job(job_id, str(exc))

    _asyncio.create_task(_run())

    return _json.dumps({
        "job_id": job_id,
        "status": "started",
        "message": (
            f"Background scan started (job_id='{job_id}'). "
            f"Call get_progress('{job_id}') every 5-10 seconds to show the user what's happening. "
            f"When status='completed', call get_scan_result('{job_id}') to retrieve the full preview."
        ),
    }, indent=2)


@mcp.tool()
async def get_scan_result(job_id: str) -> str:
    """
    Retrieve the full preview result for a completed scan_and_preview_async job.

    Call this after get_progress(job_id) returns status='completed'.
    The returned JSON is identical to what scan_and_preview would have returned —
    it contains spec_json, md_preview_path, quality_score, temp_path, and
    instructions for the approve_document step.

    Args:
        job_id: The job_id returned by scan_and_preview_async.

    Returns:
        Full preview JSON (same schema as scan_and_preview), or an error dict
        if the job is not yet complete, was not found, or failed.
    """
    import json as _json
    from core.progress import get_progress_snapshot, get_result

    _log_activity(f">>> TOOL START: get_scan_result  job_id={job_id!r}")
    snapshot = get_progress_snapshot(job_id)
    if snapshot is None:
        return _json.dumps({
            "error": f"Job '{job_id}' not found. Jobs expire after 10 minutes.",
        })

    status = snapshot.get("status")
    if status == "running":
        pct = snapshot.get("current_percent", 0)
        msg = snapshot["events"][-1]["message"] if snapshot.get("events") else "…"
        return _json.dumps({
            "error": "job_still_running",
            "current_percent": pct,
            "current_stage": msg,
            "message": f"Scan is still running ({pct}% — {msg}). Call get_progress('{job_id}') to poll.",
        })

    if status == "failed":
        return _json.dumps({
            "error": "job_failed",
            "detail": snapshot.get("final_message", "Unknown error"),
        })

    result = get_result(job_id)
    if result is None:
        return _json.dumps({
            "error": "result_not_stored",
            "message": "Job completed but result was not stored. This should not happen — please report.",
        })

    return result


@mcp.tool()
async def preview_document(content_json: str) -> str:
    """
    STEP 1b – render a custom DocumentSpec to a temporary preview file.

    Use this when the user has requested changes after reviewing a
    scan_and_preview result.  Modify the spec_json from the previous
    preview and pass it here to generate a revised preview.

    Does NOT save anything to Downloads.

    Args:
        content_json: JSON string matching the DocumentSpec schema.
                      Modify style.accent_color, sections, title, etc. as needed.

    Returns:
        JSON preview summary with new temp_path and updated details.
    """
    logger.info("[tool] preview_document")
    return await _with_tool_hooks("preview_document", preview_document_impl, content_json=content_json)


@mcp.tool()
async def approve_document(
    temp_path: str,
    output_filename: str = "project_report.docx",
) -> str:
    """
    STEP 2 of approval workflow – user approved, save to Downloads.

    Copies the temporary preview file to the Downloads folder.
    If a file with the same name already exists it is NOT overwritten –
    a versioned copy is created automatically (report_v2.docx, etc.).

    Args:
        temp_path:       The temp_path value from scan_and_preview / preview_document.
        output_filename: Desired filename in Downloads.

    Returns:
        JSON: {"success": true, "output_path": "…", "filename": "…", "message": "…"}
    """
    logger.info("[tool] approve_document  file=%s", output_filename)
    return await _with_tool_hooks("approve_document", approve_document_impl, temp_path=temp_path, output_filename=output_filename)


# ── PowerPoint tools ──────────────────────────────────────────────────────────

@mcp.tool()
async def create_ppt_document(
    content_json: str,
    output_filename: str = "presentation.pptx",
    template_path: str = "",
) -> str:
    """
    Create a professional PowerPoint presentation from a PresentationSpec JSON string.

    Uses Microsoft PowerPoint COM automation (pywin32) to generate a fully
    formatted .pptx with title slide, content slides, speaker notes, and styling.

    Args:
        content_json:    JSON string matching the PresentationSpec schema.
        output_filename: File name to save in Downloads.
        template_path:   Optional absolute path to a .potx template.

    Returns:
        JSON: {"success": true, "output_path": "…"} or {"success": false, "error": "…"}.
    """
    logger.info("[tool] create_ppt_document  output=%s", output_filename)
    return await _with_tool_hooks("create_ppt_document", create_ppt_document_impl, content_json=content_json, output_filename=output_filename, template_path=template_path)


@mcp.tool()
async def scan_and_preview_ppt(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "Project Overview Deck",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "Auto",
    creative_theme: str = "",
) -> str:
    """
    STEP 1 of PPT approval workflow – scan workspace and render a PowerPoint preview.

    ⚠️ PRECONDITION (mandatory): Before calling this tool, you MUST have asked
    the user the 6 clarifying questions via vscode_askQuestions AND received
    their selections. Pass the selections as parameters below.

    Scans the workspace, auto-builds a PresentationSpec, renders to TEMP.

    Args:
        workspace_path:  Directory to analyse.
        style_hints:     Gathered preferences, e.g. "green theme, Arial font".
        doc_type:        Deck type from Q2 (e.g. "Executive Briefing").
        status:          "Draft" or "Final" (from Q4).
        confidentiality: Sensitivity level from Q5.
        audience:        Target audience from Q3.
        diagrams:        Diagram preference from Q8.

    Returns:
        JSON preview summary.
    """
    logger.info("[tool] scan_and_preview_ppt  path=%s doc_type=%s", workspace_path, doc_type)
    return await _with_tool_hooks(
        "scan_and_preview_ppt", scan_and_preview_ppt_impl,
        workspace_path=workspace_path, style_hints=style_hints,
        doc_type=doc_type, status=status, confidentiality=confidentiality,
        audience=audience, diagrams=diagrams,
    )


@mcp.tool()
async def preview_ppt_document(content_json: str) -> str:
    """
    STEP 1b – render a custom PresentationSpec to a temporary preview .pptx.

    Use this when the user requests changes after reviewing a
    scan_and_preview_ppt result.

    Args:
        content_json: JSON string matching the PresentationSpec schema.

    Returns:
        JSON preview summary with new temp_path and updated details.
    """
    logger.info("[tool] preview_ppt_document")
    return await _with_tool_hooks("preview_ppt_document", preview_ppt_document_impl, content_json=content_json)


# ── Excel tools ───────────────────────────────────────────────────────────────

@mcp.tool()
async def create_excel_document(
    content_json: str,
    output_filename: str = "spreadsheet.xlsx",
    template_path: str = "",
) -> str:
    """
    Create a professional Excel workbook from a SpreadsheetSpec JSON string.

    Uses Microsoft Excel COM automation (pywin32) to generate a fully
    formatted .xlsx with styled headers, auto-filters, freeze panes,
    alternating row colors, totals rows, and multiple worksheets.

    Args:
        content_json:    JSON string matching the SpreadsheetSpec schema.
        output_filename: File name to save in Downloads.
        template_path:   Optional absolute path to a .xltx template.

    Returns:
        JSON: {"success": true, "output_path": "…"} or {"success": false, "error": "…"}.
    """
    logger.info("[tool] create_excel_document  output=%s", output_filename)
    return await _with_tool_hooks("create_excel_document", create_excel_document_impl, content_json=content_json, output_filename=output_filename, template_path=template_path)


@mcp.tool()
async def scan_and_preview_excel(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "File / Code Inventory",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "None",
) -> str:
    """
    STEP 1 of Excel approval workflow – scan workspace and render an Excel preview.

    ⚠️ PRECONDITION (mandatory): Before calling this tool, you MUST have asked
    the user the 6 clarifying questions via vscode_askQuestions AND received
    their selections. Pass the selections as parameters below.

    Scans the workspace, auto-builds a SpreadsheetSpec, renders to TEMP.

    Args:
        workspace_path:  Directory to analyse.
        style_hints:     Gathered preferences, e.g. "green theme".
        doc_type:        Workbook type from Q2 (e.g. "File / Code Inventory").
        status:          "Draft" or "Final" (from Q4).
        confidentiality: Sensitivity level from Q5.
        audience:        Target audience from Q3.
        diagrams:        Diagram preference from Q8 (usually "None" for Excel).

    Returns:
        JSON preview summary.
    """
    logger.info("[tool] scan_and_preview_excel  path=%s doc_type=%s", workspace_path, doc_type)
    return await _with_tool_hooks(
        "scan_and_preview_excel", scan_and_preview_excel_impl,
        workspace_path=workspace_path, style_hints=style_hints,
        doc_type=doc_type, status=status, confidentiality=confidentiality,
        audience=audience, diagrams=diagrams,
    )


@mcp.tool()
async def preview_excel_document(content_json: str) -> str:
    """
    STEP 1b – render a custom SpreadsheetSpec to a temporary preview .xlsx.

    Use this when the user requests changes after reviewing a
    scan_and_preview_excel result.

    Args:
        content_json: JSON string matching the SpreadsheetSpec schema.

    Returns:
        JSON preview summary with new temp_path and updated details.
    """
    logger.info("[tool] preview_excel_document")
    return await _with_tool_hooks("preview_excel_document", preview_excel_document_impl, content_json=content_json)


# ── Tool: health_check ────────────────────────────────────────────────────────
@mcp.tool()
async def health_check() -> str:
    """
    Run a full health check of the MCP server.

    Returns JSON with status (healthy/degraded/unhealthy), individual
    subsystem checks, uptime, and memory usage.
    """
    import asyncio
    import dataclasses
    import json as _json
    from core.health import HealthStatus
    _log_activity(">>> TOOL START: health_check")
    loop = asyncio.get_running_loop()
    result = await loop.run_in_executor(None, HealthStatus.check_all)
    _log_activity(f"<<< TOOL DONE:  health_check  status={result.status}")
    return _json.dumps(dataclasses.asdict(result), indent=2)


# ── Tool: get_metrics ─────────────────────────────────────────────────────────
@mcp.tool()
async def get_server_metrics() -> str:
    """
    Return internal server metrics (counters, histograms with percentiles, gauges).

    Useful for diagnosing performance issues or monitoring scan/render times.
    """
    import json as _json
    from core.metrics import get_metrics
    return _json.dumps(get_metrics().summary(), indent=2)


# ── Tool: get_progress ────────────────────────────────────────────────────────
@mcp.tool()
async def get_progress(job_id: str) -> str:
    """
    Poll the progress of a long-running operation by its job_id.

    job_id is returned in the response of scan_and_preview, scan_and_preview_ppt,
    scan_and_preview_excel, and other long-running tools.

    The response includes:
      - status: "running" | "completed" | "failed"
      - current_percent: 0-100
      - elapsed_s: seconds since the job started
      - events: list of progress events with stage, message, percent, elapsed_s

    Args:
        job_id: The 8-character job identifier returned by the tool call.

    Returns:
        JSON snapshot of the job's current progress, or {"error": "…"} if not found.
    """
    import json as _json
    from core.progress import get_progress_snapshot
    snapshot = get_progress_snapshot(job_id)
    if snapshot is None:
        return _json.dumps({
            "error": f"Job '{job_id}' not found. "
                     "Jobs expire after 10 minutes. "
                     "Only jobs started during this server session are tracked."
        })
    pct = snapshot.get("current_percent", 0)
    status_str = snapshot.get("status", "?")
    _log_activity(f"    get_progress({job_id})  {status_str}  {pct}%")
    return _json.dumps(snapshot, indent=2)


# ── Tool: list_jobs ───────────────────────────────────────────────────────────
@mcp.tool()
async def list_jobs(status_filter: str = "") -> str:
    """
    List all tracked jobs (active and recently completed).

    Useful for monitoring multiple concurrent operations or reviewing
    what ran in this server session.

    Args:
        status_filter: Optional — "running", "completed", or "failed".
                       Leave empty to list all jobs.

    Returns:
        JSON array of job summaries, newest first.
    """
    import json as _json
    from core.progress import get_tracker
    jobs = get_tracker().list_jobs(status=status_filter or None)
    return _json.dumps({"jobs": jobs, "total": len(jobs)}, indent=2)


# ── Utility tools ─────────────────────────────────────────────────────────────

@mcp.tool()
async def export_as_pdf(
    source_path: str,
    output_filename: str = "",
) -> str:
    """
    Convert an Office document to PDF via COM automation.

    Accepts any file produced by this server (.docx, .pptx, .xlsx) —
    either a temp preview path or an already-approved Downloads path.
    The PDF is saved to ~/Downloads (for temp files) or alongside the
    source file (for already-saved files).

    Args:
        source_path:     Absolute path to the .docx, .pptx, or .xlsx file.
        output_filename: Optional PDF filename override (default: same stem + .pdf).

    Returns:
        JSON: {"success": true, "pdf_path": "…", "filename": "…", "file_size_kb": …}
    """
    logger.info("[tool] export_as_pdf  source=%s", source_path)
    return await _with_tool_hooks("export_as_pdf", export_as_pdf_impl, source_path=source_path, output_filename=output_filename)


@mcp.tool()
async def rasterize_pdf(
    pdf_path: str,
    output_dir: str = "",
    dpi: int = 150,
    pages: str = "",
    max_pages: int = 50,
) -> str:
    """
    Rasterize a PDF into per-page PNG images — the "see-it" half of the
    render → rasterize → inspect verification loop.

    Pair with `export_as_pdf`: convert a .docx/.pptx/.xlsx to PDF, rasterize it
    here, then open the returned PNG paths to visually confirm the final layout
    (page breaks, table widths, figure placement, font fallback). This catches
    layout bugs — overflow, clipped tables, missing-glyph "tofu" boxes — that are
    invisible when working at the document-spec level.

    100% local, API-free (PyMuPDF). Also returns the document's page count.

    Args:
        pdf_path:   Absolute path to a .pdf file.
        output_dir: Folder for the PNGs. Omit to use "<pdf_stem>_pages/" beside the PDF.
        dpi:        Resolution, clamped 36–400 (default 150; use 300 for print checks).
        pages:      1-based page spec like "1-3", "2", "1,4,7". Omit for all pages.
        max_pages:  Safety cap on pages rendered per call (default 50).

    Returns:
        JSON: {"success", "page_count", "rendered", "dpi", "output_dir",
               "images": [{"page", "path", "width_px", "height_px"}],
               "truncated", "warnings"}
    """
    logger.info("[tool] rasterize_pdf  pdf=%s  dpi=%d", pdf_path, dpi)
    return await _with_tool_hooks(
        "rasterize_pdf", rasterize_pdf_impl,
        pdf_path=pdf_path, output_dir=output_dir, dpi=dpi,
        pages=pages, max_pages=max_pages,
    )


@mcp.tool()
async def open_document(file_path: str) -> str:
    """
    Open a document in its native application (Word / PowerPoint / Excel / PDF viewer).

    Uses the Windows shell default app association — same as double-clicking
    in Explorer.  Works for any file type (.docx, .pptx, .xlsx, .pdf).

    Args:
        file_path: Absolute path to the file to open.

    Returns:
        JSON: {"success": true, "message": "…"}
    """
    logger.info("[tool] open_document  path=%s", file_path)
    return await _with_tool_hooks("open_document", open_document_impl, file_path=file_path)


@mcp.tool()
async def list_recent_documents() -> str:
    """
    List recently generated documents in two categories:

    1. Pending previews — temp files awaiting approval in %TEMP%/ms-word-mcp/previews/
    2. Saved documents  — approved files in ~/Downloads

    Returns:
        JSON with "pending_previews", "saved_documents" arrays, and a summary.
    """
    logger.info("[tool] list_recent_documents")
    return await _with_tool_hooks("list_recent_documents", list_recent_documents_impl)


@mcp.tool()
async def list_themes() -> str:
    """
    Enumerate all available professional design themes.

    Returns color palettes (Executive, Client, Modern, Corporate, Minimal, Warm),
    typography stacks (Executive, Client, Modern, Technical, Classic), and
    audience profiles (pre-built palette + typography combos).

    Use the theme names in style_hints when calling scan_and_preview* tools:
      style_hints="executive theme"  or  "use warm palette, classic typography"

    Returns:
        JSON with "color_palettes", "typography_stacks", "audience_profiles", and usage hint.
    """
    logger.info("[tool] list_themes")
    return await _with_tool_hooks("list_themes", list_themes_impl)


@mcp.tool()
async def clear_cache() -> str:
    """
    Delete the SQLite workspace cache and the RAG state pickle.

    Safe to call at any time — the server rebuilds automatically on the next
    scan request.  Use when the cache seems stale after a large refactor, or
    when scan_and_preview keeps returning outdated content.

    Returns:
        JSON summary of deleted files and total disk space freed.
    """
    logger.info("[tool] clear_cache")
    return await _with_tool_hooks("clear_cache", clear_cache_impl)


@mcp.tool()
async def cancel_preview(temp_path: str) -> str:
    """
    Discard a pending preview file and free disk space.

    Call this when the user decides to abandon a document workflow without
    approving it.  Only files inside the known preview temp directory can be
    cancelled — this prevents accidental deletion of other files.

    Args:
        temp_path: The temp_path returned by scan_and_preview / preview_document
                   / scan_and_preview_ppt / scan_and_preview_excel.

    Returns:
        JSON: {"success": true, "message": "…", "freed_kb": …}
    """
    logger.info("[tool] cancel_preview  path=%s", temp_path)
    return await _with_tool_hooks("cancel_preview", cancel_preview_impl, temp_path=temp_path)


# ── Chart & provenance tools ─────────────────────────────────────────────────

@mcp.tool()
async def generate_chart(
    data_json: str,
    chart_type: str = "bar",
    title: str = "",
    xlabel: str = "",
    ylabel: str = "",
    color_palette: str = "corporate",
    output_filename: str = "",
    width_inches: float = 10.0,
    height_inches: float = 6.0,
    dpi: int = 150,
) -> str:
    """
    Generate a publication-quality PNG chart from JSON data using matplotlib.

    No internet connection or API key required.

    Supported chart types:
        bar, horizontal_bar, line, pie, area, scatter, grouped_bar, stacked_bar

    Data format (single-series):
        {"labels": ["Jan","Feb","Mar"], "values": [10,20,15], "label": "Revenue"}

    Data format (multi-series):
        {"labels": ["Q1","Q2"], "datasets": [{"label": "2025", "values": [100,150]}]}

    Args:
        data_json:       JSON string with chart data.
        chart_type:      Chart type (bar, line, pie, area, scatter, grouped_bar, stacked_bar, horizontal_bar).
        title:           Chart title shown above the chart.
        xlabel:          X-axis label.
        ylabel:          Y-axis label.
        color_palette:   One of: corporate, executive, modern, warm, minimal, client.
        output_filename: PNG filename (auto-generated from title if omitted).
        width_inches:    Chart width (default 10).
        height_inches:   Chart height (default 6).
        dpi:             Resolution — 150 dpi for screen/Office, 300 dpi for print.

    Returns:
        JSON: {"success": true, "chart_path": "…", "file_size_kb": …, "message": "…"}
    """
    logger.info("[tool] generate_chart  type=%s", chart_type)
    return await _with_tool_hooks(
        "generate_chart", generate_chart_impl,
        data_json=data_json, chart_type=chart_type, title=title, xlabel=xlabel, ylabel=ylabel,
        color_palette=color_palette, output_filename=output_filename,
        width_inches=width_inches, height_inches=height_inches, dpi=dpi,
    )


@mcp.tool()
async def embed_chart_in_document(
    document_path: str,
    chart_image_path: str,
    width_inches: float = 6.0,
    caption: str = "",
    slide_index: int = 0,
    sheet_name: str = "",
    anchor_cell: str = "A1",
) -> str:
    """
    Embed a chart image (PNG/JPG) into an existing Office document via COM.

    Supports .docx (Word), .pptx (PowerPoint), and .xlsx (Excel).

    • Word:  chart appended at the end of the document with optional caption.
    • PPT:   chart placed on the specified slide (default: last slide).
    • Excel: chart anchored to the specified cell in the specified sheet.

    Args:
        document_path:    Absolute path to the target .docx / .pptx / .xlsx file.
        chart_image_path: Path returned by generate_chart (or any PNG/JPG file).
        width_inches:     Desired image width in the document (default 6 in).
        caption:          Optional caption below the chart (Word only).
        slide_index:      Slide number for PPT (0 = last slide).
        sheet_name:       Sheet name for Excel ("" = first sheet).
        anchor_cell:      Top-left cell for image placement in Excel (default "A1").

    Returns:
        JSON: {"success": true, "message": "…", "document_path": "…"}
    """
    logger.info("[tool] embed_chart_in_document  doc=%s", document_path)
    return await _with_tool_hooks(
        "embed_chart_in_document", embed_chart_in_document_impl,
        document_path=document_path, chart_image_path=chart_image_path,
        width_inches=width_inches, caption=caption,
        slide_index=slide_index, sheet_name=sheet_name, anchor_cell=anchor_cell,
    )


@mcp.tool()
async def annotate_excel_cells(
    document_path: str,
    annotations_json: str,
) -> str:
    """
    Apply data-provenance color coding to Excel cells via COM.

    Color-codes cells to indicate how trustworthy each value is, and attaches
    a comment with the source reference so reviewers can trace data lineage.

    Confidence color scheme:
        "verified"   → light green (#E8F5E9)  — confirmed from a source file
        "inferred"   → pale yellow (#FFF9C4)  — derived from context / RAG
        "unverified" → light red   (#FFEBEE)  — needs manual confirmation

    Args:
        document_path:    Absolute path to an .xlsx file (must not be open in Excel).
        annotations_json: JSON array of annotation objects, each with keys:
                            sheet      – worksheet name (default: first sheet)
                            cell       – cell reference, e.g. "B2" or "A1:D1"
                            confidence – "verified" | "inferred" | "unverified"
                            source     – optional source reference string
                            note       – optional extra note text

    Example annotations_json:
        [
          {"sheet": "All Files", "cell": "B2", "confidence": "verified",
           "source": "main.py", "note": "Direct scan result"},
          {"sheet": "All Files", "cell": "C2", "confidence": "inferred",
           "source": "RAG context"}
        ]

    Returns:
        JSON: {"success": true, "annotated": N, "message": "…"}
    """
    logger.info("[tool] annotate_excel_cells  doc=%s", document_path)
    return await _with_tool_hooks(
        "annotate_excel_cells", annotate_excel_cells_impl,
        document_path=document_path, annotations_json=annotations_json,
    )


# ── Document registry tools ───────────────────────────────────────────────────

@mcp.tool()
async def search_documents(
    query: str,
    file_type: str = "",
    limit: int = 20,
) -> str:
    """
    Full-text search across all documents generated by this server.

    Uses SQLite FTS5 (BM25 ranking) to search across filename, title,
    doc_type, tags, and summary.  Documents are automatically registered
    when saved via approve_document.

    Args:
        query:     Search terms (e.g. "Q3 Revenue" or "status report finance").
        file_type: Optional filter: "docx", "pptx", "xlsx", "pdf", or "" for all.
        limit:     Max results to return (default 20).

    Returns:
        JSON with "results" array (id, filename, path, type, title, tags,
        summary, file_size_kb, created_at, file_exists) and "total_found".
    """
    logger.info("[tool] search_documents  query=%s", query)
    return await _with_tool_hooks(
        "search_documents", search_documents_impl,
        query=query, file_type=file_type, limit=limit,
    )


@mcp.tool()
async def list_all_documents(
    file_type: str = "",
    limit: int = 50,
) -> str:
    """
    List all documents in the registry, newest first.

    Documents are registered automatically when saved via approve_document.
    Use register_document to enrich entries with title, tags, and summaries.

    Args:
        file_type: Optional filter: "docx", "pptx", "xlsx", "pdf", or "" for all.
        limit:     Max documents to return (default 50).

    Returns:
        JSON with "documents" array and registry statistics (total, by_type, total_size_mb).
    """
    logger.info("[tool] list_all_documents  type=%s", file_type)
    return await _with_tool_hooks(
        "list_all_documents", list_all_documents_impl,
        file_type=file_type, limit=limit,
    )


@mcp.tool()
async def register_document(
    file_path: str,
    title: str = "",
    doc_type: str = "",
    tags: str = "",
    summary: str = "",
) -> str:
    """
    Manually register or enrich a document in the registry.

    Call this right after approve_document to attach rich metadata that
    approve_document doesn't have (title, doc_type, tags, summary).
    Can also register documents created outside this server.

    If the file is already registered, only non-empty fields are updated
    (existing values are preserved).

    Args:
        file_path: Absolute path to a .docx / .pptx / .xlsx / .pdf file.
        title:     Human-readable title (e.g. "Q3 Status Report").
        doc_type:  Category (e.g. "Status Report", "Technical Spec", "Sprint Review").
        tags:      Comma-separated keywords (e.g. "Q3,Revenue,Finance,Confidential").
        summary:   One-paragraph description of the document's content.

    Returns:
        JSON: {"success": true, "message": "…", "id": …}
    """
    logger.info("[tool] register_document  path=%s", file_path)
    return await _with_tool_hooks(
        "register_document", register_document_impl,
        file_path=file_path, title=title, doc_type=doc_type, tags=tags, summary=summary,
    )


# ── Native diagram tool ───────────────────────────────────────────────────────

@mcp.tool()
async def create_diagram(
    document_path: str,
    diagram_json: str,
    slide_index: int = 0,
    title: str = "",
    layout: str = "top_down",
    node_width: float = 120.0,
    node_height: float = 50.0,
    accent_color: str = "#1E3A5F",
) -> str:
    """
    Add a fully editable native shapes diagram to a Word or PowerPoint document.

    Unlike embedded PNG images, the resulting diagram uses Office's own shape
    objects — every node and connector is individually editable, resizable, and
    re-styleable directly in Word/PowerPoint without touching the code.

    Supported node shapes:
        rect, rectangle, rounded, rounded_rect (default),
        oval, circle, diamond, decision, parallelogram, hexagon, cylinder

    Diagram JSON format:
        {
          "layout": "top_down",
          "nodes": [
            {"id": "A", "label": "Start",   "shape": "oval"},
            {"id": "B", "label": "Process", "shape": "rect"},
            {"id": "C", "label": "Valid?",  "shape": "diamond"}
          ],
          "edges": [
            {"from": "A", "to": "B", "label": ""},
            {"from": "B", "to": "C", "label": "check"},
            {"from": "C", "to": "B", "label": "retry"}
          ]
        }

    Semantic colour defaults (override with node "color"):
        oval / circle   → light green  (start/end terminals)
        diamond         → pale yellow  (decision nodes)
        parallelogram   → pale blue    (input/output)
        everything else → light blue   (process nodes)

    Args:
        document_path: Absolute path to target .docx or .pptx file.
        diagram_json:  JSON string with nodes and edges (see format above).
        slide_index:   PPT only — slide to add diagram to (0 = last slide).
        title:         Optional title label drawn above the diagram.
        layout:        "top_down" (default) or "left_right".
        node_width:    Node box width in points (default 120 ≈ 1.67 in).
        node_height:   Node box height in points (default 50 ≈ 0.69 in).
        accent_color:  Hex color for node borders and connectors (default: navy).

    Returns:
        JSON: {"success": true, "nodes": N, "edges": N, "slide": N, "message": "…"}
    """
    logger.info("[tool] create_diagram  doc=%s  nodes/edges in json", document_path)
    return await _with_tool_hooks(
        "create_diagram", create_diagram_impl,
        document_path=document_path, diagram_json=diagram_json,
        slide_index=slide_index, title=title, layout=layout,
        node_width=node_width, node_height=node_height, accent_color=accent_color,
    )


# ── Mermaid diagram tools ─────────────────────────────────────────────────────

@mcp.tool()
async def render_mermaid_preview(
    code: str,
    output_path: str = "",
    accent_color: str = "#2563EB",
    dpi: int = 200,
) -> str:
    """
    Parse a Mermaid diagram and render it to a standalone PNG (no document required).

    100% local, API-free pipeline:
        Mermaid text → pure-Python parser → IR → layout → Pillow PNG

    Supported diagram types:
        - flowchart / graph  (TD, LR, TB, RL, BT)
        - sequenceDiagram     (sync/async/return messages, self-calls)
        - classDiagram        (members, visibility, all relation kinds)
        - stateDiagram / stateDiagram-v2
        - erDiagram           (entities + cardinality)
        - journey             (sections + scored tasks)
        - pie                 (slices with auto-percentages and legend)
        - mindmap             (indent-based hierarchy)

    Args:
        code: Raw Mermaid source (without ```mermaid fences).
              Example: "flowchart LR\\n A[Start] --> B{OK?} --> C[End]"
        output_path: Where to save the PNG. Omit for a temp file.
        accent_color: Hex color "#RRGGBB" used as the diagram theme accent.
        dpi: Output resolution (default 200; bump to 300 for print).

    Returns:
        JSON: {"success", "output_path", "size_kb", "diagram_kind", "node_count",
               "edge_count", "warnings"}
    """
    logger.info("[tool] render_mermaid_preview  out=%s", output_path or "<temp>")
    return await _with_tool_hooks(
        "render_mermaid_preview", render_mermaid_preview_impl,
        code=code, output_path=output_path,
        accent_color=accent_color, dpi=dpi,
    )


@mcp.tool()
async def embed_mermaid_in_document(
    document_path: str,
    code: str,
    caption: str = "",
    accent_color: str = "#2563EB",
    width_inches: float = 6.5,
    slide_title: str = "Diagram",
    as_image: bool = False,
) -> str:
    """
    Embed a Mermaid diagram into an existing .docx or .pptx file (in place).

    Behaviour by extension:
      .docx  → renders to PNG and appends as a centered figure with optional caption
      .pptx  → appends a new slide containing the diagram as native, editable shapes
               (rectangles, diamonds, ellipses, connectors, text frames — fully editable
               in PowerPoint, not a flattened image)

    The diagram theme is derived from `accent_color` and matches the rest of the
    project's monochromatic palette.

    Args:
        document_path: Absolute path to an existing .docx or .pptx file.
        code: Raw Mermaid source (without ```mermaid fences).
        caption: Optional caption shown beneath the diagram.
        accent_color: Hex "#RRGGBB" for theme.
        width_inches: Word only — picture width (1.0 to 7.0). Ignored for PPT.
        slide_title: PPT only — title shown at the top of the new diagram slide.
        as_image: PPT only — when True, insert a high-quality Mermaid.js-rendered
                  PNG (accurate auto-layout) instead of native editable shapes.

    Returns:
        JSON: {"success", "target", "type" ("docx"|"pptx"), "diagram_kind", ...}
    """
    logger.info("[tool] embed_mermaid_in_document  doc=%s", document_path)
    return await _with_tool_hooks(
        "embed_mermaid_in_document", embed_mermaid_in_document_impl,
        document_path=document_path, code=code, caption=caption,
        accent_color=accent_color, width_inches=width_inches,
        slide_title=slide_title, as_image=as_image,
    )


# ── Document intelligence tools ───────────────────────────────────────────────

@mcp.tool()
async def update_document_metadata(
    file_path: str,
    title: str = "",
    author: str = "",
    company: str = "",
    subject: str = "",
    keywords: str = "",
    category: str = "",
    comments: str = "",
) -> str:
    """
    Set Office BuiltInDocumentProperties on a Word, PowerPoint, or Excel file.

    Updated properties appear in:
      • Windows Explorer Details pane
      • SharePoint / OneDrive metadata columns
      • Office File > Info panel
      • Windows Search index

    Call this right after approve_document (or register_document) to make every
    saved document a first-class, searchable, properly attributed asset.

    Only non-empty arguments are written — existing values are preserved for
    any field left blank.

    Args:
        file_path: Absolute path to a .docx / .pptx / .xlsx file.
        title:     Document title (e.g. "Q3 2025 Status Report").
        author:    Author name.
        company:   Company / organisation name.
        subject:   Subject or department (e.g. "Engineering").
        keywords:  Comma-separated tags (e.g. "Q3,Finance,Confidential").
        category:  Document category (e.g. "Status Report").
        comments:  Free-text comments shown in the Office Properties dialog.

    Returns:
        JSON: {"success": true, "updated": ["Title", …], "message": "…"}
    """
    logger.info("[tool] update_document_metadata  path=%s", file_path)
    return await _with_tool_hooks(
        "update_document_metadata", update_document_metadata_impl,
        file_path=file_path, title=title, author=author, company=company,
        subject=subject, keywords=keywords, category=category, comments=comments,
    )


@mcp.tool()
async def add_related_documents(
    file_path: str,
    query: str = "",
    max_related: int = 5,
    section_title: str = "Related Documents",
) -> str:
    """
    Append a "Related Documents" section (Word) or slide (PPT) from the registry.

    Searches the document registry (SQLite FTS5) for the most relevant previously
    generated documents and embeds a live cross-reference:

      • Word  (.docx) → page break + Heading + styled table (Title | Type | Date | Path)
                         with clickable hyperlinks on each file path
      • PPT   (.pptx) → new slide at end with a formatted document list

    This transforms standalone documents into a connected "project workspace" —
    every document carries a map of its sibling documents.

    Typical post-approve workflow:
        approve_document(temp_path, "q3_report.docx")
        register_document(output_path, title="Q3 Report", tags="Q3,Finance")
        add_related_documents(output_path, query="Q3 Finance")

    Args:
        file_path:     Absolute path to a .docx or .pptx file.
        query:         FTS5 search query (e.g. "Q3 Revenue"). Defaults to filename stem.
        max_related:   Max related documents to include (default 5).
        section_title: Title of the appended section/slide (default: "Related Documents").

    Returns:
        JSON: {"success": true, "related_count": N, "related": […], "message": "…"}
    """
    logger.info("[tool] add_related_documents  path=%s  query=%s", file_path, query)
    return await _with_tool_hooks(
        "add_related_documents", add_related_documents_impl,
        file_path=file_path, query=query, max_related=max_related, section_title=section_title,
    )


# ── Security audit tool ──────────────────────────────────────────────────────

@mcp.tool()
async def security_audit_log(
    level: str = "",
    limit: int = 20,
) -> str:
    """
    View the security interceptor's audit log and threat summary.

    Every tool call is inspected by the security interceptor before execution.
    This tool lets you review what was blocked, flagged, or allowed.

    Use this when:
      • A tool call was blocked and you want to understand why
      • You want to verify no suspicious activity occurred
      • You need to show the user a security posture summary

    Args:
        level:  Filter by threat level: "block", "review", "safe", or "" for all.
        limit:  Max entries to return (default 20, max 100).

    Returns:
        JSON with "summary" (aggregate counts) and "recent_events" (audit entries).
    """
    import json as _json
    from core.security_interceptor import get_interceptor

    interceptor = get_interceptor()
    limit = min(max(limit, 1), 100)

    return _json.dumps({
        "summary": interceptor.get_threat_summary(),
        "recent_events": interceptor.get_audit_log(limit=limit, level=level or None),
    }, indent=2)


# ── Tool: scan_remote_repo ────────────────────────────────────────────────────
@mcp.tool()
async def scan_remote_repo(
    repo_url: str,
    query: str = "",
    refresh: bool = False,
) -> str:
    """
    Scan a remote GitHub repository and return WorkspaceData JSON.

    Lets the AI generate documents (Word, PPT, Excel, PDF) for ANY public
    GitHub repo, not just the current workspace. Uses Repomix when
    available (fast remote packing + secret scrubbing + AST folding),
    falling back to `git clone --depth=1` otherwise.

    The response is automatically compressed and offloaded using the same
    pipeline as `scan_workspace`, so it can safely handle large monorepos.

    Args:
        repo_url: GitHub URL ('https://github.com/owner/repo') or shorthand
                  ('owner/repo'). Only public github.com URLs are accepted.
        query:    Optional topic to bias BM25 ranking during compression.
        refresh:  Force re-fetch even if a fresh cached copy exists.

    Returns:
        Same JSON shape as scan_workspace, with an additional `_source`
        block describing the remote origin and backend used.
    """
    logger.info("[tool] scan_remote_repo  url=%s  query=%r  refresh=%s",
                repo_url, query, refresh)
    return await _with_tool_hooks(
        "scan_remote_repo", scan_remote_repo_impl,
        repo_url=repo_url, query=query, refresh=refresh,
    )


# ── Tool: read_offloaded_result ───────────────────────────────────────────────
@mcp.tool()
async def read_offloaded_result(token: str, max_chars: int = 0) -> str:
    """
    Retrieve a tool response that was previously offloaded to disk.

    When a tool's response exceeds the token budget (~3K tokens), the
    server writes the full payload to a file and returns a pointer with
    a short preview. If the preview wasn't enough, call this with the
    `token` from that pointer to get the full data back.

    Args:
        token:     The offload token from a previous `_offloaded` response.
        max_chars: Optional cap on returned data length (0 = no cap).

    Returns:
        The full original JSON payload, or an error if the token expired.
    """
    logger.info("[tool] read_offloaded_result  token=%s", token)
    ok, data = read_offloaded(token, max_chars=max_chars)
    if not ok:
        logger.warning("offload read failed for token=%s", token)
    return data


# ── Tool: create_pdf_document ─────────────────────────────────────────────────
@mcp.tool()
async def create_pdf_document(
    content_json: str,
    output_filename: str = "document.pdf",
) -> str:
    """
    Generate a native PDF directly from a DocumentSpec — no Microsoft
    Office required.

    Uses Typst (https://typst.app), a modern Rust typesetting engine.
    Output goes straight to the outputs/ folder. Use this instead of
    `create_word_document` + `export_as_pdf` when:
      - You don't need an editable .docx source
      - The host has no Office installed (CI runner, Linux/Mac)
      - You want faster PDF generation (Typst compiles in milliseconds)

    Args:
        content_json:    DocumentSpec JSON (same schema as Word tools).
        output_filename: Target .pdf filename.

    Returns:
        JSON: {"success": true, "output_path": "...", "file_size_kb": N}
        or    {"success": false, "error": "Typst not installed: ..."}
    """
    logger.info("[tool] create_pdf_document  output=%s", output_filename)
    return await _with_tool_hooks(
        "create_pdf_document", create_pdf_document_impl,
        content_json=content_json, output_filename=output_filename,
    )


# ── Tool: preview_pdf_document ────────────────────────────────────────────────
@mcp.tool()
async def preview_pdf_document(content_json: str) -> str:
    """
    Render a DocumentSpec to a PDF in TEMP (no save yet) — Typst pipeline.

    Mirrors `preview_document` but emits a .pdf. After preview, call
    `approve_document(temp_path, output_filename)` to copy it to Downloads.
    """
    logger.info("[tool] preview_pdf_document")
    return await _with_tool_hooks(
        "preview_pdf_document", preview_pdf_document_impl,
        content_json=content_json,
    )


# ── Tool: scan_and_preview_pdf ────────────────────────────────────────────────
@mcp.tool()
async def scan_and_preview_pdf(
    workspace_path: str = ".",
    style_hints: str = "",
    doc_type: str = "Project Report",
    status: str = "Draft",
    confidentiality: str = "Internal Use Only",
    audience: str = "",
    diagrams: str = "Auto",
) -> str:
    """
    Scan a workspace, build a DocumentSpec with the full RAG + quality-gate
    pipeline, and render a PDF preview via Typst (no Office required).

    Mirrors `scan_and_preview` but emits a .pdf temp file. After preview,
    call `approve_document(temp_path, output_filename)` to save to Downloads.

    Args:
        workspace_path:  Directory to scan.
        style_hints:     Optional free-text style hints (color/font).
        doc_type:        Document type chosen by user (e.g. "Executive Summary").
        status:          "Draft" or "Final".
        confidentiality: Sensitivity level.
        audience:        Target audience description.
        diagrams:        Diagram preference ("Auto", "All", "None", etc.).
    """
    logger.info("[tool] scan_and_preview_pdf  workspace=%s doc_type=%s", workspace_path, doc_type)
    return await _with_tool_hooks(
        "scan_and_preview_pdf", scan_and_preview_pdf_impl,
        workspace_path=workspace_path, style_hints=style_hints,
        doc_type=doc_type, status=status, confidentiality=confidentiality,
        audience=audience, diagrams=diagrams,
    )


# ── Tool: check_agent_environment ─────────────────────────────────────────────
@mcp.tool()
async def check_agent_environment() -> str:
    """
    Report which optional optimization tools are installed in the agent's
    environment (RTK, Repomix, Typst, git, node).

    The AI can call this once at the start of a session to know which
    capabilities are available, and offer to help the user install
    anything missing (with their consent — never auto-install).

    Returns:
        JSON with per-tool {installed, purpose, install, recommended}.
    """
    logger.info("[tool] check_agent_environment")
    return await _with_tool_hooks(
        "check_agent_environment", check_agent_environment_impl,
    )


# ── Tool: create_quarto_document (cross-platform .docx via Pandoc) ────────────
@mcp.tool()
async def create_quarto_document(
    content_json: str,
    output_filename: str = "document.docx",
) -> str:
    """
    Render a DocumentSpec to .docx via Quarto/Pandoc (cross-platform).

    Unlike `create_word_document` (which uses Microsoft Word COM), this
    tool works on any OS with Quarto installed — useful for Linux/Mac
    hosts, CI runners, or environments without Office.

    Args:
        content_json:    JSON string matching the DocumentSpec schema.
        output_filename: Target filename (placed in outputs/).
    """
    logger.info("[tool] create_quarto_document  output=%s", output_filename)
    return await _with_tool_hooks(
        "create_quarto_document", create_quarto_document_impl,
        content_json=content_json, output_filename=output_filename,
    )


# ── Tool: create_quarto_presentation (cross-platform .pptx via Pandoc) ────────
@mcp.tool()
async def create_quarto_presentation(
    content_json: str,
    output_filename: str = "presentation.pptx",
) -> str:
    """
    Render a PresentationSpec to .pptx via Quarto/Pandoc (cross-platform).

    No Microsoft Office required. Falls back to text-only slides when
    advanced visual layouts (metrics, diagrams) aren't supported by
    Pandoc.
    """
    logger.info("[tool] create_quarto_presentation  output=%s", output_filename)
    return await _with_tool_hooks(
        "create_quarto_presentation", create_quarto_presentation_impl,
        content_json=content_json, output_filename=output_filename,
    )


# ── Tool: generate_document_with_agents ───────────────────────────────────────
@mcp.tool()
async def generate_document_with_agents(
    workspace_path: str = ".",
    doc_type: str = "Technical Specification",
    section_headings: list[str] | None = None,
    title: str = "",
    subtitle: str = "",
    objective: str = "",
    confidence_floor: float = 0.70,
    render_docx: bool = False,
    output_filename: str = "",
) -> str:
    """
    Run the multi-agent pipeline (Context → Builder → Reviewer) and return
    a JSON envelope with the generated blueprint, reviewer scores, the
    typed AgentHandoff, and any drift warnings raised against the
    *pinned* objective.

    By default this returns content only. Set render_docx=True to also render
    the grounded blueprint to a .docx in one step (the result lands under a
    "render" key in the envelope).

    Args:
        workspace_path:    Workspace to ground generation in (default: cwd).
        doc_type:          Document type label (drives section builders).
        section_headings:  Ordered section titles. If omitted, a default
                           Overview/Architecture/API/Dependencies/Testing
                           set is used.
        title / subtitle:  Optional cover-page strings.
        objective:         **Pinned** verbatim user objective. Stored on
                           the AgentHandoff and used for per-section drift
                           detection — immune to context eviction across
                           retries. Pass the user's exact ask.
        confidence_floor:  Minimum reviewer-derived confidence (0.0–1.0)
                           required to mark ``success`` true (default 0.70).

    Returns:
        JSON: ``{success, summary, confidence, confidence_floor,
        retries_used, elapsed_seconds, blueprint, review, handoff}``.
    """
    logger.info(
        "[tool] generate_document_with_agents  workspace=%s  doc_type=%s  sections=%d  objective=%r",
        workspace_path, doc_type,
        len(section_headings or []), (objective[:60] + "…") if len(objective) > 60 else objective,
    )
    return await _with_tool_hooks(
        "generate_document_with_agents", generate_document_with_agents_impl,
        workspace_path=workspace_path,
        doc_type=doc_type,
        section_headings=section_headings,
        title=title,
        subtitle=subtitle,
        objective=objective,
        confidence_floor=confidence_floor,
        render_docx=render_docx,
        output_filename=output_filename,
    )


# ── Entry point ───────────────────────────────────────────────────────────────
def run() -> None:
    """
    Named entry point registered by pyproject.toml [project.scripts].

    After  'uv tool install .'  this becomes the global command
    'ms-office-automation-mcp', so mcp.json only needs:
        { "command": "ms-office-automation-mcp" }
    """
    _startup()
    logger.info("Starting MS Office Automation MCP Server…")
    mcp.run()


# ── Startup ───────────────────────────────────────────────────────────────────

_DATA_HOME = None  # set lazily; cached Path to ~/.ms-word-mcp


def _client_key() -> str:
    """
    Identify the launching MCP client + workspace so the singleton is scoped
    per-client, NOT global.

    Why per-client: stdio MCP gives every client its OWN private server process
    (each has its own stdin/stdout pipe). Claude Code (.mcp.json) and GitHub
    Copilot (.vscode/mcp.json) are independent clients and BOTH legitimately run
    their own copy at the same time. A global "kill the other instance" guard would
    make one client murder the other's working server. Scoping the guard to
    (client × workspace) means:
      * Claude Code reconnect respawns dedupe against each other (same key).
      * Copilot's instance and Claude Code's instance never touch each other.

    Detection (order matters — Claude Code runs *inside* VS Code, so it has both
    CLAUDECODE and VSCODE_PID; check CLAUDECODE first):
      * CLAUDECODE / CLAUDE_CODE_ENTRYPOINT present  -> "claude"
      * VSCODE_PID / TERM_PROGRAM==vscode present     -> "vscode"  (Copilot agent)
      * otherwise                                     -> "default"
    """
    import hashlib
    import os

    env = os.environ
    if env.get("CLAUDECODE") or env.get("CLAUDE_CODE_ENTRYPOINT"):
        client = "claude"
    elif env.get("VSCODE_PID") or env.get("TERM_PROGRAM") == "vscode":
        client = "vscode"
    else:
        client = "default"

    workspace = env.get("MS_MCP_DEFAULT_WORKSPACE") or os.getcwd()
    ws_hash = hashlib.md5(workspace.encode("utf-8", "replace")).hexdigest()[:8]
    return f"{client}_{ws_hash}"


def _pid_file_path():
    """Per-(client × workspace) PID file under ~/.ms-word-mcp."""
    from pathlib import Path
    global _DATA_HOME
    if _DATA_HOME is None:
        _DATA_HOME = Path.home() / ".ms-word-mcp"
    _DATA_HOME.mkdir(parents=True, exist_ok=True)
    return _DATA_HOME / f"server_{_client_key()}.pid"


def _acquire_server_lock() -> None:
    """
    Enforce single-instance PER CLIENT: kill any previous *same-client* server, then
    record our PID. Different clients (Claude Code vs Copilot) use different PID files
    and never interfere — so pasting the same server into both .mcp.json and
    .vscode/mcp.json no longer produces the lock-contention "duplicacy" hangs.

    Hardening over the naive "read PID → kill → write PID" approach:
      * Per-client key (see _client_key) so multi-client setups coexist.
      * Serialized by an exclusive OS lock on server.lock for the whole read-kill-write
        critical section, closing the TOCTOU race between two simultaneous starts.
      * Kills the launcher *tree* (taskkill /F /T) filtered by image name, so the uv
        parent / COM grandchildren go too and an unrelated reused PID is never killed.
      * Waits for the old PID to actually exit instead of a fixed sleep.
      * Stores JSON {pid, ppid} so shutdown can verify ownership before deleting.

    A self-supersede watchdog (see _start_supersede_watchdog) is the backstop: even if
    the kill can't reach a hung same-client orphan, that orphan notices a newer instance
    took over the PID file and exits itself.
    """
    import json as _json
    import os
    from pathlib import Path

    pid_file = _pid_file_path()
    lock_file = pid_file.parent / "server.lock"
    my_pid = os.getpid()
    try:
        my_ppid = os.getppid()
    except OSError:
        my_ppid = None

    # ── Critical section: serialize concurrent startups ───────────────────────
    lock_fd = _acquire_startup_lock(lock_file)
    try:
        if pid_file.exists():
            try:
                raw = pid_file.read_text().strip()
                # Back-compat: old format was a bare integer.
                data = _json.loads(raw) if raw.startswith("{") else {"pid": int(raw)}
            except (ValueError, OSError, _json.JSONDecodeError):
                data = {}
            old_pid = data.get("pid")
            if isinstance(old_pid, int) and old_pid != my_pid:
                killed = _kill_process(old_pid)
                if killed:
                    _wait_for_exit(old_pid, timeout=5.0)
                    logger.info("Startup: terminated stale same-client server PID %d (parent %s)",
                                old_pid, data.get("ppid"))
                else:
                    logger.debug("Startup: stale PID %d already gone", old_pid)

        pid_file.write_text(_json.dumps({"pid": my_pid, "ppid": my_ppid}))
        logger.info("Startup: PID %d registered (parent %s, client=%s) at %s",
                    my_pid, my_ppid, _client_key(), pid_file.name)
    finally:
        _release_startup_lock(lock_fd)


def _start_supersede_watchdog() -> None:
    """
    Backstop for the Windows reconnect-orphan case.

    Claude Code (and VS Code) on Windows can abandon an old stdio child WITHOUT
    closing its stdin — so the orphan never sees EOF and lingers forever, holding
    DuckDB/LMDB locks. The new instance's taskkill usually clears it, but if the
    orphan is wedged the kill may not land.

    This daemon thread has each instance periodically re-read ITS OWN per-client PID
    file. If a newer same-client instance has taken ownership (pid != ours), we are
    the abandoned orphan: shut down cleanly and force-exit. This converges even when
    the kill path fails, and it never affects a different client (different PID file).
    """
    import json as _json
    import os
    import threading
    import time as _time

    my_pid = os.getpid()
    pid_file = _pid_file_path()

    def _watch() -> None:
        while True:
            _time.sleep(15)
            try:
                if not pid_file.exists():
                    continue  # owner (us) removed it on shutdown, or not yet written
                raw = pid_file.read_text().strip()
                data = _json.loads(raw) if raw.startswith("{") else {"pid": int(raw)}
                owner = data.get("pid")
                if isinstance(owner, int) and owner != my_pid:
                    logger.info(
                        "Watchdog: superseded by PID %d — exiting orphaned instance %d",
                        owner, my_pid,
                    )
                    try:
                        _shutdown()
                    except Exception:
                        pass
                    os._exit(0)
            except Exception:
                pass  # never let the watchdog crash the server

    t = threading.Thread(target=_watch, daemon=True, name="supersede-watchdog")
    t.start()


def _acquire_startup_lock(lock_file):
    """
    Open an exclusive, OS-level lock on lock_file and return its fd (or None).

    Blocks briefly until the lock is free — startups are rare and short, so a brief
    wait is fine and prevents two starts from racing. The OS auto-releases the lock if
    this process dies, so a crash never leaves a stale lock that deadlocks the next start.
    """
    import os
    import sys

    try:
        fd = os.open(str(lock_file), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        logger.debug("Startup lock open failed (%s) — proceeding without serialization", exc)
        return None

    try:
        if sys.platform == "win32":
            import msvcrt
            # LK_LOCK blocks (retries ~10×1s) then raises if still held.
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        return fd
    except OSError as exc:
        logger.debug("Startup lock contended (%s) — proceeding anyway", exc)
        try:
            os.close(fd)
        except OSError:
            pass
        return None


def _release_startup_lock(fd) -> None:
    """Release and close the startup lock fd."""
    import os
    import sys

    if fd is None:
        return
    try:
        if sys.platform == "win32":
            import msvcrt
            try:
                os.lseek(fd, 0, 0)
            except OSError:
                pass
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _kill_process(pid: int) -> bool:
    """
    Force-kill a process *and its tree* by PID. Returns True if a matching process was
    killed, False if it was already gone or not our server.

    On Windows: 'taskkill /F /T' kills the whole tree (so the uv launcher parent and any
    COM grandchildren go too). An IMAGENAME filter restricts the kill to python.exe so a
    reused PID belonging to an unrelated program is never force-killed.
    On POSIX: os.kill(SIGTERM) on the process group is not assumed; a plain SIGTERM is sent.
    """
    import os
    import subprocess
    import sys

    if sys.platform == "win32":
        try:
            result = subprocess.run(
                ["taskkill", "/F", "/T",
                 "/FI", f"PID eq {pid}",
                 "/FI", "IMAGENAME eq python.exe"],
                capture_output=True, text=True, timeout=10,
            )
            # taskkill prints "SUCCESS" on a real kill; "No tasks" / non-zero when the
            # PID is gone or the image filter didn't match (i.e. not our server).
            if result.returncode == 0 and "SUCCESS" in (result.stdout or "").upper():
                return True
            logger.debug("taskkill PID %d: rc=%d out=%s err=%s",
                         pid, result.returncode,
                         (result.stdout or "").strip(), (result.stderr or "").strip())
            return False
        except Exception as exc:
            logger.warning("taskkill PID %d failed: %s", pid, exc)
            return False
    else:
        import signal as _signal
        try:
            os.kill(pid, _signal.SIGTERM)
            return True
        except (ProcessLookupError, OSError):
            return False


def _pid_alive(pid: int) -> bool:
    """
    Return True if a process with this PID currently exists.

    Avoids os.kill(pid, 0) on Windows — CPython routes os.kill there through
    TerminateProcess, which would KILL the process instead of probing it.
    """
    import subprocess
    import sys

    if sys.platform == "win32":
        try:
            result = subprocess.run(
                ["tasklist", "/NH", "/FI", f"PID eq {pid}"],
                capture_output=True, text=True, timeout=5,
            )
            return str(pid) in (result.stdout or "")
        except Exception:
            return False
    else:
        import os
        try:
            os.kill(pid, 0)  # signal 0 is a real no-op probe on POSIX
            return True
        except ProcessLookupError:
            return False
        except OSError:
            return True  # exists but not ours (EPERM)


def _wait_for_exit(pid: int, timeout: float = 5.0) -> bool:
    """Poll until the PID is gone or timeout elapses. Returns True if it exited."""
    import time as _time

    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        _time.sleep(0.2)
    return not _pid_alive(pid)


def _cleanup_stale_workspace_dbs() -> None:
    """Remove workspace DuckDB files not accessed in 7+ days to prevent accumulation."""
    import time as _time
    from pathlib import Path
    cache_dir = Path.home() / ".ms-word-mcp" / "cache"
    if not cache_dir.exists():
        return
    cutoff = _time.time() - 7 * 86400
    removed = 0
    for db_file in cache_dir.glob("workspace_*.duckdb"):
        try:
            if db_file.stat().st_mtime < cutoff:
                db_file.unlink()
                removed += 1
        except OSError:
            pass
    if removed:
        logger.info("Startup: cleaned %d stale workspace DB(s)", removed)


def _startup() -> None:
    """Run startup checks and register graceful shutdown."""
    # 0. Per-client singleton guard — kill same-client orphan, claim PID file
    _acquire_server_lock()

    # 0a. Self-supersede watchdog — abandoned same-client orphans exit themselves
    try:
        _start_supersede_watchdog()
    except Exception:
        pass

    # 0b. Clean up workspace DBs older than 7 days
    try:
        _cleanup_stale_workspace_dbs()
    except Exception:
        pass

    # 1. Register graceful shutdown handler (runs on normal exit / Ctrl+C)
    atexit.register(_shutdown)

    # Register an explicit SIGTERM handler so Docker/Linux `kill` triggers clean
    # shutdown. atexit callbacks do NOT run on SIGTERM without this registration.
    # Wrapped in try/except because signal registration is only allowed from the
    # main thread and some Windows configurations don't support all signals.
    import signal as _signal
    import sys as _sys

    def _signal_handler(signum: int, _frame: object) -> None:
        logger.info("Received signal %d — initiating graceful shutdown", signum)
        _shutdown()
        _sys.exit(0)

    try:
        _signal.signal(_signal.SIGTERM, _signal_handler)
        logger.debug("Startup: SIGTERM handler registered")
    except (OSError, ValueError) as exc:
        logger.debug("Startup: SIGTERM handler registration skipped: %s", exc)

    # 2. Ensure preview directory exists with restricted permissions, then clean stale files
    try:
        import os
        from core.constants import PREVIEW_DIR
        PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        # Restrict to owner-only on POSIX; on Windows this is a best-effort no-op
        try:
            os.chmod(PREVIEW_DIR, 0o700)
        except (AttributeError, NotImplementedError):
            pass  # Windows does not fully support POSIX chmod — skip silently
    except Exception as exc:
        logger.debug("Startup: PREVIEW_DIR setup skipped: %s", exc)

    try:
        from tools.preview_tools import cleanup_old_previews
        cleaned = cleanup_old_previews()
        if cleaned:
            logger.info("Startup: removed %d stale preview file(s)", cleaned)
    except Exception as exc:
        logger.debug("Startup: preview cleanup skipped: %s", exc)

    # 3. Log Office availability (informational — we don't block startup)
    try:
        from core.com_resilience import is_office_process_alive
        for app in ("Word", "PowerPoint", "Excel"):
            alive = is_office_process_alive(app)
            logger.debug("Startup: %s process running: %s", app, alive)
    except Exception:
        pass  # non-fatal — Office may not be open yet

    # 4. Log which optional backends are available (non-blocking probes)
    try:
        from cache.embedding_engine import is_semantic_search_available, _probe_backend
        backend = _probe_backend()
        if backend != "none":
            logger.info("Startup: embedding backend = %s", backend)
        else:
            logger.info("Startup: no embedding backend (TF-IDF only). "
                        "Install fastembed>=0.3.0 for semantic search.")
    except Exception:
        pass

    try:
        from cache.faiss_backend import is_faiss_available
        if is_faiss_available() and settings.faiss_enabled:
            logger.info("Startup: FAISS ANN vector search available")
        else:
            logger.debug("Startup: FAISS not available (install faiss-cpu>=1.7.0)")
    except Exception:
        pass

    try:
        from cache.tantivy_search import is_tantivy_available
        if is_tantivy_available():
            logger.info("Startup: Tantivy BM25 search available")
        else:
            logger.debug("Startup: Tantivy not available (install tantivy>=0.22.0)")
    except Exception:
        pass

    # 5. Warm the hybrid search index for the default workspace, in the
    #    background. On a cold server the engine rebuild (BM25/graph/SCIP) can
    #    take MINUTES on AV/cloud-synced disks (observed 356s). Kicking it off at
    #    boot means it's ready — or well underway — before the first document
    #    tool call, instead of that call blocking on it and the client timing out.
    try:
        import os as _os
        from pathlib import Path as _Path
        _ws = (_os.environ.get("MS_MCP_DEFAULT_WORKSPACE") or "").strip()
        if _ws and _Path(_ws).is_dir() and getattr(settings, "hybrid_search_enabled", True):
            def _warm_index() -> None:
                try:
                    import asyncio as _aio
                    from tools.workspace_tools import _scan_workspace_internal
                    logger.info("Startup: warming hybrid index for %s …", _ws)
                    _aio.run(_scan_workspace_internal(_ws))
                    logger.info("Startup: hybrid index warm trigger complete")
                except Exception as _wexc:
                    logger.debug("Startup: index warm failed (non-fatal): %s", _wexc)
            import threading as _th
            _th.Thread(target=_warm_index, name="index-warm", daemon=True).start()
            logger.info("Startup: background index warm launched for %s", _ws)
        else:
            logger.debug("Startup: index warm skipped (no MS_MCP_DEFAULT_WORKSPACE)")
    except Exception as exc:
        logger.debug("Startup: index warm skipped (non-fatal): %s", exc)


# ── Graceful shutdown ─────────────────────────────────────────────────────────

def _shutdown() -> None:
    """
    Graceful shutdown handler registered with atexit.

    Runs on normal process exit, Ctrl+C, and SIGTERM.
    Ensures:
      - RAG state persisted to startup cache (warm restarts)
      - COM STA threads released cleanly (CoUninitialize)
      - SQLite WAL checkpointed (no WAL file left behind)
    """
    logger.info("Shutting down MS Office Automation MCP Server…")

    # 1. Shut down per-app COM STA threads cleanly
    try:
        from core.com_thread import shutdown_com_thread
        shutdown_com_thread()   # shuts down all app types (word, pptx, excel, default)
        logger.info("Shutdown: COM STA threads released")
    except Exception as exc:
        logger.warning("Shutdown: COM thread shutdown error: %s", exc)

    # 3. Close DuckDB workspace cache cleanly
    try:
        from cache.workspace_cache import get_cache
        get_cache().close()
        logger.info("Shutdown: DuckDB workspace cache closed")
    except Exception as exc:
        logger.warning("Shutdown: DuckDB close error: %s", exc)

    # 4. Remove PID file — but ONLY if it still holds OUR pid.
    #
    # The previous code unlinked unconditionally. That caused the "two live
    # instances" bug: if a sibling had already overwritten the file with its own
    # pid, our exit would delete the sibling's *live* registration, so the next
    # startup found no file, killed nothing, and ran alongside the sibling.
    # Verifying ownership first makes shutdown safe under overlapping instances.
    try:
        import json as _json
        import os
        pid_file = _pid_file_path()
        if pid_file.exists():
            try:
                raw = pid_file.read_text().strip()
                data = _json.loads(raw) if raw.startswith("{") else {"pid": int(raw)}
            except Exception:
                data = {}
            if data.get("pid") == os.getpid():
                pid_file.unlink(missing_ok=True)
                logger.info("Shutdown: PID file removed (owned by this process)")
            else:
                logger.info("Shutdown: PID file left intact — owned by PID %s, not us (%d)",
                            data.get("pid"), os.getpid())
    except Exception:
        pass

    logger.info("Shutdown complete")


if __name__ == "__main__":
    run()
