"""
tools/skeleton_tools.py – Inversion of Control tools for agentic handoff.

Exposes a compressed "workspace skeleton" + a one-shot "generate from skeleton"
tool so external agents (Copilot, Claude Code) can reason about the codebase
themselves without paying the token cost of opening every source file.

Workflow:
  1. Agent calls get_workspace_skeleton(path) → compact JSON map (~10 KB)
  2. Agent reasons about what document the user wants
  3. Agent calls generate_document_from_skeleton(skeleton_json, format, ...)
     → server-side render via existing design agents
"""

from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from cache.code_intel import extract_workspace_intel
from cache.smart_content import detect_project_profile
from cache.workspace_triage import UnsupportedWorkspaceError, run_triage
from tools.workspace_tools import scan_workspace_impl

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Skeleton compression
# ─────────────────────────────────────────────────────────────────────────────

_MAX_FILES_IN_TREE = 250
_MAX_SYMBOLS_PER_FILE = 30
_MAX_SYMBOL_FILES = 80
_MAX_DEPENDENCIES = 100


def _compress_file_tree(files: List[dict], max_files: int = _MAX_FILES_IN_TREE) -> Dict[str, Any]:
    """
    Build a depth-bounded directory tree with file counts per directory.
    Returns: {"directories": {"src/": {"files": 12, "subdirs": [...]}}, "top_files": [...]}
    """
    dir_counter: Counter[str] = Counter()
    ext_counter: Counter[str] = Counter()
    top_level: List[str] = []

    for f in files:
        path = f.get("path", "")
        if not path:
            continue
        ext = f.get("extension", "").lower()
        if ext:
            ext_counter[ext] += 1
        parts = Path(path).parts
        if len(parts) == 1:
            top_level.append(parts[0])
        else:
            # Count up to first two directory levels
            for depth in range(1, min(len(parts), 3)):
                dir_counter["/".join(parts[:depth]) + "/"] += 1

    return {
        "top_level_files": sorted(top_level)[:30],
        "directories": [
            {"path": d, "file_count": c}
            for d, c in dir_counter.most_common(40)
        ],
        "extensions": dict(ext_counter.most_common(20)),
    }


