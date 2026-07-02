"""
tools/agent_tools.py – User-facing entry into the multi-agent pipeline.

Exposes ``Orchestrator.generate_document`` (Context → Builder → Reviewer)
to MCP callers and lets them pin a verbatim *objective* that drives drift
detection across retries. The result is a JSON envelope describing the
generated blueprint plus reviewer scores, confidence, and any drift
warnings raised against the pinned objective.

This is intentionally lightweight: it does NOT render an Office file —
that is the job of the existing `create_word_document` / `preview_document`
tools. Use this tool when you want grounded section content + an audit
trail before deciding what to render.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from agents.orchestrator import get_orchestrator
from agents.agent_handoff import DEFAULT_CONFIDENCE_FLOOR

logger = logging.getLogger(__name__)


def _blueprint_to_dict(blueprint) -> Dict[str, Any]:
    if blueprint is None:
        return {}
    return {
        "title": blueprint.title,
        "subtitle": blueprint.subtitle,
        "doc_type": blueprint.doc_type,
        "metadata": blueprint.metadata,
        "sections": [
            {
                "heading": s.heading,
                "content": s.content,
                "bullet_points": s.bullet_points,
                "tables": s.tables,
                "metadata": s.metadata,
            }
            for s in blueprint.sections
        ],
    }


def _blueprint_to_spec_dict(bp, title: str, subtitle: str, doc_type: str) -> Dict[str, Any]:
    """Map a generated blueprint onto a DocumentSpec dict for the Word renderer."""
    sections: List[Dict[str, Any]] = []
    for s in bp.sections:
        content = s.content or ""
        bullets = getattr(s, "bullet_points", None) or []
        if bullets:
            content = (content + "\n" + "\n".join(f"- {b}" for b in bullets)).strip()
        sec: Dict[str, Any] = {"heading": s.heading, "level": 1, "content": content}
        norm_tables = [
            {
                "caption": t.get("caption", ""),
                "headers": t.get("headers", []),
                "rows": t.get("rows", []),
            }
            for t in (getattr(s, "tables", None) or [])
            if isinstance(t, dict) and t.get("headers")
        ]
        if norm_tables:
            sec["tables"] = norm_tables
        sections.append(sec)
    return {
        "title": title or bp.title or "Generated Document",
        "subtitle": subtitle or bp.subtitle or "",
        "doc_type": doc_type or bp.doc_type or "Technical Specification",
        "sections": sections,
        "include_toc": True,
    }


def _review_to_dict(review) -> Dict[str, Any]:
    if review is None:
        return {}
    return {
        "passed": review.passed,
        "overall_score": round(review.overall_score, 2),
        "total_issues": review.total_issues,
        "critical_issues": review.critical_issues,
        "hallucinations": review.hallucinations,
        "summary": review.summary,
        "recommendations": review.recommendations,
        "sections": {
            heading: {
                "passed": r.passed,
                "combined_score": round(r.combined_score, 2),
                "verification_score": round(r.verification_score, 2),
                "quality_score": round(r.quality_score, 2),
                "hallucinations": r.hallucinations,
                "issues": [
                    {
                        "category": i.category,
                        "severity": i.severity,
                        "message": i.message,
                        "fix_suggestion": i.fix_suggestion,
                    }
                    for i in r.issues
                ],
            }
            for heading, r in review.section_reviews.items()
        },
    }


async def generate_document_with_agents_impl(
    workspace_path: str = ".",
    doc_type: str = "Technical Specification",
    section_headings: Optional[List[str]] = None,
    title: str = "",
    subtitle: str = "",
    objective: str = "",
    confidence_floor: float = DEFAULT_CONFIDENCE_FLOOR,
    render_docx: bool = False,
    output_filename: str = "",
) -> str:
    """
    Run the multi-agent pipeline and return a JSON envelope.

    Args:
        workspace_path:    Workspace to ground the generation in.
        doc_type:          Document type label (drives section builders).
        section_headings:  Ordered list of section titles to populate.
                           If empty, a default Overview/Architecture/API set is used.
        title / subtitle:  Optional cover-page strings.
        objective:         **Pinned** user objective. Stored verbatim on the
                           AgentHandoff and used for drift detection per section.
                           Pass the user's exact ask so retries and downstream
                           reviewers cannot drift after context eviction.
        confidence_floor:  Minimum reviewer-derived confidence (0.0-1.0)
                           required to mark ``success`` true. Defaults to
                           ``DEFAULT_CONFIDENCE_FLOOR`` (0.70).

    Returns:
        JSON string with: success, confidence, summary, blueprint, review,
        and the typed AgentHandoff (including drift_warnings).
    """
    headings = section_headings or [
        "Overview",
        "Architecture",
        "API / Interfaces",
        "Dependencies",
        "Testing",
    ]
    # Clamp confidence_floor to [0, 1]; callers occasionally pass percentages.
    if confidence_floor > 1.0:
        confidence_floor = max(0.0, min(1.0, confidence_floor / 100.0))
    confidence_floor = max(0.0, min(1.0, float(confidence_floor)))

    try:
        orch = get_orchestrator(workspace_path)
        result = orch.generate_document(
            doc_type=doc_type,
            section_headings=list(headings),
            title=title,
            subtitle=subtitle,
            objective=objective,
            confidence_floor=confidence_floor,
        )
    except Exception as exc:  # boundary error — surface as JSON
        logger.exception("generate_document_with_agents failed")
        return json.dumps({
            "success": False,
            "error": str(exc),
            "error_type": exc.__class__.__name__,
        })

    handoff_dict = result.handoff.to_dict() if result.handoff is not None else {}

    payload: Dict[str, Any] = {
        "success": result.success,
        "summary": result.summary,
        "confidence": round(result.confidence, 4),
        "confidence_floor": confidence_floor,
        "retries_used": result.retries_used,
        "elapsed_seconds": round(result.elapsed_seconds, 3),
        "blueprint": _blueprint_to_dict(result.blueprint),
        "review": _review_to_dict(result.review),
        "handoff": handoff_dict,
    }

    # Optionally render the grounded blueprint straight to a .docx, closing the
    # gap where the pipeline produced content but no actual document.
    if render_docx and result.blueprint is not None:
        try:
            from tools.word_tools import create_word_document_impl
            spec_dict = _blueprint_to_spec_dict(result.blueprint, title, subtitle, doc_type)
            render_res = await create_word_document_impl(
                json.dumps(spec_dict),
                output_filename=output_filename or "agent_document.docx",
            )
            payload["render"] = json.loads(render_res)
        except Exception as exc:  # rendering is best-effort; keep the envelope
            logger.exception("generate_document_with_agents: render failed")
            payload["render"] = {"success": False, "error": str(exc)}

    return json.dumps(payload, default=str)
