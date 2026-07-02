"""
server.py – Optional FastAPI HTTP interface.

Exposes the MCP tools as REST endpoints so they can be
called without a Claude Desktop / MCP client.

Supports Word (.docx), PowerPoint (.pptx), and Excel (.xlsx) generation.

⚠️  SECURITY WARNING ⚠️
    This server has NO authentication and NO rate limiting.
    It is designed for LOCAL USE ONLY (127.0.0.1).
    NEVER expose it to a network or the internet without first adding
    authentication middleware (e.g. HTTP Bearer token, OAuth2, or IP allowlist).
    The default CORS policy only allows localhost origins.

Run with:
    python server.py
    # or
    uvicorn server:app --host 127.0.0.1 --port 8000 --reload

Swagger UI: http://127.0.0.1:8000/docs
"""

from __future__ import annotations

import collections
import json
import logging
import threading
import time

import uvicorn
from fastapi import FastAPI, HTTPException, status, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from config import settings, setup_logging
from tools.report_tools import generate_project_report_impl
from tools.word_tools import create_word_document_impl
from tools.preview_tools import (
    approve_document_impl,
    preview_document_impl,
    scan_and_preview_impl,
)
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
from tools.workspace_tools import scan_workspace_impl

# ── Logging ───────────────────────────────────────────────────────────────────
setup_logging(log_dir=settings.log_dir, log_level=settings.log_level)
logger = logging.getLogger(__name__)

# ── Security interceptor (runtime threat detection) ───────────────────────────
from core.security_interceptor import install_security_interceptor
install_security_interceptor()

