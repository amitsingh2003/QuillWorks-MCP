# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **PDF pipeline parity** — new `scan_and_preview_pdf` MCP tool that runs the
  full Word pipeline (hybrid RAG, quality gate, audience adaptation, Mermaid
  auto-diagrams) and renders the temp output via Typst instead of `.docx`.
- **PPT doc_type templates** — `_PPT_DOC_TYPE_TEMPLATES` maps 9 user-facing
  document types (Executive Briefing, HLD, LLD, Training Material, etc.) to
  ordered slide-key lists, so each deck type now has its own structure
  instead of all PPTs sharing one 17-slide layout.
- **Audience-aware density scaling** — PPT bullets and Excel rows scale
  0.4×–1.2× based on the chosen audience (C-Suite gets condensed views,
  onboarding gets the full picture).
- **Excel doc_type templates** — `_EXCEL_DOC_TYPE_TEMPLATES` maps 6 doc_types
  to filtered sheet sets (API Catalog no longer ships File Inventory).
- `approve_document` now accepts `.pdf` files in addition to `.docx`,
  `.pptx`, and `.xlsx`.
- Diagram-pipeline failures are logged at `warning` level with full
  tracebacks instead of being silently swallowed at `debug`.

### Fixed
- `_build_ppt_spec_from_scan` now propagates `doc_type` + `audience` to the
  quality-gate retry path so regenerated decks honour the user's choices.
- Hybrid retrieval merge condition relaxed (was too strict, causing empty
  content for sparse codebases).
- Unclosed code fences in compressed sections — `_smart_truncate` now wraps
  all return paths through `_close_unclosed_code_fence()`.
- `EnrichedSection.tables` type was inconsistent; standardised to
  `list[dict]` and documented.
- Executive Summary now goes through `_adapt_content_for_audience` so the
  intro paragraph matches the rest of the doc's tone.
- `budget_multiplier` and `min_section_chars` interaction — budget is now
  `max(budget, int(min_section_chars * budget_multiplier))`.

## [2.0.0] — 2026-05

Initial public release.

### Added
- 45 MCP tools across Word, PowerPoint, Excel, and PDF.
- Anti-hallucination pipeline: AST parsing, code knowledge graph, hybrid
  RAG (BM25 + FAISS + RRF), verification engine, 5-criteria quality gate,
  6-agent pipeline with typed `AgentHandoff` (schema 1.1).
- Per-app STA threads + COM object pool + subprocess isolation.
- 11-point hook system for third-party extensions.
- Runtime security interceptor (8-check threat detection) + sandbox guards.
- OpenTelemetry tracing, structured JSON logs, performance metrics.
- 386-test pytest suite with `MockCOMRenderer` for OS-agnostic CI.

[Unreleased]: https://github.com/your-org/ms-office-automation-mcp/compare/v2.0.0...HEAD
[2.0.0]: https://github.com/your-org/ms-office-automation-mcp/releases/tag/v2.0.0
