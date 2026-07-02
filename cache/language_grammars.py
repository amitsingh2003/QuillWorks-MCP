"""
cache/language_grammars.py – Tree-sitter grammar management (polyglot).

Three-tier strategy:
  1. **Tier 1 (deep)**   – Per-language packages (tree_sitter_python, …) with
     hand-written extractors that capture decorators, async, docstrings, etc.
  2. **Tier 2 (generic)** – ``tree_sitter_language_pack`` provides grammars for
     165+ languages; a single generic extractor pulls classes / functions /
     imports via a ~30-line NODE_TYPE_MAP.
  3. **Tier 3 (text-only)** – Unsupported language → file is still listed in
     the workspace scan but yields no AST symbols.

All parsing is local; zero network calls.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, Optional

import tree_sitter

logger = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════════════════════
# GRAMMAR REGISTRY
# ══════════════════════════════════════════════════════════════════════════════

# File extension → language key (Tier 1 + Tier 2)
EXTENSION_TO_LANGUAGE: Dict[str, str] = {
    # Tier 1 (per-language packages, deep extractors)
    ".py": "python",
    ".pyw": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".cs": "c_sharp",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    # Tier 2 (generic extractor via tree-sitter-language-pack)
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".cc": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".c": "c",
    ".h": "c",
    ".rb": "ruby",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".swift": "swift",
    ".php": "php",
    ".scala": "scala",
    ".sc": "scala",
    ".lua": "lua",
    ".dart": "dart",
    ".ex": "elixir",
    ".exs": "elixir",
    ".erl": "erlang",
    ".hs": "haskell",
    ".ml": "ocaml",
    ".jl": "julia",
    ".zig": "zig",
    ".sol": "solidity",
    ".clj": "clojure",
    ".cljs": "clojure",
    ".sh": "bash",
    ".bash": "bash",
    ".ps1": "powershell",
    ".r": "r",
    ".R": "r",
}

# Tier 1: per-language modules with rich extractors
_TIER1_GRAMMAR_MODULES: Dict[str, str] = {
    "python": "tree_sitter_python",
    "javascript": "tree_sitter_javascript",
    "typescript": "tree_sitter_typescript",
    "c_sharp": "tree_sitter_c_sharp",
    "java": "tree_sitter_java",
    "go": "tree_sitter_go",
    "rust": "tree_sitter_rust",
}

# Cached parser instances (language → Parser)
_parsers: Dict[str, tree_sitter.Parser] = {}

# Track which tier each loaded language came from
_loaded_tier: Dict[str, str] = {}

# Lazy reference to tree-sitter-language-pack (loaded on first generic-language need)
_language_pack_get_language = None
_language_pack_checked = False


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ══════════════════════════════════════════════════════════════════════════════

def get_language_for_file(file_path: str) -> Optional[str]:
    """Determine the language key for a file based on its extension."""
    ext = Path(file_path).suffix.lower()
    return EXTENSION_TO_LANGUAGE.get(ext)


def get_parser(language: str) -> Optional[tree_sitter.Parser]:
    """Get a cached tree-sitter parser. Tier 1 → Tier 2 fallback."""
    if language in _parsers:
        return _parsers[language]

    parser = _load_parser(language)
    if parser:
        _parsers[language] = parser
    return parser


def get_parser_tier(language: str) -> Optional[str]:
    """Return 'tier1' / 'tier2' / None for diagnostics."""
    return _loaded_tier.get(language)


def get_supported_extensions() -> list[str]:
    """Return all file extensions we can parse."""
    return list(EXTENSION_TO_LANGUAGE.keys())


def is_supported(file_path: str) -> bool:
    """Check if a file can be parsed by tree-sitter."""
    return get_language_for_file(file_path) is not None


# ══════════════════════════════════════════════════════════════════════════════
# INTERNAL
# ══════════════════════════════════════════════════════════════════════════════

def _get_language_pack():
    """Lazy-load tree_sitter_language_pack.get_language. Returns None if absent."""
    global _language_pack_get_language, _language_pack_checked
    if _language_pack_checked:
        return _language_pack_get_language
    _language_pack_checked = True
    try:
        from tree_sitter_language_pack import get_language as _lp_get_language
        _language_pack_get_language = _lp_get_language
        logger.info("tree-sitter-language-pack loaded (Tier 2 polyglot available)")
    except ImportError:
        logger.warning(
            "tree-sitter-language-pack not installed. "
            "Install with: pip install tree-sitter-language-pack "
            "to enable C++/Ruby/Kotlin/Swift/PHP/Scala/Lua/Dart/etc."
        )
        _language_pack_get_language = None
    except Exception as e:
        logger.error(f"Failed to load tree-sitter-language-pack: {e}")
        _language_pack_get_language = None
    return _language_pack_get_language


def _load_parser(language: str) -> Optional[tree_sitter.Parser]:
    """Load a tree-sitter parser for the given language (Tier 1 then Tier 2)."""
    # Tier 1: per-language package with rich extractor
    module_name = _TIER1_GRAMMAR_MODULES.get(language)
    if module_name:
        parser = _load_tier1_parser(language, module_name)
        if parser:
            _loaded_tier[language] = "tier1"
            return parser
        # Tier 1 failed → fall through to Tier 2

    # Tier 2: tree-sitter-language-pack (universal fallback)
    lp_get_language = _get_language_pack()
    if not lp_get_language:
        return None

    try:
        ts_language = lp_get_language(language)
        parser = tree_sitter.Parser(ts_language)
        _loaded_tier[language] = "tier2"
        logger.info(f"Loaded tree-sitter grammar for: {language} (Tier 2 / language-pack)")
        return parser
    except Exception as e:
        logger.warning(f"Tier 2 grammar load failed for '{language}': {e}")
        return None


def _load_tier1_parser(language: str, module_name: str) -> Optional[tree_sitter.Parser]:
    """Load a Tier 1 per-language grammar module."""
    try:
        import importlib
        grammar_module = importlib.import_module(module_name)

        # tree-sitter-typescript has two sub-languages: typescript and tsx
        if language == "typescript":
            ts_language = tree_sitter.Language(grammar_module.language_typescript())
        else:
            ts_language = tree_sitter.Language(grammar_module.language())

        parser = tree_sitter.Parser(ts_language)
        logger.info(f"Loaded tree-sitter grammar for: {language} (Tier 1)")
        return parser

    except ImportError:
        logger.debug(
            f"Tier 1 module '{module_name}' not installed for {language} "
            f"— will try Tier 2 (tree-sitter-language-pack)"
        )
        return None
    except Exception as e:
        logger.warning(f"Tier 1 grammar load failed for {language}: {e}")
        return None


def _load_all_parsers() -> Dict[str, tree_sitter.Parser]:
    """Pre-load Tier 1 grammars. Used for startup warming."""
    loaded = {}
    for language in _TIER1_GRAMMAR_MODULES:
        parser = get_parser(language)
        if parser:
            loaded[language] = parser
    logger.info(
        f"Pre-loaded {len(loaded)}/{len(_TIER1_GRAMMAR_MODULES)} Tier 1 grammars "
        f"(Tier 2 loads lazily on first use)"
    )
    return loaded
