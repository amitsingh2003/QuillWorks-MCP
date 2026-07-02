# ADR 002 — Use stdio MCP transport as primary interface

**Status:** Accepted  
**Date:** 2026-06-08  
**Deciders:** MAQ Software engineering team

---

## Context

The Model Context Protocol (MCP) supports two transport mechanisms:

| Transport | Description |
|-----------|-------------|
| **stdio** | Parent process spawns the server as a child process; tool calls travel over stdin/stdout as JSON-RPC messages |
| **HTTP + SSE** | Server runs as a network service; tool calls arrive via HTTP POST, streaming results via Server-Sent Events |

We needed to support the widest possible range of MCP clients: Claude Desktop, VS Code Copilot Chat extension, Cursor, JetBrains AI Assistant, and programmatic API callers.

---

## Decision

Use **stdio** as the primary MCP transport, implemented via `FastMCP` from the `mcp` package.

Retain an **optional FastAPI HTTP interface** (`server.py`) for:
- CI/CD pipeline callers that can't launch a child process
- Integration testing without a full MCP client
- Users who prefer a REST API over MCP clients

---

## Consequences

**Positive:**
- Works out of the box with all major MCP clients (Claude Desktop, Cursor, VS Code). `mcp.json` is a single JSON file with `"command": "ms-office-automation-mcp"`.
- No port conflicts — the server does not listen on any TCP port in default mode.
- Simpler security model — stdio is a direct pipe between trusted processes. No network exposure in the default configuration.
- Process lifecycle is managed by the MCP client. If the client exits, the server exits automatically.

**Negative:**
- No native streaming progress over stdio. Addressed by the `get_progress` tool, which clients poll by `job_id`.
- Debugging stdio communication requires attaching to the child process, which is less convenient than HTTP. Mitigated by structured JSON log files at `~/.ms-word-mcp/logs/`.

**Neutral:**
- The optional HTTP API (`server.py`) adds maintenance surface but is a thin FastAPI wrapper around the same implementation functions. It is not used in production MCP mode.
