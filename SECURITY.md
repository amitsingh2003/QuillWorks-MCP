# Security Policy

## Supported Versions

| Version | Supported |
|---------|-----------|
| 2.x     | ✓         |
| < 2.0   | ✗         |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, email the maintainers privately (or use GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).

Include:
- A clear description of the issue.
- A minimal reproduction (tool call, spec JSON, or workspace structure).
- The version of `ms-office-automation-mcp`, Python, and Windows.

You can expect:
- An acknowledgement within 3 business days.
- A triage decision (accept / decline / need more info) within 7 business days.
- A coordinated disclosure timeline if the issue is accepted.

## Security Model

The server is designed to be safe to expose to an LLM with broad tool access.
Multiple defense layers are documented in the README's **Security** section
and implemented in:

- `core/security_interceptor.py` — runtime threat detection on every tool
  call (path traversal, shell injection, rate limiting, dangerous extensions,
  secret patterns).
- `core/sandbox.py` — path validation, template macro blocking, spec size
  limits, output directory allow-listing.
- `renderers/com_*.py` — `AutomationSecurity = 3` disables macro execution
  in all Office applications.
- `core/security_interceptor.audit_log` — persistent log of all blocked,
  flagged, and high-risk events (queryable via `security_audit_log` MCP tool).

## Out of Scope

The following are intentional design choices, not vulnerabilities:

- The server reads files from any directory the user grants via
  `workspace_path`. This is the entire point of the tool.
- The server writes to `~/Downloads` by default. Change via `OUTPUT_DIR`.
- The server opens generated documents in their native Office app on save
  (`_auto_open_file`). Disable by setting `MS_MCP_AUTO_OPEN=0`.
