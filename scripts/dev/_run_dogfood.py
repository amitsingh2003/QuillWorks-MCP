"""
_run_dogfood.py – Use MS MCP to generate its own documentation.

Generates Word, PowerPoint, and Excel documents about this project
to validate the full pipeline end-to-end.
"""

import asyncio
import json
import time
import sys


async def run_word():
    from tools.preview_tools import scan_and_preview_impl, approve_document_impl
    from tools.word_tools import create_word_document_impl

    print("=" * 60)
    print("  1/3  WORD DOCUMENT")
    print("=" * 60)

    # Step 1: Scan + preview (returns markdown + spec_json)
    t0 = time.perf_counter()
    result = await scan_and_preview_impl(
        workspace_path=".", style_hints="blue theme, professional"
    )
    t_scan = time.perf_counter() - t0
    data = json.loads(result)

    print(f"  Scan time  : {t_scan:.2f}s")
    print(f"  Quality    : {data.get('quality_score', 'N/A')}/100 ({data.get('quality_summary', '')})")
    print(f"  Sections   : {data.get('sections_count', 'N/A')}")
    for s in data.get("sections", []):
        print(f"    - {s['heading']} (score: {s['score']:.1f})")

    # Step 2: Render to .docx via create_word_document
    spec_json = data.get("spec_json", "")
    if spec_json:
        t1 = time.perf_counter()
        render_result = await create_word_document_impl(
            content_json=spec_json,
            output_filename="MS_MCP_Documentation.docx",
        )
        t_render = time.perf_counter() - t1
        rd = json.loads(render_result)
        print(f"  Render time: {t_render:.2f}s")
        print(f"  Saved to   : {rd.get('output_path', rd.get('error', 'FAILED'))}")
    else:
        t_render = 0
        print("  ERROR: No spec_json returned from scan")

    total = t_scan + t_render
    print(f"  Total      : {total:.2f}s")
    print()
    return total


async def run_ppt():
    from tools.ppt_tools import scan_and_preview_ppt_impl
    from tools.preview_tools import approve_document_impl

    print("=" * 60)
    print("  2/3  POWERPOINT PRESENTATION")
    print("=" * 60)
    t0 = time.perf_counter()
    result = await scan_and_preview_ppt_impl(
        workspace_path=".", style_hints="blue theme, professional"
    )
    elapsed = time.perf_counter() - t0
    data = json.loads(result)

    doc = data.get("document", {})
    style = data.get("style", {})
    print(f"  Time       : {elapsed:.2f}s")
    print(f"  File size  : {data.get('file_size_kb', 'N/A')} KB")
    print(f"  Title      : {doc.get('title', 'N/A')}")
    print(f"  Slides     : {doc.get('total_slides', 'N/A')}")
    print(f"  Theme      : {style.get('accent_color', 'N/A')}")
    print(f"  Temp path  : {data.get('temp_path', 'N/A')}")

    temp = data.get("temp_path", "")
    if temp:
        t2 = time.perf_counter()
        approval = await approve_document_impl(temp, "MS_MCP_Presentation.pptx")
        t3 = time.perf_counter()
        ad = json.loads(approval)
        print(f"  Save time  : {t3 - t2:.2f}s")
        print(f"  Saved to   : {ad.get('output_path', ad.get('error', 'FAILED'))}")

    print()
    return elapsed


async def run_excel():
    from tools.excel_tools import scan_and_preview_excel_impl
    from tools.preview_tools import approve_document_impl

    print("=" * 60)
    print("  3/3  EXCEL SPREADSHEET")
    print("=" * 60)
    t0 = time.perf_counter()
    result = await scan_and_preview_excel_impl(
        workspace_path=".", style_hints="blue theme"
    )
    elapsed = time.perf_counter() - t0
    data = json.loads(result)

    doc = data.get("document", {})
    style = data.get("style", {})
    sheets = doc.get("sheets", [])
    print(f"  Time       : {elapsed:.2f}s")
    print(f"  File size  : {data.get('file_size_kb', 'N/A')} KB")
    print(f"  Title      : {doc.get('title', 'N/A')}")
    print(f"  Sheets     : {doc.get('total_sheets', 'N/A')}")
    for s in sheets:
        rows = s.get("row_count", s.get("rows", "?"))
        cols = s.get("column_count", s.get("columns", "?"))
        print(f"    - {s.get('name', '?')} ({rows} rows x {cols} cols)")
    print(f"  Theme      : {style.get('accent_color', 'N/A')}")
    print(f"  Temp path  : {data.get('temp_path', 'N/A')}")

    temp = data.get("temp_path", "")
    if temp:
        t2 = time.perf_counter()
        approval = await approve_document_impl(temp, "MS_MCP_Inventory.xlsx")
        t3 = time.perf_counter()
        ad = json.loads(approval)
        print(f"  Save time  : {t3 - t2:.2f}s")
        print(f"  Saved to   : {ad.get('output_path', ad.get('error', 'FAILED'))}")

    print()
    return elapsed


async def main():
    print()
    print("*" * 60)
    print("  MS MCP DOGFOOD TEST — WORD ONLY")
    print("*" * 60)
    print()

    total_start = time.perf_counter()
    t_word = await run_word()
    total = time.perf_counter() - total_start

    print("=" * 60)
    print("  PERFORMANCE SUMMARY")
    print("=" * 60)
    print(f"  Word       : {t_word:.2f}s")
    print(f"  Total      : {total:.2f}s")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
