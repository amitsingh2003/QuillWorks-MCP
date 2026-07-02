"""Generate the Executive Summary Word document with custom styling."""
import asyncio
import json

from tools.preview_tools import scan_and_preview_impl
from tools.word_tools import create_word_document_impl


async def main():
    # Step 1: Scan workspace and build spec
    result = await scan_and_preview_impl(
        workspace_path=".",
        style_hints="blue headings, black body text, red subheadings",
    )
    data = json.loads(result)
    spec = json.loads(data["spec_json"])

    # Step 2: Apply user preferences
    spec["doc_type"] = "Executive Summary"
    spec["subtitle"] = "For Development Team"
    spec["status"] = "Final"
    spec["confidentiality"] = "Internal Use Only"
    spec["title"] = "MS Office Automation MCP Server"
    spec["style"]["accent_color"] = "#1B4F9B"      # blue for H1 headings
    spec["style"]["subheading_color"] = "#C0392B"  # red for H2/H3 subheadings
    spec["style"]["body_text_color"] = "#000000"   # pure black for body text

    # Step 3: Render
    render_result = await create_word_document_impl(
        content_json=json.dumps(spec),
        output_filename="MS_MCP_Architecture_Report_v2.docx",
    )
    rd = json.loads(render_result)
    if rd.get("success"):
        print(f"Document saved: {rd['output_path']}")
    else:
        print(f"ERROR: {rd.get('error')}")


if __name__ == "__main__":
    asyncio.run(main())
