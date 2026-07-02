"""
agents/orchestrator.py – The Manager.

Coordinates the multi-agent pipeline for document generation.
Routes requests through: Context → Builder → Reviewer.

Responsibilities:
    - Initialize all agents with workspace context
    - Route document generation requests through the pipeline
    - Handle review failures with targeted regeneration
    - Provide the single entry point for the document tools

Pipeline:
    Request → Orchestrator
        → Context Agent (gather grounded data)
        → Builder Agent (construct sections from data)
        → Reviewer Agent (verify + quality check)
        → [Pass] → Return to user
        → [Fail] → Regenerate failed sections (max 3 retries)

Unification note:
    The orchestrator is now PER-WORKSPACE (not a global singleton).
    ``scan_and_preview_with_quality_impl`` in preview_tools.py warms the
    orchestrator at scan time and uses ``verify_content()`` in its
    verification pass, ensuring both pipelines share the same grounded
    context agents rather than running independently.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .context_agent import ContextAgent, get_context_agent, ProjectContext
from .builder_agent import BuilderAgent, get_builder_agent, DocumentBlueprint, SectionContent
from .reviewer_agent import ReviewerAgent, get_reviewer_agent, DocumentReview
from .agent_handoff import (
    AgentHandoff,
    DEFAULT_CONFIDENCE_FLOOR,
    build_handoff,
    confidence_from_review,
)
from core.checkpoint import (
    CheckpointStore,
    PipelineStage,
    get_checkpoint_store,
)

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

MAX_RETRIES = 3
PASS_THRESHOLD = 80


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class PipelineResult:
    """Result of the full orchestration pipeline."""
    success: bool = False
    blueprint: Optional[DocumentBlueprint] = None
    review: Optional[DocumentReview] = None
    project_context: Optional[ProjectContext] = None
    handoff: Optional[AgentHandoff] = None
    confidence: float = 0.0
    retries_used: int = 0
    elapsed_seconds: float = 0.0
    summary: str = ""


@dataclass
class PipelineStats:
    """Cumulative pipeline statistics."""
    documents_generated: int = 0
    total_sections_built: int = 0
    total_retries: int = 0
    total_hallucinations_caught: int = 0
    average_score: float = 0.0
    _scores: List[float] = field(default_factory=list)

    def record(self, score: float, retries: int, hallucinations: int) -> None:
        self.documents_generated += 1
        self.total_retries += retries
        self.total_hallucinations_caught += hallucinations
        self._scores.append(score)
        self.average_score = sum(self._scores) / len(self._scores)


# ══════════════════════════════════════════════════════════════════════════════
# ORCHESTRATOR
# ══════════════════════════════════════════════════════════════════════════════

class Orchestrator:
    """
    The Manager – coordinates Context → Builder → Reviewer pipeline.

    Single entry point for all document generation. Handles:
      - Agent initialization and lifecycle
      - Request routing through the pipeline
      - Retry logic for failed sections
      - Statistics tracking
    """

    def __init__(self, workspace_path: str) -> None:
        self._workspace_path = workspace_path
        self._context: Optional[ContextAgent] = None
        self._builder: Optional[BuilderAgent] = None
        self._reviewer: Optional[ReviewerAgent] = None
        self._initialized = False
        self._stats = PipelineStats()

    def initialize(self) -> None:
        """Initialize all agents."""
        if self._initialized:
            return

        logger.info("Orchestrator: Initializing agent pipeline...")
        start = time.perf_counter()

        self._context = get_context_agent(self._workspace_path)
        self._context.initialize()
        self._builder = get_builder_agent(self._workspace_path)
        self._reviewer = get_reviewer_agent(self._workspace_path)

        elapsed = time.perf_counter() - start
        self._initialized = True
        logger.info(f"Orchestrator: All agents ready in {elapsed:.2f}s")

    @property
    def stats(self) -> PipelineStats:
        return self._stats

    # ──────────────────────────────────────────────────────────────────────────
    # MAIN PIPELINE
    # ──────────────────────────────────────────────────────────────────────────

    def generate_document(
        self,
        doc_type: str,
        section_headings: List[str],
        title: str = "",
        subtitle: str = "",
        objective: str = "",
        confidence_floor: float = DEFAULT_CONFIDENCE_FLOOR,
    ) -> PipelineResult:
        """
        Full pipeline: Context → Build → Review → (Retry if needed).

        This is the main entry point for document generation.

        Args:
            doc_type:          Document type label (e.g. "Architecture Overview").
            section_headings:  Ordered list of section titles to generate.
            title / subtitle:  Cover-page strings.
            objective:         The user's original ask. Pinned to the agent
                               state and used for drift detection across
                               retries (immune to context eviction).
            confidence_floor:  Minimum reviewer-derived confidence (0.0–1.0)
                               required to mark the result as successful.

        Returns:
            PipelineResult including the typed AgentHandoff and a
            ``confidence`` score for the AI caller to gate on.
        """
        from core.tracing import span as _span
        with _span(
            "Orchestrator.generate_document",
            {
                "doc_type": doc_type,
                "sections": len(section_headings),
                "objective": (objective[:80] if objective else ""),
            },
        ):
            return self._generate_document_impl(
                doc_type, section_headings, title, subtitle,
                objective=objective,
                confidence_floor=confidence_floor,
            )

    def _generate_document_impl(
        self,
        doc_type: str,
        section_headings: List[str],
        title: str = "",
        subtitle: str = "",
        *,
        objective: str = "",
        confidence_floor: float = DEFAULT_CONFIDENCE_FLOOR,
    ) -> PipelineResult:
        """Internal implementation called inside the OTEL span."""
        self.initialize()
        assert self._context and self._builder and self._reviewer

        start = time.perf_counter()
        result = PipelineResult()

        # ── Checkpoint: check for resumable state ─────────────────────────────
        store = get_checkpoint_store()
        existing_cp = store.get_latest(self._workspace_path, doc_type, section_headings)
        if existing_cp and existing_cp.stage != PipelineStage.INITIALIZED.value:
            logger.info(
                "Orchestrator: Resuming from checkpoint %s (stage=%s)",
                existing_cp.checkpoint_id, existing_cp.stage,
            )
            cp_id = existing_cp.checkpoint_id
        else:
            cp_id = store.create(self._workspace_path, doc_type, section_headings)

        try:
            result = self._run_pipeline_with_checkpoints(
                doc_type, section_headings, title, subtitle,
                objective=objective,
                confidence_floor=confidence_floor,
                cp_id=cp_id,
                existing_cp=existing_cp,
                start=start,
            )
            store.mark_complete(cp_id)
        except Exception as exc:
            store.mark_failed(cp_id, str(exc))
            raise

        return result

    def _run_pipeline_with_checkpoints(
        self,
        doc_type: str,
        section_headings: List[str],
        title: str = "",
        subtitle: str = "",
        *,
        objective: str = "",
        confidence_floor: float = DEFAULT_CONFIDENCE_FLOOR,
        cp_id: str,
        existing_cp: "Optional[object]" = None,
        start: float = 0.0,
    ) -> PipelineResult:
        """Pipeline stages with checkpoint save after each step."""
        assert self._context and self._builder and self._reviewer
        store = get_checkpoint_store()
        result = PipelineResult()

        resumed_stage = existing_cp.stage if existing_cp else None
        resumed_state = existing_cp.state_data if existing_cp else {}

        # Step 1: Get project context (skip if already checkpointed)
        if resumed_stage in (
            PipelineStage.CONTEXT_DONE.value,
            PipelineStage.BUILD_DONE.value,
            PipelineStage.REVIEW_DONE.value,
        ):
            result.project_context = self._context.get_project_context()
            logger.info("Orchestrator: Restored context from checkpoint")
        else:
            result.project_context = self._context.get_project_context()
            store.advance(cp_id, PipelineStage.CONTEXT_DONE, {
                "languages": list(result.project_context.languages.keys()),
                "frameworks": result.project_context.frameworks,
                "total_files": result.project_context.total_files,
            })

        project_dict = {
            "languages": list(result.project_context.languages.keys()),
            "frameworks": result.project_context.frameworks,
            "key_files": result.project_context.entry_points,
        }

        # Build the typed handoff envelope ONCE (the agent's north star).
        # If no explicit objective was given, synthesize a reasonable default
        # so drift detection still has keywords to work with.
        effective_objective = objective or (
            f"Generate a {doc_type} covering: {', '.join(section_headings)}"
        )
        handoff = build_handoff(
            workspace_path=self._workspace_path,
            pinned_objective=effective_objective,
            key_facts=[
                f"doc_type={doc_type}",
                f"section_count={len(section_headings)}",
                f"primary_lang={(project_dict['languages'] or ['unknown'])[0]}",
            ],
            graph_summary={
                "total_files": result.project_context.total_files,
                "total_symbols": result.project_context.total_symbols,
                "frameworks": list(project_dict["frameworks"]),
            },
            confidence_floor=confidence_floor,
        )
        result.handoff = handoff

        # Step 2: Build document
        from core.tracing import span as _span
        with _span("BuilderAgent.build_document", {"doc_type": doc_type}):
            blueprint = self._builder.build_document(
                doc_type=doc_type,
                section_headings=section_headings,
                title=title,
                subtitle=subtitle,
                handoff=handoff,
            )

        # Checkpoint: build complete
        store.advance(cp_id, PipelineStage.BUILD_DONE, {
            "section_count": len(blueprint.sections),
            "section_headings": [s.heading for s in blueprint.sections],
        })

        # Step 3: Review
        sections_content = {
            s.heading: s.content + "\n" + "\n".join(s.bullet_points)
            for s in blueprint.sections
        }

        with _span("ReviewerAgent.review_document"):
            review = self._reviewer.review_document(sections_content, project_dict, handoff)
        result.review = review

        # Checkpoint: review complete
        store.advance(cp_id, PipelineStage.REVIEW_DONE, {
            "overall_score": review.overall_score,
            "passed": review.passed,
        })

        # Step 4: Retry failed sections (if needed)
        retries = 0
        while not review.passed and retries < MAX_RETRIES:
            retries += 1
            store.advance(cp_id, PipelineStage.RETRY_START, {
                "retry_number": retries,
                "score": review.overall_score,
            }, retries_used=retries)
            logger.info(
                f"Orchestrator: Retry {retries}/{MAX_RETRIES} – "
                f"score {review.overall_score:.0f}/100"
            )

            # Identify failed sections
            failed_headings = [
                h for h, r in review.section_reviews.items() if not r.passed
            ]

            # Rebuild only failed sections with enhanced context
            for heading in failed_headings:
                section_review = review.section_reviews[heading]

                # Rebuild with more context
                enhanced_ctx = self._context.get_context_for_section(heading)

                # Remove hallucinated terms from the new build
                new_section = self._rebuild_section_clean(
                    heading,
                    enhanced_ctx,
                    section_review.hallucinations,
                    result.project_context,
                )

                # Replace in blueprint
                for i, s in enumerate(blueprint.sections):
                    if s.heading == heading:
                        blueprint.sections[i] = new_section
                        break

            # Re-review
            sections_content = {
                s.heading: s.content + "\n" + "\n".join(s.bullet_points)
                for s in blueprint.sections
            }
            review = self._reviewer.review_document(sections_content, project_dict, handoff)
            result.review = review

        # Finalize
        result.blueprint = blueprint
        result.retries_used = retries
        result.confidence = confidence_from_review(review.overall_score)

        # Drift sweep across the final blueprint vs. pinned objective is now
        # performed inline by the reviewer (per section). The handoff already
        # carries any warnings raised during review_document().

        # Gate on confidence floor: even if the reviewer technically passed,
        # treat sub-floor scores as partial success so the caller can decide.
        meets_confidence = result.confidence >= handoff.confidence_floor
        result.success = (review.passed or review.overall_score >= 70) and meets_confidence
        result.elapsed_seconds = time.perf_counter() - start
        result.summary = (
            f"{'SUCCESS' if result.success else 'PARTIAL'} | "
            f"Score: {review.overall_score:.0f}/100 | "
            f"Conf: {result.confidence:.2f} (floor {handoff.confidence_floor:.2f}) | "
            f"Sections: {len(blueprint.sections)} | "
            f"Retries: {retries} | "
            f"Drift warnings: {len(handoff.drift_warnings)} | "
            f"Time: {result.elapsed_seconds:.2f}s"
        )

        # Record stats
        self._stats.record(
            score=review.overall_score,
            retries=retries,
            hallucinations=len(review.hallucinations),
        )
        self._stats.total_sections_built += len(blueprint.sections)

        logger.info(f"Orchestrator: {result.summary}")
        return result

    # ──────────────────────────────────────────────────────────────────────────
    # SECTION REGENERATION
    # ──────────────────────────────────────────────────────────────────────────

    def _rebuild_section_clean(
        self,
        heading: str,
        context: Any,
        hallucinations: List[str],
        project: ProjectContext,
    ) -> SectionContent:
        """
        Rebuild a section, explicitly excluding hallucinated terms.

        Strategy: get fresh context and filter out any symbols
        that were flagged as hallucinations.
        """
        assert self._builder

        # Get the builder to rebuild
        section = self._builder._build_section(heading, project)

        # Remove hallucinated terms from content
        for term in hallucinations:
            section.content = section.content.replace(term, "")
            section.bullet_points = [
                b for b in section.bullet_points if term not in b
            ]

        return section

    # ──────────────────────────────────────────────────────────────────────────
    # UTILITY
    # ──────────────────────────────────────────────────────────────────────────

    def get_project_summary(self) -> Dict[str, Any]:
        """Quick project summary without full document generation."""
        self.initialize()
        assert self._context

        ctx = self._context.get_project_context()
        return {
            "project_name": ctx.project_name,
            "languages": ctx.languages,
            "total_files": ctx.total_files,
            "total_symbols": ctx.total_symbols,
            "entry_points": ctx.entry_points,
            "frameworks": ctx.frameworks,
            "layers": {k: len(v) for k, v in ctx.layers.items()},
            "public_api_count": ctx.public_api_count,
            "test_count": ctx.test_count,
            "has_git": ctx.has_git,
        }

    def verify_content(self, content: str) -> Dict[str, Any]:
        """Quick verification of arbitrary content."""
        self.initialize()
        assert self._reviewer

        passed, hallucinations = self._reviewer.quick_verify(content)
        return {
            "passed": passed,
            "hallucinations": hallucinations,
        }


# ══════════════════════════════════════════════════════════════════════════════
# PER-WORKSPACE REGISTRY
# ══════════════════════════════════════════════════════════════════════════════

_orchestrators: Dict[str, Orchestrator] = {}
_orch_lock = threading.Lock()


def get_orchestrator(workspace_path: Optional[str] = None) -> Orchestrator:
    """
    Return the Orchestrator for *workspace_path*.

    Each workspace gets its own instance so multi-workspace sessions don't
    share the wrong code graph, AST, or RAG engine.  This replaces the old
    global singleton which silently ignored the workspace_path on the
    second and subsequent calls.
    """
    key = workspace_path or "."
    with _orch_lock:
        if key not in _orchestrators:
            _orchestrators[key] = Orchestrator(key)
        return _orchestrators[key]


def drop_orchestrator(workspace_path: str) -> None:
    """
    Remove the cached orchestrator for *workspace_path*.
    Call after a workspace is closed or restructured.
    """
    with _orch_lock:
        _orchestrators.pop(workspace_path, None)
