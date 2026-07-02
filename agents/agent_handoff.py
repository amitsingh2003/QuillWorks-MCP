"""
agents/agent_handoff.py – Typed, versioned inter-agent context envelope.

Replaces ad-hoc dict passing between context_agent → builder_agent →
reviewer_agent.  Using a typed dataclass makes the contract between agents
explicit, serialisable, and forward-compatible via ``schema_version``.

Design goals:
  - Compact: RECOMP-compressed summary (≤ 4 096 chars) keeps token budgets low.
  - Grounded: ``verified_symbols`` comes from VerificationEngine so builders
    can cross-check hallucinations at write-time.
  - Traceable: ``job_id`` ties spans in OTEL / logs to the originating request.
  - Drift-resistant: ``pinned_objective`` rides every handoff and is immune
    to eviction (the agent's north star). ``check_drift()`` exposes a cheap
    keyword-overlap signal callers can use to detect topic drift across
    long retry loops without needing an LLM call.

Usage::

    from agents.agent_handoff import AgentHandoff, build_handoff

    handoff = build_handoff(
        workspace_path=".",
        job_id="abc-123",
        pinned_objective="Generate an Architecture Overview for the API team",
        context_summary="…",
        key_facts=["uses FastMCP", "Python 3.14"],
        top_chunks=[{"heading": "Overview", "content": "…"}],
        rag_confidence=0.87,
        verified_symbols={"Orchestrator", "BuilderAgent"},
        graph_summary={"nodes": 42, "edges": 18},
    )
    serialised = handoff.to_dict()          # safe to pass to any agent
    restored   = AgentHandoff.from_dict(serialised)
    drift_pct  = handoff.check_drift(text)  # 0.0 = on topic, 1.0 = total drift
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any


# Bump this when the schema changes in a backward-incompatible way.
_CURRENT_SCHEMA_VERSION = "1.1"

# Default confidence floor — below this score the orchestrator should
# trigger a re-plan rather than accept the agent's output.
DEFAULT_CONFIDENCE_FLOOR = 0.70

# Tokens stripped before keyword overlap is computed (stop-word noise).
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "have", "in", "into", "is", "it", "its", "of", "on", "or", "that", "the",
    "this", "to", "was", "were", "will", "with", "you", "your", "we", "our",
    "i", "they", "them", "their", "what", "which", "who", "why", "how", "all",
    "any", "some", "if", "but", "not", "no", "so", "do", "does", "did",
    "can", "could", "should", "would", "may", "might", "must", "shall",
    "about", "than", "then", "there", "here", "out", "up", "down", "more",
    "most", "other", "such", "only", "own", "same", "very",
})

_WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{2,}")


def _tokenize(text: str) -> set[str]:
    """Lowercase, dedupe, drop stop-words. Used by drift detection."""
    if not text:
        return set()
    return {
        tok.lower() for tok in _WORD_RE.findall(text)
        if tok.lower() not in _STOPWORDS
    }


@dataclass
class AgentHandoff:
    """
    Versioned context envelope passed between agents in the pipeline.

    All fields are optional / have safe defaults so agents can be called
    with a partial handoff when only some data is available.

    Schema 1.1 additions:
      - pinned_objective: the user's original ask, immune to eviction
      - objective_keywords: pre-tokenized keywords for fast drift checks
      - confidence_floor: minimum acceptable score (0.0–1.0); below this
        the orchestrator triggers a re-plan instead of accepting output
      - drift_warnings: append-only log of detected drift events
    """

    # ── Meta ──────────────────────────────────────────────────────────────
    schema_version: str = _CURRENT_SCHEMA_VERSION
    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    workspace_path: str = ""

    # ── Goal anchor (the "north star" — never evicted) ───────────────────
    pinned_objective: str = ""
    objective_keywords: set[str] = field(default_factory=set)

    # ── Compressed context (RECOMP output) ────────────────────────────────
    context_summary: str = ""        # max 4 096 chars
    key_facts: list[str] = field(default_factory=list)  # extracted from Zep

    # ── RAG evidence ──────────────────────────────────────────────────────
    top_chunks: list[dict[str, Any]] = field(default_factory=list)  # max 20
    rag_confidence: float = 0.0

    # ── Verification metadata ─────────────────────────────────────────────
    verified_symbols: set[str] = field(default_factory=set)
    graph_summary: dict[str, Any] = field(default_factory=dict)

    # ── Quality gates (pseudo-DoLa for hosted models) ─────────────────────
    confidence_floor: float = DEFAULT_CONFIDENCE_FLOOR
    drift_warnings: list[str] = field(default_factory=list)

    # ── Schema helpers ────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a plain dict (JSON-safe)."""
        return {
            "schema_version": self.schema_version,
            "job_id": self.job_id,
            "workspace_path": self.workspace_path,
            "pinned_objective": self.pinned_objective,
            "objective_keywords": sorted(self.objective_keywords),
            "context_summary": self.context_summary,
            "key_facts": list(self.key_facts),
            "top_chunks": self.top_chunks,
            "rag_confidence": self.rag_confidence,
            "verified_symbols": sorted(self.verified_symbols),
            "graph_summary": self.graph_summary,
            "confidence_floor": self.confidence_floor,
            "drift_warnings": list(self.drift_warnings),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentHandoff":
        """Reconstruct from a plain dict; tolerant of missing keys."""
        return cls(
            schema_version=data.get("schema_version", _CURRENT_SCHEMA_VERSION),
            job_id=data.get("job_id", str(uuid.uuid4())),
            workspace_path=data.get("workspace_path", ""),
            pinned_objective=data.get("pinned_objective", ""),
            objective_keywords=set(data.get("objective_keywords", [])),
            context_summary=data.get("context_summary", ""),
            key_facts=list(data.get("key_facts", [])),
            top_chunks=list(data.get("top_chunks", [])),
            rag_confidence=float(data.get("rag_confidence", 0.0)),
            verified_symbols=set(data.get("verified_symbols", [])),
            graph_summary=dict(data.get("graph_summary", {})),
            confidence_floor=float(data.get("confidence_floor", DEFAULT_CONFIDENCE_FLOOR)),
            drift_warnings=list(data.get("drift_warnings", [])),
        )

    # ── Convenience ───────────────────────────────────────────────────────

    def is_compatible(self) -> bool:
        """Return True if this envelope is schema-compatible with the running version."""
        major = self.schema_version.split(".")[0]
        return major == _CURRENT_SCHEMA_VERSION.split(".")[0]

    def truncate_summary(self, max_chars: int = 4096) -> None:
        """Ensure context_summary stays within the token budget."""
        if len(self.context_summary) > max_chars:
            self.context_summary = self.context_summary[:max_chars]

    def top_n_chunks(self, n: int = 20) -> list[dict[str, Any]]:
        """Return at most *n* top chunks (caller may trim before passing to LLMs)."""
        return self.top_chunks[:n]

    # ── Drift detection (cheap, no LLM call) ──────────────────────────────

    def check_drift(self, text: str) -> float:
        """
        Return a drift score in [0.0, 1.0] for *text* against the
        pinned objective. 0.0 = perfectly on topic, 1.0 = no overlap.

        Uses the *overlap coefficient* against the objective keywords —
        i.e. ``1 - |objective ∩ text| / |objective|``. This is asymmetric
        on purpose: we only care how much of the objective is reflected
        in the text, not how much extra material the text introduces.
        Fast (O(n)), requires no model call. Callers can compare against
        a threshold (e.g. > 0.85) and append to ``drift_warnings``.
        """
        if not self.objective_keywords or not text:
            return 0.0
        text_tokens = _tokenize(text)
        if not text_tokens:
            return 1.0
        overlap = self.objective_keywords & text_tokens
        return 1.0 - (len(overlap) / len(self.objective_keywords))

    def record_drift(self, source: str, score: float) -> None:
        """Append a drift event to the warnings log (caller decides threshold)."""
        self.drift_warnings.append(f"{source}: drift={score:.2f}")

    def objective_preamble(self) -> str:
        """
        Return a short prompt-friendly preamble agents can prepend to any
        LLM call or section template. Safe to include in span attributes too.
        """
        if not self.pinned_objective:
            return ""
        return f"[OBJECTIVE — do not deviate] {self.pinned_objective}"


def build_handoff(
    workspace_path: str,
    job_id: str | None = None,
    pinned_objective: str = "",
    context_summary: str = "",
    key_facts: list[str] | None = None,
    top_chunks: list[dict[str, Any]] | None = None,
    rag_confidence: float = 0.0,
    verified_symbols: set[str] | None = None,
    graph_summary: dict[str, Any] | None = None,
    confidence_floor: float = DEFAULT_CONFIDENCE_FLOOR,
) -> AgentHandoff:
    """
    Factory function for creating an ``AgentHandoff``.

    Automatically caps ``context_summary`` and ``top_chunks`` to safe limits
    and pre-tokenizes the pinned objective for cheap drift detection.
    """
    handoff = AgentHandoff(
        job_id=job_id or str(uuid.uuid4()),
        workspace_path=workspace_path,
        pinned_objective=pinned_objective,
        objective_keywords=_tokenize(pinned_objective),
        context_summary=context_summary,
        key_facts=list(key_facts or []),
        top_chunks=list(top_chunks or [])[:20],
        rag_confidence=rag_confidence,
        verified_symbols=set(verified_symbols or []),
        graph_summary=dict(graph_summary or {}),
        confidence_floor=confidence_floor,
    )
    handoff.truncate_summary()
    return handoff


# ── Confidence helpers (pseudo-DoLa for hosted-model setups) ──────────────────

def confidence_from_review(overall_score: float) -> float:
    """
    Convert a reviewer's 0–100 score into a 0.0–1.0 confidence proxy.

    We can't see logprobs of hosted models (Copilot, Claude), so we use the
    reviewer's combined verification + quality score as the closest available
    signal. Below ``confidence_floor`` the orchestrator triggers a retry.
    """
    return max(0.0, min(1.0, overall_score / 100.0))


__all__ = [
    "AgentHandoff",
    "DEFAULT_CONFIDENCE_FLOOR",
    "build_handoff",
    "confidence_from_review",
]
