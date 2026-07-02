<p align="center">
  <img src="https://img.shields.io/badge/version-2.1.0-informational" />
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white" />
  <img src="https://img.shields.io/badge/office-2016%20%7C%202019%20%7C%20365-D83B01?logo=microsoftoffice&logoColor=white" />
  <img src="https://img.shields.io/badge/tools-50-blueviolet" />
  <img src="https://img.shields.io/badge/tests-413%20passing-brightgreen" />
  <img src="https://img.shields.io/badge/license-MIT-blue" />
</p>

<h1 align="center">MS Office Automation MCP</h1>

<p align="center">
  <strong>Turn your codebase into professional Word, PowerPoint, and Excel documents — in seconds, not hours.</strong><br/>
  No API keys. No cloud. No hallucinations. Grounded entirely in your actual source code.
</p>

<p align="center">
  <a href="#-the-problem">The Problem</a> ·
  <a href="#-the-solution">The Solution</a> ·
  <a href="#-who-is-this-for">Who It's For</a> ·
  <a href="#-quick-demo">Quick Demo</a> ·
  <a href="#-what-you-get">What You Get</a> ·
  <a href="#-install">Install</a>
</p>

---

## The Problem

Every engineering team faces the same documentation tax:

- A **senior engineer spends 3–6 hours** writing an architecture doc that will be outdated in a sprint
- **AI-generated docs hallucinate** — inventing function names, wrong class hierarchies, made-up dependencies
- **Client handovers drag on** because turning a codebase into a readable Word or PowerPoint takes days
- **Onboarding new hires** means manually translating code into slide decks no one has time to maintain
- Documents live in **cloud AI tools** that mean your proprietary code leaves your environment

The result: critical documentation either doesn't exist, gets written once and rots, or costs more engineering time than the features it describes.

---

## The Solution

**MS Office Automation MCP** is a server that connects your AI coding assistant (GitHub Copilot, Claude, Cursor, Windsurf) directly to Microsoft Office — and makes it document-aware by reading your actual code first.

It works like a staff technical writer who also happens to be a software architect:

1. **Reads your codebase** — parses every file with a real AST engine across 40+ languages, builds a live code graph, detects circular dependencies, ranks your most critical symbols by architectural importance
2. **Understands what matters** — PageRank-based symbol scoring surfaces the functions and classes that are architectural hubs, not just the ones mentioned most recently
3. **Writes grounded documents** — every claim, every diagram, every section is generated from verified facts in your code, not from general training data
4. **Renders to real Office files** — uses Microsoft Office's own COM engine to produce `.docx`, `.pptx`, and `.xlsx` files that open natively with no conversion artifacts

```
Ask → Scan → Understand → Draft → Quality-check → Preview → Save
```

Everything runs locally on your machine. Your code never leaves your environment.

---

## Who Is This For

### Software Development Teams
Stop writing architecture docs by hand. Ask your AI agent *"Generate a technical architecture deck for this repo"* and get a 10-slide PowerPoint with real module dependency diagrams, class hierarchies, and call graphs — all sourced from the code, not invented.

### Tech Leads & Architects
Produce LLD/HLD documentation, ADRs, and onboarding guides in minutes. When the codebase changes, regenerate — not rewrite. Keep documentation in sync with reality.

### Consultants & Agencies
Deliver client-handover packages that look polished and are factually accurate. Generate a complete project report — executive summary, architecture overview, API catalog, dependency matrix — in a single command before a handover meeting.

### Engineering Managers
Replace the quarterly "write up a status report" ask. Scan the workspace, query for recent changes, generate a Word doc. Done in under a minute. Formatted to match your company template.

### Anyone Doing Code Reviews or Audits
Get an instant codebase map: what the entry points are, which files are most depended on, what circular imports exist, which functions are called by everything else. Visualised as Mermaid diagrams auto-embedded in the document.

---

## Quick Demo

