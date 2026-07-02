"""
Comprehensive wiring check for the MS MCP application.
Tests: imports, tool registration, hooks, agents, renderers, security.
"""
import sys
import time
import traceback

start = time.time()
results = []

def check(name, fn):
    try:
        result = fn()
        results.append(("PASS", name, result))
        print(f"  [PASS] {name}: {result}")
    except Exception as e:
        results.append(("FAIL", name, str(e)))
        print(f"  [FAIL] {name}: {e}")


print("=" * 60)
print("MS MCP APPLICATION WIRING CHECK")
print("=" * 60)

# ─────────────────────────────────────────────────────────────
print("\n[1] SERVER & TOOL REGISTRATION")
print("-" * 40)

def check_server_import():
    from main import mcp
    return f"FastMCP server loaded"

def check_tool_count():
    from main import mcp
    count = len(mcp._tool_manager._tools)
    if count != 32:
        raise ValueError(f"Expected 32 tools, got {count}")
    return f"{count} tools registered"

def check_tool_names():
    from main import mcp
    expected = {
        "scan_workspace", "scan_and_preview", "preview_document",
        "approve_document", "create_word_document", "generate_project_report",
        "scan_and_preview_ppt", "preview_ppt_document", "create_ppt_document",
        "scan_and_preview_excel", "preview_excel_document", "create_excel_document",
        "export_as_pdf", "open_document", "list_recent_documents",
        "list_themes", "clear_cache", "cancel_preview",
        "generate_chart", "embed_chart_in_document", "annotate_excel_cells",
        "search_documents", "list_all_documents", "register_document",
        "create_diagram", "update_document_metadata", "add_related_documents",
        "health_check", "get_server_metrics", "get_progress", "list_jobs",
        "security_audit_log",
    }
    actual = set(mcp._tool_manager._tools.keys())
    missing = expected - actual
    extra = actual - expected
    if missing:
        raise ValueError(f"Missing tools: {missing}")
    if extra:
        return f"All expected + extras: {extra}"
    return "All 32 expected tools present"

check("Server import", check_server_import)
check("Tool count", check_tool_count)
check("Tool names", check_tool_names)

# ─────────────────────────────────────────────────────────────
print("\n[2] SECURITY INTERCEPTOR & HOOKS")
print("-" * 40)

def check_interceptor():
    from core.security_interceptor import get_interceptor
    i = get_interceptor()
    return f"Active, classifications defined"

def check_hook_registry():
    from core.hooks import get_hook_registry
    h = get_hook_registry()
    events = h.registered_events
    return f"{len(events)} events active: {events}"

def check_tool_hooks_wired():
    from main import _with_tool_hooks
    import asyncio
    from tools.utility_tools import list_themes_impl
    asyncio.run(_with_tool_hooks("list_themes", list_themes_impl))
    from core.security_interceptor import get_interceptor
    i = get_interceptor()
    s = i.get_threat_summary()
    inspected = s.get("total_calls_inspected", 0)
    if inspected == 0:
        raise ValueError("Interceptor not firing - 0 calls inspected")
    return f"{inspected} call(s) inspected via hook"

check("Security interceptor", check_interceptor)
check("Hook registry", check_hook_registry)
check("Tool hooks wired", check_tool_hooks_wired)

# ─────────────────────────────────────────────────────────────
print("\n[3] RENDERERS")
print("-" * 40)

def check_word_renderer():
    from renderers.word_renderer_docx import WordDocxRenderer
    r = WordDocxRenderer()
    return "WordDocxRenderer instantiated"

def check_ppt_renderer():
    from renderers.ppt_renderer_pptx import PptxRenderer
    r = PptxRenderer()
    return "PptxRenderer instantiated"

def check_excel_renderer():
    from renderers.excel_renderer import ExcelRenderer
    r = ExcelRenderer()
    return "ExcelRenderer instantiated"

