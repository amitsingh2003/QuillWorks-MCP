"""
cache/ast_engine.py – Tree-sitter AST Context Engine.

Parses source files into structured symbol data using tree-sitter.
This replaces text-based chunking with AST-aware extraction that
guarantees every symbol referenced in documents actually exists.

Pipeline position:
    File System → [AST ENGINE] → CodeSymbol graph → Smart Content → Document

Anti-hallucination guarantee:
    - Every function, class, method name comes from a real AST node
    - Signatures are extracted verbatim from source
    - Import relationships are structural, not guessed
    - Call graphs are derived from actual call expressions

Supported languages: Python, JavaScript, TypeScript, C#, Java, Go, Rust
All parsing is local (tree-sitter C bindings) – zero network calls.
"""

from __future__ import annotations

import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

try:
    import tree_sitter
except ImportError as _ts_err:
    raise ImportError(
        "tree-sitter is required for AST analysis. "
        "Install with: uv tool install ms-office-automation-mcp --with 'tree-sitter>=0.25.0' "
        "or reinstall the tool with all extras: uv tool install '.[all]' --force"
    ) from _ts_err

from .language_grammars import (
    get_language_for_file,
    get_parser,
    is_supported,
)

logger = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

MAX_FILE_SIZE = 500_000      # Skip files > 500KB (likely generated/vendored)
MAX_FILES_PARALLEL = 8       # Concurrent parsing threads
MAX_SYMBOLS_PER_FILE = 200   # Cap to prevent memory blow-up on huge files


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class CodeSymbol:
    """A single extracted code symbol with full metadata."""
    name: str
    kind: str                          # "class", "function", "method", "import", "variable", "interface"
    file_path: str
    file_name: str
    line_start: int
    line_end: int
    parent: Optional[str] = None       # Enclosing class/module name (for methods)
    signature: str = ""                # Full signature string
    docstring: str = ""                # First docstring/comment
    return_type: Optional[str] = None
    parameters: List[str] = field(default_factory=list)
    decorators: List[str] = field(default_factory=list)
    imports: List[str] = field(default_factory=list)       # What this file/symbol imports
    calls: List[str] = field(default_factory=list)         # Functions this calls
    is_async: bool = False
    is_exported: bool = False          # Public API surface
    language: str = ""

    @property
    def qualified_name(self) -> str:
        """Full qualified name including parent."""
        if self.parent:
            return f"{self.parent}.{self.name}"
        return self.name

    def to_summary(self, include_docstring: bool = True) -> str:
        """Compact one-line summary for document generation."""
        prefix = "async " if self.is_async else ""
        sig = self.signature or self.name
        line = f"{prefix}{sig}"
        if include_docstring and self.docstring:
            doc_short = self.docstring[:100].replace("\n", " ")
            line += f"  # {doc_short}"
        return line


@dataclass
class FileAST:
    """Complete AST extraction result for a single file."""
    file_path: str
    file_name: str
    language: str
    symbols: List[CodeSymbol] = field(default_factory=list)
    imports: List[str] = field(default_factory=list)
    exports: List[str] = field(default_factory=list)
    module_docstring: str = ""
    parse_errors: List[str] = field(default_factory=list)
    line_count: int = 0

    @property
    def classes(self) -> List[CodeSymbol]:
        return [s for s in self.symbols if s.kind == "class"]

    @property
    def functions(self) -> List[CodeSymbol]:
        return [s for s in self.symbols if s.kind == "function"]

    @property
    def methods(self) -> List[CodeSymbol]:
        return [s for s in self.symbols if s.kind == "method"]

    def get_public_api(self) -> List[CodeSymbol]:
        """Get exported/public symbols only."""
        return [s for s in self.symbols if s.is_exported]

    def to_summary(self, max_chars: int = 2000) -> str:
        """Generate a compact summary for this file."""
        parts = []
        if self.module_docstring:
            parts.append(f"# {self.file_name}\n{self.module_docstring[:200]}")

        if self.imports:
            imp_str = ", ".join(self.imports[:10])
            if len(self.imports) > 10:
                imp_str += f" (+{len(self.imports) - 10} more)"
            parts.append(f"Imports: {imp_str}")

        for cls in self.classes[:5]:
            methods = [s for s in self.symbols if s.parent == cls.name]
            method_names = ", ".join(m.name for m in methods[:8])
            parts.append(f"class {cls.name}: [{method_names}]")

        for fn in self.functions[:10]:
            parts.append(f"  {fn.to_summary(include_docstring=False)}")

        result = "\n".join(parts)
        return result[:max_chars]


@dataclass
class WorkspaceAST:
    """Complete AST index for an entire workspace."""
    files: Dict[str, FileAST] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def total_symbols(self) -> int:
        return sum(len(f.symbols) for f in self.files.values())

    @property
    def total_files(self) -> int:
        return len(self.files)

    def get_all_symbols(self) -> List[CodeSymbol]:
        """Flat list of all symbols across all files."""
        symbols = []
        for file_ast in self.files.values():
            symbols.extend(file_ast.symbols)
        return symbols

    def get_symbol_by_name(self, name: str) -> List[CodeSymbol]:
        """Find symbols by name across all files."""
        results = []
        for file_ast in self.files.values():
            for sym in file_ast.symbols:
                if sym.name == name or sym.qualified_name == name:
                    results.append(sym)
        return results

    def get_all_classes(self) -> List[CodeSymbol]:
        """All class definitions in workspace."""
        return [s for f in self.files.values() for s in f.classes]

    def get_all_functions(self) -> List[CodeSymbol]:
        """All top-level functions in workspace."""
        return [s for f in self.files.values() for s in f.functions]

    def get_all_imports(self) -> Dict[str, List[str]]:
        """Map of file → imports for dependency analysis."""
        return {f.file_path: f.imports for f in self.files.values()}

    def get_call_graph(self) -> Dict[str, List[str]]:
        """Map of symbol → list of symbols it calls."""
        graph: Dict[str, List[str]] = {}
        for file_ast in self.files.values():
            for sym in file_ast.symbols:
                if sym.calls:
                    graph[sym.qualified_name] = sym.calls
        return graph

    def get_languages_used(self) -> Dict[str, int]:
        """Count of files per language."""
        langs: Dict[str, int] = {}
        for file_ast in self.files.values():
            langs[file_ast.language] = langs.get(file_ast.language, 0) + 1
        return langs

    def update_file(self, file_ast: FileAST) -> None:
        """Thread-safe update of a single file's AST."""
        with self._lock:
            self.files[file_ast.file_path] = file_ast

    def remove_file(self, file_path: str) -> None:
        """Thread-safe removal of a file from the index."""
        with self._lock:
            self.files.pop(file_path, None)


