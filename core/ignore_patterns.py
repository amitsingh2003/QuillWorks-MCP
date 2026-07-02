"""
core/ignore_patterns.py – .mcpignore and .gitignore support.

Loads ignore patterns from workspace root and uses them to filter
files during scanning. Supports standard gitignore syntax.
"""

from __future__ import annotations

import fnmatch
import logging
import re
import threading
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

# Cache loaded patterns per workspace — protected by a lock for thread safety
_pattern_cache: dict[str, "IgnoreRules"] = {}
_pattern_cache_lock = threading.Lock()


class IgnoreRules:
    """
    Compiled ignore rules from .mcpignore / .gitignore files.

    Supports:
      - Standard glob patterns (*.pyc, build/)
      - Directory-only patterns (trailing /)
      - Negation patterns (! prefix)
      - Comments (# prefix)
      - Nested patterns (src/**/*.test.ts)
    """

    def __init__(self, patterns: List[str]):
        self._rules: List[tuple[bool, str, bool]] = []  # (negate, pattern, dir_only)
        for p in patterns:
            self._parse_pattern(p)

    def _parse_pattern(self, pattern: str) -> None:
        """Parse a single gitignore-style pattern."""
        pattern = pattern.strip()
        if not pattern or pattern.startswith("#"):
            return

        negate = False
        if pattern.startswith("!"):
            negate = True
            pattern = pattern[1:]

        dir_only = pattern.endswith("/")
        if dir_only:
            pattern = pattern.rstrip("/")

        # Normalize: remove leading /
        pattern = pattern.lstrip("/")

        self._rules.append((negate, pattern, dir_only))

    def is_ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        """
        Check if a relative path should be ignored.

        Args:
            rel_path: Path relative to workspace root (forward slashes).
            is_dir: Whether the path is a directory.

        Returns:
            True if the path should be ignored.
        """
        # Normalize path separators
        rel_path = rel_path.replace("\\", "/").strip("/")

        ignored = False
        for negate, pattern, dir_only in self._rules:
            if dir_only and not is_dir:
                continue

            if self._matches(pattern, rel_path):
                ignored = not negate

        return ignored

    def _matches(self, pattern: str, path: str) -> bool:
        """Check if a pattern matches a path (gitignore semantics)."""
        # If pattern has no slash, match against basename only
        if "/" not in pattern:
            basename = path.rsplit("/", 1)[-1]
            return fnmatch.fnmatch(basename, pattern)

        # If pattern has slash, match against full path
        # Handle ** (match any number of directories)
        regex = self._glob_to_regex(pattern)
        return bool(re.match(regex, path))

    def _glob_to_regex(self, pattern: str) -> str:
        """Convert a glob pattern to regex, handling ** correctly."""
        parts = pattern.split("**")
        regex_parts = []
        for part in parts:
            # Convert each non-** segment and unwrap fnmatch's anchoring.
            # fnmatch.translate output varies by Python version:
            #   3.6-3.11: '(?s:PATTERN)\\Z'
            #   3.12-3.13: '(?s:PATTERN)\\Z'
            #   3.14+:    '(?s:PATTERN)\\z' (lowercase)
            # The previous .rstrip("\\Z$") only stripped chars {'\\','Z','$'},
            # which broke on 3.14's lowercase '\\z' and left an unbalanced ')'.
            converted = fnmatch.translate(part)
            # Strip the trailing end-of-string anchor regardless of case.
            for suffix in ("\\Z", "\\z", "$"):
                if converted.endswith(suffix):
                    converted = converted[: -len(suffix)]
                    break
            # Unwrap the (?s:...) group if present.
            if converted.startswith("(?s:") and converted.endswith(")"):
                converted = converted[4:-1]
            regex_parts.append(converted)

        # Join with "match any path segments"
        result = ".*".join(regex_parts)
        return f"(?s:{result})$"


def load_ignore_rules(workspace_root: Path) -> IgnoreRules:
    """
    Load ignore patterns from .mcpignore and .gitignore in workspace root.

    .mcpignore takes priority and is loaded first.
    Results are cached per workspace path.
    """
    key = str(workspace_root.resolve())

    with _pattern_cache_lock:
        if key in _pattern_cache:
            return _pattern_cache[key]

    patterns: List[str] = []

    # Load .mcpignore first (MCP-specific patterns)
    mcpignore = workspace_root / ".mcpignore"
    if mcpignore.exists():
        try:
            content = mcpignore.read_text(encoding="utf-8")
            patterns.extend(content.splitlines())
            logger.debug("Loaded %d patterns from .mcpignore", len(content.splitlines()))
        except Exception as exc:
            logger.debug("Failed to read .mcpignore: %s", exc)

    # Load .gitignore (standard patterns)
    gitignore = workspace_root / ".gitignore"
    if gitignore.exists():
        try:
            content = gitignore.read_text(encoding="utf-8")
            patterns.extend(content.splitlines())
            logger.debug("Loaded %d patterns from .gitignore", len(content.splitlines()))
        except Exception as exc:
            logger.debug("Failed to read .gitignore: %s", exc)

    rules = IgnoreRules(patterns)
    with _pattern_cache_lock:
        _pattern_cache[key] = rules
    return rules


def clear_cache(workspace_root: Optional[Path] = None) -> None:
    """Clear cached ignore rules."""
    with _pattern_cache_lock:
        if workspace_root:
            _pattern_cache.pop(str(workspace_root.resolve()), None)
        else:
            _pattern_cache.clear()
