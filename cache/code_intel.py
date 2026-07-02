"""
cache/code_intel.py – AST-based code intelligence extraction.

Extracts structured information from source code files using
Python's ast module and regex patterns for other languages.

Instead of passing raw file content to the document builder, this
module extracts:
  - Class names + methods + docstrings
  - Function signatures + docstrings
  - Import graph (what depends on what)
  - Module-level docstrings
  - Exported symbols

This gives the AI a much richer, compressed view of the codebase
without hitting context limits.
"""

from __future__ import annotations

import ast
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


# ── Data Structures ───────────────────────────────────────────────────────────

@dataclass
class FunctionInfo:
    """Extracted function/method information."""
    name: str
    args: List[str] = field(default_factory=list)
    return_type: Optional[str] = None
    docstring: Optional[str] = None
    decorators: List[str] = field(default_factory=list)
    is_async: bool = False
    line_number: int = 0


@dataclass
class ClassInfo:
    """Extracted class information."""
    name: str
    bases: List[str] = field(default_factory=list)
    docstring: Optional[str] = None
    methods: List[FunctionInfo] = field(default_factory=list)
    decorators: List[str] = field(default_factory=list)
    line_number: int = 0


@dataclass
class CodeStructure:
    """Complete structural view of a source file."""
    file_path: str
    file_name: str
    language: str
    module_docstring: Optional[str] = None
    imports: List[str] = field(default_factory=list)
    classes: List[ClassInfo] = field(default_factory=list)
    functions: List[FunctionInfo] = field(default_factory=list)
    exports: List[str] = field(default_factory=list)
    constants: List[str] = field(default_factory=list)

    def to_summary(self, max_chars: int = 1500) -> str:
        """Convert to a compact text summary for document generation."""
        parts: List[str] = []

        if self.module_docstring:
            doc = self.module_docstring[:200]
            parts.append(f"# {self.file_name}\n{doc}")

        if self.imports:
            # Show up to 10 imports
            imp_str = ", ".join(self.imports[:10])
            if len(self.imports) > 10:
                imp_str += f" (+{len(self.imports) - 10} more)"
            parts.append(f"Imports: {imp_str}")

        if self.classes:
            for cls in self.classes[:5]:
                methods_str = ", ".join(m.name for m in cls.methods[:8])
                base_str = f"({', '.join(cls.bases)})" if cls.bases else ""
                cls_line = f"class {cls.name}{base_str}: [{methods_str}]"
                if cls.docstring:
                    cls_line += f"\n  \"{cls.docstring[:100]}\""
                parts.append(cls_line)

        if self.functions:
            for fn in self.functions[:10]:
                args_str = ", ".join(fn.args[:5])
                ret = f" -> {fn.return_type}" if fn.return_type else ""
                async_prefix = "async " if fn.is_async else ""
                fn_line = f"{async_prefix}def {fn.name}({args_str}){ret}"
                if fn.docstring:
                    fn_line += f'  # {fn.docstring[:80]}'
                parts.append(fn_line)

        if self.constants:
            parts.append(f"Constants: {', '.join(self.constants[:10])}")

        summary = "\n".join(parts)
        return summary[:max_chars]


# ── Python AST Extractor ──────────────────────────────────────────────────────

def _extract_python(content: str, file_path: str, file_name: str) -> CodeStructure:
    """Extract structure from Python source using the ast module."""
    structure = CodeStructure(
        file_path=file_path,
        file_name=file_name,
        language="python",
    )

    try:
        tree = ast.parse(content)
    except SyntaxError:
        return structure

    # Module docstring
    structure.module_docstring = ast.get_docstring(tree)

    for node in ast.iter_child_nodes(tree):
        # Imports
        if isinstance(node, ast.Import):
            for alias in node.names:
                structure.imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                structure.imports.append(f"{module}.{alias.name}")

        # Classes
        elif isinstance(node, ast.ClassDef):
            cls_info = ClassInfo(
                name=node.name,
                bases=[_ast_name(b) for b in node.bases],
                docstring=ast.get_docstring(node),
                decorators=[_ast_name(d) for d in node.decorator_list],
                line_number=node.lineno,
            )
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    fn_info = _extract_function(item)
                    cls_info.methods.append(fn_info)
            structure.classes.append(cls_info)

        # Module-level functions
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn_info = _extract_function(node)
            structure.functions.append(fn_info)

        # Constants (uppercase assignments)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id.isupper():
                    structure.constants.append(target.id)

    # __all__ exports
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__all__":
                    if isinstance(node.value, (ast.List, ast.Tuple)):
                        for elt in node.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                structure.exports.append(elt.value)

    return structure