```
You:  Generate a technical architecture deck for this project

AI:   A few quick questions first —
      1. Format?          → PowerPoint
      2. Document type?   → Technical Architecture
      3. Audience?        → Development Team
      4. Status?          → Draft

AI:   Scanning workspace...
      Building code graph (47 files, 312 symbols, 891 edges)...
      Ranking key modules by PageRank...
      Generating diagrams from call graph...

      Preview ready — 11 slides (418 KB)
        ✅ Architecture diagram (auto-generated from import graph)
        ✅ Class hierarchy diagram
        ✅ Call flow sequence diagram
        ✅ Circular dependency warning (3 cycles detected)
      Quality score: 91/100

      Reply 'save' to write to ~/Downloads.

You:  save

AI:   Saved: ~/Downloads/project_technical_architecture.pptx
```

**Total time: under 60 seconds.** Manual equivalent: 3–4 hours.

---

## Why Not Just Use ChatGPT / Claude Directly?

| | Generic AI (ChatGPT, Claude web) | MS Office Automation MCP |
|---|---|---|
| Reads your actual code | No — you paste snippets | Yes — full workspace scan |
| Function names are accurate | Sometimes hallucinated | Verified against AST |
| Diagrams reflect real call graph | No — invented | Yes — from live code graph |
| Outputs real `.docx` / `.pptx` | No — text only | Yes — native Office files |
| Your code stays private | No — sent to cloud | Yes — fully local |
| Works on codebase > 10 files | Copy-paste nightmare | Handles 200+ files natively |
| Consistent professional formatting | Inconsistent | 9 built-in Office templates |

---

## What You Get

### Document Types

| Format | Document Types |
|--------|---------------|
| **Word (.docx)** | Technical Spec · Architecture Overview (HLD/LLD) · Project Status Report · PRD · Executive Summary · Onboarding Guide · Client Handover · Compliance Report · Meeting Notes |
| **PowerPoint (.pptx)** | Technical Architecture Deck · Sprint Review · Executive Briefing · Client Demo · Training Material · Project Overview |
| **Excel (.xlsx)** | API Catalog · Dependency Matrix · Test Case Summary · Sprint Metrics · File Inventory · Config Audit |
| **PDF** | Any of the above, exported to PDF |

### Auto-Generated Diagrams (From Your Code)

Every document can include diagrams generated directly from the code graph — not hand-drawn, not invented:

- **Module dependency flowchart** — shows which files import which, ranked by architectural importance
- **Class hierarchy diagram** — inheritance tree with key methods
- **Call hierarchy** — top-N most-called functions and their relationships (PageRank-ranked)
- **Circular dependency alert** — automatically flags import cycles detected by Tarjan's algorithm, rendered as a highlighted diagram

Diagrams are rendered with **real Mermaid.js** (industrial dagre auto-layout — clean edge routing, no overlap) via a bundled headless Chromium, in both Word and PowerPoint. The generator only emits **connected** nodes (no orphans) and validates every diagram against the renderer before embedding, so a malformed diagram is dropped rather than shipped. Diagram width is **sized to node count**, so sparse graphs no longer balloon and dense ones don't cramp. If Chromium is unavailable (e.g. offline), it falls back to a pure-Python renderer — in PowerPoint that fallback is fully *editable* native shapes.

### Magazine-Grade Visual Slides (PowerPoint)

Beyond native shapes, high-impact slides are composed in **HTML/CSS and rendered to crisp images** through the same headless Chromium — reaching gradients, layered shadows, and typography that raw `python-pptx` can't:

- **Hero cover, section dividers, and closing** — full-bleed gradient backgrounds with oversized type
- **Metrics, icon-grid, timeline, process-flow, comparison** — balanced cards, proper proportions, real shadows

These run in parallel and are bounded by a hard timeout; if Chromium is unavailable, slides fall back to native shapes automatically. Text-heavy slides, tables, and Mermaid diagrams stay **native and editable** by design.

### 50+ Modern & Heritage Visual Themes

The system includes an expansive library of meticulously designed presentation themes:
- **Global & Modern**: Blueprint (with technical Mermaid rendering), Neobrutalism, Dark Academia, Glassmorphism, Swiss Style, Y2K, and more.
- **Indian Heritage Art**: Future-ready scaffolding for traditional folk arts like Madhubani, Kalamkari, Warli, and Pichwai, integrating cultural geometry and patterns into professional slide layouts.

Themes dynamically override fonts, color palettes, CSS rendering logic, and Mermaid diagram styles. For example, Mermaid diagrams in the Blueprint theme are automatically transformed into translucent architectural CAD drawings with monospace typography.

