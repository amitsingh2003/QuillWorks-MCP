"""Generate the PowerPoint presentation for this project."""
import asyncio
import json

from tools.ppt_tools import scan_and_preview_ppt_impl, create_ppt_document_impl


async def main():
    # Step 1: Scan workspace and build PPT spec
    result = await scan_and_preview_ppt_impl(
        workspace_path=".",
        style_hints="blue theme, Segoe UI font",
    )
    data = json.loads(result)

    if "error" in data:
        print(f"ERROR: {data['error']}")
        return

    spec = json.loads(data["spec_json"])

    # Step 2: Apply user preferences
    spec["title"] = "MS Office Automation MCP Server"
    spec["subtitle"] = "Architecture & Technical Overview"
    spec["doc_type"] = "Technical Architecture Presentation"
    spec["status"] = "Final"
    spec["confidentiality"] = "Internal Use Only"

    # Step 3: Render to Downloads
    render_result = await create_ppt_document_impl(
        content_json=json.dumps(spec),
        output_filename="MS_MCP_Architecture_Deck.pptx",
    )
    rd = json.loads(render_result)
    if rd.get("success"):
        print(f"Presentation saved: {rd['output_path']}")
    else:
        print(f"ERROR: {rd.get('error')}")


if __name__ == "__main__":
    asyncio.run(main())
