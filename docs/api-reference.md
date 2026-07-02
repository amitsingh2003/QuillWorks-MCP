# HTTP API Reference

!!! info "Optional Interface"
    The HTTP API (`server.py`) is an optional interface on top of the MCP server.
    Most users should use the MCP tools directly via Claude Desktop, Cursor, or VS Code.
    The HTTP API is intended for CI/CD pipelines and non-MCP callers.

## Running the HTTP API

```batch
python server.py
# or
uvicorn server:app --host 127.0.0.1 --port 8000
```

Interactive Swagger UI: **http://127.0.0.1:8000/docs**

## Authentication

Set `API_BEARER_TOKEN=<secret>` in `.env` to require Bearer token auth on all endpoints.

Optional RBAC tokens:
- `RBAC_READ_TOKEN` — grants access to `/health`, `/metrics`, `/api/security/audit` only
- `RBAC_GENERATE_TOKEN` — grants access to all scan + generation endpoints

## Endpoints

| Method | Path | Scope | Description |
|--------|------|-------|-------------|
| `GET` | `/health` | read | Full subsystem health check |
| `GET` | `/metrics` | read | Internal performance metrics |
| `GET` | `/api/security/audit` | read | Security interceptor audit log |
| `POST` | `/api/scan-workspace` | generate | Scan a workspace directory |
| `POST` | `/api/create-document` | generate | Render a DocumentSpec to .docx |
| `POST` | `/api/create-ppt` | generate | Render a PresentationSpec to .pptx |
| `POST` | `/api/create-excel` | generate | Render a SpreadsheetSpec to .xlsx |
| `POST` | `/api/generate-report` | generate | Full pipeline: scan → AI → Word |
| `POST` | `/api/scan-and-preview` | generate | Scan + build Word preview (no save) |
| `POST` | `/api/scan-and-preview-ppt` | generate | Scan + build PPT preview (no save) |
| `POST` | `/api/scan-and-preview-excel` | generate | Scan + build Excel preview (no save) |
| `POST` | `/api/preview-document` | generate | Re-render Word spec to temp |
| `POST` | `/api/approve-document` | generate | Approve and move to Downloads |

## Security Headers

All responses include:
- `X-Content-Type-Options: nosniff`
- `X-Frame-Options: DENY`
- `Content-Security-Policy: default-src 'none'; ...`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `Cache-Control: no-store, no-cache, must-revalidate`
- `Permissions-Policy: geolocation=(), microphone=(), camera=()`
