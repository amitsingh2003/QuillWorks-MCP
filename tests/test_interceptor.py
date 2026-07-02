"""
tests/test_interceptor.py – Tests for core/security_interceptor.py.

Covers all 8 threat-detection categories:
  1. Rate limiting
  2. Path traversal
  3. System path access
  4. Shell injection
  5. Dangerous extensions
  6. Exec-tool safety
  7. Dangerous content (XSS etc.)
  8. Secrets in arguments
"""

from __future__ import annotations

import pytest

from core.security_interceptor import (
    SecurityInterceptor,
    ThreatLevel,
    ThreatVerdict,
)


@pytest.fixture
def interceptor():
    return SecurityInterceptor(audit_size=100)


# ── 1. Rate limiting ─────────────────────────────────────────────────────────

def test_rate_limit_flags_review(interceptor: SecurityInterceptor):
    """Exceeding rate limit per tool raises REVIEW."""
    for _ in range(31):
        v = interceptor.classify("create_word_document", {})
    assert v.level == ThreatLevel.REVIEW
    assert any("rate" in r.lower() for r in v.reasons)


def test_safe_tool_still_rate_limited(interceptor: SecurityInterceptor):
    """Even safe tools are rate-checked."""
    for _ in range(31):
        v = interceptor.classify("health_check", {})
    assert v.level == ThreatLevel.REVIEW


# ── 2. Path traversal ────────────────────────────────────────────────────────

def test_path_traversal_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_path": "../../etc/passwd"})
    assert v.level == ThreatLevel.BLOCK
    assert any("traversal" in r.lower() for r in v.reasons)


def test_url_encoded_traversal(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_path": "%2e%2e/secret"})
    assert v.level == ThreatLevel.BLOCK


def test_null_byte_traversal(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_path": "file.docx\x00.exe"})
    assert v.level == ThreatLevel.BLOCK


# ── 3. System path access ────────────────────────────────────────────────────

def test_windows_system_path_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_path": "C:\\Windows\\System32\\test.docx"})
    assert v.level == ThreatLevel.BLOCK
    assert any("system" in r.lower() for r in v.reasons)


def test_program_files_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_path": "C:\\Program Files\\test.docx"})
    assert v.level == ThreatLevel.BLOCK


def test_unix_etc_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_path": "/etc/config"})
    assert v.level == ThreatLevel.BLOCK


# ── 4. Shell injection ───────────────────────────────────────────────────────

def test_shell_metachar_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("scan_workspace", {"workspace_path": "/tmp; rm -rf /"})
    assert v.level == ThreatLevel.BLOCK
    assert any("shell" in r.lower() or "injection" in r.lower() for r in v.reasons)


def test_command_substitution_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("scan_workspace", {"workspace_path": "$(whoami)"})
    assert v.level == ThreatLevel.BLOCK


def test_powershell_keyword_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("scan_workspace", {"workspace_path": "powershell -c Get-Process"})
    assert v.level == ThreatLevel.BLOCK


def test_python_import_injection_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("scan_workspace", {"workspace_path": "__import__('os').system('rm -rf /')"})
    assert v.level == ThreatLevel.BLOCK


# ── 5. Dangerous extensions ──────────────────────────────────────────────────

def test_exe_extension_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_filename": "payload.exe"})
    assert v.level == ThreatLevel.BLOCK
    assert any("extension" in r.lower() for r in v.reasons)


def test_macro_extension_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_filename": "report.docm"})
    assert v.level == ThreatLevel.BLOCK


def test_ps1_extension_blocked(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"output_filename": "script.ps1"})
    assert v.level == ThreatLevel.BLOCK


# ── 6. Safe tools bypass deep checks ─────────────────────────────────────────

def test_safe_tool_skips_deep_checks(interceptor: SecurityInterceptor):
    """Safe tools (read-only) skip content checks — only rate limiting applies."""
    v = interceptor.classify("health_check", {"path": "C:\\Windows\\System32"})
    assert v.level == ThreatLevel.SAFE


# ── 7. Dangerous content ─────────────────────────────────────────────────────

def test_xss_script_tag_review(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"content_json": '<script>alert("xss")</script>'})
    assert v.level in (ThreatLevel.REVIEW, ThreatLevel.BLOCK)


def test_javascript_protocol_review(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"content_json": "javascript:void(0)"})
    assert v.level in (ThreatLevel.REVIEW, ThreatLevel.BLOCK)


def test_null_byte_in_content(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"content_json": "clean\x00hidden"})
    assert v.level in (ThreatLevel.REVIEW, ThreatLevel.BLOCK)


# ── 8. Secrets in arguments ──────────────────────────────────────────────────

def test_password_in_args_review(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"content_json": "password=SuperSecret123!"})
    assert v.level in (ThreatLevel.REVIEW, ThreatLevel.BLOCK)
    assert any("secret" in r.lower() for r in v.reasons)


def test_private_key_in_args_review(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {
        "content_json": "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAK...\n-----END RSA PRIVATE KEY-----"
    })
    assert v.level in (ThreatLevel.REVIEW, ThreatLevel.BLOCK)


def test_api_key_in_args_review(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {"content_json": "api_key=sk_live_abcdefghijklmnop"})
    assert v.level in (ThreatLevel.REVIEW, ThreatLevel.BLOCK)


# ── Audit log ────────────────────────────────────────────────────────────────

def test_audit_log_records_verdicts(interceptor: SecurityInterceptor):
    interceptor.classify("health_check", {})
    interceptor.classify("create_word_document", {"workspace_path": "../../etc/passwd"})
    log = interceptor.get_audit_log()
    assert len(log) == 2
    # Newest first: block then safe
    assert log[0]["level"] == "block"
    assert log[1]["level"] == "safe"


def test_audit_log_ring_buffer(interceptor: SecurityInterceptor):
    """Audit log respects max size."""
    small = SecurityInterceptor(audit_size=3)
    for i in range(5):
        small.classify("health_check", {"i": str(i)})
    assert len(small.get_audit_log()) == 3


def test_threat_summary(interceptor: SecurityInterceptor):
    interceptor.classify("health_check", {})
    interceptor.classify("create_word_document", {"output_path": "../../hack"})
    summary = interceptor.get_threat_summary()
    assert summary["total_calls_inspected"] == 2
    assert summary["blocked"] >= 1
    assert summary["safe"] >= 1


# ── Clean inputs pass ────────────────────────────────────────────────────────

def test_normal_word_doc_passes(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_word_document", {
        "output_path": "C:\\Users\\John\\Downloads\\report.docx",
        "content_json": '{"title": "Monthly Report", "sections": []}'
    })
    assert v.level == ThreatLevel.SAFE


def test_normal_ppt_passes(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_ppt_document", {
        "output_path": "C:\\Users\\Jane\\Desktop\\deck.pptx",
    })
    assert v.level == ThreatLevel.SAFE


def test_normal_excel_passes(interceptor: SecurityInterceptor):
    v = interceptor.classify("create_excel_document", {
        "output_path": "D:\\Projects\\data.xlsx",
    })
    assert v.level == ThreatLevel.SAFE
