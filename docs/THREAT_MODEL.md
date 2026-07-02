# Threat Model — MS Office Automation MCP Server

**Version:** 1.0  
**Date:** 2026-06-08  
**Methodology:** STRIDE  
**Status:** Approved

---

## Executive Summary

The MS Office Automation MCP Server runs as a local process on the user's Windows machine. It has no outbound network calls during document generation — all processing (workspace scanning, RAG indexing, COM rendering) is 100% local.

The primary threat actor is the **LLM agent** itself, which is the only caller of the 45 MCP tools. The LLM processes untrusted workspace content (source code, README files, etc.) that may contain adversarial text designed to manipulate the agent's tool calls — this is the **prompt injection** vector. All other vectors (network, credentials) are secondary.

---

## Trust Boundaries

```
┌─────────────────────────────────────────────────────────────────┐
│  UNTRUSTED ZONE                                                 │
│                                                                 │
│  ┌──────────────────┐       ┌───────────────────────────────┐  │
│  │  LLM Provider    │       │  Workspace Files              │  │
│  │  (Claude/GPT)    │       │  (*.py, *.md, README, etc.)   │  │
│  │                  │       │  MAY CONTAIN INJECTED TEXT    │  │
│  └────────┬─────────┘       └───────────────┬───────────────┘  │
│           │ MCP stdio/HTTP                  │ read by scanner   │
│           │ (tool calls)                    │                   │
└───────────┼─────────────────────────────────┼───────────────────┘
            │                                 │
┌───────────▼─────────────────────────────────▼───────────────────┐
│  MCP SERVER PROCESS (trusted)                                   │
│                                                                 │
│  SecurityInterceptor → Tool Handler → COM/Filesystem            │
│                                                                 │
│  ~/.ms-word-mcp/  (cache, logs, LMDB, embeddings)               │
│  ~/Downloads/      (approved documents)                         │
│  %TEMP%/           (preview staging area)                       │
└─────────────────────────────────────────────────────────────────┘
```

**Trust levels:**
- **Trusted:** The MCP server process itself, the user's local filesystem ACLs, the OS.
- **Partially trusted:** LLM agent calls (authenticated if Bearer token is set; assumed legitimate but may carry injected payloads from workspace content).
- **Untrusted:** Workspace file content, remote GitHub repos, any data that originates outside the server process.

---

## Out of Scope

- Physical access to the machine
- OS-level compromise (root/admin malware)
- LLM provider infrastructure security
- Network layer attacks (the server only listens on 127.0.0.1 by default)

---

## STRIDE Threat Table

### S — Spoofing

| # | Threat | Affected Component | Existing Mitigation | Residual Risk |
|---|--------|-------------------|---------------------|---------------|
| S1 | A malicious process on the same machine spoofs MCP tool calls over stdio, pretending to be the LLM agent. | `main.py` stdio transport | stdio is a direct pipe between the parent process (LLM client) and MCP server; no separate auth needed for stdio. | **Low** — requires local process-level access, which is OS-level compromise (out of scope). |
| S2 | A network attacker calls the HTTP API (server.py) without credentials, impersonating an authorized caller. | `server.py` auth middleware | Bearer token authentication (`API_BEARER_TOKEN`). Optional RBAC token scopes (read/generate). Per-IP rate limiting (120 req/min). | **Low** when `API_BEARER_TOKEN` is set. **Medium** if left unset on a non-loopback binding. |
| S3 | Injected workspace content causes the LLM to call tools with attacker-controlled arguments, spoofing a legitimate user action. | All tools via `SecurityInterceptor` | `SecurityInterceptor` blocks path traversal, system paths, shell injection, and prompt injection patterns in all tool arguments before execution. | **Medium** — the interceptor catches known patterns; novel injection variants may still pass. |

---

### T — Tampering

| # | Threat | Affected Component | Existing Mitigation | Residual Risk |
|---|--------|-------------------|---------------------|---------------|
| T1 | Attacker modifies the RAG startup cache (LMDB/JSON) to inject malicious content that survives restarts. | `cache/startup_cache.py` | SHA-256 checksum integrity check on load. Legacy pickle fallback removed (replaced with JSON). Corrupt or tampered cache is rejected and rebuilt from source. | **Low** |
| T2 | Attacker modifies workspace files between scan and document generation to change the output content. | `tools/workspace_tools.py` | mtime-based cache invalidation detects changed files. Incremental scan manifest (`ScanDelta`) tracks modifications. No TOCTOU guarantee (Windows filesystem limitation). | **Medium** — the window between scan and generation is short but non-zero. |
| T3 | Injected content in a workspace file tampers with the DocumentSpec JSON before it reaches the COM renderer. | `core/security_interceptor.py` | Dangerous content patterns (`_DANGEROUS_CONTENT_PATTERNS`, `_CONTENT_CMD_EXEC_PATTERNS`, `_PROMPT_INJECTION_PATTERNS`) are checked on all `content_json` arguments. | **Medium** — the COM renderer processes trusted Office content, but content is LLM-generated from untrusted sources. |

---

### R — Repudiation