# ══════════════════════════════════════════════════════════════════════════════
# LANGUAGE-SPECIFIC EXTRACTORS
# ══════════════════════════════════════════════════════════════════════════════

def _extract_python(tree: tree_sitter.Tree, source: bytes, file_path: str, file_name: str) -> FileAST:
    """Extract symbols from a Python AST."""
    result = FileAST(
        file_path=file_path,
        file_name=file_name,
        language="python",
        line_count=source.count(b"\n") + 1,
    )

    root = tree.root_node

    # Module docstring
    for child in root.children:
        if child.type == "expression_statement":
            expr = child.children[0] if child.children else None
            if expr and expr.type == "string":
                result.module_docstring = _node_text(expr, source).strip("\"'").strip()
            break
        elif child.type not in ("comment", "newline"):
            break

    # Walk top-level nodes
    for child in root.children:
        if child.type == "import_statement":
            result.imports.append(_node_text(child, source))
        elif child.type == "import_from_statement":
            result.imports.append(_node_text(child, source))
        elif child.type == "decorated_definition":
            # Determine whether this wraps a function or a class
            inner_node = None
            decorators_raw: list[str] = []
            for dchild in child.children:
                if dchild.type == "decorator":
                    decorators_raw.append(_node_text(dchild, source).lstrip("@").strip())
                elif dchild.type in ("function_definition", "async_function_definition"):
                    inner_node = dchild
                    break
                elif dchild.type == "class_definition":
                    inner_node = dchild
                    break

            if inner_node and inner_node.type in ("function_definition", "async_function_definition"):
                sym = _extract_python_function(child, source, file_path, file_name, parent=None)
                if sym:
                    result.symbols.append(sym)
            elif inner_node and inner_node.type == "class_definition":
                cls_sym, methods = _extract_python_class(inner_node, source, file_path, file_name)
                if cls_sym:
                    cls_sym.decorators = decorators_raw
                    result.symbols.append(cls_sym)
                    result.symbols.extend(methods)
        elif child.type == "function_definition":
            sym = _extract_python_function(child, source, file_path, file_name, parent=None)
            if sym:
                result.symbols.append(sym)
        elif child.type == "class_definition":
            cls_sym, methods = _extract_python_class(child, source, file_path, file_name)
            if cls_sym:
                result.symbols.append(cls_sym)
                result.symbols.extend(methods)

    # Determine exports
    for sym in result.symbols:
        if sym.kind in ("function", "class") and not sym.name.startswith("_"):
            sym.is_exported = True
            result.exports.append(sym.name)

    return result


def _extract_python_function(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
    parent: Optional[str],
) -> Optional[CodeSymbol]:
    """Extract a Python function/method definition."""
    decorators = []

    # Handle decorated definitions
    actual_node = node
    if node.type == "decorated_definition":
        for child in node.children:
            if child.type == "decorator":
                dec_text = _node_text(child, source).lstrip("@").strip()
                decorators.append(dec_text)
            elif child.type in ("function_definition", "async_function_definition"):
                actual_node = child
                break
        else:
            return None

    is_async = actual_node.type == "async_function_definition"
    name_node = actual_node.child_by_field_name("name")
    if not name_node:
        return None

    name = _node_text(name_node, source)
    params_node = actual_node.child_by_field_name("parameters")
    params_text = _node_text(params_node, source) if params_node else "()"

    # Return type annotation
    return_type = None
    ret_node = actual_node.child_by_field_name("return_type")
    if ret_node:
        return_type = _node_text(ret_node, source).lstrip("-> ").strip()

    # Parse parameters
    parameters = _parse_python_params(params_text)

    # Extract docstring
    docstring = ""
    body_node = actual_node.child_by_field_name("body")
    if body_node and body_node.children:
        first_stmt = body_node.children[0]
        if first_stmt.type == "expression_statement":
            expr = first_stmt.children[0] if first_stmt.children else None
            if expr and expr.type == "string":
                docstring = _node_text(expr, source).strip("\"'").strip()

    # Extract function calls within the body (receiver-aware)
    calls = []
    if body_node:
        calls = _extract_calls(body_node, source, enclosing_class=parent)

    # Build signature
    async_prefix = "async " if is_async else ""
    ret_suffix = f" -> {return_type}" if return_type else ""
    signature = f"{async_prefix}def {name}{params_text}{ret_suffix}"

    kind = "method" if parent else "function"

    return CodeSymbol(
        name=name,
        kind=kind,
        file_path=file_path,
        file_name=file_name,
        line_start=node.start_point.row + 1,
        line_end=node.end_point.row + 1,
        parent=parent,
        signature=signature,
        docstring=docstring,
        return_type=return_type,
        parameters=parameters,
        decorators=decorators,
        calls=calls[:20],  # Cap to avoid noise
        is_async=is_async,
        language="python",
    )


def _extract_python_class(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
) -> Tuple[Optional[CodeSymbol], List[CodeSymbol]]:
    """Extract a Python class and its methods."""
    name_node = node.child_by_field_name("name")
    if not name_node:
        return None, []

    name = _node_text(name_node, source)

    # Base classes
    bases = []
    args_node = node.child_by_field_name("superclasses")
    if args_node:
        bases_text = _node_text(args_node, source).strip("()")
        bases = [b.strip() for b in bases_text.split(",") if b.strip()]

    # Class docstring
    docstring = ""
    body_node = node.child_by_field_name("body")
    if body_node and body_node.children:
        first_stmt = body_node.children[0]
        if first_stmt.type == "expression_statement":
            expr = first_stmt.children[0] if first_stmt.children else None
            if expr and expr.type == "string":
                docstring = _node_text(expr, source).strip("\"'").strip()

    # Build class signature
    base_str = f"({', '.join(bases)})" if bases else ""
    signature = f"class {name}{base_str}"

    cls_symbol = CodeSymbol(
        name=name,
        kind="class",
        file_path=file_path,
        file_name=file_name,
        line_start=node.start_point.row + 1,
        line_end=node.end_point.row + 1,
        signature=signature,
        docstring=docstring,
        parameters=bases,  # Store bases in parameters for classes
        language="python",
    )

    # Extract methods
    methods: List[CodeSymbol] = []
    if body_node:
        for child in body_node.children:
            if child.type in ("function_definition", "decorated_definition", "async_function_definition"):
                method = _extract_python_function(child, source, file_path, file_name, parent=name)
                if method:
                    methods.append(method)

    return cls_symbol, methods


