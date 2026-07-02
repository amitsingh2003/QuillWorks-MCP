"""
cache/quality_gate.py – Parallel quality gate for document content validation.

Evaluates generated content against multiple criteria before presenting
to the user. Runs all section checks in parallel for speed.

Pipeline position:
    Scan → RAG → Build Content → [QUALITY GATE] → .md Preview → Office Render

Features:
    - Parallel per-section scoring (ThreadPoolExecutor)
    - 5 quality criteria: relevance, depth, specificity, coherence, uniqueness
    - Weighted aggregate score (0–100)
    - Max 3 retry attempts with escalating strategies
    - Only regenerates failed sections on retry (keeps passing ones)
    - Final fallback: notify user with best attempt + quality warning
    - Optional embedding cosine similarity boosting for relevance scoring
"""

from __future__ import annotations

import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION — reads from config.py settings (overridable via .env)
# ══════════════════════════════════════════════════════════════════════════════

def _load_settings():
    """Load quality gate settings from config.  Called lazily to avoid
    circular imports at module level."""
    from config import settings
    return settings

def _get_quality_threshold() -> int:
    return _load_settings().quality_threshold

def _get_section_fail_threshold() -> int:
    return _load_settings().section_fail_threshold

def _get_max_retries() -> int:
    return _load_settings().quality_max_retries

def _get_criteria_weights() -> dict[str, float]:
    s = _load_settings()
    return {
        "relevance": s.quality_weight_relevance,
        "depth": s.quality_weight_depth,
        "specificity": s.quality_weight_specificity,
        "coherence": s.quality_weight_coherence,
        "uniqueness": s.quality_weight_uniqueness,
    }

# Legacy module-level constants kept for any external code that reads them
# directly.  They reflect the defaults; at runtime the _get_*() helpers
# should be used instead.
QUALITY_THRESHOLD = 70
SECTION_FAIL_THRESHOLD = 60
MAX_RETRIES = 3
CRITERIA_WEIGHTS = {
    "relevance": 0.30,
    "depth": 0.20,
    "specificity": 0.25,
    "coherence": 0.15,
    "uniqueness": 0.10,
}

# Minimum char thresholds by document type
_MIN_CHARS = {
    "word": {"section": 200, "total": 3000},
    "ppt": {"section": 80, "total": 1500},
    "excel": {"section": 50, "total": 800},
}


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SectionScore:
    """Quality score for a single section."""
    heading: str
    relevance: float = 0.0      # 0–100
    depth: float = 0.0          # 0–100
    specificity: float = 0.0    # 0–100
    coherence: float = 0.0      # 0–100
    uniqueness: float = 0.0     # 0–100
    overall: float = 0.0        # weighted aggregate
    passed: bool = False
    issues: List[str] = field(default_factory=list)

    def compute_overall(self) -> None:
        """Calculate weighted overall score from config-driven weights."""
        weights = _get_criteria_weights()
        self.overall = (
            self.relevance * weights["relevance"]
            + self.depth * weights["depth"]
            + self.specificity * weights["specificity"]
            + self.coherence * weights["coherence"]
            + self.uniqueness * weights["uniqueness"]
        )
        self.passed = self.overall >= _get_section_fail_threshold()


@dataclass
class QualityReport:
    """Full quality assessment for all sections."""
    section_scores: List[SectionScore] = field(default_factory=list)
    overall_score: float = 0.0
    passed: bool = False
    failed_sections: List[str] = field(default_factory=list)
    summary: str = ""
    attempt: int = 1

    def compute_overall(self) -> None:
        """Aggregate section scores into overall quality score."""
        if not self.section_scores:
            self.overall_score = 0.0
            self.passed = False
            return

        self.overall_score = sum(s.overall for s in self.section_scores) / len(self.section_scores)
        self.failed_sections = [s.heading for s in self.section_scores if not s.passed]
        self.passed = self.overall_score >= _get_quality_threshold()

        if self.passed:
            self.summary = f"Quality: {self.overall_score:.0f}/100 ✓ — All sections meet threshold."
        else:
            self.summary = (
                f"Quality: {self.overall_score:.0f}/100 ✗ — "
                f"{len(self.failed_sections)} section(s) below threshold: "
                f"{', '.join(self.failed_sections[:3])}"
            )


# ── Embedding cosine similarity helper ────────────────────────────────────────

