"""
Property-based tests for the security interceptor.

These tests use Hypothesis to verify invariants that must hold for
ALL possible inputs, not just the cases we think to test manually.

Run with:
    pytest tests/property/test_security_hypothesis.py -v
"""
from __future__ import annotations

import pytest
from hypothesis import given, settings, assume, HealthCheck
from hypothesis import strategies as st

from core.security_interceptor import SecurityInterceptor, ThreatLevel


# ── Fixtures ───────────────────────────────────────────────────────────────────

@pytest.fixture
def interceptor() -> SecurityInterceptor:
    """Fresh interceptor for each test (no shared rate-limit state)."""
    return SecurityInterceptor(audit_size=100)


# ── Invariant: classify() never raises ────────────────────────────────────────

@given(
    tool_name=st.text(min_size=0, max_size=80),
    kwargs=st.dictionaries(
        keys=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd", "Ps"))),
        values=st.text(max_size=300),
        max_size=10,
    ),
)
@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
def test_classify_never_raises(tool_name: str, kwargs: dict) -> None:
    """classify() must not raise for any string tool name and kwargs."""
    interceptor = SecurityInterceptor(audit_size=100)
    verdict = interceptor.classify(tool_name, kwargs)
    # Must always return a ThreatVerdict with a valid level
    assert isinstance(verdict.level, ThreatLevel)
    assert verdict.tool_name == tool_name


# ── Invariant: safe tools only get SAFE or REVIEW (rate-limit) ────────────────

_SAFE_TOOL_NAMES = [
    "health_check",
    "get_server_metrics",
    "list_recent_documents",
    "list_themes",
    "list_all_documents",
    "get_progress",
    "list_jobs",
    "security_audit_log",
]


@given(tool_name=st.sampled_from(_SAFE_TOOL_NAMES))
@settings(max_examples=50)
def test_safe_tools_cannot_be_blocked(tool_name: str) -> None:
    """Read-only safe tools should never be BLOCKED regardless of kwargs."""
    interceptor = SecurityInterceptor(audit_size=100)
    for _ in range(5):  # multiple calls to avoid rate-limit interference
        verdict = interceptor.classify(tool_name, {})
        assert verdict.level in (ThreatLevel.SAFE, ThreatLevel.REVIEW), (
            f"{tool_name} returned BLOCK — safe tools should never be blocked"
        )


# ── Invariant: path traversal always blocked ──────────────────────────────────

_PATH_KEYS = ["workspace_path", "file_path", "source_path", "output_filename", "template_path"]


@given(
    path_key=st.sampled_from(_PATH_KEYS),
    suffix=st.text(min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"))),
)
@settings(max_examples=100)
def test_path_traversal_always_blocked(path_key: str, suffix: str) -> None:
    """Arguments with ../ in path-type keys must always yield BLOCK."""
    interceptor = SecurityInterceptor(audit_size=100)
    traversal_value = f"../../../{suffix}"
    verdict = interceptor.classify("create_word_document", {path_key: traversal_value})
    assert verdict.level == ThreatLevel.BLOCK, (
        f"Path traversal in '{path_key}' should be BLOCK, got {verdict.level}"
    )


# ── Invariant: Windows system paths always blocked ────────────────────────────

@pytest.mark.parametrize("system_path", [
    "C:\\Windows\\System32\\cmd.exe",
    "C:\\Windows\\system32\\calc.exe",
    "C:\\Program Files\\Microsoft Office\\root\\Office16\\WINWORD.EXE",
    "/etc/passwd",
    "/usr/bin/python3",
])
def test_system_paths_always_blocked(system_path: str) -> None:
    """Windows system paths and /etc/ paths must always yield BLOCK."""
    interceptor = SecurityInterceptor(audit_size=100)
    for key in ("workspace_path", "file_path"):
        verdict = interceptor.classify("scan_workspace", {key: system_path})
        assert verdict.level == ThreatLevel.BLOCK, (
            f"System path in '{key}' should be BLOCK, got {verdict.level}: {system_path}"
        )


# ── Invariant: safe filenames are not blocked for extensions ─────────────────

@given(
    name=st.from_regex(r"[a-zA-Z0-9_\-]{1,50}\.(docx|pptx|xlsx)", fullmatch=True),
)
@settings(max_examples=100)
def test_safe_document_filenames_not_blocked(name: str) -> None:
    """Safe Office document filenames should not be blocked on extension alone."""
    interceptor = SecurityInterceptor(audit_size=100)
    verdict = interceptor.classify("create_word_document", {"output_filename": name, "content_json": "{}"})
    # Safe filenames should not trigger BLOCK — may trigger REVIEW for other reasons
    # but the extension check alone should not block .docx/.pptx/.xlsx
    if verdict.level == ThreatLevel.BLOCK:
        # Verify the block is NOT due to the filename extension
        ext_related = any("extension" in r.lower() or "dangerous" in r.lower() for r in verdict.reasons)
        assert not ext_related, (
            f"Safe filename '{name}' was blocked due to extension: {verdict.reasons}"
        )


# ── Invariant: rate limiting triggers after sustained rapid calls ─────────────

def test_rate_limit_triggers_eventually() -> None:
    """Calling the same tool >30 times/min should trigger at least one REVIEW."""
    interceptor = SecurityInterceptor(audit_size=100)
    levels = []
    for _ in range(35):
        verdict = interceptor.classify("create_word_document", {"content_json": "{}", "output_filename": "test.docx"})
        levels.append(verdict.level)
    # At least one call should be REVIEW (rate-limited)
    assert ThreatLevel.REVIEW in levels, (
        "Rate limiter did not trigger after 35 rapid calls"
    )


# ── Invariant: verdict contains the tool_name passed in ───────────────────────

@given(tool_name=st.text(min_size=1, max_size=50))
@settings(max_examples=50)
def test_verdict_carries_tool_name(tool_name: str) -> None:
    """ThreatVerdict.tool_name must equal the tool_name that was classified."""
    interceptor = SecurityInterceptor(audit_size=100)
    verdict = interceptor.classify(tool_name, {})
    assert verdict.tool_name == tool_name
