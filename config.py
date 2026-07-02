"""
config.py – Application configuration via pydantic-settings.

All values can be overridden via environment variables or a .env file
placed in the project root.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Default data directory – under the user's home folder so it works
# on any machine regardless of the current working directory.
_DATA_HOME = Path.home() / ".ms-word-mcp"


class Settings(BaseSettings):
    """Central settings object; populated from .env then environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Workspace scanning ───────────────────────────────────────────────────
    max_file_size_kb: int = Field(default=100, description="Max file size to read (KB)")
    max_files_to_scan: int = Field(default=200, description="Max files included in scan")
    max_content_chars: int = Field(default=2000, description="Max chars per file in prompt")
    scan_workers: int = Field(default=8, description="Parallel file-read workers")

    # ── Cache ────────────────────────────────────────────────────────────────
    cache_enabled: bool = Field(default=True, description="Enable SQLite workspace cache")
    cache_ttl_hours: int = Field(default=24, description="Cache entry TTL in hours (0=forever)")

    # ── Paths ────────────────────────────────────────────────────────────────
    # Generated documents go to ~/Downloads for easy access.
    # Override via OUTPUT_DIR env var if needed.
    output_dir: Path = Field(default=Path.home() / "Downloads", description="Generated documents")
    log_dir: Path = Field(default=_DATA_HOME / "logs", description="Log files")
    template_dir: Path = Field(default=_DATA_HOME / "templates", description=".dotx templates")

    # ── Word metadata ────────────────────────────────────────────────────────
    word_author: str = Field(default="Automated Project Analysis", description="Document author")
    word_company: str = Field(default="", description="Company name")

    # ── FastAPI server ───────────────────────────────────────────────────────
    api_host: str = Field(default="127.0.0.1", description="HTTP server host")
    api_port: int = Field(default=8000, description="HTTP server port")
    api_bearer_token: str = Field(default="", description="Bearer token for HTTP API auth")
    # Set AUTH_DISABLED=true in .env to suppress the no-auth startup warning.
    # Never expose the HTTP API without either setting api_bearer_token or
    # binding to 127.0.0.1 (the default) with AUTH_DISABLED=true.
    auth_disabled: bool = Field(
        default=False,
        description="Explicit opt-out of auth — suppresses startup warning for local-only use",
    )

    # ── RBAC token scopes (optional, HTTP API only) ──────────────────────────
    # When set, these tokens grant partial access in addition to api_bearer_token.
    # api_bearer_token continues to grant full (admin) access for backward compat.
    # rbac_generate_token: scan + document generation (implies read scope too)
    # rbac_read_token: read-only endpoints (health, metrics, security audit) only
    rbac_generate_token: str = Field(
        default="",
        description="Bearer token for generate scope (scan + create docs). Implies read.",
    )
    rbac_read_token: str = Field(
        default="",
        description="Bearer token for read-only scope (health, metrics, audit).",
    )

    # ── Logging ──────────────────────────────────────────────────────────────
    log_level: str = Field(default="INFO", description="Logging level")
    log_max_bytes: int = Field(default=10 * 1024 * 1024, description="Max log file size (bytes)")
    log_backup_count: int = Field(default=5, description="Number of log file rotations to keep")
    log_structured: bool = Field(default=True, description="Use structured JSON logging")

    # ── Quality gate ─────────────────────────────────────────────────────────
    quality_threshold: int = Field(default=70, description="Overall quality pass threshold (0–100)")
    section_fail_threshold: int = Field(default=60, description="Per-section fail trigger (0–100)")
    design_score_threshold: int = Field(default=55, description="Min geometry aesthetic score (0–100); decks below this are flagged")
    quality_max_retries: int = Field(default=3, description="Max retry attempts for failed sections")
    quality_weight_relevance: float = Field(default=0.30, description="Quality weight: relevance")
    quality_weight_depth: float = Field(default=0.20, description="Quality weight: depth")
    quality_weight_specificity: float = Field(default=0.25, description="Quality weight: specificity")
    quality_weight_coherence: float = Field(default=0.15, description="Quality weight: coherence")
    quality_weight_uniqueness: float = Field(default=0.10, description="Quality weight: uniqueness")

    # ── FastEmbed / sentence-transformers (auto-detected) ─────────────────────
    # No config needed – embedding_engine.py probes fastembed then sentence-transformers.
    # Model names are set in embedding_engine.py (_FASTEMBED_MODEL / _ST_MODEL).

    # ── FAISS (local ANN vector search) ─────────────────────────────────────────
    faiss_enabled: bool = Field(
        default=True,
        description="Enable FAISS ANN vector backend when faiss-cpu is installed",
    )

    # ── Hybrid Search Engine (enterprise-grade) ──────────────────────────────────
    hybrid_search_enabled: bool = Field(
        default=True,
        description="Enable the hybrid search engine (FAISS + BM25 + Graph). "
                    "Provides interactive retrieval for high-quality document generation.",
    )
    hybrid_index_chunk_size: int = Field(
        default=1200,
        description="Characters per chunk for hybrid search indexing (larger = better context)",
    )
    hybrid_index_wait_s: int = Field(
        default=30,
        description="Max seconds a scan_and_preview_* builder waits for an in-progress "
                    "hybrid index build before degrading to non-hybrid content. Prevents "
                    "the client hanging on a slow cold-start engine rebuild.",
    )
    hybrid_max_chunks_total: int = Field(
        default=50000,
        description="Maximum total chunks in hybrid index (supports enterprise codebases)",
    )
    hybrid_rrf_k: int = Field(
        default=60,
        description="Reciprocal Rank Fusion constant (standard=60, lower=sharper ranking)",
    )
    hybrid_max_drilldowns: int = Field(
        default=5,
        description="Maximum symbol drill-downs per section during content retrieval",
    )

    # ── Memory management ────────────────────────────────────────────────────
    max_memory_mb: int = Field(
        default=2048,
        description="RAG index memory cap in MB. When exceeded, in-memory FAISS is skipped. 0 = no cap.",
    )

    # ── Search backend selection ──────────────────────────────────────────────
    search_vector_backend: str = Field(
        default="auto",
        description=(
            "Dense-vector backend: 'auto' (usearch → faiss → none), "
            "'usearch', 'faiss', or 'none'."
        ),
    )
    search_bm25_backend: str = Field(
        default="auto",
        description="BM25 backend: 'auto' (tantivy → python), 'tantivy', or 'python'.",
    )
    search_rerank_top_k: int = Field(
        default=20,
        description=(
            "Number of candidates passed to the cross-encoder re-ranker. "
            "0 = disable re-ranking. Higher values improve precision at the "
            "cost of latency (each candidate is a model forward-pass)."
        ),
    )

    # ── Token budget ──────────────────────────────────────────────────────────
    token_budget_query_result: int = Field(
        default=6000,
        description=(
            "Maximum tokens returned by query_workspace(). "
            "Results are trimmed to stay within this budget before being "
            "sent to the LLM. 0 = no limit."
        ),
    )
    token_budget_file_content: int = Field(
        default=12000,
        description=(
            "Maximum tokens returned by get_file_content(). "
            "Content is trimmed at a token boundary then snapped to the last "
            "complete line. Set to 0 to rely on max_chars only. "
            "12000 ≈ 48 000 chars ≈ 1200 lines — enough for any real-world file "
            "while preventing context overflow during document generation."
        ),
    )

    # ── Tenant isolation ─────────────────────────────────────────────────────
    tenant_isolation_enabled: bool = Field(
        default=False,
        description="Restrict workspace scans to paths under tenant_root_dir.",
    )
    tenant_root_dir: str = Field(
        default="",
        description="Root directory that all workspace paths must be under when tenant isolation is active.",
    )

    # ── SIEM / syslog audit export ────────────────────────────────────────────
    siem_syslog_host: str = Field(
        default="",
        description="SIEM syslog destination host (empty = disabled).",
    )
    siem_syslog_port: int = Field(
        default=514,
        description="SIEM syslog destination port.",
    )
    siem_syslog_protocol: str = Field(
        default="UDP",
        description="SIEM syslog transport protocol: 'UDP' or 'TCP'.",
    )