# ── FastAPI app ───────────────────────────────────────────────────────────────
app = FastAPI(
    title="MS Office Automation API",
    description=(
        "REST interface for the MS Office Automation MCP server. "
        "Scan workspaces and produce professional .docx, .pptx, and .xlsx files "
        "via pywin32 COM automation. "
        "No AI keys required — Copilot/Claude is the intelligence. "
        "\n\n⚠️ **Security notice:** This API has no authentication. "
        "It is intended for localhost use only. "
        "Do not expose to a network without adding auth middleware first."
    ),
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost", "http://127.0.0.1"],
    allow_methods=["POST", "GET"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Request-Id"],
)

# ── Per-IP rate limiter ───────────────────────────────────────────────────────
_IP_RATE_LIMIT = 120           # requests allowed per window per IP
_IP_RATE_WINDOW = 60.0         # window size in seconds
_ip_timestamps: dict[str, collections.deque] = {}
_ip_rate_lock = threading.Lock()
_MAX_IP_ENTRIES = 10_000       # cap dict size to prevent unbounded growth


def _check_ip_rate_limit(ip: str) -> bool:
    """Return True if *ip* has exceeded its per-minute request limit."""
    now = time.time()
    with _ip_rate_lock:
        ts = _ip_timestamps.setdefault(ip, collections.deque())
        ts.append(now)
        # Prune entries outside the window
        cutoff = now - _IP_RATE_WINDOW
        while ts and ts[0] < cutoff:
            ts.popleft()
        # Evict oldest IP entry when dict grows too large
        if len(_ip_timestamps) > _MAX_IP_ENTRIES:
            oldest_ip = min(
                _ip_timestamps,
                key=lambda k: _ip_timestamps[k][-1] if _ip_timestamps[k] else 0.0,
            )
            del _ip_timestamps[oldest_ip]
        return len(ts) > _IP_RATE_LIMIT


# ── RBAC scope helpers ────────────────────────────────────────────────────────
_SCOPE_READ = "read"
_SCOPE_GENERATE = "generate"
# Paths accessible with read scope only
_READ_ONLY_PATHS = frozenset({"/health", "/metrics", "/api/security/audit"})
# Paths with no auth required (Swagger UI)
_OPEN_PATHS = frozenset({"/docs", "/openapi.json", "/redoc"})


def _required_scope(path: str) -> str:
    if path in _READ_ONLY_PATHS:
        return _SCOPE_READ
    return _SCOPE_GENERATE


def _bearer_has_scope(supplied: str, required: str) -> bool:
    """Return True if *supplied* bearer token grants the *required* scope."""
    if not supplied:
        return False
    # Admin (api_bearer_token) grants everything
    admin = settings.api_bearer_token
    if admin and supplied == admin:
        return True
    # Generate token grants both read and generate scopes
    gen = settings.rbac_generate_token
    if gen and supplied == gen:
        return True
    # Read token grants read scope only
    rdt = settings.rbac_read_token
    if rdt and supplied == rdt and required == _SCOPE_READ:
        return True
    return False


# ── Auth guard: warn loudly when neither token nor explicit opt-out is set ────

_auth_warning_issued = False


def _check_auth_config() -> None:
    """Emit a one-time WARNING if the HTTP API is running without authentication."""
    global _auth_warning_issued
    if _auth_warning_issued:
        return
    _auth_warning_issued = True
    if not settings.api_bearer_token and not settings.auth_disabled:
        logger.warning(
            "[SECURITY] HTTP API is running WITHOUT authentication. "
            "Set API_BEARER_TOKEN=<secret> in .env, or set AUTH_DISABLED=true "
            "to acknowledge that this server is local-only. "
            "NEVER expose this port to a network without auth."
        )


# ── Security middleware: rate limiting, auth/RBAC, size cap, response headers ─

@app.middleware("http")
async def security_middleware(request: Request, call_next):
    """
    Layered HTTP security middleware:

    1. Request body size cap (10 MB) — reject oversized payloads early.
    2. Per-IP rate limiting (120 req/min) — prevent brute-force and DoS.
    3. Bearer token auth + RBAC scope enforcement.
    4. Security response headers on every response.
    """
    _check_auth_config()
    path = request.url.path

    # 1. Request size cap
    cl_header = request.headers.get("content-length")
    if cl_header:
        try:
            if int(cl_header) > 10 * 1024 * 1024:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request body too large (max 10 MB)."},
                )
        except ValueError:
            pass

    # 2. Per-IP rate limit
    client_ip = (request.client.host if request.client else None) or "unknown"
    if _check_ip_rate_limit(client_ip):
        logger.warning("Rate limit exceeded for IP %s on %s", client_ip, path)
        return JSONResponse(
            status_code=429,
            content={"detail": "Too many requests. Please slow down."},
            headers={"Retry-After": "60"},
        )

    # 3. Auth + RBAC (open paths skip auth)
    if path not in _OPEN_PATHS:
        any_token = settings.api_bearer_token or settings.rbac_generate_token or settings.rbac_read_token
        if any_token:
            auth = request.headers.get("authorization", "")
            if not auth.startswith("Bearer "):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Missing Bearer token."},
                    headers={"WWW-Authenticate": "Bearer"},
                )
            supplied = auth[7:]
            required = _required_scope(path)
            if not _bearer_has_scope(supplied, required):
                return JSONResponse(
                    status_code=403,
                    content={"detail": f"Token does not grant '{required}' scope for this endpoint."},
                )

    response = await call_next(request)

    # 4. Security response headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; "
        "script-src 'self' 'unsafe-inline'; "  # required for Swagger UI
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "font-src 'self' data:; "
        "frame-ancestors 'none';"
    )
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    # Remove server fingerprinting header
    response.headers.pop("server", None)

    return response


# ── Request / Response models ─────────────────────────────────────────────────

class ScanRequest(BaseModel):
    workspace_path: str = Field(default=".", description="Directory to scan")


class CreateDocumentRequest(BaseModel):
    content_json: str = Field(..., description="JSON DocumentSpec string")
    output_filename: str = Field(default="document.docx", description="Output filename")
    template_path: str = Field(default="", description="Optional .dotx template path")


class ReportRequest(BaseModel):
    workspace_path: str = Field(default=".", description="Directory to analyse")
    output_filename: str = Field(default="project_report.docx", description="Output filename")


class CreatePptRequest(BaseModel):
    content_json: str = Field(..., description="JSON PresentationSpec string")
    output_filename: str = Field(default="presentation.pptx", description="Output filename")
    template_path: str = Field(default="", description="Optional .potx template path")


class CreateExcelRequest(BaseModel):
    content_json: str = Field(..., description="JSON SpreadsheetSpec string")
    output_filename: str = Field(default="spreadsheet.xlsx", description="Output filename")
    template_path: str = Field(default="", description="Optional .xltx template path")