def _extract_javascript(tree: tree_sitter.Tree, source: bytes, file_path: str, file_name: str) -> FileAST:
    """Extract symbols from JavaScript/TypeScript AST."""
    result = FileAST(
        file_path=file_path,
        file_name=file_name,
        language="javascript" if file_path.endswith((".js", ".jsx", ".mjs")) else "typescript",
        line_count=source.count(b"\n") + 1,
    )

    root = tree.root_node

    for child in root.children:
        if child.type in ("import_statement", "import_declaration"):
            result.imports.append(_node_text(child, source))
        elif child.type == "function_declaration":
            sym = _extract_js_function(child, source, file_path, file_name)
            if sym:
                sym.is_exported = False
                result.symbols.append(sym)
        elif child.type == "class_declaration":
            cls_sym, methods = _extract_js_class(child, source, file_path, file_name)
            if cls_sym:
                result.symbols.append(cls_sym)
                result.symbols.extend(methods)
        elif child.type == "export_statement":
            # Handle exported declarations
            for export_child in child.children:
                if export_child.type == "function_declaration":
                    sym = _extract_js_function(export_child, source, file_path, file_name)
                    if sym:
                        sym.is_exported = True
                        result.symbols.append(sym)
                        result.exports.append(sym.name)
                elif export_child.type == "class_declaration":
                    cls_sym, methods = _extract_js_class(export_child, source, file_path, file_name)
                    if cls_sym:
                        cls_sym.is_exported = True
                        result.symbols.append(cls_sym)
                        result.symbols.extend(methods)
                        result.exports.append(cls_sym.name)
                elif export_child.type == "lexical_declaration":
                    syms = _extract_js_variables(export_child, source, file_path, file_name)
                    for s in syms:
                        s.is_exported = True
                        result.symbols.append(s)
                        result.exports.append(s.name)
        elif child.type == "lexical_declaration":
            syms = _extract_js_variables(child, source, file_path, file_name)
            result.symbols.extend(syms)

    return result


def _extract_js_function(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
    parent: Optional[str] = None,
) -> Optional[CodeSymbol]:
    """Extract a JS/TS function declaration."""
    name_node = node.child_by_field_name("name")
    if not name_node:
        return None

    name = _node_text(name_node, source)
    params_node = node.child_by_field_name("parameters")
    params_text = _node_text(params_node, source) if params_node else "()"

    # Check for async
    is_async = any(
        child.type == "async" for child in node.children
    )

    # Return type (TypeScript)
    return_type = None
    ret_node = node.child_by_field_name("return_type")
    if ret_node:
        return_type = _node_text(ret_node, source).lstrip(": ").strip()

    # Extract calls from body (receiver-aware)
    calls = []
    body_node = node.child_by_field_name("body")
    if body_node:
        calls = _extract_calls(body_node, source, enclosing_class=parent)

    async_prefix = "async " if is_async else ""
    ret_suffix = f": {return_type}" if return_type else ""
    signature = f"{async_prefix}function {name}{params_text}{ret_suffix}"

    kind = "method" if parent else "function"

    return CodeSymbol(
        name=name,
        kind=kind,
        file_path=file_path,
        file_name=file_name,
        line_start=node.start_point.row + 1,
        line_end=node.end_point.row + 1,
        parent=parent,
        signature=signature,
        return_type=return_type,
        calls=calls[:20],
        is_async=is_async,
        language="javascript",
    )


def _extract_js_class(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
) -> Tuple[Optional[CodeSymbol], List[CodeSymbol]]:
    """Extract a JS/TS class declaration."""
    name_node = node.child_by_field_name("name")
    if not name_node:
        return None, []

    name = _node_text(name_node, source)

    # Heritage (extends/implements)
    bases = []
    for child in node.children:
        if child.type in ("class_heritage", "extends_clause"):
            bases.append(_node_text(child, source))

    signature = f"class {name}"
    if bases:
        signature += f" {' '.join(bases)}"

    cls_symbol = CodeSymbol(
        name=name,
        kind="class",
        file_path=file_path,
        file_name=file_name,
        line_start=node.start_point.row + 1,
        line_end=node.end_point.row + 1,
        signature=signature,
        parameters=bases,
        language="javascript",
    )

    # Extract methods from class body
    methods: List[CodeSymbol] = []
    body_node = node.child_by_field_name("body")
    if body_node:
        for child in body_node.children:
            if child.type in ("method_definition", "public_field_definition"):
                method = _extract_js_method(child, source, file_path, file_name, parent=name)
                if method:
                    methods.append(method)

    return cls_symbol, methods


def _extract_js_method(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
    parent: str,
) -> Optional[CodeSymbol]:
    """Extract a method from a JS/TS class."""
    name_node = node.child_by_field_name("name")
    if not name_node:
        return None

    name = _node_text(name_node, source)
    params_node = node.child_by_field_name("parameters")
    params_text = _node_text(params_node, source) if params_node else "()"

    is_async = any(child.type == "async" for child in node.children)
    async_prefix = "async " if is_async else ""
    signature = f"{async_prefix}{name}{params_text}"

    calls = []
    body_node = node.child_by_field_name("body")
    if body_node:
        calls = _extract_calls(body_node, source, enclosing_class=parent)

    return CodeSymbol(
        name=name,
        kind="method",
        file_path=file_path,
        file_name=file_name,
        line_start=node.start_point.row + 1,
        line_end=node.end_point.row + 1,
        parent=parent,
        signature=signature,
        calls=calls[:20],
        is_async=is_async,
        language="javascript",
    )