def _build_symbol_index(
    files: List[dict],
    max_files: int = _MAX_SYMBOL_FILES,
    max_per_file: int = _MAX_SYMBOLS_PER_FILE,
) -> Dict[str, Any]:
    """
    Use the existing code_intel extractor to build a one-line-per-symbol index.
    No bodies, no docstrings beyond first 80 chars. Caps prevent context bloat.
    """
    structures = extract_workspace_intel(files)
    entries: List[dict] = []

    # Rank files by symbol density so the most "important" ones win the budget
    ranked = sorted(
        structures.items(),
        key=lambda kv: -(len(kv[1].classes) * 2 + len(kv[1].functions)),
    )

    for path, struct in ranked[:max_files]:
        symbols: List[str] = []
        for cls in struct.classes[:max_per_file // 2]:
            method_names = [m.name for m in cls.methods[:8]]
            base_str = f"({', '.join(cls.bases)})" if cls.bases else ""
            symbols.append(f"class {cls.name}{base_str}: [{', '.join(method_names)}]")
        for fn in struct.functions[:max_per_file // 2]:
            args_str = ", ".join(fn.args[:5])
            async_prefix = "async " if fn.is_async else ""
            symbols.append(f"{async_prefix}def {fn.name}({args_str})")
        if not symbols:
            continue
        entries.append({
            "path": path,
            "language": struct.language,
            "imports": struct.imports[:10],
            "symbols": symbols[:max_per_file],
        })

    return {
        "total_files_with_symbols": len(structures),
        "indexed_files": len(entries),
        "files": entries,
    }


def _extract_entry_points(files: List[dict]) -> List[str]:
    """Heuristically identify entry-point files."""
    candidates: List[str] = []
    patterns = {
        "main.py", "__main__.py", "app.py", "server.py", "manage.py",
        "index.js", "index.ts", "server.js", "server.ts", "app.js",
        "main.go", "main.rs", "Program.cs", "Main.java",
        "index.php", "config.ru", "main.swift", "main.kt",
    }
    for f in files:
        name = f.get("name", "")
        if name in patterns:
            candidates.append(f.get("path", name))
    return candidates[:20]


def _build_dependency_summary(profile, files: List[dict]) -> Dict[str, Any]:
    """Compact dependency overview from already-detected profile + manifest files."""
    manifests: List[str] = []
    for f in files:
        name = f.get("name", "").lower()
        if name in {
            "requirements.txt", "pyproject.toml", "package.json", "go.mod",
            "cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts",
            "gemfile", "composer.json", "package.swift", "podfile",
            "cmakelists.txt", "vcpkg.json", "mix.exs", "pubspec.yaml",
            "packages.config",
        } or name.endswith((".csproj", ".vbproj", ".fsproj")):
            manifests.append(f.get("path", name))
    return {
        "manifest_files": manifests[:20],
        "frameworks": profile.frameworks[:_MAX_DEPENDENCIES],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Public impls
# ─────────────────────────────────────────────────────────────────────────────

async def get_workspace_skeleton_impl(
    workspace_path: str = ".",
    max_files: int = _MAX_SYMBOL_FILES,
    include_symbols: bool = True,
) -> str:
    """
    Build a compressed structural map of the workspace for an external agent.

    Returns a JSON string containing:
      - ecosystem      (primary language family: PYTHON/DOTNET/NODE/...)
      - languages      (file counts per language)
      - markers        (detected manifest files per ecosystem)
      - project_type   (web_app/api_server/cli/cpp_app/...)
      - frameworks     (Rails, FastAPI, Qt, ASP.NET Core, ...)
      - entry_points   (likely program entry files)
      - file_tree      (depth-bounded directory map with counts)
      - symbol_index   (per-file class/function names, no bodies)
      - dependencies   (manifest files + framework list)
      - quick_stats    (file count, primary language, etc.)

    Typical size: 5–15 KB — fits comfortably in an LLM context window.
    """
    logger.info("get_workspace_skeleton: path=%s symbols=%s", workspace_path, include_symbols)

    # Run triage (fast, no full scan)
    try:
        triage = run_triage(workspace_path)
    except UnsupportedWorkspaceError as exc:
        return json.dumps({"error": str(exc)})

    # Full scan (uses existing cache → cheap on re-runs)
    scan_json = await scan_workspace_impl(workspace_path, _internal=True)
    workspace_data: dict = json.loads(scan_json)
    if "error" in workspace_data:
        return json.dumps({"error": workspace_data["error"]})

    files = workspace_data.get("files", [])
    profile = detect_project_profile(files, workspace_data)

    skeleton: Dict[str, Any] = {
        "workspace": str(Path(workspace_path).resolve()),
        "ecosystem": triage.primary_ecosystem,
        "ecosystems": triage.ecosystems,
        "languages": triage.language_counts,
        "markers": triage.markers,
        "project_type": profile.project_type,
        "frameworks": profile.frameworks,
        "entry_points": _extract_entry_points(files),
        "file_tree": _compress_file_tree(files),
        "dependencies": _build_dependency_summary(profile, files),
        "quick_stats": {
            "total_files": len(files),
            "scanned_with_scc": triage.used_scc,
            "has_tests": profile.has_tests,
            "has_docker": profile.has_docker,
            "has_ci_cd": profile.has_ci_cd,
            "has_api": profile.has_api,
        },
    }

    if include_symbols:
        skeleton["symbol_index"] = _build_symbol_index(files, max_files=max_files)

    payload = json.dumps(skeleton, separators=(",", ":"))
    logger.info("skeleton ready: %d bytes, %d files indexed",
                len(payload), len(skeleton.get("symbol_index", {}).get("files", [])))
    return payload


async def generate_document_from_skeleton_impl(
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
    Server-side: render a document driven by a previously fetched skeleton.

    Reuses the existing scan_and_preview_* pipelines (quality gate, design
    agents, smart content) but starts from the skeleton's workspace path —
    so all heavy work runs locally with full RAG, not in the agent context.
    """
    logger.info("generate_document_from_skeleton: format=%s doc_type=%s",
                output_format, doc_type)

    try:
        skeleton = json.loads(skeleton_json)
    except json.JSONDecodeError as exc:
        return json.dumps({"error": f"invalid skeleton_json: {exc}"})

    workspace_path = skeleton.get("workspace")
    if not workspace_path:
        return json.dumps({"error": "skeleton missing 'workspace' field"})

    fmt = output_format.lower().strip()
    if fmt in {"word", "docx"}:
        from tools.preview_tools import scan_and_preview_impl
        return await scan_and_preview_impl(
            workspace_path=workspace_path,
            style_hints=style_hints,
            doc_type=doc_type,
            status=status,
            confidentiality=confidentiality,
            audience=audience,
            diagrams=diagrams,
        )
    if fmt in {"ppt", "pptx", "powerpoint"}:
        from tools.ppt_tools import scan_and_preview_ppt_impl
        return await scan_and_preview_ppt_impl(
            workspace_path=workspace_path,
            style_hints=style_hints,
            doc_type=doc_type,
            status=status,
            confidentiality=confidentiality,
            audience=audience,
            diagrams=diagrams,
        )
    if fmt in {"excel", "xlsx", "spreadsheet"}:
        from tools.excel_tools import scan_and_preview_excel_impl
        return await scan_and_preview_excel_impl(
            workspace_path=workspace_path,
            style_hints=style_hints,
            doc_type=doc_type,
            status=status,
            confidentiality=confidentiality,
            audience=audience,
            diagrams=diagrams,
        )
    return json.dumps({
        "error": f"unsupported output_format '{output_format}'. "
                 f"Use one of: word, ppt, excel."
    })
