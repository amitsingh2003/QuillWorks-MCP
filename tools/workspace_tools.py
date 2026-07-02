"""
tools/workspace_tools.py – Optimized workspace scanner.

Features:
  - Persistent thread pool (module-level, not recreated per scan)
  - SQLite cache with mtime-based invalidation (instant re-scans)
  - Incremental scan manifest (only re-reads changed files)
  - Request deduplication (concurrent duplicate scans share result)
  - FTS5 full-text search across cached content
  - Metrics instrumentation
"""

from __future__ import annotations

import logging
import os
import time
from concurrent.futures import as_completed
from pathlib import Path
from typing import List, Optional, Set

# ── Fast JSON serialisation (orjson 3-10× faster than stdlib json) ───────────
try:
    import orjson as _orjson

    def _json_dumps(obj: object, *, indent: bool = True) -> str:
        opts = _orjson.OPT_INDENT_2 if indent else 0
        return _orjson.dumps(obj, option=opts).decode()

    def _json_loads(s: str) -> object:
        return _orjson.loads(s)

except ImportError:
    import json as _json

    def _json_dumps(obj: object, *, indent: bool = True) -> str:  # type: ignore[misc]
        return _json.dumps(obj, indent=2 if indent else None)

    def _json_loads(s: str) -> object:  # type: ignore[misc]
        return _json.loads(s)

import json  # kept for legacy callers that pass json.dumps directly

from config import settings
from models.document_models import FileInfo, WorkspaceData
from cache.workspace_cache import get_cache
from cache.token_counter import count_tokens, budget_text
from core.worker_pool import get_worker_pool
from core.metrics import get_metrics
from core.tracing import new_request_id
from core.dedup import get_deduplicator
from core.scan_manifest import get_manifest_store, ScanManifest

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

IMPORTANT_EXTENSIONS: Set[str] = {
    # Source code
    ".py", ".js", ".ts", ".tsx", ".jsx",
    ".cs", ".java", ".go", ".rs", ".cpp", ".c", ".h", ".hpp",
    ".rb", ".php", ".swift", ".kt", ".scala",
    # Config / build
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml",
    ".gradle", ".cmake", ".lock",
    # Documentation
    ".md", ".txt", ".rst", ".adoc",
    # Web
    ".html", ".css", ".scss", ".less",
    # Data / query
    ".sql", ".graphql",
    # Scripts
    ".sh", ".bat", ".ps1", ".cmd",
    # Infrastructure
    ".tf", ".hcl",
    # Office documents — content extracted via markitdown (see _read_content)
    ".docx", ".pptx", ".xlsx", ".pdf",
}

IMPORTANT_FILENAMES: Set[str] = {
    "readme", "requirements", "package", "setup", "makefile",
    "dockerfile", "docker-compose", "docker-compose.override",
    ".env.example", ".env.sample", "changelog", "contributing",
    "license", "pipfile", "gemfile", "cargo", "go.mod", "go.sum",
    "pyproject", "setup.cfg", "justfile", "taskfile",
}

SKIP_DIRS: Set[str] = {
    ".git", ".svn", ".hg",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "node_modules", ".venv", "venv", "env",
    "dist", "build", "target", "out", ".next", ".nuxt",
    "coverage", ".tox", ".eggs",
    "outputs", "logs",
    ".idea", ".vscode",
    "bin", "obj",
}

# Files that must NEVER be scanned — secrets / credentials leakage risk.
# These are checked by exact filename (lowercased) before extension checks.
SECRETS_FILENAMES: Set[str] = {
    ".env", ".env.local", ".env.production", ".env.staging", ".env.test",
    ".env.development", ".env.ci", ".env.override",
    ".secrets", "secrets.yaml", "secrets.yml", "secrets.json",
    "credentials", "credentials.json", "credentials.yml",
    ".netrc", ".htpasswd", ".pgpass",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa",
    "*.pem", "*.key", "*.p12", "*.pfx",
    "serviceaccount.json", "service-account.json",
    "vault-token", ".vault-token",
}


# ── Helpers ───────────────────────────────────────────────────────────────────

def _should_include(path: Path) -> bool:
    """Return True if this file should be included in the scan."""
    # Security: never include known secrets files (two-layer check)
    from core.sandbox import is_secrets_file
    name_lower = path.name.lower()
    # Check against local SECRETS_FILENAMES set first (fast, no import)
    if name_lower in {s.lower() for s in SECRETS_FILENAMES if '*' not in s}:
        logger.debug("Skipping secrets file: %s", path.name)
        return False
    if is_secrets_file(path.name):
        return False

    name_lower = path.name.lower()
    stem_lower = path.stem.lower()
    ext_lower = path.suffix.lower()

    if name_lower in IMPORTANT_FILENAMES or stem_lower in IMPORTANT_FILENAMES:
        return True
    if ext_lower in IMPORTANT_EXTENSIONS:
        return True
    # No-extension specials: Dockerfile, Makefile, Vagrantfile…
    if path.suffix == "" and name_lower in {
        "dockerfile", "makefile", "rakefile", "vagrantfile", "procfile",
    }:
        return True
    return False


