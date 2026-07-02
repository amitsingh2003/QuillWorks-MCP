# ADR 001 — Use Microsoft Office COM automation as primary renderer

**Status:** Accepted  
**Date:** 2026-06-08  
**Deciders:** MAQ Software engineering team

---

## Context

We needed a document renderer capable of producing production-quality `.docx`, `.pptx`, and `.xlsx` files with:
- Full fidelity to Microsoft's formatting engine (styles, themes, SmartArt, charts)
- Support for native Office features not available in third-party libraries (embedded charts, live data links, real font rendering)
- No per-document API cost beyond the local machine

Three alternatives were evaluated:

| Option | Pros | Cons |
|--------|------|------|
| **pywin32 COM** | Pixel-perfect fidelity; all Office features; native charts; real fonts | Windows-only; requires Office installed; COM crash can leak processes |
| **python-docx / python-pptx** | Cross-platform; no Office required; pure Python | Limited fidelity; no native charts; style support incomplete |
| **LibreOffice headless** | Cross-platform; open source | Formatting differences; slow cold start; `.pptx` fidelity gaps |

---

## Decision

Use **pywin32 COM** as the primary renderer, driving real Microsoft Office applications.

Use **python-docx** and **openpyxl** as the fallback path for:
- Linux/macOS (container/CI environments)
- Graceful degradation when Office is not installed
- Unit tests that should not depend on a licensed Office installation

---

## Consequences

**Positive:**
- Output is indistinguishable from documents created manually in Office.
- Full support for charts, embedded images, SmartArt, conditional formatting, pivot tables, and all other native features.
- COM thread pool (`core/com_thread.py`) eliminates per-document cold start overhead after the first use.
- Existing Office templates (`.dotx`, `.potx`, `.xltx`) work without modification.

**Negative:**
- The primary render path is **Windows-only**. Container deployments (Docker/Linux) fall back to the python-docx path with reduced fidelity.
- COM application crashes can leave orphaned `WINWORD.EXE` / `POWERPNT.EXE` / `EXCEL.EXE` processes. Mitigated by STA thread isolation: each COM client runs in its own Single-Threaded Apartment thread, and crash recovery restarts only that thread without affecting others.
- COM automation requires that the Office version supports the features being used. Legacy Office 2016 supports ~95% of the feature set.

**Mitigations:**
- COM thread pool uses `pythoncom.CoInitialize()` / `CoUninitialize()` correctly within STA threads.
- Health check (`core/health.py`) verifies COM availability on startup.
- `MS_MCP_NO_COM=1` environment variable disables COM paths entirely (used in Docker image).
