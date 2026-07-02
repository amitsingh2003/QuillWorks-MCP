"""
Structural code search using ast-grep (ast-grep-py) patterns.

ast-grep uses the same tree-sitter grammars as the AST engine but provides
*pattern-based* structural search: find all async functions, all class
definitions, all decorator usages, etc. — without writing regex.

Patterns use metavariables ($NAME, $$$BODY) to match any subtree.
Falls back to regex-based search if ast-grep-py is not installed.

Install: pip install ast-grep-py

Usage:
    from cache.astgrep_engine import search_kind, search_pattern

    # All async functions in workspace
    matches = search_kind(workspace, "async_function")

    # Custom pattern search
    matches = search_pattern(workspace, "async def $NAME($$$): ...", "python")
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

try:
    from ast_grep_py import SgRoot as _SgRoot  # type: ignore[import-untyped]

    _ASTGREP_AVAILABLE = True
    logger.debug("astgrep_engine: ast-grep-py loaded")
except ImportError:
    _SgRoot = None  # type: ignore[assignment, misc]
    _ASTGREP_AVAILABLE = False
    logger.debug("astgrep_engine: ast-grep-py not installed — using regex fallback")


# ── Data model ────────────────────────────────────────────────────────────────


@dataclass
class AstGrepMatch:
    file_path: str
    line_start: int           # 1-indexed
    line_end: int             # 1-indexed
    text: str                 # matched source text (first 500 chars)
    symbol_name: str          # $NAME metavar if captured
    kind: str                 # function / class / method / import / …
    language: str = ""


# ── Language patterns ─────────────────────────────────────────────────────────
# Patterns for each (kind, language) pair.  $NAME captures symbol name.
# $$$PARAMS / $$$BODY are multi-node wildcards (match anything).

_PATTERNS: Dict[str, Dict[str, str]] = {
    "function": {
        "python":     "def $NAME($$$PARAMS): $$$BODY",
        "javascript": "function $NAME($$$PARAMS) { $$$BODY }",
        "typescript": "function $NAME($$$PARAMS) { $$$BODY }",
        "go":         "func $NAME($$$PARAMS) $$$RETURN { $$$BODY }",
        "rust":       "fn $NAME($$$PARAMS) $$$RETURN { $$$BODY }",
        "java":       "$TYPE $NAME($$$PARAMS) { $$$BODY }",
        "csharp":     "$TYPE $NAME($$$PARAMS) { $$$BODY }",
        "ruby":       "def $NAME($$$PARAMS)\n$$$BODY\nend",
    },
    "async_function": {
        "python":     "async def $NAME($$$PARAMS): $$$BODY",
        "javascript": "async function $NAME($$$PARAMS) { $$$BODY }",
        "typescript": "async function $NAME($$$PARAMS) { $$$BODY }",
        "go":         "func $NAME($$$PARAMS) $$$RETURN { $$$BODY }",
    },
    "class": {
        "python":     "class $NAME: $$$BODY",
        "javascript": "class $NAME { $$$BODY }",
        "typescript": "class $NAME { $$$BODY }",
        "java":       "class $NAME { $$$BODY }",
        "csharp":     "class $NAME { $$$BODY }",
        "rust":       "struct $NAME { $$$BODY }",
        "go":         "type $NAME struct { $$$BODY }",
        "ruby":       "class $NAME\n$$$BODY\nend",
    },
    "method": {
        "python":     "def $NAME(self, $$$PARAMS): $$$BODY",
        "java":       "public $TYPE $NAME($$$PARAMS) { $$$BODY }",
        "csharp":     "public $TYPE $NAME($$$PARAMS) { $$$BODY }",
        "javascript": "$NAME($$$PARAMS) { $$$BODY }",
        "typescript": "$NAME($$$PARAMS) { $$$BODY }",
    },
    "import": {
        "python":     "import $MODULE",
        "javascript": "import $$$ITEMS from '$MODULE'",
        "typescript": "import $$$ITEMS from '$MODULE'",
        "go":         'import "$MODULE"',
        "rust":       "use $$$PATH;",
        "java":       "import $$$PATH;",
        "csharp":     "using $$$PATH;",
    },
    "from_import": {
        "python":     "from $MODULE import $$$ITEMS",
    },
    "decorator": {
        "python":     "@$NAME\ndef $FUNC($$$): $$$",
        "javascript": "@$NAME\n$$$",
        "typescript": "@$NAME\n$$$",
    },
}

# Fallback regex patterns used when ast-grep-py is unavailable.
_REGEX_PATTERNS: Dict[str, str] = {
    "function":       r"^\s*(?:(?:pub(?:\s+(?:async|unsafe))?\s+)?)?(?:async\s+)?def\s+(\w+)\s*[\(\[]",
    "async_function": r"^\s*async\s+def\s+(\w+)\s*\(",
    "class":          r"^\s*(?:pub\s+)?(?:abstract\s+)?class\s+(\w+)\s*[\(:\{]",
    "method":         r"^\s*def\s+(\w+)\s*\(\s*self",
    "import":         r"^\s*(?:import|from)\s+([\w.]+)",
    "from_import":    r"^\s*from\s+([\w.]+)\s+import",
    "decorator":      r"^\s*@(\w[\w.]*)",
}

# File extension → ast-grep language name
_EXT_TO_LANG: Dict[str, str] = {
    ".py":  "python",
    ".js":  "javascript",
    ".jsx": "javascript",
    ".ts":  "typescript",
    ".tsx": "typescript",
    ".go":  "go",
    ".rs":  "rust",
    ".java":"java",
    ".cs":  "csharp",
    ".rb":  "ruby",
    ".cpp": "cpp",
    ".cc":  "cpp",
    ".cxx": "cpp",
    ".c":   "c",
    ".h":   "c",
    ".hpp": "cpp",
}


# ── Public API ────────────────────────────────────────────────────────────────


def search_kind(
    workspace_path: str,
    kind: str,
    files: Optional[List[str]] = None,
    max_results: int = 100,
) -> List[AstGrepMatch]:
    """
    Find all symbols of a given *kind* across workspace files.

    Args:
        workspace_path: Root directory.
        kind:           "function" | "async_function" | "class" | "method" |
                        "import" | "from_import" | "decorator"
        files:          Optional file list (absolute paths). If None, walks workspace.
        max_results:    Cap on returned matches.

    Returns:
        List of AstGrepMatch sorted by file_path, line_start.
    """
    ws = Path(workspace_path).resolve()

    if files is None:
        files = [str(p) for p in ws.rglob("*") if p.is_file() and p.suffix in _EXT_TO_LANG]

    results: List[AstGrepMatch] = []

    for fpath in files:
        if len(results) >= max_results:
            break
        try:
            ext = Path(fpath).suffix.lower()
            lang = _EXT_TO_LANG.get(ext)
            if not lang:
                continue
            content = Path(fpath).read_text(encoding="utf-8", errors="replace")
            remaining = max_results - len(results)
            if _ASTGREP_AVAILABLE:
                results.extend(_astgrep_match(content, lang, kind, fpath, remaining))
            else:
                results.extend(_regex_match(content, kind, fpath, lang, remaining))
        except Exception as exc:
            logger.debug("astgrep search error %s: %s", fpath, exc)

    return sorted(results, key=lambda m: (m.file_path, m.line_start))[:max_results]


def search_pattern(
    workspace_path: str,
    pattern: str,
    language: str,
    files: Optional[List[str]] = None,
    max_results: int = 50,
) -> List[AstGrepMatch]:
    """
    Run a custom ast-grep pattern against workspace files of a given language.

    Args:
        workspace_path: Root directory.
        pattern:        ast-grep pattern, e.g. "async def $NAME($$$): $$$"
        language:       Language string: "python", "typescript", etc.
        files:          Optional file list. If None, walks workspace.
        max_results:    Cap on returned matches.

    Returns:
        List of AstGrepMatch.
    """
    if not _ASTGREP_AVAILABLE:
        logger.debug("search_pattern: ast-grep-py not available")
        return []

    ws = Path(workspace_path).resolve()
    ext_filter = {ext for ext, lang in _EXT_TO_LANG.items() if lang == language}

    if files is None:
        files = [str(p) for p in ws.rglob("*") if p.is_file() and p.suffix in ext_filter]

    results: List[AstGrepMatch] = []

    for fpath in files:
        if len(results) >= max_results:
            break
        try:
            content = Path(fpath).read_text(encoding="utf-8", errors="replace")
            remaining = max_results - len(results)
            results.extend(_astgrep_match(content, language, "__custom__", fpath, remaining, pattern=pattern))
        except Exception as exc:
            logger.debug("search_pattern error %s: %s", fpath, exc)

    return results[:max_results]


def astgrep_available() -> bool:
    """Return True if ast-grep-py is installed."""
    return _ASTGREP_AVAILABLE


# ── Internal helpers ──────────────────────────────────────────────────────────


def _astgrep_match(
    content: str,
    lang: str,
    kind: str,
    file_path: str,
    max_results: int,
    *,
    pattern: Optional[str] = None,
) -> List[AstGrepMatch]:
    """Run an ast-grep pattern match on *content*."""
    if pattern is None:
        lang_patterns = _PATTERNS.get(kind, {})
        pattern = lang_patterns.get(lang)
    if not pattern:
        return _regex_match(content, kind, file_path, lang, max_results)

    out: List[AstGrepMatch] = []
    try:
        root = _SgRoot(content, lang)
        node = root.root()
        matches = node.find_all(pattern=pattern)

        for m in matches[:max_results]:
            rng = m.range()
            symbol_name = ""
            try:
                name_node = m.get_match("NAME")
                if name_node:
                    symbol_name = name_node.text()
            except Exception:
                pass

            out.append(AstGrepMatch(
                file_path=file_path,
                line_start=rng.start.line + 1,
                line_end=rng.end.line + 1,
                text=m.text()[:500],
                symbol_name=symbol_name,
                kind=kind,
                language=lang,
            ))
    except Exception as exc:
        logger.debug("ast-grep pattern fail (%s, %s): %s", lang, kind, exc)
        return _regex_match(content, kind, file_path, lang, max_results)

    return out


def _regex_match(
    content: str,
    kind: str,
    file_path: str,
    lang: str,
    max_results: int,
) -> List[AstGrepMatch]:
    """Regex fallback structural match (line-by-line)."""
    rx_str = _REGEX_PATTERNS.get(kind)
    if not rx_str:
        return []

    pattern = re.compile(rx_str)
    out: List[AstGrepMatch] = []

    for i, line in enumerate(content.splitlines(), 1):
        if len(out) >= max_results:
            break
        m = pattern.search(line)
        if m:
            symbol = m.group(1) if m.lastindex and m.lastindex >= 1 else ""
            out.append(AstGrepMatch(
                file_path=file_path,
                line_start=i,
                line_end=i,
                text=line.strip()[:500],
                symbol_name=symbol,
                kind=kind,
                language=lang,
            ))

    return out