def _cosine(a: List[float], b: List[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _embedding_relevance_score(content: str, heading: str) -> Optional[float]:
    """
    Return 0–100 cosine similarity between *heading* and *content* embeddings.

    Returns None if no embedding backend is available (falls back to keyword scoring).
    Uses only the first 512 characters of content for speed.
    """
    try:
        from cache.embedding_engine import get_embedding_engine, EmbeddingBackendUnavailable
        engine = get_embedding_engine()
        h_vec = engine.embed(heading)
        # Truncate content to keep latency low — first 512 chars capture the gist
        c_vec = engine.embed(content[:512])
        sim = _cosine(h_vec, c_vec)
        return round(sim * 100, 1)
    except Exception:
        return None


# ══════════════════════════════════════════════════════════════════════════════
# SCORING FUNCTIONS (run in parallel)
# ══════════════════════════════════════════════════════════════════════════════

def _score_relevance(content: str, heading: str, project_context: dict) -> float:
    """
    Score how relevant the content is to the section heading and project.

    Checks:
    - Embedding cosine similarity between heading and content (primary signal
      when a vector backend is available; falls back to keyword matching)
    - Project-related terms (languages, frameworks) are referenced
    - Content isn't completely off-topic filler
    """
    if not content.strip():
        return 0.0

    content_lower = content.lower()

    # ── Primary signal: embedding cosine similarity (optional) ─────────────
    embed_score = _embedding_relevance_score(content, heading)
    if embed_score is not None:
        # Cosine similarity provides 0–100 base; blend with project-context bonus
        score = embed_score * 0.65  # up to 65 pts from semantic similarity
    else:
        # Fallback: keyword overlap between heading and content
        score = 0.0
        heading_words = set(re.findall(r'\b\w{4,}\b', heading.lower()))
        heading_words -= {"section", "overview", "summary", "project", "files"}
        if heading_words:
            matches = sum(1 for w in heading_words if w in content_lower)
            score = (matches / len(heading_words)) * 40  # up to 40 pts

    # ── Secondary signal: project-context term presence ─────────────────────
    project_terms = set()
    for lang in project_context.get("languages", []):
        project_terms.add(lang.lower())
    for fw in project_context.get("frameworks", []):
        project_terms.add(fw.lower())
    for fname in project_context.get("key_files", [])[:20]:
        project_terms.add(fname.lower())

    if project_terms:
        ctx_matches = sum(1 for t in project_terms if t in content_lower)
        ctx_ratio = min(ctx_matches / max(len(project_terms) * 0.3, 1), 1.0)
        score += ctx_ratio * 25  # up to 25 pts

    # ── Filler penalty ───────────────────────────────────────────────────────
    filler_patterns = [
        r"lorem ipsum", r"placeholder", r"todo:", r"tbd",
        r"this section (contains|describes|will)", r"insert .* here",
    ]
    has_filler = any(re.search(p, content_lower) for p in filler_patterns)
    if not has_filler:
        score += 10  # bonus for no filler (reduced from 25 since embed covers it)
    else:
        score -= 20

    return max(0.0, min(100.0, score))


def _score_depth(content: str, heading: str, doc_type: str) -> float:
    """
    Score whether content has sufficient depth/length.

    Considers section type and document format to set expectations.
    Rewards well-structured prose over raw data dumps.
    """
    if not content.strip():
        return 0.0

    char_count = len(content.strip())
    min_chars = _MIN_CHARS.get(doc_type, _MIN_CHARS["word"])["section"]

    # Tiered scoring based on length
    if char_count >= min_chars * 3:
        length_score = 100.0
    elif char_count >= min_chars * 2:
        length_score = 85.0
    elif char_count >= min_chars:
        length_score = 70.0
    elif char_count >= min_chars * 0.5:
        length_score = 50.0
    else:
        length_score = max(0.0, (char_count / min_chars) * 40)

    # Bonus for structured content (bullets, headings, subheadings)
    structure_bonus = 0.0
    if re.search(r'^[-•*]\s', content, re.MULTILINE):
        structure_bonus += 5
    if re.search(r'^#{1,3}\s', content, re.MULTILINE):
        structure_bonus += 8
    if '```' in content or re.search(r'^\s{4,}\S', content, re.MULTILINE):
        structure_bonus += 3

    # Bonus for proper prose (complete sentences ending with period)
    sentences = re.findall(r'[A-Z][^.!?]*[.!?]', content)
    if len(sentences) >= 3:
        structure_bonus += 10
    elif len(sentences) >= 1:
        structure_bonus += 5

    return min(100.0, length_score + structure_bonus)


def _score_specificity(content: str, project_context: dict) -> float:
    """
    Score how specific the content is (references actual code artifacts).

    High specificity = mentions real file names, class names, function names.
    Low specificity = generic descriptions that could apply to any project.
    """
    if not content.strip():
        return 0.0

    score = 0.0
    content_lower = content.lower()

    # Check for file name references
    file_refs = project_context.get("key_files", [])
    if file_refs:
        file_matches = sum(1 for f in file_refs[:30] if f.lower() in content_lower)
        file_ratio = min(file_matches / max(len(file_refs[:30]) * 0.15, 1), 1.0)
        score += file_ratio * 35

    # Check for code-like references (class names, function names, imports)
    code_patterns = [
        r'\b[A-Z][a-z]+[A-Z]\w*\b',     # CamelCase (class names)
        r'\b\w+\(\)',                      # function calls
        r'\b\w+\.\w+',                     # module.attribute
        r'`[^`]+`',                        # inline code references
        r'\b(import|from|require|include)\b',  # import statements
    ]
    code_refs = sum(len(re.findall(p, content)) for p in code_patterns)
    code_score = min(code_refs * 5, 35)  # up to 35 pts
    score += code_score

    # Bonus for structured code references (bold filenames, backtick symbols)
    # These are strong specificity signals from hybrid search output
    bold_file_refs = len(re.findall(r'\*\*`?[\w./\\]+\.\w{1,5}`?\*\*', content))
    backtick_symbols = len(re.findall(r'`[A-Z]\w+`|`\w+\(\)`|`\w+\.\w+`', content))
    structured_refs = bold_file_refs + backtick_symbols
    score += min(structured_refs * 4, 25)  # up to 25 pts for structured refs

    # Penalize overly generic language
    generic_phrases = [
        "this project", "the system", "the application",
        "various features", "multiple components", "several modules",
        "provides functionality", "handles various", "supports multiple",
    ]
    generic_count = sum(1 for p in generic_phrases if p in content_lower)
    generic_penalty = min(generic_count * 5, 20)

    # Bonus for specific numbers / metrics
    if re.search(r'\b\d+\b', content):
        score += 10

    # Bonus for paths
    if re.search(r'[\w/\\]+\.\w{1,5}\b', content):
        score += 10

    return max(0.0, min(100.0, score + 20 - generic_penalty))  # base 20 for having content


def _score_coherence(content: str) -> float:
    """
    Score content coherence — well-formed sentences, no artifacts.

    Checks for:
    - Complete sentences (ending with punctuation)
    - No mid-word truncation
    - No random code fragments without context
    - Logical paragraph structure
    """
    if not content.strip():
        return 0.0

    score = 70.0  # start at passing, deduct for issues

    lines = content.strip().split('\n')
    non_empty_lines = [l.strip() for l in lines if l.strip()]

    if not non_empty_lines:
        return 0.0

    # Check for truncation artifacts (ends mid-word or with ...)
    last_line = non_empty_lines[-1]
    if last_line and not last_line[-1] in '.!?:)]\'"…-':
        # Doesn't end with punctuation — might be truncated
        if not last_line.startswith(('-', '•', '*', '#', '`')):
            score -= 15

    # Check for broken words (unusual short fragments)
    for line in non_empty_lines[-3:]:
        if len(line) < 10 and not line.startswith(('-', '•', '*', '#', '|', '`')):
            if not re.match(r'^[\d.]+$', line):  # not a number
                score -= 5

    # Bonus for proper paragraph structure
    if len(non_empty_lines) >= 3:
        score += 10

    # Bonus for consistent formatting (all bullets or all paragraphs)
    bullet_lines = sum(1 for l in non_empty_lines if l.startswith(('-', '•', '*')))
    if bullet_lines == len(non_empty_lines) or bullet_lines == 0:
        score += 10  # consistent style

    # Penalize very short total content
    if len(content.strip()) < 50:
        score -= 20

    return max(0.0, min(100.0, score))


def _score_uniqueness(content: str, all_contents: List[str], section_idx: int) -> float:
    """
    Score how unique this section is compared to others.

    Penalizes duplicated content across sections.
    Uses 4+ letter words but excludes common project-wide terms 
    (framework names, project identifiers) that naturally appear everywhere.
    """
    if not content.strip():
        return 0.0

    # Common terms that appear across all sections (not duplications)
    # These are structural words that naturally recur in a technical document
    _EXEMPT_OVERLAP = frozenset({
        "function", "class", "method", "module", "import", "return",
        "async", "await", "config", "settings", "model", "schema",
        "handler", "service", "controller", "middleware", "router",
        "endpoint", "request", "response", "interface", "abstract",
        "static", "instance", "factory", "registry", "provider",
    })

    content_words = set(re.findall(r'\b\w{4,}\b', content.lower())) - _EXEMPT_OVERLAP
    if not content_words:
        return 100.0  # nothing to compare

    max_overlap = 0.0
    for i, other in enumerate(all_contents):
        if i == section_idx:
            continue
        if not other.strip():
            continue
        other_words = set(re.findall(r'\b\w{4,}\b', other.lower())) - _EXEMPT_OVERLAP
        if not other_words:
            continue

        # Jaccard-like overlap
        intersection = content_words & other_words
        overlap = len(intersection) / len(content_words)
        max_overlap = max(max_overlap, overlap)

    # More relaxed thresholds (was 0.7/0.5/0.3 → now 0.75/0.6/0.45)
    # Rationale: in codebases with consistent naming, 30-45% word overlap
    # between architecture and API sections is natural, not duplication.
    if max_overlap > 0.75:
        return 20.0
    elif max_overlap > 0.60:
        return 50.0
    elif max_overlap > 0.45:
        return 70.0
    else:
        return 95.0


# ══════════════════════════════════════════════════════════════════════════════
# PARALLEL QUALITY CHECK
# ══════════════════════════════════════════════════════════════════════════════

def _score_single_section(
    idx: int,
    heading: str,
    content: str,
    all_contents: List[str],
    project_context: dict,
    doc_type: str,
) -> SectionScore:
    """Score one section across all criteria. Called in parallel."""
    score = SectionScore(heading=heading)

    score.relevance = _score_relevance(content, heading, project_context)
    score.depth = _score_depth(content, heading, doc_type)
    score.specificity = _score_specificity(content, project_context)
    score.coherence = _score_coherence(content)
    score.uniqueness = _score_uniqueness(content, all_contents, idx)

    score.compute_overall()

    # Collect issues for diagnostics
    if score.relevance < 50:
        score.issues.append("low_relevance")
    if score.depth < 50:
        score.issues.append("insufficient_depth")
    if score.specificity < 40:
        score.issues.append("too_generic")
    if score.coherence < 50:
        score.issues.append("poor_coherence")
    if score.uniqueness < 40:
        score.issues.append("duplicated_content")

    return score


def check_quality(
    sections: List[dict],
    project_context: dict,
    doc_type: str = "word",
) -> QualityReport:
    """
    Run parallel quality check on all sections.

    Args:
        sections: List of {"heading": str, "content": str} dicts
        project_context: {"languages": [...], "frameworks": [...], "key_files": [...]}
        doc_type: "word" | "ppt" | "excel"

    Returns:
        QualityReport with per-section scores and overall assessment.
    """
    if not sections:
        report = QualityReport()
        report.summary = "No sections to evaluate."
        return report

    all_contents = [s.get("content", "") for s in sections]

    # Run all section checks in parallel
    report = QualityReport()

    with ThreadPoolExecutor(max_workers=min(len(sections), 8)) as pool:
        futures = {
            pool.submit(
                _score_single_section,
                idx, s.get("heading", f"Section {idx+1}"),
                s.get("content", ""),
                all_contents, project_context, doc_type,
            ): idx
            for idx, s in enumerate(sections)
        }

        for future in as_completed(futures):
            try:
                section_score = future.result()
                report.section_scores.append(section_score)
            except Exception as exc:
                logger.warning("Section scoring failed: %s", exc)
                # Add a default failing score
                idx = futures[future]
                report.section_scores.append(SectionScore(
                    heading=sections[idx].get("heading", "Unknown"),
                    overall=30.0,
                    passed=False,
                    issues=["scoring_error"],
                ))

    # Sort by original order (ThreadPoolExecutor may return out of order)
    heading_order = {s.get("heading", ""): i for i, s in enumerate(sections)}
    report.section_scores.sort(key=lambda x: heading_order.get(x.heading, 999))

    report.compute_overall()
    logger.info(
        "Quality gate: %.0f/100 %s (attempt %d) — %d/%d sections passed",
        report.overall_score,
        "✓" if report.passed else "✗",
        report.attempt,
        len(report.section_scores) - len(report.failed_sections),
        len(report.section_scores),
    )
    return report


# ══════════════════════════════════════════════════════════════════════════════
# RETRY ORCHESTRATOR
# ══════════════════════════════════════════════════════════════════════════════

def _reflexion_hints(quality_report: "QualityReport") -> str:
    """
    Generate a rule-based repair hint from failed section scores.

    Produces deterministic hints from the quality report data directly —
    no external dependency required.
    """
    failed = [ss for ss in quality_report.section_scores if not ss.passed]
    if not failed:
        return ""

    hints: List[str] = []
    for ss in failed:
        issues_str = "; ".join(ss.issues[:3]) if ss.issues else "low overall score"
        hints.append(f"Section '{ss.heading}' (score {ss.overall:.0f}): {issues_str}")

    return "Fix these sections: " + " | ".join(hints[:5])


def get_retry_params(attempt: int, failed_sections: List[str], quality_report: "QualityReport") -> dict:
    """
    Determine retry parameters based on attempt number and failure analysis.

    On attempt 2 (third try), calls Reflexion to get an LLM-generated verbal
    repair hint that the content builder can use to improve weak sections.

    Returns dict with strategy adjustments for the content builder.
    """
    if attempt == 1:
        # Second attempt: widen search parameters
        return {
            "strategy": "widen",
            "min_relevance": 0.01,
            "top_k_per_query": 12,
            "total_budget": 30000,
            "failed_sections": failed_sections,
            "regenerate_only_failed": True,
        }
    elif attempt == 2:
        # Third attempt: Reflexion verbal repair + maximum parameters
        issues = []
        for ss in quality_report.section_scores:
            if not ss.passed:
                issues.extend(ss.issues)

        # Reflexion: LLM reflects on failures → concrete repair hint
        reflexion_hint = _reflexion_hints(quality_report)

        return {
            "strategy": "rewrite",
            "min_relevance": 0.005,
            "top_k_per_query": 15,
            "total_budget": 35000,
            "failed_sections": failed_sections,
            "regenerate_only_failed": True,
            "swap_weak_sections": True,
            "issues": issues,
            "use_broader_categories": True,
            "reflexion_hint": reflexion_hint,   # passed to content builder
        }
    else:
        return {
            "strategy": "best_effort",
            "failed_sections": failed_sections,
        }


def build_project_context(files: List[dict], profile) -> dict:
    """
    Build a project context dict from files and profile for quality scoring.

    This provides the reference data that scorers check against.
    """
    key_files = []
    for f in files[:50]:
        name = f.get("name", "")
        if name:
            key_files.append(name)

    languages = []
    frameworks = []
    if profile:
        languages = getattr(profile, "languages", [])
        frameworks = getattr(profile, "frameworks", [])

    return {
        "languages": languages,
        "frameworks": frameworks,
        "key_files": key_files,
        "project_type": getattr(profile, "project_type", "general") if profile else "general",
    }


# ══════════════════════════════════════════════════════════════════════════════
# MARKDOWN PREVIEW GENERATOR
# ══════════════════════════════════════════════════════════════════════════════

def generate_md_preview(
    sections: List[dict],
    title: str,
    subtitle: str = "",
    quality_report: Optional[QualityReport] = None,
    doc_type: str = "word",
    metadata: Optional[dict] = None,
) -> str:
    """
    Generate a markdown preview of the document content.

    This is what the user sees in VS Code before approving the final render.

    Args:
        sections: List of {"heading": str, "content": str, "level": int}
        title: Document title
        subtitle: Optional subtitle
        quality_report: Quality scores to display at top
        doc_type: "word" | "ppt" | "excel"
        metadata: Optional dict with status, confidentiality, etc.

    Returns:
        Markdown string ready to write to a .md file.
    """
    lines = []

    # Header
    lines.append(f"# {title}")
    if subtitle:
        lines.append(f"*{subtitle}*")
    lines.append("")

    # Metadata bar
    if metadata:
        meta_parts = []
        if metadata.get("status"):
            meta_parts.append(f"**Status:** {metadata['status']}")
        if metadata.get("confidentiality"):
            meta_parts.append(f"**Confidentiality:** {metadata['confidentiality']}")
        if metadata.get("doc_type"):
            meta_parts.append(f"**Type:** {metadata['doc_type']}")
        if metadata.get("date"):
            meta_parts.append(f"**Date:** {metadata['date']}")
        if meta_parts:
            lines.append(" | ".join(meta_parts))
            lines.append("")

    # Quality score badge
    if quality_report:
        score = quality_report.overall_score
        if score >= 85:
            badge = f"✅ Quality Score: {score:.0f}/100 — Excellent"
        elif score >= 70:
            badge = f"✓ Quality Score: {score:.0f}/100 — Good"
        elif score >= 50:
            badge = f"⚠️ Quality Score: {score:.0f}/100 — Acceptable (some sections limited)"
        else:
            badge = f"❌ Quality Score: {score:.0f}/100 — Below threshold"

        lines.append(f"> {badge}")
        lines.append("")

    lines.append("---")
    lines.append("")

    # Document type indicator
    type_labels = {"word": "📄 Word Document", "ppt": "📊 PowerPoint", "excel": "📈 Excel Workbook"}
    lines.append(f"**Output Format:** {type_labels.get(doc_type, 'Document')}")
    lines.append("")
    lines.append("---")
    lines.append("")

    # Sections content
    for section in sections:
        heading = section.get("heading", "Untitled")
        content = section.get("content", "")
        level = section.get("level", 1)

        # Heading with proper markdown level
        prefix = "#" * (level + 1)  # +1 because doc title is #
        lines.append(f"{prefix} {heading}")
        lines.append("")

        if content.strip():
            lines.append(content.strip())
        else:
            lines.append("*No content generated for this section.*")
        lines.append("")

        # Subsections
        subsections = section.get("subsections", [])
        for sub in subsections:
            sub_heading = sub.get("heading", "")
            sub_content = sub.get("content", "")
            sub_prefix = "#" * (level + 2)
            lines.append(f"{sub_prefix} {sub_heading}")
            lines.append("")
            if sub_content.strip():
                lines.append(sub_content.strip())
            else:
                lines.append("*No content.*")
            lines.append("")

    # Footer
    lines.append("---")
    lines.append("")
    lines.append("*This is a content preview. The final document will be professionally formatted.*")
    lines.append("")
    lines.append("**Actions:** Say `save` to render the final document, or describe changes to make.")
    lines.append("")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# FULL PIPELINE: QUALITY GATE WITH RETRIES
# ══════════════════════════════════════════════════════════════════════════════

def run_quality_gate(
    sections: List[dict],
    project_context: dict,
    doc_type: str = "word",
    rebuild_fn=None,
    rebuild_kwargs: Optional[dict] = None,
) -> Tuple[List[dict], QualityReport]:
    """
    Run the full quality gate pipeline with automatic retries.

    Emits hooks:
        - before_quality_gate(sections, doc_type)
        - after_quality_gate(sections, report, doc_type)

    Args:
        sections: Initial list of {"heading": str, "content": str, "level": int}
        project_context: Context dict from build_project_context()
        doc_type: "word" | "ppt" | "excel"
        rebuild_fn: Callable to regenerate sections (receives retry_params + rebuild_kwargs)
        rebuild_kwargs: Extra kwargs passed to rebuild_fn

    Returns:
        (final_sections, quality_report) — best sections after up to 3 attempts
    """
    from core.hooks import get_hook_registry
    hooks = get_hook_registry()
    hooks.emit_sync("before_quality_gate", sections=sections, doc_type=doc_type)

    if rebuild_kwargs is None:
        rebuild_kwargs = {}

    best_sections = sections
    best_report = None
    best_score = 0.0

    # Single-exit variables
    final_sections = sections
    final_report = QualityReport()

    for attempt in range(1, _get_max_retries() + 1):
        # Run parallel quality check
        report = check_quality(best_sections, project_context, doc_type)
        report.attempt = attempt

        # Track best result
        if report.overall_score > best_score:
            best_score = report.overall_score
            best_report = report
            best_sections_snapshot = list(best_sections)

        # Pass → we're done
        if report.passed:
            logger.info("Quality gate PASSED on attempt %d (score: %.0f)", attempt, report.overall_score)
            final_sections, final_report = best_sections, report
            break

        # Fail on last attempt → return best we have
        if attempt == _get_max_retries():
            logger.warning(
                "Quality gate: max retries reached. Best score: %.0f/100 (attempt %d)",
                best_score, attempt,
            )
            if best_score > report.overall_score:
                final_sections, final_report = best_sections_snapshot, best_report
            else:
                final_sections, final_report = best_sections, report
            break

        # Not passed, retries remaining → regenerate failed sections
        if rebuild_fn is None:
            logger.warning("Quality gate failed but no rebuild_fn provided. Returning as-is.")
            final_sections, final_report = best_sections, report
            break

        retry_params = get_retry_params(attempt, report.failed_sections, report)
        logger.info(
            "Quality gate: attempt %d failed (%.0f/100). Retrying with strategy='%s' for %d failed sections.",
            attempt, report.overall_score, retry_params["strategy"], len(report.failed_sections),
        )

        try:
            # Rebuild only failed sections, keep passing ones
            new_sections = rebuild_fn(
                retry_params=retry_params,
                current_sections=best_sections,
                **rebuild_kwargs,
            )
            if new_sections:
                best_sections = new_sections
        except Exception as exc:
            logger.warning("Rebuild attempt %d failed: %s", attempt, exc)
            # Continue with what we have
    else:
        # Loop completed without break (shouldn't normally happen)
        final_report = best_report or QualityReport()
        final_sections = best_sections

    # Single emission point for after_quality_gate
    hooks.emit_sync("after_quality_gate", sections=final_sections, report=final_report, doc_type=doc_type)
    return final_sections, final_report


# ══════════════════════════════════════════════════════════════════════════════
# PPT SLIDE-LEVEL VALIDATION
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class SlideValidationResult:
    """Result of per-slide validation."""
    slide_index: int
    title: str
    passed: bool = True
    issues: list = None

    def __post_init__(self):
        if self.issues is None:
            self.issues = []


def validate_ppt_slides(spec) -> list:
    """
    Validate each slide in a PresentationSpec for content and formatting issues.

    Returns list of SlideValidationResult. Checks:
      - Empty/missing content
      - Markdown artifacts remaining (**, ##, ```)
      - Minimum content length per layout type
      - Missing required data for specialized layouts
    """
    from models.presentation_models import SlideContent

    results = []

    for idx, slide in enumerate(spec.slides):
        result = SlideValidationResult(slide_index=idx, title=slide.title or f"Slide {idx+1}")

        # Check 1: Title must exist
        if not slide.title or not slide.title.strip():
            result.issues.append("missing_title")
            result.passed = False

        # Check 2: Content must exist for content-type slides
        content_layouts = {"title_content", "section_header", None, ""}
        if slide.layout in content_layouts or not slide.layout:
            if not slide.content or len(slide.content.strip()) < 30:
                result.issues.append("insufficient_content")
                result.passed = False

        # Check 3: Markdown artifacts in title or content
        md_patterns = [r'\*\*[^*]+\*\*', r'```', r'^#{1,3}\s']
        text_to_check = (slide.title or "") + " " + (slide.content or "")
        for pattern in md_patterns:
            if re.search(pattern, text_to_check, re.MULTILINE):
                result.issues.append("markdown_artifacts")
                break

        # Check 4: Specialized layout data
        if slide.layout == "metrics" and not slide.metrics:
            result.issues.append("metrics_layout_missing_data")
            result.passed = False
        if slide.layout == "process_flow" and not slide.process_steps:
            result.issues.append("process_flow_missing_steps")
            result.passed = False
        if slide.layout == "timeline" and not slide.timeline_entries:
            result.issues.append("timeline_missing_entries")
            result.passed = False
        if slide.layout == "comparison" and not slide.comparison_columns:
            result.issues.append("comparison_missing_columns")
            result.passed = False
        if slide.layout == "table" and (not slide.table_data or not slide.table_data.rows):
            result.issues.append("table_missing_data")
            result.passed = False
        if slide.layout == "icon_grid" and not slide.icon_items:
            result.issues.append("icon_grid_missing_items")
            result.passed = False

        # Check 5: Content too long for a single slide (>2000 chars is hard to fit)
        if slide.content and len(slide.content) > 2000:
            result.issues.append("content_overflow_risk")

        results.append(result)

    return results