def _extract_js_variables(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
) -> List[CodeSymbol]:
    """Extract variable declarations (const/let) – captures arrow functions."""
    symbols = []
    for child in node.children:
        if child.type == "variable_declarator":
            name_node = child.child_by_field_name("name")
            value_node = child.child_by_field_name("value")
            if not name_node:
                continue

            name = _node_text(name_node, source)

            # Check if it's an arrow function
            if value_node and value_node.type == "arrow_function":
                params_node = value_node.child_by_field_name("parameters")
                params_text = _node_text(params_node, source) if params_node else "()"
                is_async = any(c.type == "async" for c in value_node.children)
                async_prefix = "async " if is_async else ""
                signature = f"const {name} = {async_prefix}{params_text} =>"

                calls = []
                body = value_node.child_by_field_name("body")
                if body:
                    calls = _extract_calls(body, source)

                symbols.append(CodeSymbol(
                    name=name,
                    kind="function",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=node.start_point.row + 1,
                    line_end=node.end_point.row + 1,
                    signature=signature,
                    calls=calls[:20],
                    is_async=is_async,
                    language="javascript",
                ))
            else:
                symbols.append(CodeSymbol(
                    name=name,
                    kind="variable",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=node.start_point.row + 1,
                    line_end=node.end_point.row + 1,
                    signature=f"const {name}",
                    language="javascript",
                ))
    return symbols


def _extract_csharp(tree: tree_sitter.Tree, source: bytes, file_path: str, file_name: str) -> FileAST:
    """Extract symbols from C# AST."""
    result = FileAST(
        file_path=file_path,
        file_name=file_name,
        language="c_sharp",
        line_count=source.count(b"\n") + 1,
    )

    root = tree.root_node
    _walk_csharp_node(root, source, file_path, file_name, result, parent=None)
    return result


def _walk_csharp_node(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
    result: FileAST,
    parent: Optional[str],
) -> None:
    """Recursively walk C# AST for namespace/class/method extraction."""
    for child in node.children:
        if child.type == "using_directive":
            result.imports.append(_node_text(child, source))
        elif child.type == "namespace_declaration":
            _walk_csharp_node(child, source, file_path, file_name, result, parent)
        elif child.type == "class_declaration":
            name_node = child.child_by_field_name("name")
            if name_node:
                cls_name = _node_text(name_node, source)
                result.symbols.append(CodeSymbol(
                    name=cls_name,
                    kind="class",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=child.start_point.row + 1,
                    line_end=child.end_point.row + 1,
                    parent=parent,
                    signature=f"class {cls_name}",
                    is_exported=True,
                    language="c_sharp",
                ))
                # Walk class body for methods
                body = child.child_by_field_name("body")
                if body:
                    _walk_csharp_node(body, source, file_path, file_name, result, parent=cls_name)
        elif child.type == "interface_declaration":
            name_node = child.child_by_field_name("name")
            if name_node:
                iface_name = _node_text(name_node, source)
                result.symbols.append(CodeSymbol(
                    name=iface_name,
                    kind="interface",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=child.start_point.row + 1,
                    line_end=child.end_point.row + 1,
                    signature=f"interface {iface_name}",
                    is_exported=True,
                    language="c_sharp",
                ))
        elif child.type == "method_declaration":
            name_node = child.child_by_field_name("name")
            if name_node:
                method_name = _node_text(name_node, source)
                params_node = child.child_by_field_name("parameters")
                params_text = _node_text(params_node, source) if params_node else "()"
                ret_node = child.child_by_field_name("type")
                ret_type = _node_text(ret_node, source) if ret_node else "void"

                calls = _extract_calls(child, source, enclosing_class=parent)
                result.symbols.append(CodeSymbol(
                    name=method_name,
                    kind="method",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=child.start_point.row + 1,
                    line_end=child.end_point.row + 1,
                    parent=parent,
                    signature=f"{ret_type} {method_name}{params_text}",
                    return_type=ret_type,
                    calls=calls[:20],
                    is_exported=True,
                    language="c_sharp",
                ))


def _extract_java(tree: tree_sitter.Tree, source: bytes, file_path: str, file_name: str) -> FileAST:
    """Extract symbols from Java AST."""
    result = FileAST(
        file_path=file_path,
        file_name=file_name,
        language="java",
        line_count=source.count(b"\n") + 1,
    )

    root = tree.root_node
    for child in root.children:
        if child.type == "import_declaration":
            result.imports.append(_node_text(child, source))
        elif child.type == "class_declaration":
            name_node = child.child_by_field_name("name")
            if name_node:
                cls_name = _node_text(name_node, source)
                result.symbols.append(CodeSymbol(
                    name=cls_name,
                    kind="class",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=child.start_point.row + 1,
                    line_end=child.end_point.row + 1,
                    signature=f"class {cls_name}",
                    is_exported=True,
                    language="java",
                ))
                # Extract methods
                body = child.child_by_field_name("body")
                if body:
                    for member in body.children:
                        if member.type == "method_declaration":
                            m_name_node = member.child_by_field_name("name")
                            if m_name_node:
                                m_name = _node_text(m_name_node, source)
                                params_node = member.child_by_field_name("parameters")
                                params_text = _node_text(params_node, source) if params_node else "()"
                                ret_node = member.child_by_field_name("type")
                                ret_type = _node_text(ret_node, source) if ret_node else "void"

                                result.symbols.append(CodeSymbol(
                                    name=m_name,
                                    kind="method",
                                    file_path=file_path,
                                    file_name=file_name,
                                    line_start=member.start_point.row + 1,
                                    line_end=member.end_point.row + 1,
                                    parent=cls_name,
                                    signature=f"{ret_type} {m_name}{params_text}",
                                    return_type=ret_type,
                                    is_exported=True,
                                    language="java",
                                ))
    return result