_MARKITDOWN_EXTENSIONS: Set[str] = {".docx", ".pptx", ".xlsx", ".pdf"}


def _read_content(path: Path, max_kb: int) -> Optional[str]:
    """
    Read file text.  Office/PDF files are converted to markdown via
    markitdown before being returned; all others are read as UTF-8 text.

    Returns a notice string for oversized or unreadable files.
    """
    try:
        size = path.stat().st_size
        if size > max_kb * 1024:
            return f"[Skipped – {size / 1024:.1f} KB exceeds {max_kb} KB limit]"

        ext = path.suffix.lower()

        # ── Office / PDF → Markdown via markitdown ────────────────────────────
        if ext in _MARKITDOWN_EXTENSIONS:
            return _read_content_office(path)

        # ── Plain-text files ──────────────────────────────────────────────────
        for encoding in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
            try:
                content = path.read_text(encoding=encoding)
                from core.sandbox import redact_secrets
                return redact_secrets(content)
            except (UnicodeDecodeError, ValueError):
                continue
        return "[Binary or unreadable file]"
    except PermissionError:
        return "[Permission denied]"
    except OSError as exc:
        logger.debug("Could not read %s: %s", path, exc)
        return None


def _read_content_office(path: Path) -> Optional[str]:
    """
    Convert an Office/PDF file to clean Markdown using markitdown.

    markitdown preserves headings, tables, lists, and paragraph structure —
    everything the hybrid search engine needs to build a useful index.

    Returns None (skip the file) if markitdown is not installed.
    """
    try:
        from markitdown import MarkItDown  # type: ignore[import-untyped]

        md = MarkItDown()
        result = md.convert(str(path))
        text = result.text_content or ""
        if not text.strip():
            return f"[{path.name} — no text extracted by markitdown]"

        # Redact any secrets embedded in document text
        from core.sandbox import redact_secrets
        text = redact_secrets(text)

        # Prepend a header so the index knows this is a converted doc
        header = f"<!-- source: {path.name} (converted from {path.suffix[1:].upper()}) -->\n"
        return header + text
    except ImportError:
        logger.debug("markitdown not installed — skipping Office file %s", path.name)
        return f"[{path.name} — install markitdown to index Office files]"
    except Exception as exc:
        logger.debug("markitdown conversion failed for %s: %s", path.name, exc)
        return f"[{path.name} — markitdown conversion error: {exc}]"


def _infer_project_name(root: Path) -> str:
    """Guess the project name from manifest files or directory name."""
    # package.json → "name"
    pkg = root / "package.json"
    if pkg.exists():
        try:
            data = json.loads(pkg.read_text(encoding="utf-8"))
            if name := data.get("name"):
                return str(name)
        except Exception:
            pass

    # pyproject.toml → [project] name = "…"
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        try:
            for line in pyproject.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped.startswith("name") and "=" in stripped:
                    return stripped.split("=", 1)[-1].strip().strip("\"'")
        except Exception:
            pass

    return root.name or "Unknown Project"


# ── Parallel I/O helpers ──────────────────────────────────────────────────────


def _read_file_info(
    fpath: Path, root: Path, max_kb: int, cache, workspace_key: str
) -> Optional[FileInfo]:
    """
    Read a single file (cache-aware). Runs in a thread pool worker.
    Returns FileInfo or None if unreadable.
    """
    try:
        stat = fpath.stat()
        rel = str(fpath.relative_to(root)).replace("\\", "/")
        mtime = stat.st_mtime
        size = stat.st_size

        # Check cache first
        cached = cache.get(workspace_key, rel, mtime, size)
        if cached is not None:
            get_metrics().increment("cache.hits")
            return FileInfo(
                path=cached["path"],
                name=cached["name"],
                extension=cached["extension"],
                size_bytes=cached["size_bytes"],
                content=cached["content"],
            )

        get_metrics().increment("cache.misses")

        # Cache miss → read from disk
        content = _read_content(fpath, max_kb)

        info = FileInfo(
            path=rel,
            name=fpath.name,
            extension=fpath.suffix,
            size_bytes=size,
            content=content,
        )

        # Store in cache
        cache.put(
            workspace_key,
            {
                "path": rel,
                "name": fpath.name,
                "extension": fpath.suffix,
                "size_bytes": size,
                "content": content,
            },
            mtime,
        )

        return info
    except OSError as exc:
        logger.debug("Skipping %s: %s", fpath, exc)
        return None


# ── Public implementation ─────────────────────────────────────────────────────

