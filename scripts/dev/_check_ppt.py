"""Diagnostic: dump PPT spec to check slide content."""
import asyncio
import json
from tools.workspace_tools import scan_workspace_impl
from tools.ppt_tools import _build_ppt_spec_from_scan


async def check():
    scan_json = await scan_workspace_impl(".")
    workspace_data = json.loads(scan_json)
    spec, profile = _build_ppt_spec_from_scan(workspace_data, "blue theme")
    spec_dict = json.loads(spec.model_dump_json())

    print(f"Total slides: {len(spec_dict['slides'])}")
    print(f"Profile: type={profile.project_type}, frameworks={profile.frameworks}")
    print()
    for i, s in enumerate(spec_dict["slides"]):
        content = s.get("content", "") or ""
        metrics = s.get("metrics", [])
        process_steps = s.get("process_steps", [])
        timeline = s.get("timeline_entries", [])
        table = s.get("table_data")
        icon_items = s.get("icon_items", [])
        comparison = s.get("comparison_columns", [])
        print(f"Slide {i+1}: [{s['layout']}] {s['title']}")
        if content:
            lines = content.strip().split("\n")
            print(f"  Content: {len(lines)} lines, {len(content)} chars")
            for l in lines[:3]:
                print(f"    {l[:100]}")
        if metrics:
            print(f"  Metrics: {len(metrics)} items")
            for m in metrics:
                print(f"    {m['label']}: {m['value']}")
        if process_steps:
            print(f"  Steps: {len(process_steps)}")
            for ps in process_steps:
                print(f"    {ps['title']}: {ps.get('description','')[:60]}")
        if timeline:
            print(f"  Timeline: {len(timeline)} entries")
            for t in timeline:
                print(f"    {t['label']}: {t['title']}")
        if table:
            rows = table.get("rows", [])
            print(f"  Table: {len(rows)} rows x {len(table.get('headers',[]))} cols")
        if icon_items:
            print(f"  Icons: {len(icon_items)}")
            for ic in icon_items:
                print(f"    {ic['label']}: {ic.get('description','')}")
        if comparison:
            print(f"  Comparison: {len(comparison)} columns")
            for c in comparison:
                print(f"    {c['heading']}: {len(c.get('items',[]))} items")
        if not any([content, metrics, process_steps, timeline, table, icon_items, comparison]):
            print("  ** EMPTY **")
        print()


asyncio.run(check())