def _extract_go(tree: tree_sitter.Tree, source: bytes, file_path: str, file_name: str) -> FileAST:
    """Extract symbols from Go AST."""
    result = FileAST(
        file_path=file_path,
        file_name=file_name,
        language="go",
        line_count=source.count(b"\n") + 1,
    )

    root = tree.root_node
    for child in root.children:
        if child.type == "import_declaration":
            result.imports.append(_node_text(child, source))
        elif child.type == "function_declaration":
            name_node = child.child_by_field_name("name")
            if name_node:
                name = _node_text(name_node, source)
                params_node = child.child_by_field_name("parameters")
                params_text = _node_text(params_node, source) if params_node else "()"
                signature = f"func {name}{params_text}"

                # Exported if starts with uppercase
                is_exported = name[0].isupper() if name else False

                result.symbols.append(CodeSymbol(
                    name=name,
                    kind="function",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=child.start_point.row + 1,
                    line_end=child.end_point.row + 1,
                    signature=signature,
                    is_exported=is_exported,
                    language="go",
                ))
                if is_exported:
                    result.exports.append(name)

        elif child.type == "type_declaration":
            # Struct/interface types
            for spec in child.children:
                if spec.type == "type_spec":
                    name_node = spec.child_by_field_name("name")
                    type_node = spec.child_by_field_name("type")
                    if name_node:
                        name = _node_text(name_node, source)
                        kind = "interface" if (type_node and type_node.type == "interface_type") else "class"
                        is_exported = name[0].isupper() if name else False
                        result.symbols.append(CodeSymbol(
                            name=name,
                            kind=kind,
                            file_path=file_path,
                            file_name=file_name,
                            line_start=spec.start_point.row + 1,
                            line_end=spec.end_point.row + 1,
                            signature=f"type {name}",
                            is_exported=is_exported,
                            language="go",
                        ))

    return result


def _extract_rust(tree: tree_sitter.Tree, source: bytes, file_path: str, file_name: str) -> FileAST:
    """Extract symbols from Rust AST."""
    result = FileAST(
        file_path=file_path,
        file_name=file_name,
        language="rust",
        line_count=source.count(b"\n") + 1,
    )

    root = tree.root_node
    for child in root.children:
        if child.type == "use_declaration":
            result.imports.append(_node_text(child, source))
        elif child.type == "function_item":
            name_node = child.child_by_field_name("name")
            if name_node:
                name = _node_text(name_node, source)
                params_node = child.child_by_field_name("parameters")
                params_text = _node_text(params_node, source) if params_node else "()"
                # Check if pub
                is_exported = any(c.type == "visibility_modifier" for c in child.children)
                signature = f"fn {name}{params_text}"
                if is_exported:
                    signature = f"pub {signature}"

                result.symbols.append(CodeSymbol(
                    name=name,
                    kind="function",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=child.start_point.row + 1,
                    line_end=child.end_point.row + 1,
                    signature=signature,
                    is_exported=is_exported,
                    language="rust",
                ))
        elif child.type == "struct_item":
            name_node = child.child_by_field_name("name")
            if name_node:
                name = _node_text(name_node, source)
                is_exported = any(c.type == "visibility_modifier" for c in child.children)
                result.symbols.append(CodeSymbol(
                    name=name,
                    kind="class",
                    file_path=file_path,
                    file_name=file_name,
                    line_start=child.start_point.row + 1,
                    line_end=child.end_point.row + 1,
                    signature=f"struct {name}",
                    is_exported=is_exported,
                    language="rust",
                ))
        elif child.type == "impl_item":
            # Extract methods from impl blocks
            type_node = child.child_by_field_name("type")
            impl_name = _node_text(type_node, source) if type_node else None
            body = child.child_by_field_name("body")
            if body and impl_name:
                for member in body.children:
                    if member.type == "function_item":
                        fn_name_node = member.child_by_field_name("name")
                        if fn_name_node:
                            fn_name = _node_text(fn_name_node, source)
                            params_node = member.child_by_field_name("parameters")
                            params_text = _node_text(params_node, source) if params_node else "()"
                            is_pub = any(c.type == "visibility_modifier" for c in member.children)
                            result.symbols.append(CodeSymbol(
                                name=fn_name,
                                kind="method",
                                file_path=file_path,
                                file_name=file_name,
                                line_start=member.start_point.row + 1,
                                line_end=member.end_point.row + 1,
                                parent=impl_name,
                                signature=f"fn {fn_name}{params_text}",
                                is_exported=is_pub,
                                language="rust",
                            ))

    return result


# ══════════════════════════════════════════════════════════════════════════════
# SHARED HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _node_text(node: tree_sitter.Node, source: bytes) -> str:
    """Get the source text for a tree-sitter node."""
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _extract_calls(
    node: tree_sitter.Node, source: bytes, enclosing_class: Optional[str] = None
) -> List[str]:
    """
    Extract function/method call names from a node (recursive walk).

    Returns qualified calls where possible:
    - self.method() → ClassName.method (if enclosing_class provided)
    - obj.method() → obj.method (preserves receiver for graph resolution)
    - plain_func() → plain_func (standalone calls)

    Both the qualified form AND the bare method name are emitted so that
    graph resolution can try qualified first, then fallback to name-only.
    """
    calls: List[str] = []
    _walk_for_calls(node, source, calls, enclosing_class=enclosing_class, depth=0)
    return list(dict.fromkeys(calls))  # Deduplicate while preserving order


def _walk_for_calls(
    node: tree_sitter.Node,
    source: bytes,
    calls: List[str],
    enclosing_class: Optional[str] = None,
    depth: int = 0,
) -> None:
    """
    Recursively find call expressions with receiver-aware resolution.

    Produces qualified names when the receiver is identifiable:
    - self.process() with enclosing_class="MyClass" → "MyClass.process"
    - obj.method() → "obj.method" (for later type-inference resolution)
    - func() → "func" (standalone)
    """
    if depth > 15:  # Prevent stack overflow on deeply nested code
        return

    if node.type == "call" or node.type == "call_expression":
        func_node = node.child_by_field_name("function")
        if func_node:
            call_text = _node_text(func_node, source)
            if "." in call_text:
                parts = call_text.rsplit(".", 1)
                receiver = parts[0].strip()
                method_name = parts[1].strip()

                if method_name and not method_name.startswith("__") and len(method_name) > 1:
                    # self.method() → resolve to ClassName.method
                    if receiver in ("self", "this", "cls") and enclosing_class:
                        qualified = f"{enclosing_class}.{method_name}"
                        calls.append(qualified)
                    elif "." not in receiver and receiver.isidentifier():
                        # Simple obj.method() — keep qualified
                        calls.append(f"{receiver}.{method_name}")

                    # Always also emit the bare method name for fallback resolution
                    calls.append(method_name)
            else:
                # Plain function call
                if call_text and not call_text.startswith("__") and len(call_text) > 1:
                    calls.append(call_text)

    for child in node.children:
        _walk_for_calls(child, source, calls, enclosing_class=enclosing_class, depth=depth + 1)


