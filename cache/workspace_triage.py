"""
cache/workspace_triage.py
─────────────────────────
Polyglot workspace triage. Quickly classifies a project root by:
  • Calling `scc` (https://github.com/boyter/scc) if installed for fast,
    accurate file/line/language stats across 200+ languages.
  • Falling back to a Python implementation that walks the workspace
    looking for well-known project marker files (Gemfile, CMakeLists.txt,
    package.json, pom.xml, Cargo.toml, etc.) and tallies file extensions.

Public API:
    detect_workspace_markers(path)        -> dict[str, list[str]]
    run_triage(path)                      -> WorkspaceTriage
    UnsupportedWorkspaceError             -> raised when nothing parseable
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


# Marker files that strongly signal a particular ecosystem.
WORKSPACE_MARKERS: Dict[str, List[str]] = {
    "DOTNET":  [".sln", ".csproj", ".vbproj", ".fsproj", "packages.config", "global.json"],
    "NODE":    ["package.json", "yarn.lock", "pnpm-lock.yaml"],
    "PYTHON":  ["requirements.txt", "pyproject.toml", "Pipfile", "setup.py", "setup.cfg"],
    "JAVA":    ["pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle"],
    "GO":      ["go.mod", "go.sum"],
    "RUST":    ["Cargo.toml", "Cargo.lock"],
    "CPP":     ["CMakeLists.txt", "conanfile.txt", "conanfile.py", "vcpkg.json",
                "Makefile", "meson.build"],
    "RUBY":    ["Gemfile", "Gemfile.lock", "Rakefile", ".gemspec"],
    "PHP":     ["composer.json", "composer.lock", "artisan"],
    "SWIFT":   ["Package.swift", "Podfile", "Podfile.lock"],
    "KOTLIN":  ["build.gradle.kts", "settings.gradle.kts"],
    "DART":    ["pubspec.yaml"],
    "ELIXIR":  ["mix.exs"],
    "SCALA":   ["build.sbt"],
    "HASKELL": ["stack.yaml", "package.yaml", ".cabal"],
}


# Extension → ecosystem tag for fallback when no marker files present.
EXTENSION_ECOSYSTEM: Dict[str, str] = {
    ".cs": "DOTNET", ".vb": "DOTNET", ".fs": "DOTNET",
    ".js": "NODE", ".jsx": "NODE", ".ts": "NODE", ".tsx": "NODE",
    ".py": "PYTHON",
    ".java": "JAVA",
    ".go": "GO",
    ".rs": "RUST",
    ".cpp": "CPP", ".cxx": "CPP", ".cc": "CPP", ".hpp": "CPP",
    ".c": "CPP", ".h": "CPP",
    ".rb": "RUBY",
    ".php": "PHP",
    ".swift": "SWIFT",
    ".kt": "KOTLIN", ".kts": "KOTLIN",
    ".dart": "DART",
    ".ex": "ELIXIR", ".exs": "ELIXIR",
    ".scala": "SCALA", ".sc": "SCALA",
    ".hs": "HASKELL",
}


class UnsupportedWorkspaceError(RuntimeError):
    """Raised when triage cannot find any parseable code files."""


@dataclass
class WorkspaceTriage:
    """Result of a workspace triage scan."""
    primary_ecosystem: str = "UNKNOWN"
    ecosystems: List[str] = field(default_factory=list)
    markers: Dict[str, List[str]] = field(default_factory=dict)
    language_counts: Dict[str, int] = field(default_factory=dict)
    total_files: int = 0
    used_scc: bool = False


def detect_workspace_markers(workspace_path: str | Path,
                             max_depth: int = 2) -> Dict[str, List[str]]:
    """
    Walk the workspace root + nested dirs (up to max_depth) and return a
    mapping of ecosystem → list of matched marker filenames.
    """
    root = Path(workspace_path)
    if not root.exists():
        return {}

    found: Dict[str, List[str]] = {}
    suffix_markers: Dict[str, List[str]] = {}
    name_markers: Dict[str, List[str]] = {}

    for eco, markers in WORKSPACE_MARKERS.items():
        for m in markers:
            if m.startswith("."):
                suffix_markers.setdefault(eco, []).append(m.lower())
            else:
                name_markers.setdefault(eco, []).append(m.lower())

    def _scan(dir_path: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = list(dir_path.iterdir())
        except (PermissionError, OSError):
            return
        for entry in entries:
            try:
                if entry.is_file():
                    name_l = entry.name.lower()
                    suffix_l = entry.suffix.lower()
                    for eco, names in name_markers.items():
                        if name_l in names:
                            found.setdefault(eco, []).append(entry.name)
                    for eco, suffixes in suffix_markers.items():
                        if suffix_l in suffixes:
                            found.setdefault(eco, []).append(entry.name)
                elif entry.is_dir() and not entry.name.startswith("."):
                    # Skip common heavy/output directories
                    if entry.name.lower() in {
                        "node_modules", "venv", ".venv", "env", "__pycache__",
                        "build", "dist", "target", "bin", "obj", "out",
                        "packages", "vendor",
                    }:
                        continue
                    _scan(entry, depth + 1)
            except (PermissionError, OSError):
                continue

    _scan(root, 0)
    # Dedup while preserving order
    return {k: list(dict.fromkeys(v)) for k, v in found.items()}


def _run_scc(workspace_path: Path) -> Optional[Dict[str, int]]:
    """Run `scc --format json` if available. Returns language → file-count map."""
    scc_exe = shutil.which("scc")
    if not scc_exe:
        return None
    try:
        proc = subprocess.run(
            [scc_exe, "--format", "json", "--no-cocomo", str(workspace_path)],
            capture_output=True, text=True, timeout=60, check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("scc triage failed: %s", exc)
        return None
    if proc.returncode != 0:
        logger.warning("scc returned %d: %s", proc.returncode, proc.stderr[:200])
        return None
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        logger.warning("scc output was not valid JSON")
        return None

    # scc top-level is a list of {"Name": "Python", "Count": N, "Code": ...}
    counts: Dict[str, int] = {}
    for entry in data:
        name = entry.get("Name")
        count = entry.get("Count", 0)
        if name and count:
            counts[name] = int(count)
    return counts


def _python_triage(workspace_path: Path) -> Dict[str, int]:
    """Walk the workspace and count files by detected language extension."""
    counts: Counter[str] = Counter()
    skip_dirs = {
        "node_modules", "venv", ".venv", "env", "__pycache__",
        "build", "dist", "target", "bin", "obj", "out",
        ".git", ".idea", ".vscode", "packages", "vendor",
    }

    def _walk(dir_path: Path, depth: int = 0) -> None:
        if depth > 8:
            return
        try:
            entries = list(dir_path.iterdir())
        except (PermissionError, OSError):
            return
        for entry in entries:
            try:
                if entry.is_file():
                    suffix = entry.suffix.lower()
                    if suffix in EXTENSION_ECOSYSTEM:
                        counts[EXTENSION_ECOSYSTEM[suffix]] += 1
                elif entry.is_dir() and entry.name.lower() not in skip_dirs \
                        and not entry.name.startswith("."):
                    _walk(entry, depth + 1)
            except (PermissionError, OSError):
                continue

    _walk(workspace_path)
    return dict(counts)


def run_triage(workspace_path: str | Path) -> WorkspaceTriage:
    """
    Classify a workspace. Tries scc first, falls back to Python walk.
    Raises UnsupportedWorkspaceError if no source files are found.
    """
    root = Path(workspace_path)
    if not root.exists():
        raise UnsupportedWorkspaceError(f"Workspace does not exist: {root}")

    markers = detect_workspace_markers(root)

    triage = WorkspaceTriage(markers=markers)

    scc_counts = _run_scc(root)
    if scc_counts:
        triage.used_scc = True
        triage.language_counts = scc_counts
        triage.total_files = sum(scc_counts.values())
    else:
        eco_counts = _python_triage(root)
        triage.language_counts = eco_counts
        triage.total_files = sum(eco_counts.values())

    # Determine primary ecosystem: markers win, then language counts
    if markers:
        # Pick ecosystem with most marker hits
        triage.ecosystems = sorted(markers.keys(), key=lambda k: -len(markers[k]))
        triage.primary_ecosystem = triage.ecosystems[0]
    elif triage.language_counts:
        # When using scc, the keys are language names — map a few common ones
        if triage.used_scc:
            lang_to_eco = {
                "Python": "PYTHON", "JavaScript": "NODE", "TypeScript": "NODE",
                "C#": "DOTNET", "Java": "JAVA", "Go": "GO", "Rust": "RUST",
                "C++": "CPP", "C": "CPP", "Ruby": "RUBY", "PHP": "PHP",
                "Swift": "SWIFT", "Kotlin": "KOTLIN", "Scala": "SCALA",
                "Dart": "DART", "Elixir": "ELIXIR",
            }
            mapped: Counter[str] = Counter()
            for lang, count in triage.language_counts.items():
                eco = lang_to_eco.get(lang)
                if eco:
                    mapped[eco] += count
            if mapped:
                triage.ecosystems = [e for e, _ in mapped.most_common()]
                triage.primary_ecosystem = triage.ecosystems[0]
        else:
            triage.ecosystems = [
                e for e, _ in sorted(triage.language_counts.items(),
                                     key=lambda kv: -kv[1])
            ]
            triage.primary_ecosystem = triage.ecosystems[0]

    if triage.total_files == 0 and not markers:
        raise UnsupportedWorkspaceError(
            f"No recognised source files or project markers found in {root}. "
            f"Supported ecosystems: {', '.join(WORKSPACE_MARKERS.keys())}."
        )

    return triage
