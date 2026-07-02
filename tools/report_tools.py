"""
tools/report_tools.py – Full pipeline orchestrator (no AI key required).

generate_project_report() chains:
  scan_workspace → _build_spec_from_scan → create_word_document

The intelligence (summarising, interpreting, deciding what to highlight)
is provided by the MCP *caller* – GitHub Copilot or Claude – NOT by this
server.  This tool simply organises raw scan data into a professional
Word document structure so the AI can hand it straight to create_word_document.

v2: Uses smart_content module with hybrid search pipeline for:
  - Project-type auto-detection
  - Vector + BM25 + CodeGraph retrieval (HybridSearchEngine)
  - Adaptive section generation
  - Quality-filtered, deduplicated content
  - Intelligent summarization instead of brute truncation
"""

from __future__ import annotations

import json
import logging
from datetime import datetime

from models.document_models import DocumentSection, DocumentSpec
from tools.word_tools import create_word_document_impl
from tools.workspace_tools import scan_workspace_impl

from core.constants import SOURCE_EXTS as _SOURCE_EXTS, CONFIG_EXTS as _CONFIG_EXTS, DOC_EXTS as _DOC_EXTS

logger = logging.getLogger(__name__)


# ── Diagram injection helper ──────────────────────────────────────────────────

def _inject_diagrams(sections: list, workspace_path: str) -> None:
    """
    Auto-generate Mermaid diagrams from the live CodeGraph and inject them
    as a new 'Architecture Diagrams' section.

    Uses generate_diagrams_from_graph() (no hybrid-engine indexing required)
    so it works immediately after a workspace scan.  Diagrams include:
      - Circular import cycles (if any)        — cycle diagram
      - Module dependency flowchart             — architecture diagram
      - Class hierarchy                         — class diagram
      - Call hierarchy (PageRank-ranked)        — call_hierarchy diagram
    """
    try:
        from cache.graph_rag import get_code_graph
        from cache.diagram_builder import generate_diagrams_from_graph
        from models.document_models import MermaidDiagram

        graph = get_code_graph(workspace_path)
        if graph is None or graph._graph.number_of_nodes() == 0:
            return

        generated = generate_diagrams_from_graph(graph, diagram_prefs=["auto"], max_diagrams=4)
        if not generated:
            return

        mermaid_items = [
            MermaidDiagram(code=d.code, caption=d.caption, width_inches=d.width_inches)
            for d in generated
        ]
        sections.append(DocumentSection(
            heading="Architecture Diagrams",
            level=1,
            content=(
                "The following diagrams are auto-generated from the source code graph "
                "(call edges, import relationships, and PageRank centrality scores)."
            ),
            mermaid_diagrams=mermaid_items,
        ))
        logger.info("Injected %d auto-generated diagrams into report", len(generated))
    except Exception as exc:
        logger.debug("Diagram injection skipped: %s", exc)


# ── Spec builder (with Smart Content + RAG + Code Intel + Professional Templates) ──