async def scan_workspace_impl(
    workspace_path: str = ".",
    query: str = "",
    compress: bool = True,
    scan_mode: str = "native",
    output_mode: str = "standard",
    _internal: bool = False,
) -> str:
    import os as _os
    if workspace_path in (".", "", None):
        env_ws = _os.environ.get("MS_MCP_DEFAULT_WORKSPACE", "").strip()
        if env_ws:
            workspace_path = env_ws
    """
    Scan a workspace directory and return a JSON-encoded WorkspaceData.

    Optimizations:
      - Request deduplication (concurrent calls share result)
      - Persistent thread pool (not recreated per call)
      - Incremental manifest (only re-reads changed files)
      - SQLite cache (mtime-based invalidation)
      - Metrics instrumentation
      - Headroom-BM25 compression when response exceeds budget
      - Tool-result offloading when even compressed response is too large

    Args:
        workspace_path: Directory to scan (default: current working directory).
        query:          Optional topic/keyword to bias BM25 ranking
                        (e.g. "database models", "authentication"). Empty =
                        structural relevance heuristic.
        compress:       If True (default), apply Headroom-BM25 compression
                        when the raw response would exceed ~15K tokens.
        scan_mode:      "native" (default) uses the built-in Tree-sitter
                        scanner. "repomix" shells out to Repomix CLI for
                        aggressive AST folding + secret scrubbing — useful
                        for very large monorepos. Falls back to native if
                        Repomix is unavailable.
        output_mode:    Controls token usage of the response:
                        "quick"    — file tree + stats only, no content
                                     (~400-800 tokens). Use for orientation
                                     before deciding what to fetch.
                        "standard" — BM25-compressed content (default,
                                     ~3-8K tokens). Good for most document
                                     generation tasks.
                        "full"     — raw uncompressed content. Only needed
                                     when full fidelity is essential.
        _internal:      When True, skip compression and offloading. Used by
                        internal callers (ppt_tools, excel_tools, etc.) that
                        need the full raw WorkspaceData JSON.

    Returns:
        JSON string (WorkspaceData, or compressed/offloaded variant).
    """
    # Security: validate workspace path is safe to scan
    from core.sandbox import validate_workspace_path, SecurityError
    try:
        validate_workspace_path(workspace_path)
    except SecurityError as sec_err:
        logger.warning("Workspace path blocked: %s", sec_err)
        return json.dumps({"error": str(sec_err)})

    # Tenant isolation: when enabled, workspace must reside under the configured root.
    # Prevents cross-tenant scanning when the server is shared across user groups.
    if settings.tenant_isolation_enabled and settings.tenant_root_dir:
        _tenant_root = Path(settings.tenant_root_dir).resolve()
        _ws_resolved = Path(workspace_path).resolve()
        try:
            _ws_resolved.relative_to(_tenant_root)
        except ValueError:
            logger.warning(
                "Tenant isolation: blocked workspace %s (not under %s)",
                _ws_resolved, _tenant_root,
            )
            return json.dumps({
                "error": "Tenant isolation violation: workspace path is outside the allowed tenant root.",
                "workspace": str(_ws_resolved),
                "tenant_root": str(_tenant_root),
                "hint": "Set TENANT_ROOT_DIR in .env to the parent of your allowed workspace directories.",
            })

    # Deduplicate concurrent calls for the same workspace
    resolved = str(Path(workspace_path).resolve())
    dedup_key = f"scan:{resolved}:{query}:{compress}:{scan_mode}"
    dedup = get_deduplicator()

    if scan_mode == "repomix":
        raw = await dedup.execute(
            dedup_key, _scan_workspace_via_repomix, resolved
        )
    else:
        raw = await dedup.execute(
            dedup_key, _scan_workspace_internal, workspace_path
        )

    # Internal callers need the full raw data — skip compression/offload
    if _internal:
        return raw

    # Quick mode: strip all content and return a compact structural summary.
    # The hybrid index was still built above (enables query_workspace later),
    # but the LLM receives only the file tree + stats — ~400-800 tokens.
    if output_mode == "quick":
        return _build_quick_scan_response(raw, query=query)

    # Apply compression + offload pipeline
    # NOTE: When hybrid search is enabled, compression is less critical because
    # the document builder pulls targeted content via interactive retrieval
    # rather than relying on the compressed scan. Compression is kept as a
    # fallback for non-hybrid consumers.
    # "full" mode explicitly opts out of compression.
    if compress and output_mode != "full":
        try:
            from config import settings as _comp_cfg
            if not getattr(_comp_cfg, "hybrid_search_enabled", False):
                from cache.scan_compression import compress_scan_response
                raw = compress_scan_response(raw, query=query or None)
            else:
                logger.debug("scan compression skipped (hybrid search active)")
        except Exception as exc:
            logger.debug("scan compression skipped: %s", exc)

    try:
        from core.offload import offload_payload
        raw = offload_payload(raw, tool_name="scan_workspace")
    except Exception as exc:
        logger.debug("scan offload skipped: %s", exc)

    return raw