def check_word_render_flow():
    from renderers.word_renderer_docx import WordDocxRenderer
    from models.document_models import DocumentSpec, DocumentSection, DocumentStyle
    from pathlib import Path
    import tempfile
    spec = DocumentSpec(
        title="Wiring Test", subtitle="Auto", author="CI", date="2026",
        doc_type="Test", status="Draft", confidentiality="Internal Use Only",
        executive_summary="Wiring check.",
        sections=[DocumentSection(heading="Test", level=1, content="Content.")],
        include_toc=False, style=DocumentStyle()
    )
    out = Path(tempfile.gettempdir()) / "ms-word-mcp" / "wiring_test.docx"
    out.parent.mkdir(parents=True, exist_ok=True)
    r = WordDocxRenderer()
    result = r.render(spec, out)
    size = result.stat().st_size
    result.unlink()  # cleanup
    return f"Rendered {size:,} bytes"

check("Word renderer import", check_word_renderer)
check("PPT renderer import", check_ppt_renderer)
check("Excel renderer import", check_excel_renderer)
check("Word render end-to-end", check_word_render_flow)

# ─────────────────────────────────────────────────────────────
print("\n[4] AGENT PIPELINE")
print("-" * 40)

def check_context_agent():
    from agents.context_agent import ContextAgent
    a = ContextAgent(r"C:\Users\AmitSinghMAQSoftware\Desktop\MS MCP")
    return "ContextAgent created"

def check_builder_agent():
    from agents.builder_agent import BuilderAgent
    from agents.context_agent import ContextAgent
    ctx = ContextAgent(r"C:\Users\AmitSinghMAQSoftware\Desktop\MS MCP")
    b = BuilderAgent(ctx)
    return "BuilderAgent created"

def check_reviewer_agent():
    from agents.reviewer_agent import ReviewerAgent
    r = ReviewerAgent(r"C:\Users\AmitSinghMAQSoftware\Desktop\MS MCP")
    return "ReviewerAgent created"

def check_orchestrator():
    from agents.orchestrator import Orchestrator
    o = Orchestrator(r"C:\Users\AmitSinghMAQSoftware\Desktop\MS MCP")
    return "Orchestrator created"

def check_design_agents():
    from agents.doc_design_agent import SpacingRules, TypographyRules
    from agents.ppt_design_agent import PptColorPalette, SlideGridSystem
    from agents.slide_content_enforcer import enforce_slide_limits
    return "All design agents importable"

check("Context agent", check_context_agent)
check("Builder agent", check_builder_agent)
check("Reviewer agent", check_reviewer_agent)
check("Orchestrator", check_orchestrator)
check("Design agents", check_design_agents)

# ─────────────────────────────────────────────────────────────
print("\n[5] CORE INFRASTRUCTURE")
print("-" * 40)

def check_com_thread():
    from core.com_thread import get_com_thread
    return "COM thread module OK"

def check_health():
    from core.health import HealthStatus
    return "HealthStatus importable"

def check_metrics():
    from core.metrics import get_metrics
    m = get_metrics()
    return f"Metrics collector active"

def check_tracing():
    from core.tracing import span
    return "Tracing module OK"

def check_crash_handler():
    from core.crash_handler import install_crash_handler
    return "Crash handler importable"

def check_worker_pool():
    from core.worker_pool import get_worker_pool
    return "Worker pool importable"

def check_cancellation():
    from core.cancellation import CancellationToken
    return "Cancellation token OK"

check("COM thread", check_com_thread)
check("Health monitor", check_health)
check("Metrics", check_metrics)
check("Tracing", check_tracing)
check("Crash handler", check_crash_handler)
check("Worker pool", check_worker_pool)
check("Cancellation", check_cancellation)

# ─────────────────────────────────────────────────────────────
print("\n[6] CACHE & INTELLIGENCE")
print("-" * 40)

def check_rag_engine():
    from cache.rag_engine import get_rag_engine
    return "RAG engine importable"

def check_ast_engine():
    from cache.ast_engine import get_workspace_ast
    return "AST engine importable"

def check_quality_gate():
    from cache.quality_gate import run_quality_gate
    return "Quality gate importable"

def check_verification():
    from cache.verification_engine import get_verification_engine
    return "Verification engine importable"

def check_workspace_cache():
    from cache.workspace_cache import get_cache
    return "Workspace cache importable"

def check_document_registry():
    from cache.document_registry import search_documents_impl, register_document_impl, list_all_documents_impl
    return "Document registry importable (3 impls)"

