"""
agents/reviewer_agent.py – The QA.

Reviews and validates document content before delivery.
Catches hallucinations, verifies claims, and scores quality.

Responsibilities:
    - Run verification engine on all sections
    - Flag hallucinated symbols, wrong signatures, fake imports
    - Score content quality (relevance, depth, specificity)
    - Provide fix suggestions for failed sections
    - Gate output: only passes content that meets threshold

The Reviewer is the final checkpoint before content reaches the user.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from cache.verification_engine import (
    VerificationEngine,
    get_verification_engine,
)
from cache.quality_gate import (
    _score_relevance,
    _score_depth,
)
from .agent_handoff import AgentHandoff

logger = logging.getLogger(__name__)


# Drift score above this triggers a review issue. Overlap-coefficient based
# distance — 0.85 means <15% of the objective's keywords appear in the text.
_DRIFT_WARN_THRESHOLD = 0.85


# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

# Combined threshold (verification + quality)
REVIEW_PASS_THRESHOLD = 80

# Max retry suggestions before giving up
MAX_SUGGESTIONS = 5


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ReviewIssue:
    """A single issue found during review."""
    section: str
    category: str           # "hallucination", "quality", "accuracy", "style"
    severity: str           # "critical", "warning", "info"
    message: str
    fix_suggestion: str = ""


@dataclass
class SectionReview:
    """Review result for a single section."""
    heading: str
    verification_score: float = 0.0
    quality_score: float = 0.0
    combined_score: float = 0.0
    passed: bool = False
    issues: List[ReviewIssue] = field(default_factory=list)
    hallucinations: List[str] = field(default_factory=list)


@dataclass
class DocumentReview:
    """Complete review of an entire document."""
    overall_score: float = 0.0
    passed: bool = False
    section_reviews: Dict[str, SectionReview] = field(default_factory=dict)
    total_issues: int = 0
    critical_issues: int = 0
    hallucinations: List[str] = field(default_factory=list)
    summary: str = ""
    recommendations: List[str] = field(default_factory=list)


# ══════════════════════════════════════════════════════════════════════════════
# REVIEWER AGENT
# ══════════════════════════════════════════════════════════════════════════════

class ReviewerAgent:
    """
    The QA – validates document content before delivery.

    Combines:
      - Verification Engine (Phase 4): symbol/signature/import checks
      - Quality Gate (existing): relevance/depth/specificity scoring
      - Fix suggestions: actionable recommendations for failed content

    Output: Pass/Fail with detailed issue report.
    """

    def __init__(self, workspace_path: Optional[str] = None) -> None:
        self._workspace_path = workspace_path
        self._verifier: Optional[VerificationEngine] = None

    @property
    def verifier(self) -> VerificationEngine:
        if self._verifier is None:
            self._verifier = get_verification_engine(self._workspace_path)
        return self._verifier

    # ──────────────────────────────────────────────────────────────────────────
    # REVIEW API
    # ──────────────────────────────────────────────────────────────────────────

    def review_section(
        self,
        heading: str,
        content: str,
        project_context: Optional[Dict[str, Any]] = None,
        handoff: Optional[AgentHandoff] = None,
    ) -> SectionReview:
        """
        Review a single document section.

        Runs verification + quality scoring and returns combined result.
        If a ``handoff`` is supplied with a pinned objective, also performs
        a cheap drift check and surfaces a review issue when the section
        text barely overlaps with the objective.
        """
        review = SectionReview(heading=heading)

        # 1. Verification (anti-hallucination)
        ver_result = self.verifier.verify_section(content, heading)
        review.verification_score = ver_result.score
        review.hallucinations = ver_result.hallucinations

        # Convert verification issues to review issues
        for issue in ver_result.issues:
            review.issues.append(ReviewIssue(
                section=heading,
                category="hallucination" if issue.severity == "error" else "accuracy",
                severity="critical" if issue.severity == "error" else "warning",
                message=issue.message,
                fix_suggestion=issue.suggestion,
            ))

        # 2. Quality scoring
        quality_score = self._score_quality(content, heading, project_context or {})
        review.quality_score = quality_score

        # 3. Combined score (60% verification, 40% quality)
        review.combined_score = (
            review.verification_score * 0.6 +
            review.quality_score * 0.4
        )
        review.passed = review.combined_score >= REVIEW_PASS_THRESHOLD

        # Add quality issues
        if quality_score < 70:
            review.issues.append(ReviewIssue(
                section=heading,
                category="quality",
                severity="warning",
                message=f"Section quality score is low ({quality_score:.0f}/100)",
                fix_suggestion="Add more specific details from the codebase",
            ))

        # 4. Objective-drift check (only if a handoff with an objective exists)
        if handoff is not None and handoff.objective_keywords:
            drift = handoff.check_drift(content)
            if drift > _DRIFT_WARN_THRESHOLD:
                handoff.record_drift(f"section[{heading}]", drift)
                review.issues.append(ReviewIssue(
                    section=heading,
                    category="drift",
                    severity="warning",
                    message=(
                        f"Section drifts from pinned objective "
                        f"(distance={drift:.2f}, threshold={_DRIFT_WARN_THRESHOLD})"
                    ),
                    fix_suggestion=(
                        f"Rewrite to address the objective: "
                        f"'{handoff.pinned_objective[:120]}'"
                    ),
                ))

        return review

    def review_document(
        self,
        sections: Dict[str, str],
        project_context: Optional[Dict[str, Any]] = None,
        handoff: Optional[AgentHandoff] = None,
    ) -> DocumentReview:
        """
        Review an entire document (all sections).

        Returns comprehensive review with pass/fail, issues, and recommendations.
        When ``handoff`` is supplied, per-section drift detection runs
        against the pinned objective and warnings are appended to
        ``handoff.drift_warnings`` (in addition to surfacing as review issues).
        """
        doc_review = DocumentReview()

        for heading, content in sections.items():
            section_review = self.review_section(heading, content, project_context, handoff)
            doc_review.section_reviews[heading] = section_review
            doc_review.hallucinations.extend(section_review.hallucinations)
            doc_review.total_issues += len(section_review.issues)
            doc_review.critical_issues += sum(
                1 for i in section_review.issues if i.severity == "critical"
            )

        # Calculate overall score
        if doc_review.section_reviews:
            scores = [r.combined_score for r in doc_review.section_reviews.values()]
            doc_review.overall_score = sum(scores) / len(scores)
        doc_review.passed = (
            doc_review.overall_score >= REVIEW_PASS_THRESHOLD
            and doc_review.critical_issues == 0
        )

        # Generate summary
        doc_review.summary = self._generate_summary(doc_review)
        doc_review.recommendations = self._generate_recommendations(doc_review)

        return doc_review

    # ──────────────────────────────────────────────────────────────────────────
    # QUICK CHECKS
    # ──────────────────────────────────────────────────────────────────────────

    def quick_verify(self, content: str) -> Tuple[bool, List[str]]:
        """
        Quick pass/fail check on content.

        Returns: (passed, list_of_hallucinated_names)
        """
        verified, hallucinated = self.verifier.verify_symbols(content)
        passed = len(hallucinated) == 0
        return passed, hallucinated

    def get_fix_suggestions(self, review: SectionReview) -> List[str]:
        """Generate actionable fix suggestions for a failed section."""
        suggestions = []

        for issue in review.issues[:MAX_SUGGESTIONS]:
            if issue.fix_suggestion:
                suggestions.append(issue.fix_suggestion)
            elif issue.category == "hallucination":
                suggestions.append(
                    f"Remove or replace '{issue.message.split(chr(39))[1]}' – "
                    f"it does not exist in the codebase"
                )
            elif issue.category == "quality":
                suggestions.append(
                    "Add specific file names, function signatures, or "
                    "class names from the codebase"
                )

        return suggestions

    # ──────────────────────────────────────────────────────────────────────────
    # QUALITY SCORING
    # ──────────────────────────────────────────────────────────────────────────

    def _score_quality(
        self,
        content: str,
        heading: str,
        project_context: Dict[str, Any],
    ) -> float:
        """Score content quality using existing quality gate criteria."""
        if not content.strip():
            return 0.0

        # Reuse scoring functions from quality_gate
        relevance = _score_relevance(content, heading, project_context)
        depth = _score_depth(content, heading, "word")

        # Specificity: count code-like references
        import re
        code_refs = len(re.findall(r'`\w+`|\b[A-Z][a-z]+[A-Z]\w+\b', content))
        specificity = min(100.0, code_refs * 10)

        # Coherence: check for complete sentences
        sentences = content.split(".")
        complete = sum(1 for s in sentences if len(s.strip()) > 20)
        coherence = min(100.0, (complete / max(len(sentences), 1)) * 100)

        # Weighted aggregate
        score = (
            relevance * 0.30 +
            depth * 0.25 +
            specificity * 0.25 +
            coherence * 0.20
        )

        return min(100.0, max(0.0, score))

    # ──────────────────────────────────────────────────────────────────────────
    # REPORTING
    # ──────────────────────────────────────────────────────────────────────────

    def _generate_summary(self, review: DocumentReview) -> str:
        """Generate a human-readable review summary."""
        status = "PASSED" if review.passed else "FAILED"
        parts = [
            f"Review: {review.overall_score:.0f}/100 [{status}]",
            f"Sections: {len(review.section_reviews)}",
            f"Issues: {review.total_issues} ({review.critical_issues} critical)",
        ]
        if review.hallucinations:
            parts.append(f"Hallucinations: {', '.join(review.hallucinations[:5])}")
        return " | ".join(parts)

    def _generate_recommendations(self, review: DocumentReview) -> List[str]:
        """Generate top-level recommendations."""
        recs = []

        if review.hallucinations:
            recs.append(
                f"Remove {len(review.hallucinations)} hallucinated symbol(s): "
                f"{', '.join(review.hallucinations[:3])}"
            )

        failed_sections = [
            h for h, r in review.section_reviews.items() if not r.passed
        ]
        if failed_sections:
            recs.append(
                f"Improve {len(failed_sections)} section(s): "
                f"{', '.join(failed_sections[:3])}"
            )

        low_quality = [
            h for h, r in review.section_reviews.items() if r.quality_score < 60
        ]
        if low_quality:
            recs.append(
                "Add more specific code references (function names, "
                "file paths, signatures) to low-quality sections"
            )

        if not recs:
            recs.append("Document meets all quality and accuracy thresholds.")

        return recs


# ══════════════════════════════════════════════════════════════════════════════
# SINGLETON
# ══════════════════════════════════════════════════════════════════════════════

_reviewer_agents: Dict[str, ReviewerAgent] = {}
_reviewer_lock = threading.Lock()


def get_reviewer_agent(workspace_path: Optional[str] = None) -> ReviewerAgent:
    """Return the ReviewerAgent for *workspace_path* — one instance per workspace.

    Keyed per workspace (like get_orchestrator) so multi-workspace sessions don't
    share a reviewer bound to the first workspace's verification engine.
    """
    key = workspace_path or "."
    with _reviewer_lock:
        if key not in _reviewer_agents:
            _reviewer_agents[key] = ReviewerAgent(workspace_path)
        return _reviewer_agents[key]
