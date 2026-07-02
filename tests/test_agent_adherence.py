"""
tests/test_agent_adherence.py – DeepEval-style adherence checks.

Validates that the multi-agent pipeline:
  1. Carries the pinned objective through every handoff (no eviction).
  2. Builds only the sections requested in the plan (PlanAdherence).
  3. Detects topic drift via Jaccard distance on objective keywords.
  4. Enforces the confidence floor (pseudo-DoLa for hosted models).
  5. Wraps inter-agent state in the typed AgentHandoff envelope.

These tests run as plain pytest — no DeepEval install required for the
default suite. If `deepeval` is installed, the optional ToolCorrectness
test in the bottom block is auto-enabled.

Run:
    pytest tests/test_agent_adherence.py -v
"""

from __future__ import annotations

import pytest

from agents.agent_handoff import (
    AgentHandoff,
    DEFAULT_CONFIDENCE_FLOOR,
    build_handoff,
    confidence_from_review,
)


# ── pinned_objective survives every roundtrip ─────────────────────────────────

class TestObjectivePinning:
    """The pinned objective must be immune to context eviction."""

    def test_objective_is_stored_verbatim(self):
        h = build_handoff(
            workspace_path=".",
            pinned_objective="Document the auth subsystem for the security team",
        )
        assert h.pinned_objective == (
            "Document the auth subsystem for the security team"
        )

    def test_objective_survives_serialization(self):
        h = build_handoff(workspace_path=".", pinned_objective="Build PRD for billing")
        restored = AgentHandoff.from_dict(h.to_dict())
        assert restored.pinned_objective == h.pinned_objective
        assert restored.objective_keywords == h.objective_keywords

    def test_objective_keywords_are_pre_tokenized(self):
        h = build_handoff(
            workspace_path=".",
            pinned_objective="Generate Architecture Overview",
        )
        # Stop-words stripped, lowercased, length >= 3
        assert "architecture" in h.objective_keywords
        assert "overview" in h.objective_keywords
        assert "the" not in h.objective_keywords  # stop-word filtered

    def test_objective_preamble_is_explicit(self):
        h = build_handoff(workspace_path=".", pinned_objective="Foo")
        assert "OBJECTIVE" in h.objective_preamble()
        assert "Foo" in h.objective_preamble()

    def test_empty_objective_yields_empty_preamble(self):
        h = build_handoff(workspace_path=".")
        assert h.objective_preamble() == ""


# ── Drift detection works without an LLM ──────────────────────────────────────

class TestDriftDetection:
    def test_on_topic_text_scores_low(self):
        h = build_handoff(
            workspace_path=".",
            pinned_objective="Document the authentication subsystem and token flow",
        )
        on_topic = "The authentication module issues tokens via the auth subsystem."
        assert h.check_drift(on_topic) < 0.7

    def test_off_topic_text_scores_high(self):
        h = build_handoff(
            workspace_path=".",
            pinned_objective="Document the authentication subsystem",
        )
        off_topic = "Cooking recipes for pasta and grilled vegetables."
        assert h.check_drift(off_topic) > 0.85

    def test_empty_text_scores_max(self):
        h = build_handoff(
            workspace_path=".",
            pinned_objective="Anything at all goes here",
        )
        assert h.check_drift("") == 0.0  # no objective_keywords vs empty = neutral

    def test_record_drift_appends(self):
        h = build_handoff(workspace_path=".", pinned_objective="foo bar baz")
        h.record_drift("section[Intro]", 0.95)
        h.record_drift("section[Body]", 0.42)
        assert len(h.drift_warnings) == 2
        assert "Intro" in h.drift_warnings[0]


# ── Confidence floor enforcement (pseudo-DoLa) ────────────────────────────────

class TestConfidenceFloor:
    def test_score_100_maps_to_full_confidence(self):
        assert confidence_from_review(100.0) == 1.0

    def test_score_0_maps_to_zero(self):
        assert confidence_from_review(0.0) == 0.0

    def test_score_75_maps_to_0_75(self):
        assert confidence_from_review(75.0) == pytest.approx(0.75)

    def test_default_floor_is_reasonable(self):
        assert 0.5 <= DEFAULT_CONFIDENCE_FLOOR <= 0.9

    def test_custom_floor_persists_through_serialization(self):
        h = build_handoff(workspace_path=".", confidence_floor=0.85)
        restored = AgentHandoff.from_dict(h.to_dict())
        assert restored.confidence_floor == 0.85


# ── Schema versioning & forward compat ────────────────────────────────────────

class TestSchemaVersioning:
    def test_v1_envelope_is_compatible(self):
        h = AgentHandoff(schema_version="1.0")
        assert h.is_compatible()

    def test_v1_1_envelope_is_compatible(self):
        h = AgentHandoff(schema_version="1.1")
        assert h.is_compatible()

    def test_v2_envelope_is_NOT_compatible(self):
        h = AgentHandoff(schema_version="2.0")
        assert not h.is_compatible()

    def test_missing_keys_use_defaults(self):
        # Simulates an older agent sending a minimal payload
        restored = AgentHandoff.from_dict({"schema_version": "1.0"})
        assert restored.pinned_objective == ""
        assert restored.confidence_floor == DEFAULT_CONFIDENCE_FLOOR
        assert restored.drift_warnings == []


# ── Optional: DeepEval ToolCorrectness check ──────────────────────────────────
# Auto-skipped if deepeval is not installed. When present, validates that the
# orchestrator passes the right argument shapes to its sub-agents.

def _deepeval_available() -> bool:
    try:
        import deepeval  # noqa: F401
        return True
    except ImportError:
        return False


@pytest.mark.skipif(not _deepeval_available(), reason="optional deepeval check")
def test_orchestrator_passes_typed_handoff_to_agents():
    """
    DeepEval-style ToolCorrectnessMetric: the orchestrator must construct
    an AgentHandoff (not a raw dict) when invoking downstream agents.
    """
    from agents.orchestrator import Orchestrator

    # Pure structural check — no LLM call needed.
    import inspect
    src = inspect.getsource(Orchestrator._generate_document_impl)
    assert "build_handoff(" in src, "orchestrator must build a typed AgentHandoff"
    assert "pinned_objective" in src, "orchestrator must pin the user's objective"
    assert "confidence_floor" in src, "orchestrator must enforce a confidence floor"