check("RAG engine", check_rag_engine)
check("AST engine", check_ast_engine)
check("Quality gate", check_quality_gate)
check("Verification engine", check_verification)
check("Workspace cache", check_workspace_cache)
check("Document registry", check_document_registry)

# ─────────────────────────────────────────────────────────────
print("\n[7] MODELS")
print("-" * 40)

def check_doc_models():
    from models.document_models import DocumentSpec, DocumentSection, DocumentStyle
    s = DocumentSpec(
        title="t", subtitle="s", author="a", date="d",
        doc_type="x", status="Draft", confidentiality="Public",
        executive_summary="e",
        sections=[DocumentSection(heading="h", level=1, content="c")],
        include_toc=True, style=DocumentStyle()
    )
    return f"DocumentSpec validates OK"

def check_ppt_models():
    from models.presentation_models import PresentationSpec, SlideContent
    return "PresentationSpec importable"

def check_excel_models():
    from models.spreadsheet_models import SpreadsheetSpec
    return "SpreadsheetSpec importable"

check("Document models", check_doc_models)
check("Presentation models", check_ppt_models)
check("Spreadsheet models", check_excel_models)

# ─────────────────────────────────────────────────────────────
print("\n[8] TOOL IMPLEMENTATIONS")
print("-" * 40)

def check_tool_impls():
    from tools.workspace_tools import scan_workspace_impl
    from tools.preview_tools import scan_and_preview_impl, preview_document_impl, approve_document_impl
    from tools.word_tools import create_word_document_impl
    from tools.ppt_tools import scan_and_preview_ppt_impl, preview_ppt_document_impl, create_ppt_document_impl
    from tools.excel_tools import scan_and_preview_excel_impl, preview_excel_document_impl, create_excel_document_impl
    from tools.utility_tools import (
        export_as_pdf_impl, open_document_impl, list_recent_documents_impl,
        list_themes_impl, clear_cache_impl, cancel_preview_impl
    )
    from tools.chart_tools import generate_chart_impl, embed_chart_in_document_impl, annotate_excel_cells_impl
    from cache.document_registry import search_documents_impl, list_all_documents_impl, register_document_impl
    from tools.doc_tools import update_document_metadata_impl, add_related_documents_impl
    from tools.diagram_tools import create_diagram_impl
    from tools.report_tools import generate_project_report_impl
    return "All tool impl functions importable"

check("All tool implementations", check_tool_impls)

# ─────────────────────────────────────────────────────────────
print("\n[9] SUBPROCESS RENDERER")
print("-" * 40)

def check_subprocess_renderer():
    from pathlib import Path
    worker = Path("renderers/com_worker_process.py")
    if not worker.exists():
        raise FileNotFoundError("com_worker_process.py missing")
    import ast
    ast.parse(worker.read_text(encoding="utf-8"))
    return "com_worker_process.py exists & valid syntax"

check("Subprocess worker", check_subprocess_renderer)

# ─────────────────────────────────────────────────────────────
print("\n[10] CONFIGURATION")
print("-" * 40)

def check_config():
    from config import settings
    return f"Settings loaded (log_level={settings.log_level})"

def check_mcp_json():
    import json
    from pathlib import Path
    p = Path(".vscode/mcp.json")
    if not p.exists():
        raise FileNotFoundError(".vscode/mcp.json missing")
    data = json.loads(p.read_text(encoding="utf-8"))
    servers = data.get("servers", {})
    if "ms-office-automation" not in servers:
        raise ValueError("ms-office-automation server not defined")
    cfg = servers["ms-office-automation"]
    cmd = cfg.get("command", "")
    return f"mcp.json OK (command={cmd})"

check("App config", check_config)
check("MCP JSON config", check_mcp_json)

# ─────────────────────────────────────────────────────────────
elapsed = time.time() - start
print("\n" + "=" * 60)
passes = sum(1 for r in results if r[0] == "PASS")
fails = sum(1 for r in results if r[0] == "FAIL")
print(f"RESULTS: {passes} PASS / {fails} FAIL ({elapsed:.1f}s)")
if fails:
    print("\nFAILURES:")
    for status, name, msg in results:
        if status == "FAIL":
            print(f"  - {name}: {msg}")
print("=" * 60)
sys.exit(1 if fails else 0)