async def _scan_workspace_via_repomix(workspace_path: str) -> str:
    """
    Alternative scanner: shell out to Repomix for local packing.

    Falls back to the native scanner if Repomix is not installed or fails.
    """
    import asyncio as _asyncio
    import tempfile as _tempfile
    from pathlib import Path as _Path

    try:
        from tools.remote_repo_tools import (
            _has_repomix, _run_repomix_local, _repomix_json_to_workspace,
        )
    except ImportError as exc:
        logger.warning("repomix backend unavailable: %s", exc)
        return await _scan_workspace_internal(workspace_path)

    if not _has_repomix():
        logger.info("repomix not installed; using native scanner")
        return await _scan_workspace_internal(workspace_path)

    loop = _asyncio.get_running_loop()
    with _tempfile.TemporaryDirectory(prefix="msmcp_repomix_local_") as tmp:
        out = _Path(tmp) / "packed.json"
        ok, msg = await loop.run_in_executor(
            None, _run_repomix_local, _Path(workspace_path), out
        )
        if not ok:
            logger.warning("repomix local scan failed (%s); falling back", msg)
            return await _scan_workspace_internal(workspace_path)
        return _repomix_json_to_workspace(out, f"local://{workspace_path}")


async def _scan_workspace_internal(workspace_path: str = ".") -> str:
    """Internal scan implementation (called via deduplicator)."""
    metrics = get_metrics()
    new_request_id()

    try:
        root = Path(workspace_path).resolve()

        if not root.exists():
            return json.dumps({"error": f"Path does not exist: {workspace_path}"})
        if not root.is_dir():
            return json.dumps({"error": f"Path is not a directory: {workspace_path}"})

        # Guard against the common misconfiguration where workspace_path is "."
        # and the MCP server process was started from its own install directory.
        # Only triggers for implicit/default paths — an explicit absolute path
        # pointing at the install dir is intentional (e.g. documenting the tool itself).
        _mcp_install_dir = Path(__file__).resolve().parent.parent
        _explicit = workspace_path not in (".", "", None)
        if root == _mcp_install_dir and not _explicit:
            return json.dumps({
                "error": (
                    "workspace_path resolved to the MCP server's own install directory "
                    f"({root}). This means no explicit workspace was provided and the "
                    "server was launched from its install location. "
                    "Pass the actual project path explicitly, e.g. "
                    "workspace_path='C:/Users/you/my-project', or set the "
                    "MS_MCP_DEFAULT_WORKSPACE environment variable in mcp.json."
                ),
                "hint": "See README § 'Pass your real workspace folder' for setup instructions.",
            })

        logger.info("Scanning workspace: %s", root)
        t0 = time.perf_counter()

        # Load per-workspace config overrides (e.g. tenant_id, max_file_size_kb)
        from config import load_workspace_config
        ws_config = load_workspace_config(root)
        if ws_config.tenant_id:
            logger.info("Workspace tenant: %s", ws_config.tenant_id)

        cache = get_cache()
        workspace_key = str(root)
        cache.set_workspace(workspace_key)
        manifest_store = get_manifest_store()

        # Load .mcpignore / .gitignore patterns
        from core.ignore_patterns import load_ignore_rules
        ignore_rules = load_ignore_rules(root)

        # Start file watcher for real-time cache invalidation
        from cache.file_watcher import get_workspace_watcher
        try:
            get_workspace_watcher().watch(root)
        except Exception as exc:
            logger.debug("File watcher unavailable: %s", exc)

        # Phase 1: Walk directory tree (fast, metadata only)
        candidates: List[Path] = []
        total_files = 0
        current_file_state: dict[str, tuple[float, int]] = {}

        for dirpath, dirnames, filenames in os.walk(str(root)):
            # Prune traversal: skip unwanted directories in-place
            dirnames[:] = [
                d for d in sorted(dirnames)
                if d not in SKIP_DIRS and not d.startswith(".")
                and not ignore_rules.is_ignored(
                    str(Path(dirpath, d).relative_to(root)).replace("\\", "/"),
                    is_dir=True,
                )
            ]

            for fname in sorted(filenames):
                total_files += 1
                fpath = Path(dirpath) / fname

                # Check .mcpignore / .gitignore rules
                rel = str(fpath.relative_to(root)).replace("\\", "/")
                if ignore_rules.is_ignored(rel):
                    continue

                if not _should_include(fpath):
                    continue
                if len(candidates) >= settings.max_files_to_scan:
                    continue

                candidates.append(fpath)
                # Track state for manifest
                try:
                    stat = fpath.stat()
                    rel = str(fpath.relative_to(root)).replace("\\", "/")
                    current_file_state[rel] = (stat.st_mtime, stat.st_size)
                except OSError:
                    pass

        # Check manifest for incremental scan
        old_manifest = manifest_store.load(workspace_key)
        if old_manifest:
            delta = old_manifest.compute_delta(current_file_state)
            if not delta.has_changes:
                # No changes — use cached data, skip file reads entirely
                metrics.increment("scan.cache_hit_full")
                logger.info("Scan: no changes detected, using cached results")
            else:
                metrics.increment("scan.incremental")
                logger.info(
                    "Incremental scan: %s",
                    f"+{len(delta.added)} ~{len(delta.modified)} -{len(delta.removed)}"
                )
                # Evict cache entries for deleted files so they do not appear
                # as ghost content in future RAG queries or document sections.
                if delta.removed:
                    for removed_rel in delta.removed:
                        try:
                            cache.invalidate(workspace_key, removed_rel)
                        except Exception as _evict_exc:
                            logger.debug(
                                "Cache eviction failed for %s: %s", removed_rel, _evict_exc
                            )
                    logger.info(
                        "Scan: evicted %d deleted-file cache entries", len(delta.removed)
                    )
        else:
            metrics.increment("scan.full")

        # Phase 2: Parallel file reads using persistent worker pool
        files: List[FileInfo] = []
        pool = get_worker_pool()

        futures = {
            pool.submit(
                _read_file_info, fpath, root, settings.max_file_size_kb, cache, workspace_key
            ): fpath
            for fpath in candidates
        }

        for future in as_completed(futures):
            result = future.result()
            if result is not None:
                files.append(result)

        # Sort by path for deterministic output
        files.sort(key=lambda f: f.path)

        # Commit all cache writes
        cache.commit()

        project_name = _infer_project_name(root)
        cache.put_scan_meta(workspace_key, project_name, total_files)

        # Save manifest for next incremental scan
        new_manifest = ScanManifest(
            workspace=workspace_key,
            scan_time=time.time(),
            file_entries=current_file_state,
        )
        manifest_store.save(workspace_key, new_manifest)

        import concurrent.futures

        # Build Hybrid Search Index (enterprise-grade, background)
        # Combines vector, BM25, and graph-based search into a persistent
        # index that enables interactive retrieval during document generation.
        # (Also builds CodeGraph internally via AST parsing — no separate
        # extract_workspace_intel call needed.)
        hybrid_stats = None
        try:
            from config import settings as _cfg
            if _cfg.hybrid_search_enabled:
                from cache.hybrid_search import get_hybrid_engine

                def _do_hybrid_index():
                    try:
                        engine = get_hybrid_engine(str(root))
                        enriched_dicts = [
                            {"path": f.path, "name": f.name, "content": f.content,
                             "extension": f.extension, "size_bytes": f.size_bytes}
                            for f in files if f.content
                        ]
                        stats = engine.index_workspace(enriched_dicts)
                        if stats:
                            logger.info(
                                "Hybrid index ready: %d files, %d chunks, %d symbols, %d graph nodes",
                                stats.total_files, stats.total_chunks,
                                stats.total_symbols, stats.graph_nodes,
                            )
                    except Exception as _exc:
                        logger.debug("Hybrid index build failed (non-fatal): %s", _exc)

                # Fire-and-forget: don't block the scan waiting for indexing.
                # The engine marks itself as indexed once done; document generation
                # will wait if it runs before indexing completes.
                hybrid_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                hybrid_pool.submit(_do_hybrid_index)
                hybrid_pool.shutdown(wait=False)
                logger.info("Hybrid index: build launched in background")
        except Exception as hybrid_exc:
            logger.debug("Hybrid index launch skipped (non-fatal): %s", hybrid_exc)

        elapsed = time.perf_counter() - t0
        metrics.record_duration("scan.duration_ms", elapsed * 1000)
        metrics.set_gauge("scan.files_count", len(files))
        metrics.set_gauge("scan.chunks_indexed", hybrid_stats.total_chunks if hybrid_stats else 0)

        result = WorkspaceData(
            workspace_path=str(root),
            project_name=project_name,
            total_files=total_files,
            scanned_files=len(files),
            files=files,
        )

        logger.info(
            "Scan complete – project=%r  scanned=%d/%d  "
            "hybrid=%s  elapsed=%.2fs",
            project_name,
            len(files),
            total_files,
            f"{hybrid_stats.total_chunks}chunks/{hybrid_stats.total_symbols}sym" if hybrid_stats else "off",
            elapsed,
        )
        return result.model_dump_json(indent=2)

    except Exception as exc:
        logger.error("Workspace scan failed: %s", exc, exc_info=True)
        metrics.increment("scan.errors")
        return json.dumps({"error": str(exc)})


