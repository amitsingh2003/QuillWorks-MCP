"""
cache/interactive_retrieval.py – Interactive Content Retrieval Loop.

Replaces the old single-shot "compress → dump" approach with an iterative,
query-driven content gathering strategy that produces high-specificity,
high-relevance content for document generation.

Architecture:
    ┌───────────────────────────────────────────────────────────────────┐
    │                 InteractiveContentBuilder                          │
    │                                                                    │
    │   For each document section:                                       │
    │     1. Generate focused queries from section heading + context     │
    │     2. Execute hybrid search (vector + BM25 + graph)              │
    │     3. Drill into top symbols (get_implementation)                 │
    │     4. Follow relationships (callers/callees) for depth            │
    │     5. Assemble high-specificity content with literal references   │
    │     6. Score and validate before passing to document builder       │
    │                                                                    │
    │   Budget: Each section gets a token allocation proportional to     │
    │   its importance. No global compression — each query is precise.   │
    └───────────────────────────────────────────────────────────────────┘

Key difference from old pipeline:
    OLD: workspace (20MB) → compress (24KB) → single RAG query → generate
    NEW: workspace → index once → N targeted queries per section → rich content

This produces content that naturally passes the quality gate because:
    - Specificity: Literal file names and symbol names from graph
    - Relevance: Multi-hop retrieval ensures topical accuracy
    - Depth: Source code + docstrings + relationships provide detail
    - Coherence: Structured assembly avoids truncation artifacts
    - Uniqueness: Section-specific queries prevent cross-section overlap
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


def _rel_path(abs_path: str) -> str:
    """Strip absolute Windows paths to just the relative file path."""
    if not abs_path:
        return abs_path
    # Strip C:\Users\...\ProjectDir\ prefix → just the filename or relative path
    cleaned = re.sub(r'[A-Z]:\\(?:Users\\[^\\]+\\[^\\]+\\)*(?:[^\\]+\\)*', '', abs_path)
    return cleaned or abs_path


from cache.hybrid_search import (
    HybridSearchEngine,
    SearchResult,
    get_hybrid_engine,
)
from cache.smart_content import ProjectProfile, detect_project_profile

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

# Per-section token budgets (chars ≈ tokens * 4)
SECTION_TOKEN_BUDGETS = {
    "overview": 3000,
    "architecture": 4000,
    "api_surface": 3500,
    "data_models": 3000,
    "testing": 2500,
    "configuration": 2000,
    "security": 2500,
    "deployment": 2000,
    "dependencies": 2000,
    "error_handling": 2000,
}

DEFAULT_SECTION_BUDGET = 2500  # tokens for unrecognized sections

# Queries per section (more = higher coverage, slower)
QUERIES_PER_SECTION = 3

# Drill-down budget (how many symbols to expand per section)
try:
    from config import settings as _ir_cfg
    MAX_DRILLDOWNS_PER_SECTION = getattr(_ir_cfg, "hybrid_max_drilldowns", 5)
except Exception:
    MAX_DRILLDOWNS_PER_SECTION = 5


# ══════════════════════════════════════════════════════════════════════════════
# SECTION-SPECIFIC QUERY STRATEGIES
# ══════════════════════════════════════════════════════════════════════════════

# Maps section categories to focused, high-precision queries
SECTION_QUERY_STRATEGIES: Dict[str, List[str]] = {
    "overview": [
        "{project_name} purpose main functionality what it does",
        "README introduction getting started description",
        "entry point main application bootstrap",
    ],
    "architecture": [
        "architecture module structure layers components",
        "class hierarchy design pattern factory registry",
        "import dependency graph module relationship",
    ],
    "api_surface": [
        "API endpoint route handler controller",
        "public function interface exported method",
        "tool definition schema parameter",
    ],
    "data_models": [
        "model schema class fields properties type",
        "database entity table relationship",
        "dataclass pydantic BaseModel validation",
    ],
    "testing": [
        "test case unit integration fixture",
        "test coverage assertion mock",
        "conftest setup teardown",
    ],
    "configuration": [
        "configuration settings environment variable",
        "setup installation requirements dependency",
        "config file yaml toml json settings",
    ],
    "security": [
        "authentication authorization token permission",
        "validation sanitize input boundary security",
        "middleware guard interceptor",
    ],
    "deployment": [
        "deployment docker container kubernetes",
        "CI CD pipeline build deploy",
        "infrastructure environment production",
    ],
    "dependencies": [
        "dependency requirement package library",
        "import external third-party module",
        "version compatibility integration",
    ],
    "error_handling": [
        "error exception handling try catch",
        "logging warning recovery retry",
        "fallback graceful degradation",
    ],
}


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SectionContent:
    """Rich, structured content for a single document section."""
    heading: str
    category: str
    content: str                       # Final assembled content text
    file_references: List[str] = field(default_factory=list)
    symbol_references: List[str] = field(default_factory=list)
    code_snippets: List[Dict] = field(default_factory=list)
    source_results: List[SearchResult] = field(default_factory=list)
    token_count: int = 0
    specificity_score: float = 0.0     # Pre-computed specificity metric


@dataclass
class RetrievalPlan:
    """A plan for what content to gather for a document."""
    sections: List[Dict[str, str]]     # [{heading, category, query_hint}]
    project_profile: ProjectProfile
    total_budget_tokens: int = 25000
    workspace_path: str = ""


# ══════════════════════════════════════════════════════════════════════════════
# INTERACTIVE CONTENT BUILDER
# ══════════════════════════════════════════════════════════════════════════════

class InteractiveContentBuilder:
    """
    Builds high-quality document content through interactive search queries.
    
    Instead of compressing the workspace and hoping the LLM can write
    specific content from a thin slice, this builder:
    
    1. Plans what queries to run per section
    2. Executes hybrid search for each section independently
    3. Drills into relevant symbols for source-level detail
    4. Assembles content with literal file/symbol references
    5. Pre-validates specificity before returning
    
    The result naturally passes quality gates because it contains:
    - Actual file names (not abstractions like "the API module")
    - Real function signatures (from AST graph)
    - Accurate relationships (from call graph)
    - Verified symbol names (from parsed code)
    """

    def __init__(self, workspace_path: str) -> None:
        self._workspace_path = workspace_path
        self._engine: Optional[HybridSearchEngine] = None
        self._profile: Optional[ProjectProfile] = None

    def _ensure_engine(self) -> HybridSearchEngine:
        """Get or create the hybrid search engine."""
        if self._engine is None:
            self._engine = get_hybrid_engine(self._workspace_path)
        return self._engine

    def build_content(
        self,
        plan: RetrievalPlan,
        *,
        workspace_data: Optional[Dict] = None,
    ) -> List[SectionContent]:
        """
        Execute the full interactive retrieval loop for all sections.
        
        Args:
            plan: What sections to build and their configurations
            workspace_data: Optional raw workspace data for profile detection
            
        Returns:
            List of SectionContent, one per planned section
        """
        engine = self._ensure_engine()
        
        if not engine.is_indexed:
            logger.warning("Hybrid engine not indexed — falling back to empty content")
            return [SectionContent(heading=s["heading"], category=s["category"], content="")
                    for s in plan.sections]

        self._profile = plan.project_profile
        project_name = self._profile.primary_purpose or Path(self._workspace_path).name
        
        # Build content for each section independently
        results: List[SectionContent] = []
        used_symbols: Set[str] = set()  # Track cross-section to avoid overlap
        
        for section_spec in plan.sections:
            heading = section_spec["heading"]
            category = section_spec.get("category", self._infer_category(heading))
            budget = SECTION_TOKEN_BUDGETS.get(category, DEFAULT_SECTION_BUDGET)
            
            section_content = self._build_section(
                heading=heading,
                category=category,
                budget_tokens=budget,
                project_name=project_name,
                used_symbols=used_symbols,
                engine=engine,
            )
            
            # Track used symbols for uniqueness
            used_symbols.update(section_content.symbol_references)
            results.append(section_content)
        
        return results

    def _build_section(
        self,
        *,
        heading: str,
        category: str,
        budget_tokens: int,
        project_name: str,
        used_symbols: Set[str],
        engine: HybridSearchEngine,
    ) -> SectionContent:
        """
        Build content for a single section through targeted queries.
        
        Strategy:
            1. Generate section-specific queries
            2. Run hybrid search for each query
            3. Drill into top results for source detail
            4. Assemble structured content with references
        """
        # Step 1: Generate queries for this section
        queries = self._generate_section_queries(heading, category, project_name)
        
        # Step 2: Execute hybrid search
        all_results: List[SearchResult] = []
        for query in queries:
            results = engine.search(query, top_k=10)
            all_results.extend(results)
        
        # Deduplicate by file+symbol
        seen_keys: Set[str] = set()
        unique_results: List[SearchResult] = []
        for r in sorted(all_results, key=lambda x: x.score, reverse=True):
            key = f"{r.file_path}:{r.symbol_name or r.line_start}"
            if key not in seen_keys:
                seen_keys.add(key)
                unique_results.append(r)
        
        # Step 3: Drill into top symbols for depth + call-graph traversal
        drilldowns: List[Dict] = []
        drilled_count = 0
        
        for r in unique_results:
            if drilled_count >= MAX_DRILLDOWNS_PER_SECTION:
                break
            if r.symbol_name and r.symbol_name not in used_symbols:
                impl = engine.get_implementation(r.symbol_name)
                if impl and impl.source_code:
                    drilldowns.append({
                        "symbol": impl.symbol_name,
                        "kind": impl.kind,
                        "file": impl.file_path,
                        "signature": impl.signature,
                        "docstring": impl.docstring,
                        "code": impl.source_code[:1500],  # Budget-aware truncation
                        "callers": [c.get("name", "") for c in impl.callers[:5]],
                        "callees": [c.get("name", "") for c in impl.callees[:5]],
                        "caller_files": [c.get("file_path", "") for c in impl.callers[:5]],
                        "callee_files": [c.get("file_path", "") for c in impl.callees[:5]],
                    })
                    drilled_count += 1

        # Step 3b: Follow call-graph edges for architecture sections
        if category in ("architecture", "api_surface", "overview") and drilldowns:
            call_graph_extras: List[SearchResult] = []
            for d in drilldowns[:3]:
                # Pull in caller context for relationship mapping
                for caller_name in d.get("callers", [])[:2]:
                    if caller_name and caller_name not in used_symbols:
                        caller_impl = engine.get_implementation(caller_name)
                        if caller_impl and caller_impl.signature:
                            call_graph_extras.append(SearchResult(
                                file_path=caller_impl.file_path,
                                file_name=Path(caller_impl.file_path).name,
                                symbol_name=caller_impl.symbol_name,
                                symbol_kind=caller_impl.kind,
                                text=caller_impl.signature,
                                score=0.5,
                                sources=["call_graph"],
                                signature=caller_impl.signature,
                            ))
            unique_results.extend(call_graph_extras)
        
        # Step 4: Assemble content
        content = self._assemble_section_content(
            heading=heading,
            category=category,
            results=unique_results[:15],
            drilldowns=drilldowns,
            budget_chars=budget_tokens * 4,
        )
        
        # Compute specificity metrics
        file_refs = list({r.file_name for r in unique_results if r.file_name})
        symbol_refs = list({r.symbol_name for r in unique_results if r.symbol_name})
        code_snippets = [{"symbol": d["symbol"], "code": d["code"][:500]} for d in drilldowns]
        
        return SectionContent(
            heading=heading,
            category=category,
            content=content,
            file_references=file_refs,
            symbol_references=symbol_refs,
            code_snippets=code_snippets,
            source_results=unique_results[:10],
            token_count=len(content) // 4,
            specificity_score=self._compute_specificity(content, file_refs, symbol_refs),
        )

    def _generate_section_queries(
        self, heading: str, category: str, project_name: str
    ) -> List[str]:
        """Generate focused queries for a section."""
        strategies = SECTION_QUERY_STRATEGIES.get(category, [])
        
        queries = []
        for template in strategies[:QUERIES_PER_SECTION]:
            query = template.replace("{project_name}", project_name)
            queries.append(query)
        
        # Always add the heading itself as a query (often the most relevant)
        queries.append(heading)
        
        # Add project-specific context if available
        if self._profile and self._profile.frameworks:
            fw = self._profile.frameworks[0]
            queries.append(f"{heading} {fw}")
        
        return queries[:QUERIES_PER_SECTION + 1]

    def _assemble_section_content(
        self,
        *,
        heading: str,
        category: str,
        results: List[SearchResult],
        drilldowns: List[Dict],
        budget_chars: int,
    ) -> str:
        """
        Assemble structured content from search results and drilldowns.
        
        Produces content with high specificity: literal file names,
        real function signatures, accurate descriptions.
        """
        parts: List[str] = []
        chars_used = 0
        
        # Group results by file for organized presentation
        by_file: Dict[str, List[SearchResult]] = defaultdict(list)
        for r in results:
            if r.file_name:
                by_file[r.file_name].append(r)
        
        # Assembly strategy depends on category
        if category == "overview":
            parts.append(self._assemble_overview(results, drilldowns))
        elif category == "architecture":
            parts.append(self._assemble_architecture(results, drilldowns, by_file))
        elif category == "api_surface":
            parts.append(self._assemble_api_surface(results, drilldowns))
        elif category == "data_models":
            parts.append(self._assemble_data_models(results, drilldowns))
        elif category == "testing":
            parts.append(self._assemble_testing(results, drilldowns))
        else:
            parts.append(self._assemble_generic(heading, results, drilldowns, by_file))
        
        content = "\n\n".join(p for p in parts if p)
        
        # Budget enforcement (truncate at sentence boundary)
        if len(content) > budget_chars:
            content = self._truncate_at_boundary(content, budget_chars)
        
        return content

    def _assemble_overview(self, results: List[SearchResult], drilldowns: List[Dict]) -> str:
        """Assemble overview content with project purpose and key components."""
        lines = []
        
        # Find README-like content — strip HTML and take first meaningful paragraph
        for r in results:
            if r.file_name and "readme" in r.file_name.lower():
                readme_text = r.text.strip()
                # Remove BOM first (it can interfere with regex)
                readme_text = readme_text.replace('\ufeff', '')
                # Strip all HTML tags
                readme_text = re.sub(r'<[^>]+>', ' ', readme_text)
                # Remove markdown separators (---, ===)
                readme_text = re.sub(r'[-=]{3,}', ' ', readme_text)
                # Remove markdown headings (# Title)
                readme_text = re.sub(r'^#{1,6}\s+', '', readme_text, flags=re.MULTILINE)
                # Collapse whitespace
                readme_text = re.sub(r'\s+', ' ', readme_text).strip()
                # Take first 2-3 sentences (not the whole README)
                sentences = re.split(r'(?<=[.!?])\s+', readme_text)
                overview_text = ' '.join(sentences[:3]).strip()
                if overview_text and len(overview_text) > 10:
                    lines.append(overview_text)
                break
        
        # Key files and their purposes (professional prose, not code dumps)
        seen_files: Set[str] = set()
        for r in results:
            if r.file_name and r.file_name not in seen_files and r.docstring:
                # Skip test files and internal helpers from the overview
                if r.file_name.startswith("test_") or r.file_name.startswith("_"):
                    continue
                seen_files.add(r.file_name)
                # Take first sentence of docstring only
                doc_first = r.docstring.split(chr(10))[0].strip().rstrip(".")
                if doc_first and len(doc_first) > 10:
                    lines.append(f"**{_rel_path(r.file_name)}** — {doc_first}.")
                if len(seen_files) >= 6:
                    break
        
        # Summarize key capabilities from drilldowns (prose, not code signatures)
        public_fns = [d for d in drilldowns
                      if d["kind"] == "function" and d["signature"]
                      and not d["signature"].startswith("_")
                      and "def _" not in d["signature"]
                      and "class Test" not in d["signature"]]
        if public_fns:
            fn_names = [d["signature"].split("(")[0].replace("def ", "").replace("async def ", "").strip()
                        for d in public_fns[:5]]
            # Filter out any remaining private names
            fn_names = [n for n in fn_names if not n.startswith("_")]
            if fn_names:
                lines.append(f"Key capabilities include: {', '.join(fn_names)}.")
        
        return "\n\n".join(lines)

    def _assemble_architecture(
        self, results: List[SearchResult], drilldowns: List[Dict],
        by_file: Dict[str, List[SearchResult]]
    ) -> str:
        """Assemble architecture section with module relationships."""
        lines = []
        
        # Module structure from file groupings
        dirs: Dict[str, List[str]] = defaultdict(list)
        for fname in by_file.keys():
            parts = Path(fname).parts if "/" in fname or "\\" in fname else (fname,)
            if len(parts) > 1:
                dirs[parts[0]].append(fname)
            else:
                dirs["root"].append(fname)
        
        if dirs:
            lines.append("**Module Structure:**")
            for dir_name, files in sorted(dirs.items()):
                if dir_name == "root":
                    continue
                file_list = ", ".join(f"`{f}`" for f in files[:5])
                lines.append(f"- `{dir_name}/`: {file_list}")
        
        # Class hierarchies and patterns from drilldowns
        classes = [d for d in drilldowns if d["kind"] == "class"]
        if classes:
            lines.append("\n**Key Classes:**")
            for cls in classes:
                sig = cls["signature"] or cls["symbol"]
                doc = cls["docstring"].split("\n")[0] if cls["docstring"] else ""
                lines.append(f"- `{sig}`: {doc}")
                if cls["callers"]:
                    lines.append(f"  Used by: {', '.join(f'`{c}`' for c in cls['callers'][:3])}")
        
        # Key functions
        functions = [d for d in drilldowns if d["kind"] in ("function", "method")]
        if functions:
            lines.append("\n**Key Functions:**")
            for fn in functions:
                sig = fn["signature"] or fn["symbol"]
                lines.append(f"- `{sig}` in `{_rel_path(fn['file'])}`")
        
        return "\n".join(lines)

    def _assemble_api_surface(self, results: List[SearchResult], drilldowns: List[Dict]) -> str:
        """Assemble API surface with endpoints and signatures."""
        lines = []
        
        for d in drilldowns:
            sig = d["signature"] or d["symbol"]
            doc = d["docstring"].split("\n")[0] if d["docstring"] else ""
            lines.append(f"**`{sig}`** ({_rel_path(d['file'])})")
            if doc:
                lines.append(f"  {doc}")
            if d["callees"]:
                lines.append(f"  Calls: {', '.join(f'`{c}`' for c in d['callees'][:4])}")
            lines.append("")
        
        # Add results without drilldowns
        seen = {d["symbol"] for d in drilldowns}
        for r in results:
            if r.symbol_name and r.symbol_name not in seen:
                sig = r.signature or r.symbol_name
                lines.append(f"- `{sig}` ({r.file_name})")
                seen.add(r.symbol_name)
                if len(seen) > 15:
                    break
        
        return "\n".join(lines)

    def _assemble_data_models(self, results: List[SearchResult], drilldowns: List[Dict]) -> str:
        """Assemble data models section."""
        lines = []
        
        for d in drilldowns:
            if d["kind"] == "class":
                lines.append(f"**`{d['signature'] or d['symbol']}`** ({_rel_path(d['file'])})")
                if d["docstring"]:
                    lines.append(f"  {d['docstring'].split(chr(10))[0]}")
                # Show a code preview if short enough
                if d["code"] and len(d["code"]) < 500:
                    lines.append(f"  ```\n  {d['code'][:400]}\n  ```")
                lines.append("")
        
        for r in results:
            if r.symbol_kind in ("class", "interface") and r.symbol_name:
                if not any(d["symbol"] == r.symbol_name for d in drilldowns):
                    lines.append(f"- `{r.signature or r.symbol_name}` ({r.file_name})")
        
        return "\n".join(lines)

    def _assemble_testing(self, results: List[SearchResult], drilldowns: List[Dict]) -> str:
        """Assemble testing section."""
        lines = []
        
        test_files: Set[str] = set()
        for r in results:
            if r.file_name and ("test" in r.file_name.lower() or "spec" in r.file_name.lower()):
                test_files.add(r.file_name)
        
        if test_files:
            lines.append(f"**Test Files:** {', '.join(f'`{f}`' for f in sorted(test_files)[:10])}")
        
        for d in drilldowns:
            sig = d["signature"] or d["symbol"]
            lines.append(f"- `{sig}` ({_rel_path(d['file'])})")
        
        return "\n".join(lines)

    def _assemble_generic(
        self, heading: str, results: List[SearchResult],
        drilldowns: List[Dict], by_file: Dict[str, List[SearchResult]]
    ) -> str:
        """Generic assembly for sections without specific templates."""
        lines = []
        
        # Group by relevance
        for d in drilldowns:
            sig = d["signature"] or d["symbol"]
            doc = d["docstring"].split("\n")[0] if d["docstring"] else ""
            lines.append(f"**`{sig}`** ({_rel_path(d['file'])})")
            if doc:
                lines.append(f"  {doc}")
            lines.append("")
        
        # File-level summaries
        for fname, file_results in sorted(by_file.items())[:8]:
            if not any(d["file"].endswith(fname) for d in drilldowns):
                top_result = file_results[0]
                text_preview = top_result.text[:150].replace("\n", " ")
                lines.append(f"- `{fname}`: {text_preview}")
        
        return "\n".join(lines)

    def _truncate_at_boundary(self, text: str, max_chars: int) -> str:
        """Truncate text at a sentence or paragraph boundary."""
        if len(text) <= max_chars:
            return text
        
        # Find last complete sentence within budget
        truncated = text[:max_chars]
        last_period = truncated.rfind(". ")
        last_newline = truncated.rfind("\n\n")
        
        cut_point = max(last_period + 1, last_newline) if last_period > max_chars * 0.7 else max_chars
        return text[:cut_point].rstrip()

    def _compute_specificity(
        self, content: str, file_refs: List[str], symbol_refs: List[str]
    ) -> float:
        """Pre-compute specificity score for quality gate assistance."""
        score = 0.0
        
        # File name mentions in content (high specificity signal)
        for fname in file_refs:
            if fname in content:
                score += 5.0
        
        # Symbol name mentions (code-level specificity)
        for sym in symbol_refs:
            if sym in content:
                score += 3.0
        
        # Code patterns (backtick-wrapped, camelCase, etc.)
        code_patterns = len(re.findall(r"`[^`]+`", content))
        score += min(code_patterns * 2.0, 20.0)
        
        # Normalize to 0-100
        return min(score, 100.0)

    def _infer_category(self, heading: str) -> str:
        """Infer content category from section heading."""
        heading_lower = heading.lower()
        
        category_keywords = {
            "overview": ["overview", "introduction", "summary", "about", "purpose"],
            "architecture": ["architecture", "design", "structure", "module", "component", "system"],
            "api_surface": ["api", "endpoint", "interface", "route", "handler", "tool"],
            "data_models": ["model", "schema", "data", "entity", "type", "class"],
            "testing": ["test", "spec", "coverage", "quality", "validation"],
            "configuration": ["config", "setting", "setup", "install", "environment"],
            "security": ["security", "auth", "permission", "access", "token"],
            "deployment": ["deploy", "docker", "ci", "cd", "pipeline", "infra"],
            "dependencies": ["depend", "requirement", "package", "library", "import"],
            "error_handling": ["error", "exception", "handling", "logging", "recovery"],
        }
        
        for category, keywords in category_keywords.items():
            if any(kw in heading_lower for kw in keywords):
                return category
        
        return "overview"  # default fallback


# ══════════════════════════════════════════════════════════════════════════════
# CONVENIENCE: Plan builder from document spec
# ══════════════════════════════════════════════════════════════════════════════

def build_retrieval_plan(
    workspace_path: str,
    sections: List[Dict[str, str]],
    workspace_data: Optional[Dict] = None,
    total_budget: int = 25000,
) -> RetrievalPlan:
    """
    Build a retrieval plan from document section specifications.
    
    Args:
        workspace_path: Path to the workspace being documented
        sections: List of {heading, category (optional)} for each section
        workspace_data: Raw workspace scan data for profile detection
        total_budget: Total token budget across all sections
        
    Returns:
        RetrievalPlan ready for InteractiveContentBuilder
    """
    # Detect project profile
    profile = ProjectProfile()
    if workspace_data:
        files = workspace_data.get("files", [])
        if files:
            profile = detect_project_profile(files, workspace_data)
    
    return RetrievalPlan(
        sections=sections,
        project_profile=profile,
        total_budget_tokens=total_budget,
        workspace_path=workspace_path,
    )


def retrieve_content_for_document(
    workspace_path: str,
    sections: List[Dict[str, str]],
    workspace_data: Optional[Dict] = None,
) -> List[SectionContent]:
    """
    High-level API: retrieve rich content for all document sections.
    
    This is the main entry point that replaces the old smart_content
    multi_query_rag approach.
    
    Args:
        workspace_path: Path to workspace
        sections: [{heading, category}] list
        workspace_data: Optional scan data for profile detection
        
    Returns:
        List of SectionContent with rich, specific content per section
    """
    plan = build_retrieval_plan(workspace_path, sections, workspace_data)
    builder = InteractiveContentBuilder(workspace_path)
    return builder.build_content(plan, workspace_data=workspace_data)