def _extract_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> FunctionInfo:
    """Extract info from a function/method AST node."""
    args = []
    for arg in node.args.args:
        if arg.arg != "self" and arg.arg != "cls":
            args.append(arg.arg)

    return_type = None
    if node.returns:
        return_type = _ast_name(node.returns)

    return FunctionInfo(
        name=node.name,
        args=args,
        return_type=return_type,
        docstring=ast.get_docstring(node),
        decorators=[_ast_name(d) for d in node.decorator_list],
        is_async=isinstance(node, ast.AsyncFunctionDef),
        line_number=node.lineno,
    )


def _ast_name(node) -> str:
    """Get a string name from various AST node types."""
    if isinstance(node, ast.Name):
        return node.id
    elif isinstance(node, ast.Attribute):
        return f"{_ast_name(node.value)}.{node.attr}"
    elif isinstance(node, ast.Call):
        return _ast_name(node.func)
    elif isinstance(node, ast.Constant):
        return repr(node.value)
    elif isinstance(node, ast.Subscript):
        return f"{_ast_name(node.value)}[{_ast_name(node.slice)}]"
    return "..."


# ── JavaScript/TypeScript Extractor (regex-based) ─────────────────────────────

_JS_CLASS_RE = re.compile(
    r"(?:export\s+)?class\s+(\w+)(?:\s+extends\s+([\w.]+))?",
    re.MULTILINE,
)
_JS_FUNCTION_RE = re.compile(
    r"(?:export\s+)?(?:async\s+)?function\s+(\w+)\s*\(([^)]*)\)",
    re.MULTILINE,
)
_JS_ARROW_RE = re.compile(
    r"(?:export\s+)?(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s+)?\([^)]*\)\s*=>",
    re.MULTILINE,
)
_JS_IMPORT_RE = re.compile(
    r"import\s+.*?\s+from\s+['\"]([^'\"]+)['\"]",
    re.MULTILINE,
)
_JS_EXPORT_RE = re.compile(
    r"export\s+(?:default\s+)?(?:class|function|const|let|var|interface|type|enum)\s+(\w+)",
    re.MULTILINE,
)


def _extract_javascript(content: str, file_path: str, file_name: str) -> CodeStructure:
    """Extract structure from JS/TS source using regex patterns."""
    structure = CodeStructure(
        file_path=file_path,
        file_name=file_name,
        language="javascript" if file_name.endswith(".js") else "typescript",
    )

    # Imports
    for m in _JS_IMPORT_RE.finditer(content):
        structure.imports.append(m.group(1))

    # Classes
    for m in _JS_CLASS_RE.finditer(content):
        cls = ClassInfo(
            name=m.group(1),
            bases=[m.group(2)] if m.group(2) else [],
            line_number=content[:m.start()].count("\n") + 1,
        )
        structure.classes.append(cls)

    # Functions
    for m in _JS_FUNCTION_RE.finditer(content):
        fn = FunctionInfo(
            name=m.group(1),
            args=[a.strip().split(":")[0].strip() for a in m.group(2).split(",") if a.strip()],
            line_number=content[:m.start()].count("\n") + 1,
        )
        structure.functions.append(fn)

    # Arrow functions
    for m in _JS_ARROW_RE.finditer(content):
        fn = FunctionInfo(
            name=m.group(1),
            line_number=content[:m.start()].count("\n") + 1,
        )
        structure.functions.append(fn)

    # Exports
    for m in _JS_EXPORT_RE.finditer(content):
        structure.exports.append(m.group(1))

    return structure