# ── Quick scan response builder ────────────────────────────────────────────────

def _build_quick_scan_response(raw_json: str, query: str = "") -> str:
    """
    Transform a full WorkspaceData JSON into a token-minimal structural summary.

    Keeps:  project_name, file tree, language stats, key files, README excerpt.
    Strips: all file content — the primary token consumer.

    Output is ~400-800 tokens vs. 5,000-50,000 for a standard scan, enabling
    the LLM to orient itself before deciding which files to fetch via
    get_file_content() or which sections to query via query_workspace().
    """
    try:
        data = json.loads(raw_json)
    except (ValueError, TypeError):
        return raw_json

    if "error" in data:
        return raw_json

    files_raw = data.get("files", [])
    project_name = data.get("project_name", "Unknown")
    workspace_path_str = data.get("workspace_path", "")
    total_files = data.get("total_files", len(files_raw))

    # ── Compact file tree (indented, no content) ──────────────────────────────
    dirs_seen: set[str] = set()
    tree_lines: list[str] = []

    for f in sorted(files_raw, key=lambda x: x.get("path", "")):
        path = f.get("path", "").replace("\\", "/")
        parts = path.split("/")
        for depth in range(len(parts) - 1):
            dir_key = "/".join(parts[:depth + 1])
            if dir_key not in dirs_seen:
                dirs_seen.add(dir_key)
                tree_lines.append("  " * depth + parts[depth] + "/")
        size_b = f.get("size_bytes", 0)
        size_str = f"{size_b / 1024:.1f}KB" if size_b >= 1024 else f"{size_b}B"
        indent = "  " * (len(parts) - 1)
        tree_lines.append(f"{indent}{parts[-1]}  ({size_str})")

    file_tree = "\n".join(tree_lines[:250])  # cap at 250 lines

    # ── Language distribution ─────────────────────────────────────────────────
    _EXT_LANG: dict[str, str] = {
        "py": "Python", "js": "JavaScript", "ts": "TypeScript",
        "tsx": "TypeScript/React", "jsx": "JavaScript/React",
        "cs": "C#", "java": "Java", "go": "Go", "rs": "Rust",
        "cpp": "C++", "c": "C", "rb": "Ruby", "php": "PHP",
        "swift": "Swift", "kt": "Kotlin", "scala": "Scala",
        "sql": "SQL", "html": "HTML", "css": "CSS", "scss": "SCSS",
        "tf": "Terraform", "hcl": "HCL", "sh": "Shell", "ps1": "PowerShell",
        "yaml": "YAML", "yml": "YAML", "toml": "TOML", "json": "JSON",
        "md": "Markdown", "rst": "reStructuredText",
    }
    ext_counts: dict[str, int] = {}
    for f in files_raw:
        ext = f.get("extension", "").lstrip(".").lower()
        if ext and _EXT_LANG.get(ext):
            ext_counts[ext] = ext_counts.get(ext, 0) + 1

    languages = sorted(
        [{"name": _EXT_LANG[ext], "files": cnt} for ext, cnt in ext_counts.items()],
        key=lambda x: -x["files"],
    )[:8]

    # ── Key/important files ───────────────────────────────────────────────────
    _KEY_NAMES = {
        "readme.md", "readme.txt", "readme.rst", "readme",
        "pyproject.toml", "package.json", "cargo.toml", "go.mod",
        "dockerfile", "docker-compose.yml", "docker-compose.yaml",
        "main.py", "app.py", "index.ts", "index.js", "index.tsx",
        "setup.py", "setup.cfg", "requirements.txt", ".env.example",
        "makefile", "justfile", "taskfile.yml",
    }
    key_files = [
        f.get("path", "") for f in files_raw
        if f.get("name", "").lower() in _KEY_NAMES
    ][:15]

    # ── README excerpt (first 500 chars of first README found) ───────────────
    readme_excerpt = ""
    for f in files_raw:
        if f.get("name", "").lower().startswith("readme"):
            raw_content = f.get("content", "") or ""
            readme_excerpt = raw_content[:500].strip()
            break

    est_tokens = 300 + count_tokens(file_tree) + count_tokens(readme_excerpt)

    result: dict = {
        "workspace_path": workspace_path_str,
        "project_name": project_name,
        "quick_scan": True,
        "stats": {
            "total_files": total_files,
            "indexed_files": len(files_raw),
            "languages": languages,
        },
        "key_files": key_files,
        "file_tree": file_tree,
        "readme_excerpt": readme_excerpt or "(no README found)",
        "_token_hint": {
            "mode": "quick",
            "estimated_tokens": est_tokens,
            "message": (
                "Structural overview only — file content omitted. "
                "Next steps: (1) call query_workspace(query='<topic>') for targeted code retrieval; "
                "(2) call get_file_content(file_path='<path>') to read a specific file; "
                "(3) call scan_and_preview / generate_document_from_skeleton for full document generation."
            ),
        },
    }
    if query:
        result["query"] = query

    return _json_dumps(result)


