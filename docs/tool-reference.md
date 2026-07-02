# Tool Reference

!!! note "Coming Soon"
    Full tool reference documentation is being generated from source docstrings.
    In the meantime, use the Swagger UI at `http://127.0.0.1:8000/docs` when running
    in HTTP API mode, or ask your AI assistant to call `health_check` for a live
    list of all available tools and their schemas.

## Tool Categories

| Category | Tools | Description |
|----------|-------|-------------|
| **Word** | `scan_and_preview`, `preview_document`, `create_word_document`, `generate_project_report` | Generate and manage `.docx` documents |
| **PowerPoint** | `scan_and_preview_ppt`, `preview_ppt_document`, `create_ppt_document` | Generate and manage `.pptx` presentations |
| **Excel** | `scan_and_preview_excel`, `preview_excel_document`, `create_excel_document` | Generate and manage `.xlsx` workbooks |
| **Workspace** | `scan_workspace`, `query_workspace`, `clear_cache` | Scan and search your project |
| **Remote** | `scan_remote_repo` | Scan public GitHub repositories |
| **Shared** | `approve_document`, `cancel_preview`, `export_as_pdf`, `open_document` | Document lifecycle management |
| **Charts** | `generate_chart`, `embed_chart_in_document`, `annotate_excel_cells` | Data visualization |
| **Diagrams** | `create_diagram` | Native Office shape diagrams |
| **Registry** | `search_documents`, `list_all_documents`, `register_document` | Document discovery and search |
| **Infrastructure** | `health_check`, `get_server_metrics`, `get_progress`, `list_jobs` | Observability and monitoring |
