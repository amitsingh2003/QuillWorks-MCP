# MS Office Automation MCP Server

Generate professional **Word**, **PowerPoint**, and **Excel** documents from natural language — powered by your AI assistant, rendered by Microsoft Office on your local machine. Zero cloud calls during generation.

[Get Started](quickstart.md){ .md-button .md-button--primary }
[Tool Reference](tool-reference.md){ .md-button }

---

## Why This Tool?

Most AI-generated documents are plain text. This server gives your AI assistant the ability to produce **pixel-perfect Office documents** — complete with charts, diagrams, templates, branded styles, and data tables — while keeping all your source code local.

---

## Feature Highlights

| Feature | Benefit | Detail |
|---------|---------|--------|
| **Office COM rendering** | Production-quality documents | Drives real Microsoft Office — same engine as manual authoring |
| **45 MCP tools** | Rich document control | Word, PowerPoint, Excel; preview/approve workflow; charts, diagrams, metadata |
| **Local-first RAG** | Source code stays on-premise | BM25 + FAISS + TF-IDF hybrid search, fully local |
| **Security interceptor** | Runtime threat detection | Blocks path traversal, injection, dangerous extensions before execution |
| **Startup cache** | Fast repeated generation | LMDB-backed index persists across restarts; only re-indexes changed files |
| **Incremental scanning** | Large monorepo support | ScanDelta tracks added/modified/removed files; only re-reads what changed |
| **Preview & approve** | Human-in-the-loop | Documents staged in TEMP before you approve them to Downloads |
| **Audit log** | Compliance-ready | Persistent JSONL log of all security events; optional SIEM syslog export |

---

## Architecture at a Glance

```mermaid
flowchart LR
    A[AI Agent\nClaude / Copilot] -->|MCP stdio| B[MCP Server\n45 tools]
    B --> C[Workspace Scanner\nRAG + AST + Graph]
    B --> D[COM Renderer\nWord / PPT / Excel]
    B --> E[Security Interceptor\nSTRIDE mitigations]
    C --> F[(Local Cache\nDuckDB + LMDB)]
    D --> G[📄 ~/Downloads]
```

All components run on your machine. No workspace content is sent externally.

---

## Requirements

- Windows 10 or 11
- Microsoft Office 2016 or later (365 recommended)
- Python 3.11+
- 500 MB disk space minimum; 2 GB recommended for large workspaces