class PreviewRequest(BaseModel):
    workspace_path: str = Field(default=".", description="Directory to scan")
    style_hints: str = Field(default="", description="Style preferences, e.g. 'green theme, Arial font'")
    doc_type: str = Field(default="Project Report", description="Document type (e.g. 'Technical Specification')")
    status: str = Field(default="Draft", description="'Draft' or 'Final'")
    confidentiality: str = Field(default="Internal Use Only", description="Sensitivity level")
    audience: str = Field(default="", description="Target audience (e.g. 'Development Team')")
    diagrams: str = Field(default="Auto", description="Diagram preference ('Auto', 'All', 'None')")


class PreviewDocumentRequest(BaseModel):
    content_json: str = Field(..., description="JSON spec string (DocumentSpec / PresentationSpec / SpreadsheetSpec)")


class ApproveDocumentRequest(BaseModel):
    temp_path: str = Field(..., description="Temp file path from preview step")
    output_filename: str = Field(default="document.docx", description="Desired filename in Downloads")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_or_raise(raw_json: str) -> dict:
    """Parse JSON tool result; raise 500 on error keys."""
    data = json.loads(raw_json)
    if "error" in data:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=data["error"],
        )
    if data.get("success") is False:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=data.get("error", "Unknown error"),
        )
    return data


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health", summary="Health check")
async def health() -> JSONResponse:
    """Full health check with subsystem diagnostics."""
    import dataclasses
    from core.health import HealthStatus
    report = dataclasses.asdict(HealthStatus.check_all())
    status_code = 200 if report["status"] == "healthy" else 503
    return JSONResponse(report, status_code=status_code)


@app.get("/metrics", summary="Internal metrics")
async def metrics() -> JSONResponse:
    """Expose in-process metrics (counters, histograms, gauges)."""
    from core.metrics import get_metrics
    return JSONResponse(get_metrics().summary())


@app.post("/api/scan-workspace", summary="Scan workspace directory")
async def scan_workspace(request: ScanRequest) -> JSONResponse:
    """
    Scan a project directory and return metadata for important files.
    """
    raw = await scan_workspace_impl(request.workspace_path)
    data = _parse_or_raise(raw)
    return JSONResponse(data)


@app.post("/api/create-document", summary="Create Word document from spec")
async def create_document(request: CreateDocumentRequest) -> JSONResponse:
    """
    Render a DocumentSpec JSON string to a professional .docx file.
    """
    raw = await create_word_document_impl(
        request.content_json,
        request.output_filename,
        request.template_path,
    )
    data = _parse_or_raise(raw)
    return JSONResponse(data)


@app.post("/api/generate-report", summary="Full pipeline: workspace → AI → Word")
async def generate_report(request: ReportRequest) -> JSONResponse:
    """
    End-to-end: scan workspace, generate AI summary, create Word document.
    Returns the path to the generated .docx file.
    """
    raw = await generate_project_report_impl(
        request.workspace_path,
        request.output_filename,
    )
    data = _parse_or_raise(raw)
    return JSONResponse(data)


@app.post("/api/create-ppt", summary="Create PowerPoint from spec")
async def create_ppt(request: CreatePptRequest) -> JSONResponse:
    """
    Render a PresentationSpec JSON string to a professional .pptx file.
    """
    raw = await create_ppt_document_impl(
        request.content_json,
        request.output_filename,
        request.template_path,
    )
    data = _parse_or_raise(raw)
    return JSONResponse(data)


@app.post("/api/create-excel", summary="Create Excel workbook from spec")
async def create_excel(request: CreateExcelRequest) -> JSONResponse:
    """
    Render a SpreadsheetSpec JSON string to a professional .xlsx file.
    """
    raw = await create_excel_document_impl(
        request.content_json,
        request.output_filename,
        request.template_path,
    )
    data = _parse_or_raise(raw)
    return JSONResponse(data)


# ── Approval workflow: Word ───────────────────────────────────────────────────

@app.post("/api/scan-and-preview", summary="Step 1: Scan workspace → Word preview")
async def scan_and_preview(request: PreviewRequest) -> JSONResponse:
    """Scan workspace, auto-build DocumentSpec, render to TEMP for review."""
    raw = await scan_and_preview_impl(
        workspace_path=request.workspace_path,
        style_hints=request.style_hints,
        doc_type=request.doc_type,
        status=request.status,
        confidentiality=request.confidentiality,
        audience=request.audience,
        diagrams=request.diagrams,
    )
    data = _parse_or_raise(raw)
    return JSONResponse(data)