def _parse_python_params(params_text: str) -> List[str]:
    """Parse Python parameter list into individual param names."""
    # Remove parentheses
    inner = params_text.strip("()")
    if not inner.strip():
        return []

    params = []
    for part in inner.split(","):
        part = part.strip()
        if not part:
            continue
        # Get just the name (before : type annotation or = default)
        name = part.split(":")[0].split("=")[0].strip()
        if name and name != "self" and name != "cls":
            params.append(name)
    return params


# ══════════════════════════════════════════════════════════════════════════════
# GENERIC EXTRACTOR (Tier 2)
# ══════════════════════════════════════════════════════════════════════════════
#
# Powers ~30 languages via tree-sitter-language-pack without per-language code.
# Each entry maps a language to the set of AST node-types that represent
# classes / functions / methods / imports for that language. The walker uses
# this table to extract CodeSymbol records in a language-agnostic way.
#
# Add a new language by appending one dict — no new extractor function needed.
# Node-type names come from the grammar's `node-types.json` (inspect via
# `_explore_langs.py`).
# ══════════════════════════════════════════════════════════════════════════════

NODE_TYPE_MAP: Dict[str, Dict[str, set]] = {
    "cpp": {
        "class": {"class_specifier", "struct_specifier"},
        "function": {"function_definition"},
        "method": set(),  # cpp methods are function_definition inside class_specifier
        "import": {"preproc_include", "using_declaration"},
        "namespace": {"namespace_definition"},
    },
    "c": {
        "class": {"struct_specifier"},
        "function": {"function_definition"},
        "method": set(),
        "import": {"preproc_include"},
        "namespace": set(),
    },
    "ruby": {
        "class": {"class"},
        "function": {"method", "singleton_method"},
        "method": {"method", "singleton_method"},
        "import": {"call"},  # require/require_relative show up as call w/ identifier "require"
        "namespace": {"module"},
    },
    "kotlin": {
        "class": {"class_declaration", "object_declaration"},
        "function": {"function_declaration"},
        "method": {"function_declaration"},
        "import": {"import_header"},
        "namespace": {"package_header"},
    },
    "swift": {
        "class": {"class_declaration", "protocol_declaration"},
        "function": {"function_declaration", "protocol_function_declaration", "init_declaration"},
        "method": {"function_declaration", "init_declaration"},
        "import": {"import_declaration"},
        "namespace": set(),
    },
    "php": {
        "class": {"class_declaration", "interface_declaration", "trait_declaration"},
        "function": {"function_definition", "method_declaration"},
        "method": {"method_declaration"},
        "import": {"namespace_use_declaration"},
        "namespace": {"namespace_definition"},
    },
    "scala": {
        "class": {"class_definition", "object_definition", "trait_definition"},
        "function": {"function_definition", "function_declaration"},
        "method": {"function_definition", "function_declaration"},
        "import": {"import_declaration"},
        "namespace": {"package_clause"},
    },
    "lua": {
        "class": set(),
        "function": {"function_declaration", "function_definition"},
        "method": {"function_declaration"},
        "import": set(),
        "namespace": set(),
    },
    "dart": {
        "class": {"class_definition", "mixin_declaration"},
        "function": {"function_signature", "method_signature"},
        "method": {"method_signature"},
        "import": {"import_or_export"},
        "namespace": set(),
    },
    "elixir": {
        "class": {"call"},  # defmodule shows up as call
        "function": {"call"},  # def shows up as call
        "method": set(),
        "import": set(),
        "namespace": set(),
    },
    "haskell": {
        "class": {"class", "data_type"},
        "function": {"function", "signature"},
        "method": set(),
        "import": {"import"},
        "namespace": {"module"},
    },
    "julia": {
        "class": {"struct_definition", "abstract_definition"},
        "function": {"function_definition", "short_function_definition"},
        "method": set(),
        "import": {"import_statement", "using_statement"},
        "namespace": {"module_definition"},
    },
    "zig": {
        "class": set(),
        "function": {"FnProto", "function_declaration"},
        "method": set(),
        "import": set(),
        "namespace": set(),
    },
    "solidity": {
        "class": {"contract_declaration", "interface_declaration", "library_declaration"},
        "function": {"function_definition", "modifier_definition"},
        "method": {"function_definition"},
        "import": {"import_directive"},
        "namespace": set(),
    },
    "clojure": {
        "class": set(),
        "function": {"list_lit"},  # defn shows up as list_lit
        "method": set(),
        "import": set(),
        "namespace": set(),
    },
    "bash": {
        "class": set(),
        "function": {"function_definition"},
        "method": set(),
        "import": set(),
        "namespace": set(),
    },
    "powershell": {
        "class": {"class_statement"},
        "function": {"function_statement"},
        "method": set(),
        "import": set(),
        "namespace": set(),
    },
    "r": {
        "class": set(),
        "function": {"function_definition"},
        "method": set(),
        "import": {"call"},
        "namespace": set(),
    },
    "erlang": {
        "class": set(),
        "function": {"fun_decl"},
        "method": set(),
        "import": set(),
        "namespace": set(),
    },
    "ocaml": {
        "class": {"class_definition", "module_definition"},
        "function": {"let_binding"},
        "method": set(),
        "import": {"open_module"},
        "namespace": set(),
    },
}


def _extract_generic(
    tree: tree_sitter.Tree,
    source: bytes,
    file_path: str,
    file_name: str,
    language: str,
) -> FileAST:
    """Generic AST extractor driven by NODE_TYPE_MAP.

    Works for any Tier 2 language: walks the tree, classifies each node by
    looking up its ``node.type`` in the language's NODE_TYPE_MAP entry, and
    emits a CodeSymbol for matches.

    No grammar-specific assumptions — falls back to ``child_by_field_name("name")``
    or the first ``identifier`` / ``simple_identifier`` / ``type_identifier`` child
    to pick up a name. Symbols without a discoverable name are skipped.
    """
    result = FileAST(
        file_path=file_path,
        file_name=file_name,
        language=language,
        line_count=source.count(b"\n") + 1,
    )

    type_map = NODE_TYPE_MAP.get(language, {})
    class_types = type_map.get("class", set())
    function_types = type_map.get("function", set())
    import_types = type_map.get("import", set())
    namespace_types = type_map.get("namespace", set())

    if not (class_types or function_types or import_types):
        # No mapping for this language — return empty FileAST (Tier 3 behaviour)
        return result

    _walk_generic_node(
        tree.root_node,
        source,
        file_path,
        file_name,
        result,
        language,
        class_types,
        function_types,
        import_types,
        namespace_types,
        parent=None,
        depth=0,
    )

    # Mark exports (anything not starting with `_` is public surface in most langs)
    for sym in result.symbols:
        if sym.kind in ("class", "function") and not sym.name.startswith("_"):
            sym.is_exported = True
            result.exports.append(sym.name)

    return result