def _build_spec_from_scan(workspace_data: dict, workspace_path: str = "") -> DocumentSpec:
    """
    Construct a DocumentSpec from workspace scan data.

    v2: Uses the smart_content module for:
      - Project-type auto-detection
      - Multi-query RAG with hybrid retrieval
      - Adaptive section generation based on project characteristics
      - Smart summarization with quality filtering
      - Professional templates
    """
    project_name: str = workspace_data.get("project_name", "Unknown Project")
    files: list[dict] = workspace_data.get("files", [])

    source_files = [f for f in files if f.get("extension", "").lower() in _SOURCE_EXTS]
    config_files = [f for f in files if f.get("extension", "").lower() in _CONFIG_EXTS]
    doc_files    = [f for f in files if f.get("extension", "").lower() in _DOC_EXTS]

    # ── Use smart content builder (hybrid search pipeline) ──────────────────
    enriched_sections = []
    exec_summary = ""

    from cache.smart_content import build_enriched_content

    profile, enriched_sections, exec_summary = build_enriched_content(
        files=files,
        workspace_data=workspace_data,
        doc_type="Project Report",
        total_budget=25000,  # ~6000 tokens of rich content
    )
    logger.info(
        "Smart content built: %d sections, project_type=%s",
        len(enriched_sections), profile.project_type if profile else "unknown",
    )

    # ── Convert EnrichedSections → DocumentSections ──────────────────────────
    sections: list[DocumentSection] = []
    for es in enriched_sections:
        subsections = []
        parent_level = es.level if hasattr(es, "level") else 1
        if hasattr(es, "subsections") and es.subsections:
            for sub in es.subsections:
                subsections.append(DocumentSection(
                    heading=sub.heading,
                    level=getattr(sub, "level", parent_level + 1),
                    content=sub.content,
                ))
        sections.append(DocumentSection(
            heading=es.heading,
            level=es.level if hasattr(es, "level") else 1,
            content=es.content,
            subsections=subsections,
        ))

    # ── Add README section (if present and not already covered) ──────────────
    readme_covered = any("readme" in s.heading.lower() or "documentation" in s.heading.lower()
                         for s in sections)
    if not readme_covered:
        for f in doc_files:
            if f["name"].lower().startswith("readme"):
                content = f.get("content") or ""
                if content and not content.startswith("["):
                    sections.insert(1, DocumentSection(
                        heading="Project Documentation",
                        level=1,
                        content=content[:3000],
                    ))
                break

    # ── Auto-generate Mermaid diagrams from the code graph ──────────────────
    if workspace_path:
        _inject_diagrams(sections, workspace_path)

    # ── Add file structure section ───────────────────────────────────────────
    file_lines = [f"- {f['path']}  ({f['size_bytes']:,} bytes)" for f in files]
    sections.append(DocumentSection(
        heading="File Structure",
        level=1,
        content="\n".join(file_lines) if file_lines else "No files found.",
    ))

    # ── Executive Summary ────────────────────────────────────────────────────
    if not exec_summary:
        total = workspace_data.get("total_files", 0)
        scanned = workspace_data.get("scanned_files", 0)
        exec_summary = (
            f"This report provides a comprehensive analysis of the **{project_name}** project. "
            f"The workspace contains **{total}** file(s) in total, of which **{scanned}** were analyzed. "
            f"The project comprises **{len(source_files)}** source file(s), "
            f"**{len(config_files)}** configuration file(s), and "
            f"**{len(doc_files)}** documentation file(s)."
        )

    # ── Apply professional template ──────────────────────────────────────────
    try:
        from templates.professional_themes import get_word_theme, apply_theme_to_word_style
        theme = get_word_theme("default")
        style_dict = apply_theme_to_word_style(theme)
    except Exception:
        style_dict = {}

    # ── Build spec ───────────────────────────────────────────────────────────
    spec = DocumentSpec(
        title=f"{project_name} \u2014 Project Report",
        subtitle="Technical Documentation & Analysis",
        author="Automated Project Analysis",
        date=datetime.now().strftime("%B %d, %Y"),
        executive_summary=exec_summary,
        include_toc=True,
        sections=sections,
    )

    if style_dict:
        for key, value in style_dict.items():
            if hasattr(spec.style, key):
                setattr(spec.style, key, value)

    return spec


# ── Public implementation ─────────────────────────────────────────────────────

async def generate_project_report_impl(
    workspace_path: str = ".",
    output_filename: str = "project_report.docx",
) -> str:
    """
    End-to-end pipeline without any external AI calls.

    Steps:
        1. scan_workspace  → WorkspaceData
        2. _build_spec_from_scan → DocumentSpec  (pure Python, no AI key)
        3. create_word_document  → .docx saved in outputs/

    Args:
        workspace_path:  Directory to analyse.
        output_filename: Output .docx filename.

    Returns:
        JSON: {"success": true, "output_path": "…", "message": "…"}
        or    {"success": false, "error": "…"}
    """
    logger.info("generate_project_report: workspace=%s  output=%s",
                workspace_path, output_filename)

    # ── Step 1: Scan ──────────────────────────────────────────────────────────
    logger.info("Step 1/2 – Scanning workspace…")
    scan_json = await scan_workspace_impl(workspace_path, _internal=True)
    workspace_data: dict = json.loads(scan_json)

    if "error" in workspace_data:
        return json.dumps({"success": False, "error": workspace_data["error"]})

    # ── Step 2: Build spec (no AI) ────────────────────────────────────────────
    logger.info("Step 2/2 – Building document spec and rendering Word file…")
    spec = _build_spec_from_scan(workspace_data, workspace_path=workspace_path)

    # ── Step 3: Render ────────────────────────────────────────────────────────
    result_json = await create_word_document_impl(
        content_json=spec.model_dump_json(),
        output_filename=output_filename,
    )
    result: dict = json.loads(result_json)

    if not result.get("success"):
        return json.dumps({"success": False, "error": result.get("error", "Rendering failed")})

    output_path = result["output_path"]
    logger.info("Report generated: %s", output_path)
    return json.dumps({
        "success": True,
        "output_path": output_path,
        "message": f"Project report saved to: {output_path}",
    }, indent=2)

