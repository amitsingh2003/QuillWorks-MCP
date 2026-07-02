# ADR 004 — Local-first architecture: zero network calls during generation

**Status:** Accepted  
**Date:** 2026-06-08  
**Deciders:** MAQ Software engineering team

---

## Context

Enterprise customers using AI code assistants have strict requirements around data sovereignty — source code cannot be sent to cloud services without explicit authorization. At the same time, document generation from a codebase requires deep understanding of that codebase.

Two architectural options existed:

| Option | Data Flow | Risk |
|--------|-----------|------|
| **Cloud-assisted generation** | Codebase content sent to cloud API for summarization and generation | Source code leaves the machine — unacceptable for most enterprise policies |
| **Local-first** | All analysis (RAG, AST, graph) runs locally; only the AI-generated document spec reaches the LLM API | Source code never leaves the machine |

---

## Decision

Adopt a **local-first architecture** where the MCP server performs all heavy analysis locally:

1. **Workspace scanning** — parallel file I/O with thread pool, DuckDB cache (local)
2. **RAG indexing** — BM25 + FAISS + TF-IDF built and queried locally
3. **AST parsing** — Tree-sitter runs locally for 15+ languages
4. **Code graph** — NetworkX symbol dependency graph built locally
5. **Document rendering** — Microsoft Office COM runs locally

The only data that travels externally is the **AI-generated document specification** (a structured JSON outline), which is produced by the LLM agent from the compressed scan summary. This is sent by the **LLM agent host** (e.g., Claude Desktop), not by this server.

---

## Consequences

**Positive:**
- Compliance-safe by design. Passes enterprise security reviews without requiring network policy exceptions for source code.
- Works fully offline / air-gapped after first setup (only `fastembed` model download requires internet access, and it can be pre-provisioned).
- No per-document API cost attributable to this server. The only API cost is the LLM inference call made by the agent host.
- Startup cache (LMDB) and incremental scan manifest make repeat document generation fast even for large codebases.

**Negative:**
- Requires meaningful local compute. Large codebases (50k+ files) take longer to index than a cloud call would. Mitigated by:
  - Startup cache persists index state across restarts
  - Incremental scan only re-indexes changed files
  - Tiered scan pipeline (planned for v2.1): lightweight context-header-only first pass for simple requests

**Neutral:**
- The "local-first" constraint shapes all future feature decisions. Any feature that requires sending workspace content to an external service must be explicitly opt-in and clearly documented in `DATA_RESIDENCY.md`.