# ── C#/Java Extractor (regex-based) ───────────────────────────────────────────

_CSHARP_CLASS_RE = re.compile(
    r"(?:public|internal|private|protected)?\s*(?:static|abstract|sealed|partial)?\s*class\s+(\w+)(?:\s*:\s*([\w,\s<>]+))?",
    re.MULTILINE,
)
_CSHARP_METHOD_RE = re.compile(
    r"(?:public|private|protected|internal)\s+(?:static\s+)?(?:async\s+)?(?:[\w<>\[\]]+)\s+(\w+)\s*\(([^)]*)\)",
    re.MULTILINE,
)
_CSHARP_USING_RE = re.compile(r"using\s+([\w.]+)\s*;", re.MULTILINE)


def _extract_csharp(content: str, file_path: str, file_name: str) -> CodeStructure:
    """Extract structure from C#/Java source using regex patterns."""
    structure = CodeStructure(
        file_path=file_path,
        file_name=file_name,
        language="csharp" if file_name.endswith(".cs") else "java",
    )

    for m in _CSHARP_USING_RE.finditer(content):
        structure.imports.append(m.group(1))

    for m in _CSHARP_CLASS_RE.finditer(content):
        bases = [b.strip() for b in m.group(2).split(",")] if m.group(2) else []
        cls = ClassInfo(
            name=m.group(1),
            bases=bases,
            line_number=content[:m.start()].count("\n") + 1,
        )
        structure.classes.append(cls)

    for m in _CSHARP_METHOD_RE.finditer(content):
        args = [a.strip().split()[-1] for a in m.group(2).split(",") if a.strip()]
        fn = FunctionInfo(
            name=m.group(1),
            args=args,
            line_number=content[:m.start()].count("\n") + 1,
        )
        structure.functions.append(fn)

    return structure


# ── Public API ────────────────────────────────────────────────────────────────

# Map file extensions to extractors
_EXTRACTORS = {
    ".py": _extract_python,
    ".js": _extract_javascript,
    ".jsx": _extract_javascript,
    ".ts": _extract_javascript,
    ".tsx": _extract_javascript,
    ".mjs": _extract_javascript,
    ".cs": _extract_csharp,
    ".java": _extract_csharp,
}


def extract_code_structure(
    content: str, file_path: str, file_name: str
) -> Optional[CodeStructure]:
    """
    Extract code structure from a source file.

    Returns CodeStructure if the file type is supported, None otherwise.
    """
    ext = Path(file_name).suffix.lower()
    extractor = _EXTRACTORS.get(ext)
    if extractor is None:
        return None

    try:
        return extractor(content, file_path, file_name)
    except Exception as exc:
        logger.debug("Code extraction failed for %s: %s", file_path, exc)
        return None


def extract_workspace_intel(files: List[dict]) -> Dict[str, CodeStructure]:
    """
    Extract code structure from all supported files in a workspace.

    Args:
        files: List of dicts with path, name, content keys.

    Returns:
        Dict mapping file_path → CodeStructure for supported files.
    """
    results: Dict[str, CodeStructure] = {}

    for f in files:
        content = f.get("content")
        if not content or not isinstance(content, str):
            continue
        if content.startswith("["):
            continue  # Skip placeholder text

        structure = extract_code_structure(content, f["path"], f["name"])
        if structure:
            results[f["path"]] = structure

    logger.info("Code intel extracted from %d/%d files", len(results), len(files))
    return results


def get_workspace_summary(structures: Dict[str, CodeStructure], max_chars: int = 10000) -> str:
    """
    Generate a compact workspace summary from all code structures.

    Returns a formatted string showing the codebase architecture.
    """
    parts: List[str] = []
    total_chars = 0

    for path, structure in sorted(structures.items()):
        summary = structure.to_summary(max_chars=1200)
        entry = f"\n## {path}\n{summary}\n"
        if total_chars + len(entry) > max_chars:
            parts.append(f"\n... and {len(structures) - len(parts)} more files")
            break
        parts.append(entry)
        total_chars += len(entry)

    return "".join(parts)
