"""
cache/semantic_chunker.py – Structure-aware text chunking.

Instead of splitting at fixed character boundaries, this module splits
at semantic boundaries (functions, classes, headings) for better
RAG retrieval quality.

Supported strategies:
  - Python: AST-based splitting at def/class boundaries
  - Markdown: Split at heading boundaries (# / ## / ###)
  - Generic: Fall back to overlap chunking (original behavior)
"""

from __future__ import annotations

import ast
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────────

MAX_CHUNK_SIZE = 800       # Larger chunks for semantic boundaries
MIN_CHUNK_SIZE = 50        # Don't create tiny fragments
MAX_CHUNKS_PER_FILE = 20   # Same cap as standard chunker


# ── Data Structures ───────────────────────────────────────────────────────────

@dataclass
class SemanticChunk:
    """A semantically coherent chunk with rich metadata."""
    text: str
    file_path: str
    file_name: str
    chunk_index: int
    start_char: int
    end_char: int
    # Semantic metadata
    chunk_type: str = "generic"     # "function", "class", "heading", "generic"
    symbol_name: str = ""           # Name of the function/class/heading


# ── Python AST Chunking ──────────────────────────────────────────────────────

def _chunk_python(content: str, file_path: str, file_name: str) -> List[SemanticChunk]:
    """
    Split Python source at top-level function/class boundaries.

    Each function or class becomes its own chunk. Module-level code
    between definitions is grouped together.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []  # Fall back to generic chunking

    chunks: List[SemanticChunk] = []
    lines = content.split("\n")

    # Collect top-level nodes with line ranges
    nodes: list[tuple[int, int, str, str]] = []  # (start_line, end_line, type, name)

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            nodes.append((
                node.lineno - 1,
                node.end_lineno or node.lineno,
                "function",
                node.name,
            ))
        elif isinstance(node, ast.ClassDef):
            nodes.append((
                node.lineno - 1,
                node.end_lineno or node.lineno,
                "class",
                node.name,
            ))

    if not nodes:
        # No top-level definitions → treat as single chunk
        text = content.strip()
        if text and len(text) >= MIN_CHUNK_SIZE:
            chunks.append(SemanticChunk(
                text=text[:MAX_CHUNK_SIZE],
                file_path=file_path,
                file_name=file_name,
                chunk_index=0,
                start_char=0,
                end_char=min(len(text), MAX_CHUNK_SIZE),
                chunk_type="module",
                symbol_name=file_name,
            ))
        return chunks

    # Module header (imports, constants before first definition)
    if nodes[0][0] > 0:
        header_lines = lines[:nodes[0][0]]
        header_text = "\n".join(header_lines).strip()
        if header_text and len(header_text) >= MIN_CHUNK_SIZE:
            chunks.append(SemanticChunk(
                text=header_text[:MAX_CHUNK_SIZE],
                file_path=file_path,
                file_name=file_name,
                chunk_index=len(chunks),
                start_char=0,
                end_char=len(header_text),
                chunk_type="module_header",
                symbol_name="imports",
            ))

    # Each definition as a chunk
    for start_line, end_line, node_type, name in nodes:
        if len(chunks) >= MAX_CHUNKS_PER_FILE:
            break

        chunk_lines = lines[start_line:end_line]
        text = "\n".join(chunk_lines).strip()

        if not text or len(text) < MIN_CHUNK_SIZE:
            continue

        # If too large, take first MAX_CHUNK_SIZE chars
        start_char = sum(len(l) + 1 for l in lines[:start_line])
        end_char = start_char + len(text)

        chunks.append(SemanticChunk(
            text=text[:MAX_CHUNK_SIZE],
            file_path=file_path,
            file_name=file_name,
            chunk_index=len(chunks),
            start_char=start_char,
            end_char=min(end_char, start_char + MAX_CHUNK_SIZE),
            chunk_type=node_type,
            symbol_name=name,
        ))

    return chunks


# ── Markdown Heading Chunking ─────────────────────────────────────────────────

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


def _chunk_markdown(content: str, file_path: str, file_name: str) -> List[SemanticChunk]:
    """
    Split Markdown at heading boundaries.

    Each section (heading + body until next heading) becomes a chunk.
    """
    headings = list(_HEADING_RE.finditer(content))

    if not headings:
        # No headings → single chunk
        text = content.strip()
        if text and len(text) >= MIN_CHUNK_SIZE:
            return [SemanticChunk(
                text=text[:MAX_CHUNK_SIZE],
                file_path=file_path,
                file_name=file_name,
                chunk_index=0,
                start_char=0,
                end_char=min(len(text), MAX_CHUNK_SIZE),
                chunk_type="heading",
                symbol_name=file_name,
            )]
        return []

    chunks: List[SemanticChunk] = []

    # Content before first heading
    if headings[0].start() > 0:
        pre_text = content[:headings[0].start()].strip()
        if pre_text and len(pre_text) >= MIN_CHUNK_SIZE:
            chunks.append(SemanticChunk(
                text=pre_text[:MAX_CHUNK_SIZE],
                file_path=file_path,
                file_name=file_name,
                chunk_index=len(chunks),
                start_char=0,
                end_char=headings[0].start(),
                chunk_type="preamble",
                symbol_name="introduction",
            ))

    # Each heading section
    for i, match in enumerate(headings):
        if len(chunks) >= MAX_CHUNKS_PER_FILE:
            break

        section_start = match.start()
        section_end = headings[i + 1].start() if i + 1 < len(headings) else len(content)
        heading_name = match.group(2).strip()

        text = content[section_start:section_end].strip()
        if not text or len(text) < MIN_CHUNK_SIZE:
            continue

        chunks.append(SemanticChunk(
            text=text[:MAX_CHUNK_SIZE],
            file_path=file_path,
            file_name=file_name,
            chunk_index=len(chunks),
            start_char=section_start,
            end_char=section_end,
            chunk_type="heading",
            symbol_name=heading_name,
        ))

    return chunks


# ── JavaScript/TypeScript Chunking ────────────────────────────────────────────

_JS_FUNC_RE = re.compile(
    r"^(?:export\s+)?(?:async\s+)?(?:function\s+(\w+)|(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?\(|class\s+(\w+))",
    re.MULTILINE,
)


def _chunk_javascript(content: str, file_path: str, file_name: str) -> List[SemanticChunk]:
    """
    Split JS/TS at function/class boundaries using regex heuristics.

    Not as precise as AST, but handles most common patterns.
    """
    matches = list(_JS_FUNC_RE.finditer(content))

    if not matches:
        return []  # Fall back to generic

    chunks: List[SemanticChunk] = []

    for i, match in enumerate(matches):
        if len(chunks) >= MAX_CHUNKS_PER_FILE:
            break

        start = match.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(content)
        name = match.group(1) or match.group(2) or match.group(3) or "anonymous"

        text = content[start:end].strip()
        if not text or len(text) < MIN_CHUNK_SIZE:
            continue

        # Determine type
        chunk_type = "class" if match.group(3) else "function"

        chunks.append(SemanticChunk(
            text=text[:MAX_CHUNK_SIZE],
            file_path=file_path,
            file_name=file_name,
            chunk_index=len(chunks),
            start_char=start,
            end_char=end,
            chunk_type=chunk_type,
            symbol_name=name,
        ))

    return chunks


# ── Public API ────────────────────────────────────────────────────────────────

# Extension → chunker mapping
_CHUNKERS = {
    ".py": _chunk_python,
    ".md": _chunk_markdown,
    ".rst": _chunk_markdown,  # RST has similar heading patterns
    ".js": _chunk_javascript,
    ".ts": _chunk_javascript,
    ".jsx": _chunk_javascript,
    ".tsx": _chunk_javascript,
}


def semantic_chunk(
    content: str,
    file_path: str,
    file_name: str,
) -> Optional[List[SemanticChunk]]:
    """
    Attempt semantic chunking based on file type.

    Returns:
        List of SemanticChunk if a semantic strategy is available and produces results.
        None if no semantic strategy applies (caller should fall back to generic chunking).
    """
    ext = Path(file_name).suffix.lower()
    chunker = _CHUNKERS.get(ext)

    if chunker is None:
        return None

    try:
        chunks = chunker(content, file_path, file_name)
        if chunks:
            return chunks
        return None  # Empty result → fall back to generic
    except Exception as exc:
        logger.debug("Semantic chunking failed for %s: %s", file_path, exc)
        return None