### Real Tech-Stack Logos

The Technology Stack slide renders **real brand logos** — Python, FastAPI, Docker, Postgres, React, and ~125 more — vendored offline from [Simple Icons](https://simpleicons.org) (CC0 icon data, no network at render time). Anything without a known logo falls back to a clean lettermark tile. Trademarks remain their owners'; logos are used only as nominative identifiers.

### Data-Viz Charts

A **"files per module" bar chart** (matplotlib, themed to your accent color) is auto-generated from the scan and embedded in both Word and PowerPoint — real data-viz, not just tables.

### Professional by Default

Generated content is kept business-appropriate: factual, neutral tone (hedge words auto-stripped), **no decorative emoji**, and no internal diagnostics leaking into the document.

### The Anti-Hallucination Guarantee

Documents pass through 7 sequential phases before reaching your screen:

```
AST Parsing → Code Graph → Symbol Verification → Hybrid RAG →
Quality Gate → Multi-Agent Review → Approval
```

The Quality Gate scores each section on 5 criteria and auto-retries sections that score below your threshold. The multi-agent reviewer detects factual drift by measuring keyword overlap with your original prompt — it cannot be silently overridden.

**If a function name, class, or file doesn't exist in your codebase, it won't appear in your document.**

---

## How It Works (For the Technical Buyer)

```
User → AI Agent (Copilot / Claude / Cursor)
                ↓
         MCP Server (local process)
                ↓
    ┌───────────────────────────┐
    │   5-Layer Hybrid Search   │
    │  ┌─────────────────────┐  │
    │  │ Tantivy BM25 (Rust) │  │   ← persistent, sub-ms keyword search
    │  │ USearch HNSW        │  │   ← vector similarity, 40+ languages
    │  │ ast-grep patterns   │  │   ← structural code pattern matching
    │  │ Code graph 2-hop    │  │   ← call/import graph traversal
    │  │ Louvain communities │  │   ← architectural boundary detection
    │  └─────────────────────┘  │
    │  RRF fusion → rerank      │
    └───────────────────────────┘
                ↓
    Code Intelligence Layer
    ┌─────────────────────────────────────────┐
    │  Tree-sitter AST (40+ languages)        │
    │  PageRank symbol scoring                │
    │  Tarjan SCC (circular dep detection)    │
    │  xxhash content-based cache             │
    │  Incremental graph sync (watchdog)      │
    └─────────────────────────────────────────┘
                ↓
    Microsoft Office COM (STA, pooled)
    → .docx · .pptx · .xlsx · .pdf
```

**Token efficiency:** Instead of dumping 50,000–200,000 tokens of raw code at the AI, the server answers targeted queries at ~400 tokens each. Result: 10–50× cheaper inference with equal or better document quality.

---

## Supported AI Agents

Works out-of-the-box with any MCP-compatible agent:

| Agent | Version |
|-------|---------|
| GitHub Copilot (VS Code) | 1.96+ |
| Claude Desktop | 0.7.0+ |
| Claude Code (CLI) | Any |
| Cursor | 0.42+ |
| Windsurf | 1.4.0+ |

---

## Security & Privacy

- **No API keys required** — the calling AI is the intelligence; this server is the hands
- **Fully local execution** — your code never leaves your machine
- **Secret scrubbing** — `.env`, credentials, private keys are automatically excluded from scans
- **Approval gate** — documents are only saved to disk after you explicitly approve the preview
- **Secrets audit tool** — built-in security audit log tracks every file accessed during a scan
- **Per-workspace isolation** — each project uses an isolated cache DB under `~/.ms-word-mcp/`

---

## Install

```powershell
git clone <repo-url>
cd "MS MCP"
.\setup.bat
```

Add to your project's `.mcp.json` (or `.vscode/mcp.json` for VS Code):

```jsonc
{
  "mcpServers": {
    "ms-office-automation": {
      "command": "uv",
      "args": ["run", "--directory", "C:\\path\\to\\MS MCP", "python", "main.py"],
      "env": {
        "MS_MCP_DEFAULT_WORKSPACE": "C:\\path\\to\\your\\project"
      }
    }
  }
}
```

Reload your AI agent → **50 tools** appear automatically.

> **Tip:** Set `MS_MCP_DEFAULT_WORKSPACE` to your project root so you never have to type the path in prompts. The server also **warms the search index for this workspace at startup** (in the background), so your first document request doesn't wait on a cold index build. On cloud-synced / AV-scanned drives the first warm can take several minutes — for fastest cold-starts, keep the workspace on a local path (not OneDrive/Desktop).

> **Diagrams:** `setup.bat` installs a headless Chromium so Mermaid diagrams render with real Mermaid.js. If you installed manually, run `uv run playwright install chromium` once. Without it, diagrams still work via the pure-Python fallback.

---

## Requirements

| | Minimum |
|--|---------|
| Windows | 10 / 11 |
| Microsoft Office | 2016 / 2019 / 365 |
| Python | 3.11+ |
| Disk space | ~320 MB (search index + bundled Chromium for diagrams) |

Tests run on any OS without Office installed (MockCOMRenderer). **413 tests, all passing.**

---

## Configuration

Core settings via `.env`:

```ini
OUTPUT_DIR=~/Downloads              # where approved documents are saved
QUALITY_THRESHOLD=70                # 0–100; sections below this auto-retry
TOKEN_BUDGET_QUERY_RESULT=6000      # tokens returned per workspace query
HYBRID_SEARCH_ENABLED=true          # 5-layer search pipeline on/off
```

Per-workspace override — drop `.ms-mcp-config.json` in any project root:

```json
{ "output_dir": "~/Documents/ClientReports", "quality_threshold": 80 }
```

<details>
<summary>Full configuration reference (24 keys)</summary>

| Variable | Default | Description |
|----------|---------|-------------|
| `OUTPUT_DIR` | `~/Downloads` | Approved document output directory |
| `LOG_DIR` | `~/.ms-word-mcp/logs` | Log file location |
| `MAX_FILES_TO_SCAN` | `200` | Max files per workspace scan |
| `MAX_FILE_SIZE_KB` | `100` | Max file size read per file |
| `SCAN_WORKERS` | `8` | Parallel file-read threads |
| `CACHE_ENABLED` | `true` | Enable DuckDB workspace cache |
| `CACHE_TTL_HOURS` | `24` | Cache entry TTL |
| `HYBRID_SEARCH_ENABLED` | `true` | Enable 5-layer hybrid search |
| `HYBRID_INDEX_CHUNK_SIZE` | `1200` | Characters per indexed chunk |
| `HYBRID_INDEX_WAIT_S` | `30` | Max seconds a preview build waits for an in-progress index before degrading to non-hybrid content (prevents cold-start hangs) |
| `HYBRID_MAX_CHUNKS_TOTAL` | `50000` | Max chunks in index |
| `HYBRID_RRF_K` | `60` | Reciprocal Rank Fusion constant |
| `SEARCH_VECTOR_BACKEND` | `auto` | `auto` → usearch → faiss → none |
| `SEARCH_BM25_BACKEND` | `auto` | `auto` → tantivy → python |
| `SEARCH_RERANK_TOP_K` | `20` | Cross-encoder candidates (0 = off) |
| `TOKEN_BUDGET_QUERY_RESULT` | `6000` | Max tokens for `query_workspace` |
| `TOKEN_BUDGET_FILE_CONTENT` | `12000` | Max tokens for `get_file_content` |
| `QUALITY_THRESHOLD` | `70` | Overall quality pass (0–100) |
| `SECTION_FAIL_THRESHOLD` | `60` | Per-section retry trigger |
| `QUALITY_MAX_RETRIES` | `3` | Max auto-retry attempts |
| `LOG_LEVEL` | `INFO` | Logging verbosity |
| `LOG_STRUCTURED` | `true` | JSON structured logging |
| `WORD_AUTHOR` | `Automated Project Analysis` | Document author metadata |
| `API_PORT` | `8000` | HTTP interface port |
| `API_BEARER_TOKEN` | *(empty)* | Bearer token (empty = no auth) |

</details>

---

## Optional Extras

```powershell
uv tool install ".[all]" --force
```

| Extra | What it unlocks |
|-------|----------------|
| `search` | Tantivy BM25 · USearch HNSW · ast-grep · cross-encoder reranker · Office file indexing |
| `ast` | Tree-sitter grammars for 40+ languages (C++, Ruby, Kotlin, Swift, PHP, Scala, …) |
| `graph` | NetworkX code graph + live file watcher |
| `community` | Louvain GraphRAG architectural boundary detection |
| `tracing` | OpenTelemetry spans for observability |
| `templates` | Jinja2-style Word templates |
| `all` | Everything above |

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `query_workspace` returns nothing | Run `scan_workspace` first, or call `search_health` for layer diagnostics |
| Diagrams missing from document | Ensure `workspace_path` is set; graph needs ≥3 files to generate diagrams |
| `com_error: Word.Application` | Install Microsoft Word or verify COM registration |
| `pywin32 import error` | `.venv\Scripts\python.exe .venv\Scripts\pywin32_postinstall.py -install` |
| Vector search inactive | `pip install usearch>=2.9 fastembed>=0.3.0` |
| BM25 using Python fallback | `pip install tantivy>=0.22.0` |
| TOC shows placeholder text | Open in Word → Ctrl+A → F9 |
| `export_as_pdf` fails | Close the file in Office first |

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| MCP protocol | FastMCP |
| Office rendering | pywin32 COM (STA threads, pooled) · python-docx · python-pptx · openpyxl |
| Code intelligence | tree-sitter (40+ languages) · NetworkX · ast-grep · xxhash |
| Search | Tantivy (Rust BM25) · USearch HNSW · FastEmbed · cross-encoder reranker |
| Diagrams | Real Mermaid.js via Playwright + headless Chromium (primary) · pure-Python Mermaid renderer (offline fallback) · Pillow · matplotlib |
| Visual slides | HTML/CSS → PNG via Playwright + Chromium (hero / metrics / icon-grid / timeline / process / comparison) · Simple Icons brand logos (CC0, offline) |
| Data | DuckDB · Pydantic v2 · orjson · tiktoken |
| Observability | OpenTelemetry · structured JSON logging |

---

## Changelog

| Version | Key additions |
|---------|---------------|
| **Unreleased** | **50+ Presentation Themes** scaffolding (Global Modern & Indian Heritage) · Blueprint Mermaid CAD styling · Glassmorphism robust CSS rendering · **HTML/CSS → PNG visual slides** for PowerPoint (hero cover/section/closing + metrics/icon-grid/timeline/process/comparison) via Playwright/Chromium, with native-shape fallback · **real tech-stack brand logos** (Simple Icons, CC0, vendored offline) with lettermark fallback · auto **"files per module" data-viz chart** in Word + PPT · content-aware **diagram width sizing** · professional content pass (neutral tone, **no decorative emoji**, no diagnostic leaks) · **startup index warm** + bounded-wait degrade (`HYBRID_INDEX_WAIT_S`) so cold-start index builds never hang a tool call · PPT geometry design-gate handles full-bleed image slides · Real Mermaid.js diagram rendering (Playwright + Chromium, dagre layout) the default for Word **and** PowerPoint · diagram generator prunes orphan nodes + dedupes + validates before embedding · DuckDB crash-recovery guard · fixed re-entrant lock deadlock in the workspace cache · async event-loop offloading for scan/quality-gate · `playwright` promoted to a core dependency |
| **2.1.0** | xxhash content-based cache · Tarjan SCC cycle detection · PageRank `top_symbols` · auto-generated call hierarchy + cycle diagrams · tree-sitter language pack (40+ languages) · 5-layer hybrid search · Tantivy BM25 · USearch HNSW · live file-watcher · `search_health` |
| **2.0.0** | Adaptive doc_type/audience · 9 PPT templates · RAPTOR · HyDE · 7-language AST · multi-agent pipeline |

See [CHANGELOG.md](CHANGELOG.md) for full history.

---

<p align="center">
  <strong>Stop writing documentation by hand.</strong><br/>
  Your AI assistant already knows your code — give it the tools to write about it.
</p>

<p align="center">
  <a href="#-install">Get started in 5 minutes →</a>
</p>

<p align="center"><sub>Windows · Microsoft Office · Zero cloud dependencies · MIT License</sub></p>
# QuillWorks-MCP
#   Q u i l l W o r k s - M C P  
 