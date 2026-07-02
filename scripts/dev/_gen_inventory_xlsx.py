"""Generate a File / Code Inventory Excel workbook for this workspace.

Bypasses the MCP server (whose pooled Excel COM instance is in a bad state)
by spawning a fresh win32com Excel process in this script.
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from renderers.excel_renderer_openpyxl import XlsxRenderer
from models.spreadsheet_models import (
    SpreadsheetSpec, SheetData, SheetColumn, SpreadsheetStyle,
)

IGNORE_DIRS = {
    ".git", ".cache", "__pycache__", ".pytest_cache", "outputs", "logs",
    "ms_office_automation_mcp.egg-info", ".venv", "venv", "node_modules",
}
IGNORE_FILES_PREFIX = ("_",)  # skip workspace helper scripts


def categorize(path: Path) -> str:
    s = path.suffix.lower()
    if s == ".py":
        parts = path.parts
        if "tests" in parts:
            return "Test"
        if any(p in {"agents", "tools", "renderers", "cache", "core", "models", "templates"} for p in parts):
            return "Source"
        return "Script"
    if s in {".md", ".rst", ".txt"}:
        return "Docs"
    if s in {".json", ".toml", ".yaml", ".yml", ".ini", ".cfg"}:
        return "Config"
    if s in {".bat", ".ps1", ".sh"}:
        return "Script"
    return "Other"


def collect_files(root: Path) -> list[dict]:
    rows = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in IGNORE_DIRS for part in rel.parts):
            continue
        if rel.parts and rel.parts[0].startswith(IGNORE_FILES_PREFIX) and rel.parent == Path():
            continue
        try:
            size = p.stat().st_size
        except OSError:
            continue
        loc = 0
        if p.suffix.lower() in {".py", ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".bat", ".ps1", ".sh"}:
            try:
                loc = sum(1 for _ in p.open("r", encoding="utf-8", errors="ignore"))
            except OSError:
                loc = 0
        rows.append({
            "path": str(rel).replace("\\", "/"),
            "name": p.name,
            "folder": str(rel.parent).replace("\\", "/") if rel.parent != Path() else "(root)",
            "ext": p.suffix.lower() or "(none)",
            "category": categorize(p),
            "size_bytes": size,
            "size_kb": round(size / 1024, 2),
            "lines": loc,
        })
    return rows


def build_spec(rows: list[dict]) -> SpreadsheetSpec:
    # --- All Files sheet ---
    all_cols = [
        SheetColumn(header="Path"),
        SheetColumn(header="Folder"),
        SheetColumn(header="Name"),
        SheetColumn(header="Category"),
        SheetColumn(header="Extension"),
        SheetColumn(header="Size (KB)", number_format="#,##0.00"),
        SheetColumn(header="Lines", number_format="#,##0"),
    ]
    all_rows = sorted(rows, key=lambda r: r["path"])
    all_sheet = SheetData(
        name="All Files",
        columns=all_cols,
        rows=[[r["path"], r["folder"], r["name"], r["category"], r["ext"], r["size_kb"], r["lines"]] for r in all_rows],
        include_filters=True,
        freeze_header=True,
        include_totals=True,
    )

    # --- Statistics sheet (by category) ---
    cats: dict[str, dict] = {}
    for r in rows:
        c = cats.setdefault(r["category"], {"files": 0, "size_kb": 0.0, "lines": 0})
        c["files"] += 1
        c["size_kb"] += r["size_kb"]
        c["lines"] += r["lines"]
    stats_rows = [
        [k, v["files"], round(v["size_kb"], 2), v["lines"]]
        for k, v in sorted(cats.items(), key=lambda kv: -kv[1]["files"])
    ]
    stats_sheet = SheetData(
        name="By Category",
        columns=[
            SheetColumn(header="Category"),
            SheetColumn(header="Files", number_format="#,##0"),
            SheetColumn(header="Total Size (KB)", number_format="#,##0.00"),
            SheetColumn(header="Total Lines", number_format="#,##0"),
        ],
        rows=stats_rows,
        include_filters=False,
        include_totals=True,
    )

    # --- Source files (Python only) ---
    py_rows = [r for r in rows if r["ext"] == ".py" and r["category"] == "Source"]
    py_rows.sort(key=lambda r: -r["lines"])
    src_sheet = SheetData(
        name="Source Files",
        columns=[
            SheetColumn(header="Path"),
            SheetColumn(header="Module"),
            SheetColumn(header="Lines", number_format="#,##0"),
            SheetColumn(header="Size (KB)", number_format="#,##0.00"),
        ],
        rows=[[r["path"], r["folder"], r["lines"], r["size_kb"]] for r in py_rows],
        include_filters=True,
        include_totals=True,
    )

    # --- Config files ---
    cfg_rows = [r for r in rows if r["category"] == "Config"]
    cfg_rows.sort(key=lambda r: r["path"])
    cfg_sheet = SheetData(
        name="Config Files",
        columns=[
            SheetColumn(header="Path"),
            SheetColumn(header="Extension"),
            SheetColumn(header="Size (KB)", number_format="#,##0.00"),
        ],
        rows=[[r["path"], r["ext"], r["size_kb"]] for r in cfg_rows],
        include_filters=True,
    )

    # --- By folder (top-level) ---
    folders: dict[str, dict] = {}
    for r in rows:
        top = r["folder"].split("/")[0] if r["folder"] != "(root)" else "(root)"
        f = folders.setdefault(top, {"files": 0, "size_kb": 0.0, "lines": 0})
        f["files"] += 1
        f["size_kb"] += r["size_kb"]
        f["lines"] += r["lines"]
    folder_rows = [
        [k, v["files"], round(v["size_kb"], 2), v["lines"]]
        for k, v in sorted(folders.items(), key=lambda kv: -kv[1]["files"])
    ]
    folder_sheet = SheetData(
        name="By Folder",
        columns=[
            SheetColumn(header="Top-Level Folder"),
            SheetColumn(header="Files", number_format="#,##0"),
            SheetColumn(header="Total Size (KB)", number_format="#,##0.00"),
            SheetColumn(header="Total Lines", number_format="#,##0"),
        ],
        rows=folder_rows,
        include_filters=False,
        include_totals=True,
    )

    return SpreadsheetSpec(
        title="MS Office MCP — Code Inventory",
        subtitle="Full file inventory and statistics for the workspace",
        doc_type="File / Code Inventory",
        status="Draft",
        confidentiality="Internal Use Only",
        sheets=[all_sheet, stats_sheet, folder_sheet, src_sheet, cfg_sheet],
        style=SpreadsheetStyle(),
        include_summary_sheet=True,
    )


def main() -> int:
    print("Scanning workspace...")
    rows = collect_files(ROOT)
    print(f"  found {len(rows)} files")

    spec = build_spec(rows)

    out_dir = ROOT / "outputs"
    out_dir.mkdir(exist_ok=True)
    tmp_out = out_dir / "MS_MCP_Code_Inventory.xlsx"

    print(f"Rendering to: {tmp_out}")
    renderer = XlsxRenderer()
    result = renderer.render(spec, tmp_out, None)
    size_kb = result.stat().st_size / 1024
    print(f"  OK  {size_kb:.1f} KB")

    downloads = Path.home() / "Downloads"
    downloads.mkdir(exist_ok=True)
    final = downloads / "MS_MCP_Code_Inventory.xlsx"
    n = 1
    while final.exists():
        n += 1
        final = downloads / f"MS_MCP_Code_Inventory_v{n}.xlsx"
    shutil.copy2(result, final)
    print(f"Saved to: {final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