| # | Threat | Affected Component | Existing Mitigation | Residual Risk |
|---|--------|-------------------|---------------------|---------------|
| R1 | An attacker generates a malicious document and disputes it was created through this server. | Audit log | Persistent JSONL audit log at `~/.ms-word-mcp/logs/security_audit.jsonl` records all BLOCK and REVIEW verdicts with timestamps and argument summaries. | **Low** for security events. **Medium** for SAFE events (not all calls are logged). |
| R2 | A malicious LLM agent deletes the audit log to cover its tracks. | `_AUDIT_LOG_PATH` | Log directory is under the user's home (`~/.ms-word-mcp/logs/`). The MCP server process does not expose a "delete audit log" tool. | **Low** — requires direct filesystem access outside MCP tools. |

---

### I — Information Disclosure

| # | Threat | Affected Component | Existing Mitigation | Residual Risk |
|---|--------|-------------------|---------------------|---------------|
| I1 | Workspace scan returns secrets (API keys, passwords) from source files to the LLM agent. | `tools/workspace_tools.py` | `SECRETS_FILENAMES` blocklist excludes `.env`, credential files. `core/sandbox.redact_secrets()` redacts key patterns from file content before it leaves the scanner. | **Medium** — regex-based redaction may miss non-standard secret formats. |
| I2 | LanceDB embedding cache key (SHA-256 of content) leaks file content hashes via a timing side channel. | `cache/embedding_engine.py` | Hashes are content-addressed — knowing the hash reveals nothing without the original content. Cache is local-only. | **Low** |
| I3 | HTTP API error responses reveal server internals (stack traces, file paths, OS info). | `server.py` endpoints | FastAPI returns structured error objects via `_parse_or_raise`. Server version header removed by middleware. | **Low** — stack traces are logged server-side, not returned to callers. |
| I4 | Preview documents in `%TEMP%` are readable by other local processes before the user approves them. | `tools/preview_tools.py` | Preview directory restricted to `0o700` (owner-only) on POSIX. Windows TEMP is per-user by default. Stale previews cleaned on startup. | **Medium** on Windows (TEMP ACLs vary by configuration). |

---

### D — Denial of Service

| # | Threat | Affected Component | Existing Mitigation | Residual Risk |
|---|--------|-------------------|---------------------|---------------|
| D1 | Attacker submits a very large workspace path containing millions of files, causing unbounded scan time and memory. | `scan_workspace_impl` | `max_files_to_scan` config (default 200). `max_file_size_kb` per-file cap. | **Low** |
| D2 | Attacker calls tools in a tight loop to exhaust COM STA threads. | COM thread pool | `SecurityInterceptor` rate limiter (30 calls/min per tool). COM STA pool is bounded. | **Low** |
| D3 | HTTP API client sends a giant request body (e.g., 100 MB `content_json`). | `server.py` | Request body size cap: 10 MB hard limit enforced before auth check. | **Low** |
| D4 | FAISS or RAPTOR indexing hangs indefinitely, blocking startup. | `cache/rag_engine.py` | FAISS wrapped in `ThreadPoolExecutor` with 30s timeout. RAPTOR wrapped with 120s timeout in daemon thread. | **Low** |
| D5 | LLM agent triggers unbounded memory growth by indexing thousands of large files. | `cache/rag_engine.py` | `max_memory_mb` config (default 2048 MB) — FAISS indexing is skipped when RSS exceeds the cap. `max_chunks_per_file` / `hybrid_max_chunks_total` bounds. | **Low** |

---

### E — Elevation of Privilege

| # | Threat | Affected Component | Existing Mitigation | Residual Risk |
|---|--------|-------------------|---------------------|---------------|
| E1 | Injected `workspace_path` pointing to `C:\Windows\System32` allows reading system files. | `core/sandbox.validate_workspace_path` | `_BLOCKED_WINDOWS_ROOTS` blocklist rejects system paths. `workspace_path="."` resolves to CWD — guard added to block MCP install dir. | **Low** |
| E2 | Injected `output_filename` with path traversal (`../../secrets.docx`) writes a file outside Downloads. | `SecurityInterceptor._check_traversal` | Path traversal patterns detected and blocked at BLOCK level. Output path is resolved + validated against `output_dir`. | **Low** |
| E3 | LLM agent calls `open_document` with a `.exe` or `.bat` file to execute arbitrary code via `ShellExecute`. | `SecurityInterceptor._check_exec_safety` | `_DANGEROUS_EXTENSIONS` blocklist covers all executable types. `open_document` only opens safe document file types. | **Low** |
| E4 | LLM agent calls `scan_workspace` on a path belonging to another tenant, exfiltrating their code. | `tools/workspace_tools.py` | `tenant_isolation_enabled` + `tenant_root_dir` config enforces path containment when multi-tenant mode is activated. | **Low** when enabled. **Medium** in default single-tenant mode (by design — all paths are accessible). |

---

## Recommended Next Steps

1. **S3 / T3**: Add a sandboxed document preview renderer to verify generated content before it reaches COM.
2. **I1**: Upgrade secret redaction to use a secrets-scanner library (e.g., `detect-secrets`) rather than regex patterns alone.
3. **I4**: Add ACL hardening for the preview directory on Windows using `icacls`.
4. **R1**: Add SAFE-level tool call logging (currently only BLOCK/REVIEW are persisted) with configurable verbosity.