# ══════════════════════════════════════════════════════════════════════════════
# Per-workspace / per-tenant configuration
# ══════════════════════════════════════════════════════════════════════════════

from pydantic import BaseModel  # noqa: E402 — placed here to avoid circular import

_CONFIG_FILENAME = ".ms-mcp-config.json"


class WorkspaceConfig(BaseModel):
    """
    Per-workspace configuration loaded from ``<workspace>/.ms-mcp-config.json``.

    Allows different workspaces (tenants) to override global Settings without
    touching environment variables or the server process.

    Fields default to global ``settings`` values if the JSON key is absent.
    """

    tenant_id: str = ""
    output_dir: Path = Path.home() / "Downloads"
    quality_threshold: int = 70
    max_file_size_kb: int = 100
    allowed_doc_types: list[str] = ["word", "pptx", "xlsx"]

    model_config = {"extra": "ignore"}


def load_workspace_config(workspace_path: str | Path) -> WorkspaceConfig:
    """
    Load per-workspace config from ``<workspace>/.ms-mcp-config.json``.

    Silently returns a default ``WorkspaceConfig`` if the file does not exist
    or cannot be parsed — never raises.
    """
    cfg_file = Path(workspace_path) / _CONFIG_FILENAME
    if cfg_file.is_file():
        try:
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            return WorkspaceConfig.model_validate(data)
        except Exception:
            pass
    return WorkspaceConfig()