def _walk_generic_node(
    node: tree_sitter.Node,
    source: bytes,
    file_path: str,
    file_name: str,
    result: FileAST,
    language: str,
    class_types: set,
    function_types: set,
    import_types: set,
    namespace_types: set,
    parent: Optional[str],
    depth: int,
) -> None:
    """Recursively walk the tree, emitting symbols based on NODE_TYPE_MAP."""
    if depth > 20:  # Guard against pathological deep trees
        return
    if len(result.symbols) >= MAX_SYMBOLS_PER_FILE:
        return

    node_type = node.type

    # ── Imports ──────────────────────────────────────────────────────────────
    if node_type in import_types:
        text = _node_text(node, source).strip()
        # Ruby imports are a `call` with identifier 'require' — filter
        if language == "ruby":
            if not (text.startswith("require") or text.startswith("load ") or text.startswith("autoload")):
                # Recurse into call children anyway in case it contains nested defs
                for child in node.children:
                    _walk_generic_node(child, source, file_path, file_name, result,
                                       language, class_types, function_types,
                                       import_types, namespace_types, parent, depth + 1)
                return
        if language == "r":
            if not text.startswith(("library", "require", "source")):
                return
        result.imports.append(text[:200])
        return  # imports don't contain nested defs

    # ── Class / namespace declarations ───────────────────────────────────────
    if node_type in class_types or node_type in namespace_types:
        kind = "class" if node_type in class_types else "namespace"
        name = _find_symbol_name(node, source, language)
        if name:
            cls_sym = CodeSymbol(
                name=name,
                kind=kind,
                file_path=file_path,
                file_name=file_name,
                line_start=node.start_point.row + 1,
                line_end=node.end_point.row + 1,
                parent=parent,
                signature=f"{kind} {name}",
                is_exported=True,
                language=language,
            )
            result.symbols.append(cls_sym)
            # Recurse into the body with the new parent
            for child in node.children:
                _walk_generic_node(child, source, file_path, file_name, result,
                                   language, class_types, function_types,
                                   import_types, namespace_types, parent=name,
                                   depth=depth + 1)
            return

    # ── Function / method declarations ───────────────────────────────────────
    if node_type in function_types:
        name = _find_symbol_name(node, source, language)
        if name:
            params_text = _find_params_text(node, source)
            kind = "method" if parent else "function"
            sig = f"{name}{params_text}" if params_text else name
            calls = _extract_calls(node, source, enclosing_class=parent)
            sym = CodeSymbol(
                name=name,
                kind=kind,
                file_path=file_path,
                file_name=file_name,
                line_start=node.start_point.row + 1,
                line_end=node.end_point.row + 1,
                parent=parent,
                signature=sig,
                calls=calls[:20],
                is_exported=True,
                language=language,
            )
            result.symbols.append(sym)
        # Don't recurse into function bodies for symbol extraction
        return

    # ── Generic recursion ────────────────────────────────────────────────────
    for child in node.children:
        _walk_generic_node(child, source, file_path, file_name, result,
                           language, class_types, function_types,
                           import_types, namespace_types, parent, depth + 1)


_NAME_FIELDS = ("name",)
_NAME_NODE_TYPES = (
    "identifier", "type_identifier", "simple_identifier",
    "constant", "name", "field_identifier", "scoped_identifier",
)


def _find_symbol_name(node: tree_sitter.Node, source: bytes, language: str) -> Optional[str]:
    """Best-effort name extraction across languages."""
    # First try the standard `name` field
    for field in _NAME_FIELDS:
        name_node = node.child_by_field_name(field)
        if name_node:
            text = _node_text(name_node, source).strip()
            if text:
                return text.split("(")[0].split("<")[0].split(":")[0].strip()

    # Special-case Ruby: `module Foo` / `class Bar` → second child is the name
    if language == "ruby":
        for child in node.children:
            if child.type == "constant":
                return _node_text(child, source).strip()

    # Special-case PHP `namespace App\Service` → namespace_name child
    if language == "php":
        for child in node.children:
            if child.type in ("name", "namespace_name"):
                return _node_text(child, source).strip()

    # Special-case Elixir / Clojure: function name is in argument_list of call
    if language in ("elixir", "clojure"):
        for child in node.children:
            if child.type in ("arguments", "argument_list"):
                for arg in child.children:
                    if arg.type in _NAME_NODE_TYPES:
                        return _node_text(arg, source).strip()

    # Fallback: first identifier-like child
    for child in node.children:
        if child.type in _NAME_NODE_TYPES:
            text = _node_text(child, source).strip()
            if text and text not in {"class", "def", "fun", "func", "function",
                                     "module", "namespace", "let", "static",
                                     "public", "private", "protected"}:
                return text.split("(")[0].split("<")[0].split(":")[0].strip()

    # Deep fallback: walk one level into wrapper children (function_declarator,
    # init_declarator, etc.) which hold the identifier for C/C++/Rust-like grammars.
    for child in node.children:
        if child.type in ("function_declarator", "init_declarator",
                          "pointer_declarator", "reference_declarator",
                          "qualified_identifier"):
            for grand in child.children:
                if grand.type in _NAME_NODE_TYPES:
                    text = _node_text(grand, source).strip()
                    if text:
                        return text.split("(")[0].split("<")[0].split(":")[0].strip()

    return None