# ── Tool impl: query_workspace ─────────────────────────────────────────────────

async def query_workspace_impl(
    workspace_path: str,
    query: str,
    top_k: int = 10,
    file_filter: str = "",
    kind_filter: str = "",
) -> str:
    """
    Run a hybrid semantic search (vector + BM25 + code graph) over the indexed workspace.

    Returns the most relevant code chunks and symbols for the given query —
    typically 10-50× fewer tokens than scan_workspace while surfacing exactly
    the content needed for the task at hand.

    The workspace must have been scanned at least once (via scan_workspace or
    scan_and_preview) for the full hybrid index to exist. Falls back to
    DuckDB full-text search if the hybrid engine is not yet indexed.

    Args:
        workspace_path: Root directory of the workspace.
        query:          Natural language or keyword query
                        (e.g. "JWT authentication", "database connection pool").
        top_k:          Number of results to return (default 10, max 50).
        file_filter:    Optional glob restricting results to matching files
                        (e.g. "*.py", "src/api/*").
        kind_filter:    Optional symbol kind: "function", "class", "method", "file".

    Returns:
        JSON with ranked results: file_path, text excerpt, symbol, score,
        and a _token_hint showing estimated token cost vs. a full scan.
    """
    from core.sandbox import validate_workspace_path, SecurityError

    try:
        validate_workspace_path(workspace_path)
    except SecurityError as sec_err:
        return json.dumps({"error": str(sec_err)})

    if not query or not query.strip():
        return json.dumps({
            "error": "query is required",
            "hint": "Provide a natural language query, e.g. 'authentication flow' or 'database models'.",
        })

    top_k = max(1, min(top_k, 50))
    resolved = str(Path(workspace_path).resolve())

    try:
        from cache.hybrid_search import get_hybrid_engine
        engine = get_hybrid_engine(resolved)

        results = engine.search(
            query.strip(),
            top_k=top_k,
            file_filter=file_filter.strip() or None,
            kind_filter=kind_filter.strip() or None,
        )

        if not results:
            return _query_workspace_fts_fallback(workspace_path, query, top_k)

        chunks = []
        for r in results:
            chunk: dict = {
                "file_path": r.file_path,
                "file_name": r.file_name,
                "score": round(r.score, 4),
                "sources": r.sources,
            }
            if r.symbol_name:
                chunk["symbol"] = r.symbol_name
                chunk["symbol_kind"] = r.symbol_kind
            if r.signature:
                chunk["signature"] = r.signature
            if r.text:
                chunk["text"] = r.text[:1500]
            if r.line_start:
                chunk["lines"] = f"{r.line_start}-{r.line_end}"
            if r.docstring:
                chunk["docstring"] = r.docstring[:300]
            chunks.append(chunk)

        # Apply token budget — trim chunk text to stay within limit
        budget = settings.token_budget_query_result
        if budget > 0:
            used = 0
            trimmed_chunks = []
            for c in chunks:
                chunk_tokens = count_tokens(c.get("text", "") + c.get("signature", ""))
                if used + chunk_tokens > budget:
                    remaining = max(0, budget - used)
                    if remaining > 50 and "text" in c:
                        c = dict(c)
                        trimmed, _ = budget_text(c["text"], remaining)
                        c["text"] = trimmed + "\n... [excerpt truncated]"
                        c["_truncated"] = True
                    elif used > 0:
                        break
                trimmed_chunks.append(c)
                used += count_tokens(c.get("text", "") + c.get("signature", ""))
            chunks = trimmed_chunks

        est_tokens = 80 + sum(count_tokens(c.get("text", "") + c.get("signature", "")) for c in chunks)
        first_path = chunks[0]["file_path"] if chunks else ""

        return _json_dumps({
            "query": query,
            "workspace_path": workspace_path,
            "total_results": len(chunks),
            "results": chunks,
            "_token_hint": {
                "estimated_tokens": est_tokens,
                "vs_full_scan": "10-50x fewer tokens than scan_workspace",
                "next_step": (
                    f"Call get_file_content(workspace_path=..., file_path='{first_path}') "
                    "to read the top result in full."
                ) if first_path else "",
            },
        })

    except Exception as exc:
        logger.debug("query_workspace: hybrid search failed (%s) — using FTS fallback", exc)
        return _query_workspace_fts_fallback(workspace_path, query, top_k)