@app.post("/api/preview-document", summary="Step 1b: Re-render Word preview")
async def preview_document(request: PreviewDocumentRequest) -> JSONResponse:
    """Render a modified DocumentSpec to TEMP for review."""
    raw = await preview_document_impl(request.content_json)
    data = _parse_or_raise(raw)
    return JSONResponse(data)


# ── Approval workflow: PowerPoint ─────────────────────────────────────────────

@app.post("/api/scan-and-preview-ppt", summary="Step 1: Scan workspace → PPT preview")
async def scan_and_preview_ppt(request: PreviewRequest) -> JSONResponse:
    """Scan workspace, auto-build PresentationSpec, render to TEMP for review."""
    raw = await scan_and_preview_ppt_impl(
        workspace_path=request.workspace_path,
        style_hints=request.style_hints,
        doc_type=request.doc_type,
        status=request.status,
        confidentiality=request.confidentiality,
        audience=request.audience,
        diagrams=request.diagrams,
    )
    data = _parse_or_raise(raw)
    return JSONResponse(data)


@app.post("/api/preview-ppt-document", summary="Step 1b: Re-render PPT preview")
async def preview_ppt_document(request: PreviewDocumentRequest) -> JSONResponse:
    """Render a modified PresentationSpec to TEMP for review."""
    raw = await preview_ppt_document_impl(request.content_json)
    data = _parse_or_raise(raw)
    return JSONResponse(data)


# ── Approval workflow: Excel ──────────────────────────────────────────────────

@app.post("/api/scan-and-preview-excel", summary="Step 1: Scan workspace → Excel preview")
async def scan_and_preview_excel(request: PreviewRequest) -> JSONResponse:
    """Scan workspace, auto-build SpreadsheetSpec, render to TEMP for review."""
    raw = await scan_and_preview_excel_impl(
        workspace_path=request.workspace_path,
        style_hints=request.style_hints,
        doc_type=request.doc_type,
        status=request.status,
        confidentiality=request.confidentiality,
        audience=request.audience,
        diagrams=request.diagrams,
    )
    data = _parse_or_raise(raw)
    return JSONResponse(data)


@app.post("/api/preview-excel-document", summary="Step 1b: Re-render Excel preview")
async def preview_excel_document(request: PreviewDocumentRequest) -> JSONResponse:
    """Render a modified SpreadsheetSpec to TEMP for review."""
    raw = await preview_excel_document_impl(request.content_json)
    data = _parse_or_raise(raw)
    return JSONResponse(data)


# ── Approval workflow: Shared ─────────────────────────────────────────────────

@app.post("/api/approve-document", summary="Step 2: Approve and save to Downloads")
async def approve_document(request: ApproveDocumentRequest) -> JSONResponse:
    """Copy approved temp file to Downloads. Works for .docx, .pptx, .xlsx."""
    raw = await approve_document_impl(request.temp_path, request.output_filename)
    data = _parse_or_raise(raw)
    return JSONResponse(data)


# ── Security audit ────────────────────────────────────────────────────────────

@app.get("/api/security/audit", summary="Security interceptor audit log")
async def security_audit(level: str = "", limit: int = 20) -> JSONResponse:
    """
    View the security interceptor's audit log and threat summary.

    Every API call is inspected by the security interceptor before execution.
    Returns blocked, flagged, and safe events with aggregate statistics.

    Args:
        level: Filter by threat level: "block", "review", "safe", or "" for all.
        limit: Max entries (1–100, default 20).
    """
    from core.security_interceptor import get_interceptor
    interceptor = get_interceptor()
    limit = min(max(limit, 1), 100)
    return JSONResponse({
        "summary": interceptor.get_threat_summary(),
        "recent_events": interceptor.get_audit_log(limit=limit, level=level or None),
    })


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logger.info(
        "Starting FastAPI server on http://%s:%d",
        settings.api_host,
        settings.api_port,
    )
    uvicorn.run(
        "server:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=False,
        log_level=settings.log_level.lower(),
    )