def _find_params_text(node: tree_sitter.Node, source: bytes) -> str:
    """Best-effort parameter extraction across languages."""
    # Standard field name first
    for field in ("parameters", "formal_parameters", "function_value_parameters",
                  "parameter_list"):
        params_node = node.child_by_field_name(field)
        if params_node:
            return _node_text(params_node, source).split("\n")[0]

    # Fallback: first paren-delimited child or named children of those types
    for child in node.children:
        if child.type in ("parameters", "parameter_list", "formal_parameters",
                          "function_value_parameters", "class_parameters",
                          "argument_list"):
            return _node_text(child, source).split("\n")[0]

    return "()"


# ══════════════════════════════════════════════════════════════════════════════
# LANGUAGE DISPATCH
# ══════════════════════════════════════════════════════════════════════════════

# Tier 1 extractors (hand-written, deep)
_EXTRACTORS = {
    "python": _extract_python,
    "javascript": _extract_javascript,
    "typescript": _extract_javascript,  # Same extractor handles both
    "c_sharp": _extract_csharp,
    "java": _extract_java,
    "go": _extract_go,
    "rust": _extract_rust,
}


def _get_extractor(language: str):
    """Return the extractor function for a language (Tier 1 or generic Tier 2)."""
    if language in _EXTRACTORS:
        return _EXTRACTORS[language]
    if language in NODE_TYPE_MAP:
        # Bind language into a closure
        def _generic_with_lang(tree, source, file_path, file_name, _lang=language):
            return _extract_generic(tree, source, file_path, file_name, _lang)
        return _generic_with_lang
    return None


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ══════════════════════════════════════════════════════════════════════════════

def parse_file(file_path: str) -> Optional[FileAST]:
    """
    Parse a single file and extract its AST symbols.

    Returns None if:
      - Language is not supported
      - File is too large
      - Parsing fails
    """
    path = Path(file_path)

    # Skip oversized files
    try:
        size = path.stat().st_size
        if size > MAX_FILE_SIZE:
            logger.debug(f"Skipping oversized file ({size} bytes): {file_path}")
            return None
    except OSError:
        return None

    # Determine language
    language = get_language_for_file(file_path)
    if not language:
        return None

    # Get parser
    parser = get_parser(language)
    if not parser:
        return None

    # Read source
    try:
        source = path.read_bytes()
    except (OSError, PermissionError) as e:
        logger.warning(f"Cannot read {file_path}: {e}")
        return None

    # Parse
    try:
        tree = parser.parse(source)
    except Exception as e:
        logger.error(f"Tree-sitter parse error for {file_path}: {e}")
        return None

    # Extract with language-specific handler (Tier 1) or generic handler (Tier 2)
    extractor = _get_extractor(language)
    if not extractor:
        return None

    try:
        file_ast = extractor(tree, source, file_path, path.name)
    except Exception as e:
        logger.error(f"Symbol extraction failed for {file_path}: {e}")
        return None

    # Cap symbols to prevent memory issues
    if len(file_ast.symbols) > MAX_SYMBOLS_PER_FILE:
        file_ast.symbols = file_ast.symbols[:MAX_SYMBOLS_PER_FILE]
        file_ast.parse_errors.append(
            f"Truncated to {MAX_SYMBOLS_PER_FILE} symbols (file has more)"
        )

    return file_ast


def parse_workspace(
    workspace_path: str,
    exclude_patterns: Optional[Set[str]] = None,
) -> WorkspaceAST:
    """
    Parse all supported files in a workspace directory.

    Uses parallel parsing for speed. Skips:
      - Hidden directories (., __pycache__, node_modules, .git, etc.)
      - Files larger than MAX_FILE_SIZE
      - Unsupported file types

    Returns a WorkspaceAST containing all parsed files.
    """
    if exclude_patterns is None:
        exclude_patterns = {
            "__pycache__", "node_modules", ".git", ".venv", "venv",
            ".tox", ".mypy_cache", ".pytest_cache", "dist", "build",
            ".egg-info", "site-packages", ".next", "coverage",
        }

    workspace = WorkspaceAST()
    files_to_parse: List[str] = []

    # Collect parseable files
    root = Path(workspace_path)
    for dirpath, dirnames, filenames in os.walk(root):
        # Filter out excluded directories (in-place to prevent descent)
        dirnames[:] = [
            d for d in dirnames
            if d not in exclude_patterns and not d.startswith(".")
        ]

        for filename in filenames:
            file_path = os.path.join(dirpath, filename)
            if is_supported(file_path):
                files_to_parse.append(file_path)

    logger.info(f"AST Engine: Found {len(files_to_parse)} parseable files in {workspace_path}")

    # Parse in parallel
    with ThreadPoolExecutor(max_workers=MAX_FILES_PARALLEL) as executor:
        futures = {
            executor.submit(parse_file, fp): fp
            for fp in files_to_parse
        }

        for future in as_completed(futures):
            file_path = futures[future]
            try:
                file_ast = future.result()
                if file_ast:
                    workspace.update_file(file_ast)
            except Exception as e:
                logger.error(f"Failed to parse {file_path}: {e}")

    logger.info(
        f"AST Engine: Parsed {workspace.total_files} files, "
        f"extracted {workspace.total_symbols} symbols"
    )

    return workspace


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON ACCESS
# ══════════════════════════════════════════════════════════════════════════════

_workspace_ast: Optional[WorkspaceAST] = None
_workspace_ast_lock = threading.Lock()


def get_workspace_ast(workspace_path: Optional[str] = None) -> WorkspaceAST:
    """
    Get or create the workspace AST singleton.

    Thread-safe. First call with a workspace_path triggers a full parse.
    Subsequent calls return the cached result.
    """
    global _workspace_ast

    with _workspace_ast_lock:
        if _workspace_ast is None:
            if workspace_path:
                _workspace_ast = parse_workspace(workspace_path)
            else:
                _workspace_ast = WorkspaceAST()
        return _workspace_ast


def refresh_file(file_path: str) -> Optional[FileAST]:
    """
    Re-parse a single file and update the workspace AST.

    Used by the file watcher for incremental updates.
    """
    global _workspace_ast

    file_ast = parse_file(file_path)
    if _workspace_ast:
        if file_ast:
            _workspace_ast.update_file(file_ast)
        else:
            # File might have been deleted or become unparseable
            _workspace_ast.remove_file(file_path)
    return file_ast


def reset_workspace_ast() -> None:
    """Clear the cached workspace AST (for testing or full rescan)."""
    global _workspace_ast
    with _workspace_ast_lock:
        _workspace_ast = None
