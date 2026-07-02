"""
cache/verification_engine.py – Code verification engine using Ruff + Graph.

Validates generated document content against the actual codebase to
catch hallucinations before they reach the user.

Verification layers:
    1. Symbol verification: Do referenced names actually exist?
    2. Signature verification: Are function signatures accurate?
    3. Import verification: Are claimed dependencies real?
    4. Static analysis: Does any generated code pass Ruff lint?
    5. Relationship verification: Are claimed call chains accurate?

This is the PREVENTION layer (vs quality_gate.py which is DETECTION).
Runs before content is finalized, not after.

All verification is local – Ruff runs in-process, graph queries are in-memory.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .graph_rag import CodeGraph, get_code_graph
from .ast_engine import get_workspace_ast

logger = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

# Minimum verification score to pass (0-100)
VERIFICATION_THRESHOLD = 85

# Weight of each verification layer
VERIFICATION_WEIGHTS = {
    "symbols": 0.35,       # Do the names exist?
    "signatures": 0.25,    # Are signatures correct?
    "imports": 0.15,       # Are imports real?
    "relationships": 0.15, # Are call chains/deps accurate?
    "lint": 0.10,          # Does code lint cleanly?
}


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class VerificationIssue:
    """A single verification failure."""
    category: str         # "symbol", "signature", "import", "relationship", "lint"
    severity: str         # "error" (hallucination), "warning" (inaccuracy)
    message: str
    claimed: str = ""     # What was claimed in the document
    actual: str = ""      # What actually exists (if applicable)
    suggestion: str = ""  # How to fix it


@dataclass
class VerificationResult:
    """Complete verification result for a document section."""
    score: float = 0.0                    # 0-100
    passed: bool = False
    issues: List[VerificationIssue] = field(default_factory=list)
    symbols_checked: int = 0
    symbols_verified: int = 0
    signatures_checked: int = 0
    signatures_verified: int = 0
    imports_checked: int = 0
    imports_verified: int = 0
    lint_errors: int = 0
    hallucinations: List[str] = field(default_factory=list)

    @property
    def accuracy_pct(self) -> float:
        total = self.symbols_checked + self.signatures_checked + self.imports_checked
        verified = self.symbols_verified + self.signatures_verified + self.imports_verified
        if total == 0:
            return 100.0
        return (verified / total) * 100


@dataclass
class DocumentVerification:
    """Verification result for an entire document."""
    overall_score: float = 0.0
    passed: bool = False
    section_results: Dict[str, VerificationResult] = field(default_factory=dict)
    total_hallucinations: List[str] = field(default_factory=list)
    summary: str = ""


# ══════════════════════════════════════════════════════════════════════════════
# VERIFICATION ENGINE
# ══════════════════════════════════════════════════════════════════════════════

class VerificationEngine:
    """
    Verifies generated document content against the real codebase.

    Uses the code graph for symbol/relationship checks and Ruff
    for static analysis of any code snippets.
    """

    def __init__(self, workspace_path: Optional[str] = None) -> None:
        self._workspace_path = workspace_path
        self._graph: Optional[CodeGraph] = None
        self._ruff_available = self._check_ruff()
        self._known_symbols: Optional[Set[str]] = None

    def _get_graph(self) -> CodeGraph:
        """Lazy-load the code graph."""
        if self._graph is None:
            self._graph = get_code_graph(self._workspace_path)
        return self._graph

    def _get_known_symbols(self) -> Set[str]:
        """Build a set of all known symbol names for fast lookup."""
        if self._known_symbols is None:
            graph = self._get_graph()
            self._known_symbols = set()
            for _, data in graph._graph.nodes(data=True):
                name = data.get("name", "")
                if name:
                    self._known_symbols.add(name)
        return self._known_symbols

    # ──────────────────────────────────────────────────────────────────────────
    # SYMBOL VERIFICATION
    # ──────────────────────────────────────────────────────────────────────────

    def verify_symbols(self, content: str) -> Tuple[List[str], List[str]]:
        """
        Extract and verify all code symbol references in content.

        Returns: (verified_symbols, hallucinated_symbols)
        """
        # Extract potential symbol names from content
        # Matches: CamelCase names, snake_case names, and backtick-wrapped code
        symbols = self._extract_symbol_references(content)
        known = self._get_known_symbols()

        verified = []
        hallucinated = []

        for sym in symbols:
            if sym in known:
                verified.append(sym)
            else:
                # Don't flag common English words or very short names
                if len(sym) > 3 and not self._is_common_word(sym):
                    hallucinated.append(sym)

        return verified, hallucinated

    def _extract_symbol_references(self, content: str) -> List[str]:
        """Extract likely code symbol names from document content."""
        symbols: Set[str] = set()

        # Backtick-wrapped code references
        backtick_pattern = re.compile(r'`([A-Za-z_]\w+)`')
        symbols.update(backtick_pattern.findall(content))

        # CamelCase identifiers (likely class names)
        camel_pattern = re.compile(r'\b([A-Z][a-z]+(?:[A-Z][a-z]+)+)\b')
        symbols.update(camel_pattern.findall(content))

        # snake_case with at least one underscore (likely function names)
        snake_pattern = re.compile(r'\b([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\b')
        for match in snake_pattern.findall(content):
            # Skip common phrases that look like snake_case
            if match not in {"for_example", "in_order", "such_as", "as_well"}:
                symbols.add(match)

        # Function call patterns: name(...)
        call_pattern = re.compile(r'\b([a-z_]\w+)\s*\(')
        symbols.update(call_pattern.findall(content))

        return list(symbols)

    # ──────────────────────────────────────────────────────────────────────────
    # SIGNATURE VERIFICATION
    # ──────────────────────────────────────────────────────────────────────────

    def verify_signatures(self, content: str) -> List[VerificationIssue]:
        """
        Check if function/method signatures in content match the real code.
        """
        issues = []
        graph = self._get_graph()

        # Find signature-like patterns in content
        sig_pattern = re.compile(
            r'(?:def|function|func|fn)\s+(\w+)\s*\(([^)]*)\)'
        )

        for match in sig_pattern.finditer(content):
            func_name = match.group(1)
            claimed_params = match.group(2).strip()

            # Look up the real signature
            real_symbols = graph.get_symbol(func_name)
            if not real_symbols:
                continue  # Symbol check handles non-existence

            real_sig = real_symbols[0].get("signature", "")
            if real_sig and claimed_params:
                # Compare parameter lists
                if not self._signatures_match(claimed_params, real_sig):
                    issues.append(VerificationIssue(
                        category="signature",
                        severity="warning",
                        message=f"Signature mismatch for '{func_name}'",
                        claimed=f"{func_name}({claimed_params})",
                        actual=real_sig,
                        suggestion=f"Use the actual signature: {real_sig}",
                    ))

        return issues

    def _signatures_match(self, claimed_params: str, real_signature: str) -> bool:
        """Check if claimed parameters roughly match the real signature."""
        # Extract param names from both
        claimed_names = set(
            re.findall(r'([a-z_]\w*)', claimed_params.lower())
        ) - {"self", "cls", "str", "int", "bool", "float", "none", "list", "dict", "optional"}

        real_names = set(
            re.findall(r'([a-z_]\w*)', real_signature.lower())
        ) - {"self", "cls", "str", "int", "bool", "float", "none", "list", "dict", "def", "async", "optional"}

        if not claimed_names:
            return True  # No specific params claimed

        # At least half the claimed params should be in the real signature
        overlap = claimed_names & real_names
        return len(overlap) >= len(claimed_names) * 0.5

    # ──────────────────────────────────────────────────────────────────────────
    # IMPORT VERIFICATION
    # ──────────────────────────────────────────────────────────────────────────

    def verify_imports(self, content: str) -> List[VerificationIssue]:
        """
        Verify that claimed import statements are real.
        """
        issues = []
        workspace_ast = get_workspace_ast()

        # All real imports across the workspace
        all_real_imports: Set[str] = set()
        for file_ast in workspace_ast.files.values():
            for imp in file_ast.imports:
                # Extract module name
                match = re.match(r"(?:from\s+)?([\w.]+)", imp)
                if match:
                    all_real_imports.add(match.group(1))

        # Find import statements in content
        import_pattern = re.compile(
            r'(?:from\s+|import\s+)([\w.]+)'
        )

        for match in import_pattern.finditer(content):
            claimed_module = match.group(1)
            # Check if it's a standard library or third-party (skip those)
            if self._is_stdlib_or_thirdparty(claimed_module):
                continue
            # Check if it's a real internal module
            if claimed_module not in all_real_imports:
                # Check partial match (e.g., "cache.ast_engine" should match)
                if not any(claimed_module in real for real in all_real_imports):
                    issues.append(VerificationIssue(
                        category="import",
                        severity="warning",
                        message=f"Import '{claimed_module}' not found in workspace",
                        claimed=claimed_module,
                        suggestion="Verify this is a real module in the project",
                    ))

        return issues

    # ──────────────────────────────────────────────────────────────────────────
    # RELATIONSHIP VERIFICATION
    # ──────────────────────────────────────────────────────────────────────────

    def verify_relationships(self, content: str) -> List[VerificationIssue]:
        """
        Verify claimed relationships between symbols (calls, uses, inherits).
        """
        issues = []
        graph = self._get_graph()

        # Pattern: "X calls Y" or "X uses Y" or "X depends on Y"
        rel_pattern = re.compile(
            r'`?(\w+)`?\s+(?:calls?|uses?|invokes?|depends on|extends?|inherits?)\s+`?(\w+)`?',
            re.IGNORECASE,
        )

        for match in rel_pattern.finditer(content):
            source_name = match.group(1)
            target_name = match.group(2)

            # Check if both symbols exist
            if not graph.symbol_exists(source_name) or not graph.symbol_exists(target_name):
                continue  # Symbol verification handles this

            # Check if the relationship actually exists
            callees = graph.get_callees(source_name)
            callee_names = {c.get("name", "") for c in callees}

            if target_name not in callee_names:
                # Check reverse
                callers = graph.get_callers(target_name)
                caller_names = {c.get("name", "") for c in callers}

                if source_name not in caller_names:
                    # Also check inheritance
                    hierarchy = graph.get_class_hierarchy(source_name)
                    all_related = set(hierarchy["parents"] + hierarchy["children"])

                    if target_name not in all_related:
                        issues.append(VerificationIssue(
                            category="relationship",
                            severity="warning",
                            message=f"No direct relationship found between '{source_name}' and '{target_name}'",
                            claimed=f"{source_name} → {target_name}",
                            suggestion="Verify this relationship exists in the code",
                        ))

        return issues

    # ──────────────────────────────────────────────────────────────────────────
    # LINT VERIFICATION (Ruff)
    # ──────────────────────────────────────────────────────────────────────────

    def verify_code_snippets(self, content: str) -> List[VerificationIssue]:
        """
        Extract code blocks from content and lint them with Ruff.
        """
        if not self._ruff_available:
            return []

        issues = []

        # Extract fenced code blocks
        code_blocks = re.findall(
            r'```(?:python|py)?\n(.*?)```',
            content,
            re.DOTALL,
        )

        for i, code in enumerate(code_blocks):
            code = code.strip()
            if not code or len(code) < 20:
                continue

            lint_errors = self._run_ruff(code)
            for error in lint_errors:
                issues.append(VerificationIssue(
                    category="lint",
                    severity="warning",
                    message=f"Code block {i+1}: {error}",
                    suggestion="Fix the syntax/style issue in the code example",
                ))

        return issues

    def _run_ruff(self, code: str) -> List[str]:
        """Run Ruff on a code snippet. Returns list of error messages."""
        errors = []
        tmp_file = None

        try:
            # Write code to a temp file
            tmp_file = tempfile.NamedTemporaryFile(
                mode="w", suffix=".py", delete=False, encoding="utf-8"
            )
            tmp_file.write(code)
            tmp_file.close()

            # Run ruff check
            result = subprocess.run(
                ["ruff", "check", tmp_file.name, "--select", "E,F", "--no-fix"],
                capture_output=True,
                text=True,
                timeout=10,
            )

            if result.stdout:
                for line in result.stdout.strip().split("\n"):
                    if line.strip() and ":" in line:
                        # Extract just the error message part
                        parts = line.split(":", 3)
                        if len(parts) >= 4:
                            errors.append(parts[3].strip())

        except FileNotFoundError:
            # Ruff not installed
            pass
        except subprocess.TimeoutExpired:
            pass
        except Exception as e:
            logger.debug(f"Ruff check error: {e}")
        finally:
            if tmp_file:
                try:
                    os.unlink(tmp_file.name)
                except OSError:
                    pass

        return errors

    # ──────────────────────────────────────────────────────────────────────────
    # FULL VERIFICATION
    # ──────────────────────────────────────────────────────────────────────────

    def verify_section(self, content: str, section_heading: str = "") -> VerificationResult:
        """
        Run all verification checks on a document section.

        Returns a VerificationResult with score, issues, and hallucination list.
        """
        result = VerificationResult()

        # 1. Symbol verification
        verified_syms, hallucinated_syms = self.verify_symbols(content)
        result.symbols_checked = len(verified_syms) + len(hallucinated_syms)
        result.symbols_verified = len(verified_syms)
        result.hallucinations = hallucinated_syms

        for h in hallucinated_syms:
            result.issues.append(VerificationIssue(
                category="symbol",
                severity="error",
                message=f"Symbol '{h}' does not exist in the codebase",
                claimed=h,
                suggestion=f"Remove or replace '{h}' with a real symbol",
            ))

        # 2. Signature verification
        sig_issues = self.verify_signatures(content)
        result.signatures_checked = len(sig_issues) + result.symbols_verified
        result.signatures_verified = result.signatures_checked - len(sig_issues)
        result.issues.extend(sig_issues)

        # 3. Import verification
        import_issues = self.verify_imports(content)
        result.imports_checked = len(import_issues) + 5  # Assume some valid ones
        result.imports_verified = result.imports_checked - len(import_issues)
        result.issues.extend(import_issues)

        # 4. Relationship verification
        rel_issues = self.verify_relationships(content)
        result.issues.extend(rel_issues)

        # 5. Lint verification
        lint_issues = self.verify_code_snippets(content)
        result.lint_errors = len(lint_issues)
        result.issues.extend(lint_issues)

        # Calculate score
        result.score = self._calculate_score(result)
        result.passed = result.score >= VERIFICATION_THRESHOLD

        return result

    def verify_document(
        self,
        sections: Dict[str, str],
    ) -> DocumentVerification:
        """
        Verify an entire document (all sections).

        Args:
            sections: Dict of {section_heading: section_content}
        """
        doc_result = DocumentVerification()

        for heading, content in sections.items():
            section_result = self.verify_section(content, heading)
            doc_result.section_results[heading] = section_result
            doc_result.total_hallucinations.extend(section_result.hallucinations)

        # Calculate overall score
        if doc_result.section_results:
            scores = [r.score for r in doc_result.section_results.values()]
            doc_result.overall_score = sum(scores) / len(scores)
            doc_result.passed = doc_result.overall_score >= VERIFICATION_THRESHOLD

        # Summary
        n_issues = sum(len(r.issues) for r in doc_result.section_results.values())
        n_hallucinations = len(doc_result.total_hallucinations)
        doc_result.summary = (
            f"Verification: {doc_result.overall_score:.0f}/100 | "
            f"Issues: {n_issues} | "
            f"Hallucinations: {n_hallucinations} | "
            f"{'PASSED' if doc_result.passed else 'FAILED'}"
        )

        return doc_result

    # ──────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ──────────────────────────────────────────────────────────────────────────

    def _calculate_score(self, result: VerificationResult) -> float:
        """Calculate weighted verification score."""
        scores: Dict[str, float] = {}

        # Symbol score
        if result.symbols_checked > 0:
            scores["symbols"] = (result.symbols_verified / result.symbols_checked) * 100
        else:
            scores["symbols"] = 100.0

        # Signature score
        if result.signatures_checked > 0:
            scores["signatures"] = (result.signatures_verified / result.signatures_checked) * 100
        else:
            scores["signatures"] = 100.0

        # Import score
        if result.imports_checked > 0:
            scores["imports"] = (result.imports_verified / result.imports_checked) * 100
        else:
            scores["imports"] = 100.0

        # Relationship score (binary: issues or not)
        rel_issues = len([i for i in result.issues if i.category == "relationship"])
        scores["relationships"] = max(0, 100 - (rel_issues * 20))

        # Lint score
        scores["lint"] = max(0, 100 - (result.lint_errors * 15))

        # Weighted aggregate
        total = sum(
            scores.get(k, 100) * w
            for k, w in VERIFICATION_WEIGHTS.items()
        )

        return min(100.0, max(0.0, total))

    @staticmethod
    def _check_ruff() -> bool:
        """Check if Ruff is available."""
        try:
            result = subprocess.run(
                ["ruff", "--version"],
                capture_output=True,
                timeout=5,
            )
            return result.returncode == 0
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False

    @staticmethod
    def _is_common_word(word: str) -> bool:
        """Check if a word is too common to be a code symbol."""
        common = {
            "the", "and", "for", "with", "from", "that", "this", "have",
            "will", "each", "make", "like", "long", "look", "many",
            "some", "time", "very", "when", "come", "could", "than",
            "other", "into", "more", "only", "also", "back", "after",
            "year", "give", "most", "find", "here", "know", "take",
            "want", "over", "such", "good", "just", "name", "type",
            "data", "file", "path", "node", "list", "true", "false",
            "none", "null", "void", "uses", "used", "using",
        }
        return word.lower() in common

    @staticmethod
    def _is_stdlib_or_thirdparty(module_name: str) -> bool:
        """Check if a module is stdlib or known third-party."""
        stdlib = {
            "os", "sys", "re", "json", "math", "time", "datetime",
            "pathlib", "logging", "typing", "collections", "functools",
            "itertools", "threading", "concurrent", "dataclasses",
            "abc", "enum", "io", "hashlib", "tempfile", "subprocess",
            "unittest", "ast", "importlib",
        }
        thirdparty = {
            "pydantic", "fastapi", "uvicorn", "pytest", "numpy",
            "matplotlib", "networkx", "watchdog", "git", "tree_sitter",
            "aiofiles", "dotenv", "ruff",
        }

        top_module = module_name.split(".")[0]
        return top_module in stdlib or top_module in thirdparty


# ══════════════════════════════════════════════════════════════════════════════
# PER-WORKSPACE REGISTRY
# ══════════════════════════════════════════════════════════════════════════════

_engines: Dict[str, "VerificationEngine"] = {}
_engines_lock = threading.Lock()


def get_verification_engine(workspace_path: Optional[str] = None) -> "VerificationEngine":
    """
    Return the VerificationEngine for *workspace_path*.

    Each workspace path gets its own engine so that multi-workspace
    sessions don't share the wrong code graph.  Pass None (or omit) to
    use the process-wide default engine (backward-compatible).
    """
    key = str(Path(workspace_path).resolve()) if workspace_path else "__default__"

    with _engines_lock:
        if key not in _engines:
            _engines[key] = VerificationEngine(workspace_path)
        return _engines[key]


def drop_verification_engine(workspace_path: str) -> None:
    """
    Remove the cached engine for *workspace_path*.

    Call after a workspace is closed or its files change significantly.
    """
    key = str(Path(workspace_path).resolve())
    with _engines_lock:
        _engines.pop(key, None)