# ── Structured JSON Formatter ─────────────────────────────────────────────────

class StructuredFormatter(logging.Formatter):
    """
    JSON structured logging for machine parsing and observability.

    Each log line is a single JSON object with standardized fields.
    """

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "module": record.name,
            "func": record.funcName,
            "msg": record.getMessage(),
        }
        # Inject request_id if available (from TracingFilter)
        if hasattr(record, "request_id") and record.request_id != "---":
            log_entry["rid"] = record.request_id
        # Inject duration if available
        if hasattr(record, "duration_ms"):
            log_entry["duration_ms"] = record.duration_ms
        # Include exception info
        if record.exc_info and record.exc_info[0]:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry, ensure_ascii=False)


def setup_logging(log_dir: Path | None = None, log_level: str = "INFO") -> None:
    """
    Configure root logger with:
      - Console handler (human-readable)
      - Rotating file handler (structured JSON, 10MB × 5 rotations)
      - TracingFilter for request_id injection
    """
    effective_dir = log_dir or (_DATA_HOME / "logs")
    effective_dir.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, log_level.upper(), logging.INFO)

    # Human-readable format for console
    console_fmt = "%(asctime)s | %(levelname)-8s | %(name)-25s | [%(request_id)s] %(message)s"
    date_fmt = "%Y-%m-%d %H:%M:%S"

    import sys as _sys
    # Pin the console handler to STDERR explicitly. stdout is the MCP stdio
    # JSON-RPC channel — logging there would corrupt the protocol.
    console_handler = logging.StreamHandler(_sys.stderr)
    console_handler.setFormatter(logging.Formatter(fmt=console_fmt, datefmt=date_fmt))
    # In MCP stdio mode the console stream is a pipe to the client. A high volume
    # of INFO logs during a render can fill that pipe faster than the client drains
    # it; once full, every further log write BLOCKS — stalling the render and the
    # tool response (the call appears to hang while the doc is actually produced).
    # Keep the console terse (WARNING+); full INFO/DEBUG still goes to the file.
    console_handler.setLevel(logging.WARNING)

    # Rotating file handler with structured JSON.
    # The filename is suffixed with the PID so two MCP server instances
    # (e.g. one per VS Code window) never contend on the same log file
    # during rotation (Windows raises WinError 32 when the file is held
    # open by another process).
    log_filename = f"mcp_server_{os.getpid()}.log"
    file_handler = logging.handlers.RotatingFileHandler(
        effective_dir / log_filename,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
        encoding="utf-8",
    )
    file_handler.setFormatter(StructuredFormatter())

    # Tracing filter (injects request_id into all records)
    from core.tracing import TracingFilter
    tracing_filter = TracingFilter()

    handlers: list[logging.Handler] = [console_handler, file_handler]
    for h in handlers:
        h.addFilter(tracing_filter)

    logging.basicConfig(level=level, handlers=handlers, force=True)


# Module-level singleton (safe – all fields have defaults)
settings = Settings()