def _query_workspace_fts_fallback(workspace_path: str, query: str, top_k: int) -> str:
    """DuckDB full-text-search fallback when hybrid engine is not yet indexed."""
    try:
        cache = get_cache()
        workspace_key = str(Path(workspace_path).resolve())
        rows = cache.search_content(query, workspace_key, limit=top_k)
        if not rows:
            return json.dumps({
                "query": query,
                "results": [],
                "_token_hint": {
                    "message": (
                        "No results found. The workspace may not have been scanned yet. "
                        "Call scan_workspace first to build the search index."
                    ),
                },
            })
        chunks = [
            {
                "file_path": r.get("rel_path", r.get("path", "")),
                "file_name": r.get("name", ""),
                "text": r.get("snippet", r.get("content", ""))[:800],
            }
            for r in rows
        ]
        est_tokens = 60 + sum(count_tokens(c.get("text", "")) for c in chunks)
        return json.dumps({
            "query": query,
            "results": chunks,
            "_source": "fts_fallback",
            "_token_hint": {"estimated_tokens": est_tokens},
        }, indent=2)
    except Exception as exc:
        return json.dumps({
            "error": f"query_workspace failed: {exc}",
            "hint": "Ensure the workspace has been scanned first.",
        })


# ── Tool impl: get_file_content ────────────────────────────────────────────────

