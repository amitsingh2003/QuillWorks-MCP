# Quick Start

Get up and running in 5 minutes.

---

## Step 1 — Prerequisites

| Requirement | Minimum Version | Check |
|-------------|----------------|-------|
| Windows | 10 (build 19041) | `winver` |
| Microsoft Office | 2016 | File → Account → About |
| Python | 3.11 | `python --version` |
| uv (package manager) | 0.4+ | `uv --version` |

!!! tip "Don't have uv?"
    Install it with: `pip install uv`

---

## Step 2 — Install

```batch
git clone https://github.com/your-org/ms-office-automation-mcp.git
cd ms-office-automation-mcp
uv tool install .
```

After install, verify it works:

```batch
ms-office-automation-mcp --version
```

---

## Step 3 — Add to your project's `mcp.json`

Create (or update) `.mcp.json` in your project root:

```json
{
  "mcpServers": {
    "ms-office-automation": {
      "command": "ms-office-automation-mcp",
      "args": [],
      "env": {}
    }
  }
}
```

Then open your project in Claude Desktop, Cursor, or VS Code with the MCP extension. All 45 tools will appear automatically.

!!! warning "Set workspace_path correctly"
    When calling scan tools, set `workspace_path` to **your project directory** (e.g., `C:\Users\you\Projects\myapp`).

    Do **not** set it to the MCP server's own install directory — the server detects this and returns an error to prevent self-referential scanning.

---

## Step 4 — Generate your first document

Ask your AI assistant:

> "Scan my workspace and create a technical specification Word document for the authentication module."

The AI will:
1. Call `scan_workspace` to index your project
2. Call `scan_and_preview` to build a DocumentSpec and render it to a temp file
3. Show you the preview path and ask for approval

---

## Step 5 — Approve the preview

When the AI shows you the preview path, review the document in Word (it opens in read-only from TEMP). Then tell the AI:

> "Looks good, approve it."

The AI calls `approve_document`, which moves the file to `~/Downloads/` with your chosen filename.

---

## Optional: HTTP API mode

If you prefer a REST interface instead of MCP:

```batch
python server.py
```

Open `http://127.0.0.1:8000/docs` for the Swagger UI.

!!! warning "Security"
    Set `API_BEARER_TOKEN=<your-secret>` in a `.env` file before exposing the HTTP API to any process other than localhost.

---

## Optional: Configuration

Create a `.env` file in the project root to override defaults:

```dotenv
# Workspace scanning
MAX_FILES_TO_SCAN=500
MAX_FILE_SIZE_KB=200

# Security
API_BEARER_TOKEN=your-secret-here
TENANT_ISOLATION_ENABLED=false

# Memory
MAX_MEMORY_MB=4096

# SIEM (optional)
SIEM_SYSLOG_HOST=
SIEM_SYSLOG_PORT=514
SIEM_SYSLOG_PROTOCOL=UDP
```