async def get_file_content_impl(
    workspace_path: str,
    file_path: str,
    start_line: int = 0,
    end_line: int = 0,
    max_chars: int = 8000,
) -> str:
    """
    Fetch the content of a specific file within the workspace.

    Enables progressive disclosure: call scan_workspace with output_mode='quick'
    or query_workspace to identify relevant files, then call this to read the
    exact content needed — paying only for what you use.

    Args:
        workspace_path: Root directory of the workspace (same path used for scan).
        file_path:      Path to the file, relative to workspace_path (recommended)
                        or absolute (must be within workspace_path).
        start_line:     First line to return, 1-indexed (0 = beginning of file).
        end_line:       Last line to return, inclusive (0 = end of file).
        max_chars:      Maximum characters to return (default 8000 ≈ 2000 tokens).
                        Increase for larger files; use line range for targeted reads.

    Returns:
        JSON with content, line range, total line count, and token estimate.
    """
    from core.sandbox import validate_workspace_path, SecurityError, is_secrets_file

    try:
        validate_workspace_path(workspace_path)
    except SecurityError as sec_err:
        return json.dumps({"error": str(sec_err)})

    workspace_root = Path(workspace_path).resolve()

    # Resolve: support both relative and absolute paths
    requested = Path(file_path)
    resolved_file = (requested if requested.is_absolute() else workspace_root / file_path).resolve()

    # Security: file must stay inside the workspace (path traversal guard)
    try:
        resolved_file.relative_to(workspace_root)
    except ValueError:
        return json.dumps({
            "error": "Access denied: file_path resolves outside the workspace root.",
            "workspace_path": str(workspace_root),
            "file_path": file_path,
            "hint": "Use a path relative to workspace_path, e.g. 'src/api/users.py'.",
        })

    # Security: never serve known secrets files
    if is_secrets_file(resolved_file.name):
        return json.dumps({
            "error": f"Access denied: {resolved_file.name!r} matches the secrets file blocklist.",
        })

    if not resolved_file.exists():
        return json.dumps({"error": f"File not found: {file_path}"})
    if not resolved_file.is_file():
        return json.dumps({"error": f"Not a file: {file_path}"})

    size = resolved_file.stat().st_size
    if size > settings.max_file_size_kb * 1024 * 5:  # 5× normal limit for targeted reads
        return json.dumps({
            "error": f"File too large ({size / 1024:.0f} KB). Use start_line/end_line to read a range.",
            "file_size_kb": round(size / 1024, 1),
            "hint": "Example: get_file_content(..., start_line=1, end_line=100)",
        })

    # Read with encoding detection (same as workspace scanner)
    content: Optional[str] = None
    for enc in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
        try:
            content = resolved_file.read_text(encoding=enc)
            break
        except (UnicodeDecodeError, ValueError):
            continue

    if content is None:
        return json.dumps({"error": "File is binary or unreadable."})

    lines = content.splitlines(keepends=True)
    total_lines = len(lines)

    # Apply line range
    if start_line > 0 or end_line > 0:
        s = max(0, start_line - 1) if start_line > 0 else 0
        e = min(total_lines, end_line) if end_line > 0 else total_lines
        selected = lines[s:e]
        content = "".join(selected)
        line_range = f"{s + 1}-{s + len(selected)}"
    else:
        line_range = f"1-{total_lines}"

    # Apply char budget first — snap to last newline to avoid mid-line cuts
    truncated = len(content) > max_chars
    if truncated:
        cut = content[:max_chars]
        nl = cut.rfind("\n")
        content = cut[:nl + 1] if nl > max_chars // 2 else cut

    # Token-level budget (hard cap from settings)
    tok_budget = settings.token_budget_file_content
    if tok_budget > 0:
        content, tok_truncated = budget_text(content, tok_budget)
        if tok_truncated:
            truncated = True

    # Redact secrets patterns before returning
    from core.sandbox import redact_secrets
    content = redact_secrets(content)

    # Compute line count BEFORE appending the marker (keeps start_line hint accurate)
    lines_read = content.count("\n") + 1

    # Append a language-neutral truncation notice directly in the content so
    # the LLM sees it inline, regardless of how the JSON wrapper is parsed.
    if truncated:
        content += f"\n\n[... file truncated at line {lines_read} — call get_file_content(start_line={lines_read + 1}) to read more ...]"

    rel_path = str(resolved_file.relative_to(workspace_root)).replace("\\", "/")
    est_tokens = count_tokens(content)

    result: dict = {
        "file_path": rel_path,
        "workspace_path": str(workspace_root),
        "total_lines": total_lines,
        "line_range": line_range,
        "content": content,
        "_token_hint": {
            "estimated_tokens": est_tokens,
            "truncated": truncated,
        },
    }
    if truncated:
        result["_token_hint"]["hint"] = (
            f"Content truncated at ~{est_tokens} tokens ({lines_read} lines shown). "
            f"Call get_file_content(..., start_line={lines_read + 1}) to continue reading."
        )

    return _json_dumps(result)
