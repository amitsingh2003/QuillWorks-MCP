"""
tools/chart_tools.py – Chart generation, embedding, and Excel data provenance.

Provides three capabilities:

1. generate_chart        – Generate a publication-quality PNG chart from raw data
                           using matplotlib (offline, no API key required).
                           Supported types: bar, horizontal_bar, line, pie, area,
                           scatter, grouped_bar, stacked_bar.

2. embed_chart_in_document – Embed a chart image into an existing Word (.docx),
                              PowerPoint (.pptx), or Excel (.xlsx) file via COM.

3. annotate_excel_cells  – Apply data-provenance color coding to Excel cells so
                           readers can see which values are verified, inferred, or
                           unverified. Adds color backgrounds and source comments
                           via COM automation.

Data format for generate_chart
──────────────────────────────
Single-series (shorthand):
    {"labels": ["Jan","Feb","Mar"], "values": [10,20,15], "label": "Revenue"}

Multi-series:
    {
      "labels": ["Q1","Q2","Q3","Q4"],
      "datasets": [
        {"label": "2025", "values": [100,150,120,200]},
        {"label": "2026", "values": [140, 95,130, 75]}
      ]
    }

Provenance annotations for annotate_excel_cells
─────────────────────────────────────────────────
    [
      {"sheet": "Sheet1", "cell": "B2", "confidence": "verified",   "source": "main.py:42", "note": "Direct scan"},
      {"sheet": "Sheet1", "cell": "C2", "confidence": "inferred",   "source": "RAG context"},
      {"sheet": "Sheet1", "cell": "D2", "confidence": "unverified"}
    ]

Confidence colour scheme:
    verified   → #E8F5E9 (light green)  border #4CAF50
    inferred   → #FFF9C4 (pale yellow)  border #FFC107
    unverified → #FFEBEE (light red)    border #F44336
"""

from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Chart output directory  (temp; agent can embed or user can open directly)
_CHART_DIR = Path(tempfile.gettempdir()) / "ms-word-mcp" / "charts"

# ── Colour palettes for charts ────────────────────────────────────────────────

_CHART_PALETTES: dict[str, list[str]] = {
    "corporate":  ["#1E3A5F", "#2E74B5", "#5B9BD5", "#9DC3E6", "#C9DCF0", "#E7F3FF"],
    "executive":  ["#1B365D", "#2E5090", "#4A7CC9", "#7FA9D8", "#B8D3ED", "#DCE9F7"],
    "modern":     ["#2563EB", "#7C3AED", "#06B6D4", "#10B981", "#F59E0B", "#EF4444"],
    "warm":       ["#92400E", "#B45309", "#D97706", "#F59E0B", "#FCD34D", "#FEF3C7"],
    "minimal":    ["#18181B", "#3F3F46", "#71717A", "#A1A1AA", "#D4D4D8", "#F4F4F5"],
    "client":     ["#0F4C81", "#1A73A8", "#5BA4CF", "#89C4E1", "#B8DDF0", "#DEEFF9"],
}
_DEFAULT_PALETTE = "corporate"

# ── Provenance colour scheme (Excel BGR integers) ────────────────────────────

from core.constants import hex_to_office_color as _hex_to_bgr


_PROVENANCE_STYLES: dict[str, dict[str, Any]] = {
    "verified": {
        "bg": _hex_to_bgr("#E8F5E9"),
        "border": _hex_to_bgr("#4CAF50"),
        "label": "VERIFIED",
    },
    "inferred": {
        "bg": _hex_to_bgr("#FFF9C4"),
        "border": _hex_to_bgr("#FFC107"),
        "label": "INFERRED",
    },
    "unverified": {
        "bg": _hex_to_bgr("#FFEBEE"),
        "border": _hex_to_bgr("#F44336"),
        "label": "UNVERIFIED",
    },
}


# ══════════════════════════════════════════════════════════════════════════════
# 1. generate_chart
# ══════════════════════════════════════════════════════════════════════════════

async def generate_chart_impl(
    data_json: str,
    chart_type: str = "bar",
    title: str = "",
    xlabel: str = "",
    ylabel: str = "",
    color_palette: str = "corporate",
    output_filename: str = "",
    width_inches: float = 10.0,
    height_inches: float = 6.0,
    dpi: int = 150,
) -> str:
    """
    Generate a publication-quality PNG chart from JSON data using matplotlib.

    Does NOT require an internet connection or API key.

    Args:
        data_json:       JSON string (see module docstring for formats).
        chart_type:      One of: bar, horizontal_bar, line, pie, area,
                         scatter, grouped_bar, stacked_bar.
        title:           Chart title (shown above the chart).
        xlabel:          X-axis label.
        ylabel:          Y-axis label.
        color_palette:   One of: corporate, executive, modern, warm, minimal, client.
        output_filename: Target filename (e.g. "revenue_chart.png").
                         Defaults to "<title>_chart.png" or "chart.png".
        width_inches:    Chart width in inches (default 10).
        height_inches:   Chart height in inches (default 6).
        dpi:             Resolution for the PNG (default 150 ≈ print quality).

    Returns:
        JSON: {"success": true, "chart_path": "...", "file_size_kb": …,
               "chart_type": "…", "message": "…"}
    """
    try:
        import matplotlib
        matplotlib.use("Agg")  # non-interactive backend (safe for server use)
        import matplotlib.pyplot as plt
        import numpy as np
    except ImportError:
        return json.dumps({
            "success": False,
            "error": "matplotlib is required. Run: pip install matplotlib",
        })

    # ── Parse data ────────────────────────────────────────────────────────────
    try:
        data: dict[str, Any] = json.loads(data_json)
    except json.JSONDecodeError as exc:
        return json.dumps({"success": False, "error": f"Invalid data_json: {exc}"})

    # Normalise to multi-series format
    labels: list[str] = [str(x) for x in data.get("labels", [])]
    if "datasets" in data:
        datasets: list[dict[str, Any]] = data["datasets"]
    else:
        # Single-series shorthand → wrap
        datasets = [{
            "label":  data.get("label", ""),
            "values": data.get("values", []),
        }]

    if not labels or not datasets:
        return json.dumps({"success": False, "error": "data_json must contain 'labels' and 'values' or 'datasets'."})

    # ── Style setup ───────────────────────────────────────────────────────────
    palette = _CHART_PALETTES.get(color_palette, _CHART_PALETTES[_DEFAULT_PALETTE])
    colors = (palette * ((max(len(datasets), 1) // len(palette)) + 1))[:len(datasets)]

    plt.rcParams.update({
        "font.family":       "DejaVu Sans",
        "font.size":         11,
        "axes.spines.top":   False,
        "axes.spines.right": False,
        "axes.grid":         True,
        "grid.alpha":        0.25,
        "grid.linestyle":    "--",
        "axes.titlesize":    14,
        "axes.titleweight":  "bold",
        "axes.labelsize":    11,
        "xtick.labelsize":   10,
        "ytick.labelsize":   10,
        "legend.fontsize":   10,
        "figure.facecolor":  "white",
        "axes.facecolor":    "white",
    })

    fig, ax = plt.subplots(figsize=(width_inches, height_inches))
    x = np.arange(len(labels))
    ctype = chart_type.lower().replace("-", "_")

    # ── Draw chart ────────────────────────────────────────────────────────────
    if ctype == "bar":
        width = 0.8 / max(len(datasets), 1)
        for i, ds in enumerate(datasets):
            offset = (i - (len(datasets) - 1) / 2) * width
            ax.bar(x + offset, ds["values"], width, label=ds["label"], color=colors[i], alpha=0.85)
        ax.set_xticks(x)
        ax.set_xticklabels(labels)

    elif ctype == "grouped_bar":
        width = 0.8 / max(len(datasets), 1)
        for i, ds in enumerate(datasets):
            offset = (i - (len(datasets) - 1) / 2) * width
            ax.bar(x + offset, ds["values"], width, label=ds["label"], color=colors[i], alpha=0.85)
        ax.set_xticks(x)
        ax.set_xticklabels(labels)

    elif ctype == "stacked_bar":
        bottoms = np.zeros(len(labels))
        for i, ds in enumerate(datasets):
            ax.bar(x, ds["values"], label=ds["label"], color=colors[i], bottom=bottoms, alpha=0.85)
            bottoms += np.array(ds["values"], dtype=float)
        ax.set_xticks(x)
        ax.set_xticklabels(labels)

    elif ctype == "horizontal_bar":
        width = 0.8 / max(len(datasets), 1)
        y = np.arange(len(labels))
        for i, ds in enumerate(datasets):
            offset = (i - (len(datasets) - 1) / 2) * width
            ax.barh(y + offset, ds["values"], width, label=ds["label"], color=colors[i], alpha=0.85)
        ax.set_yticks(y)
        ax.set_yticklabels(labels)
        ax.grid(axis="x", alpha=0.25, linestyle="--")
        ax.grid(axis="y", alpha=0)

    elif ctype == "line":
        for i, ds in enumerate(datasets):
            ax.plot(labels, ds["values"], marker="o", markersize=5,
                    linewidth=2.2, label=ds["label"], color=colors[i])

    elif ctype == "area":
        for i, ds in enumerate(datasets):
            ax.fill_between(labels, ds["values"], alpha=0.35, color=colors[i], label=ds["label"])
            ax.plot(labels, ds["values"], linewidth=2, color=colors[i])

    elif ctype == "scatter":
        for i, ds in enumerate(datasets):
            vals = ds["values"]
            if len(vals) >= 2 * len(labels):
                # paired (x, y) values provided as flat list
                xs = vals[::2]
                ys = vals[1::2]
            else:
                xs = list(range(len(vals)))
                ys = vals
            ax.scatter(xs, ys, label=ds["label"], color=colors[i], s=60, alpha=0.8)

    elif ctype == "pie":
        vals = datasets[0]["values"]
        wedge_colors = (palette * ((len(labels) // len(palette)) + 1))[:len(labels)]
        ax.pie(
            vals, labels=labels, colors=wedge_colors,
            autopct="%1.1f%%", startangle=140,
            wedgeprops={"edgecolor": "white", "linewidth": 1.5},
        )
        ax.set_aspect("equal")

    else:
        plt.close(fig)
        return json.dumps({"success": False,
                           "error": f"Unknown chart_type '{chart_type}'. "
                                    "Use: bar, horizontal_bar, line, pie, area, scatter, grouped_bar, stacked_bar"})

    # ── Professional polish (skip pie — it has no cartesian axes) ─────────────
    if ctype != "pie":
        # Despine: drop the top/right frame; lighten the rest.
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color("#D1D5DB")
        ax.tick_params(colors="#6B7280", length=0)
        # Subtle dashed grid on the value axis only, drawn behind the data.
        value_axis = "x" if ctype == "horizontal_bar" else "y"
        ax.grid(axis=value_axis, alpha=0.25, linestyle="--", color="#9CA3AF")
        ax.grid(axis=("y" if value_axis == "x" else "x"), alpha=0)
        ax.set_axisbelow(True)
        # Direct value labels on bars — more readable than reading off the grid.
        if ctype in ("bar", "grouped_bar", "horizontal_bar"):
            for container in ax.containers:
                try:
                    ax.bar_label(container, padding=2, fontsize=8, color="#374151")
                except Exception:
                    pass

    # ── Labels & legend ───────────────────────────────────────────────────────
    if title:
        ax.set_title(title, pad=12, fontweight="bold")
    if xlabel and ctype != "horizontal_bar":
        ax.set_xlabel(xlabel)
    if ylabel:
        ax.set_ylabel(ylabel)
    if len(datasets) > 1 or (len(datasets) == 1 and datasets[0].get("label")):
        if ctype != "pie":
            ax.legend(loc="best", framealpha=0.8)

    plt.tight_layout()

    # ── Save PNG ──────────────────────────────────────────────────────────────
    _CHART_DIR.mkdir(parents=True, exist_ok=True)
    safe_title = "".join(c if c.isalnum() or c in " _-" else "_" for c in (title or "chart"))
    fname = output_filename or f"{safe_title.strip().replace(' ', '_')}.png"
    if not fname.lower().endswith(".png"):
        fname += ".png"
    out_path = _CHART_DIR / fname

    fig.savefig(str(out_path), dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    size_kb = round(out_path.stat().st_size / 1024, 1)
    logger.info("generate_chart: saved %s (%.1f KB)", out_path.name, size_kb)

    return json.dumps({
        "success":     True,
        "chart_path":  str(out_path),
        "file_size_kb": size_kb,
        "chart_type":  chart_type,
        "dimensions":  f"{width_inches}×{height_inches} in @ {dpi} dpi",
        "message":     (
            f"✓ Chart generated: '{fname}' ({size_kb} KB). "
            "Use embed_chart_in_document to insert it into a Word/PPT/Excel file."
        ),
    })


# Named placeholder prefixes recognised in template shapes
_PLACEHOLDER_PREFIXES = ("chart_placeholder", "image_placeholder", "figure_placeholder")

# ══════════════════════════════════════════════════════════════════════════════
# 2. embed_chart_in_document
# ══════════════════════════════════════════════════════════════════════════════

async def embed_chart_in_document_impl(
    document_path: str,
    chart_image_path: str,
    width_inches: float = 6.0,
    caption: str = "",
    slide_index: int = 0,
    sheet_name: str = "",
    anchor_cell: str = "A1",
) -> str:
    """
    Embed a chart image (PNG/JPG) into an existing Office document via COM.

    Supports: .docx (Word), .pptx (PowerPoint), .xlsx (Excel).

    Args:
        document_path:    Absolute path to the target document (.docx/.pptx/.xlsx).
        chart_image_path: Absolute path to the chart image file (.png/.jpg).
        width_inches:     Desired image width in the document (default 6 in).
        caption:          Optional caption text placed below the chart (Word only).
        slide_index:      Slide number to embed into (PPT only; 0 = last slide).
        sheet_name:       Worksheet name to embed into (Excel only; "" = Sheet1).
        anchor_cell:      Top-left anchor cell for image placement (Excel/PPT; default "A1").

    Returns:
        JSON: {"success": true, "message": "…", "document_path": "…"}
    """
    doc_path = Path(document_path)
    img_path = Path(chart_image_path)

    if not doc_path.exists():
        return json.dumps({"success": False, "error": f"Document not found: {document_path}"})
    if not img_path.exists():
        return json.dumps({"success": False, "error": f"Chart image not found: {chart_image_path}"})

    ext = doc_path.suffix.lower()
    if ext not in (".docx", ".pptx", ".xlsx"):
        return json.dumps({"success": False, "error": f"Unsupported document type: {ext}"})

    # Security: validate document path
    from core.sandbox import validate_document_path, SecurityError
    try:
        doc_path = validate_document_path(doc_path)
    except SecurityError as sec_err:
        return json.dumps({"success": False, "error": str(sec_err)})

    # Security: validate chart image is actually an image.
    # NOTE: no ".svg" — Office COM (AddPicture / add_picture) can't embed SVG,
    # so allowing it through only fails later at embed time with a confusing error.
    img_ext = img_path.suffix.lower()
    if img_ext not in (".png", ".jpg", ".jpeg", ".gif", ".bmp"):
        return json.dumps({"success": False, "error": f"Unsupported image type: {img_ext}"})

    try:
        if ext == ".docx":
            return await _embed_in_word(doc_path, img_path, width_inches, caption)
        elif ext == ".pptx":
            return await _embed_in_ppt(doc_path, img_path, width_inches, slide_index)
        else:
            return await _embed_in_excel(doc_path, img_path, width_inches, sheet_name, anchor_cell)
    except Exception as exc:
        logger.error("embed_chart_in_document failed: %s", exc, exc_info=True)
        return json.dumps({"success": False, "error": str(exc)})


async def _embed_in_word(
    doc_path: Path,
    img_path: Path,
    width_inches: float,
    caption: str,
) -> str:
    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        word = None
        doc = None
        try:
            word = win32com.client.Dispatch("Word.Application")
            word.Visible = False
            doc = word.Documents.Open(str(doc_path.resolve()))

            # Insert at end of document
            end = doc.Content.End - 1
            rng = doc.Range(end, end)
            rng.InsertParagraphBefore()
            rng = doc.Range(rng.End, rng.End)

            shape = rng.InlineShapes.AddPicture(
                FileName=str(img_path.resolve()),
                LinkToFile=False,
                SaveWithDocument=True,
            )
            # Resize width; keep aspect ratio
            pt_per_inch = 72.0
            target_w = width_inches * pt_per_inch
            shape.LockAspectRatio = -1  # True in COM
            shape.Width = target_w

            # Optional caption
            if caption:
                cap_rng = doc.Range(shape.Range.End, shape.Range.End)
                cap_rng.InsertParagraphAfter()
                cap_rng = doc.Range(cap_rng.End, cap_rng.End)
                cap_rng.Text = caption
                cap_rng.Font.Italic = True
                cap_rng.Font.Size = 9
                cap_rng.ParagraphFormat.Alignment = 2  # wdAlignParagraphCenter

            doc.Save()
            return json.dumps({
                "success": True,
                "message": f"✓ Chart embedded in '{doc_path.name}' (Word, end of document).",
                "document_path": str(doc_path.resolve()),
            })
        finally:
            if doc is not None:
                try:
                    doc.Close(SaveChanges=False)
                except Exception:
                    pass
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    import asyncio
    return await asyncio.get_running_loop().run_in_executor(None, _run)


async def _embed_in_ppt(
    doc_path: Path,
    img_path: Path,
    width_inches: float,
    slide_index: int,
) -> str:
    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        ppt_app = None
        prs = None
        try:
            ppt_app = win32com.client.Dispatch("PowerPoint.Application")
            prs = ppt_app.Presentations.Open(
                str(doc_path.resolve()), WithWindow=False
            )
            n_slides = prs.Slides.Count
            idx = slide_index if 1 <= slide_index <= n_slides else n_slides

            slide = prs.Slides(idx)
            slide_w = prs.PageSetup.SlideWidth    # points
            slide_h = prs.PageSetup.SlideHeight

            pt_per_inch = 72.0
            target_w = width_inches * pt_per_inch

            # ── Check for named placeholder shapes ────────────────────────────
            # Template designers can pre-place shapes named "Chart_Placeholder_1",
            # "Image_Placeholder_N", etc.  If found, the image is inserted at the
            # exact placeholder coordinates and the placeholder shape is deleted.
            placeholder_found = False
            for i in range(1, slide.Shapes.Count + 1):
                try:
                    ph = slide.Shapes(i)
                    if ph.Name.lower().startswith(_PLACEHOLDER_PREFIXES):
                        left      = ph.Left
                        top       = ph.Top
                        target_w  = ph.Width
                        placeholder_found = True
                        ph.Delete()
                        break
                except Exception:
                    continue

            if not placeholder_found:
                # Centre horizontally, place at ~55% of slide height
                left = (slide_w - target_w) / 2
                top  = slide_h * 0.55

            # Height will be set by COM after inserting (aspect ratio preserved)
            slide.Shapes.AddPicture(
                FileName=str(img_path.resolve()),
                LinkToFile=False,
                SaveWithDocument=True,
                Left=left,
                Top=top,
                Width=target_w,
                Height=-1,  # COM ignores -1 and preserves aspect ratio
            )
            placed_via = "placeholder" if placeholder_found else "default position"
            prs.Save()
            return json.dumps({
                "success": True,
                "message": f"✓ Chart embedded in '{doc_path.name}' (slide {idx} of {n_slides}, {placed_via}).",
                "document_path": str(doc_path.resolve()),
                "placeholder_used": placeholder_found,
            })
        finally:
            if prs is not None:
                try:
                    prs.Close()
                except Exception:
                    pass
            if ppt_app is not None:
                try:
                    ppt_app.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    import asyncio
    return await asyncio.get_running_loop().run_in_executor(None, _run)


async def _embed_in_excel(
    doc_path: Path,
    img_path: Path,
    width_inches: float,
    sheet_name: str,
    anchor_cell: str,
) -> str:
    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        xl = None
        wb = None
        try:
            xl = win32com.client.Dispatch("Excel.Application")
            xl.Visible = False
            xl.DisplayAlerts = False
            wb = xl.Workbooks.Open(str(doc_path.resolve()))

            ws_name = sheet_name or wb.Worksheets(1).Name
            ws = wb.Worksheets(ws_name)

            cell = ws.Range(anchor_cell)
            left = cell.Left
            top  = cell.Top
            pt_per_inch = 72.0
            target_w = width_inches * pt_per_inch

            ws.Shapes.AddPicture(
                Filename=str(img_path.resolve()),
                LinkToFile=False,
                SaveWithDocument=True,
                Left=left,
                Top=top,
                Width=target_w,
                Height=-1,
            )
            wb.Save()
            return json.dumps({
                "success": True,
                "message": f"✓ Chart embedded in '{doc_path.name}' (sheet '{ws_name}', anchor {anchor_cell}).",
                "document_path": str(doc_path.resolve()),
            })
        finally:
            if wb is not None:
                try:
                    wb.Close(SaveChanges=False)
                except Exception:
                    pass
            if xl is not None:
                try:
                    xl.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    import asyncio
    return await asyncio.get_running_loop().run_in_executor(None, _run)


# ══════════════════════════════════════════════════════════════════════════════
# 3. annotate_excel_cells  (data provenance)
# ══════════════════════════════════════════════════════════════════════════════

async def annotate_excel_cells_impl(
    document_path: str,
    annotations_json: str,
) -> str:
    """
    Apply data-provenance color coding to Excel cells via COM.

    Color-codes cells to indicate how trustworthy each value is, and
    attaches a source comment so reviewers can trace the data lineage.

    Confidence levels and their visual treatment:
        "verified"   → light green  (#E8F5E9) — value confirmed from source file
        "inferred"   → pale yellow  (#FFF9C4) — value derived from context/RAG
        "unverified" → light red    (#FFEBEE) — value needs manual confirmation

    Args:
        document_path:    Absolute path to an .xlsx file (must be closed in Excel).
        annotations_json: JSON array of annotation objects, each with keys:
                            sheet      – worksheet name (default: first sheet)
                            cell       – cell reference, e.g. "B2" or "A1:D1" (range)
                            confidence – "verified" | "inferred" | "unverified"
                            source     – optional source reference string
                            note       – optional extra note text

    Returns:
        JSON: {"success": true, "annotated": N, "message": "…"}
    """
    doc_path = Path(document_path)
    if not doc_path.exists():
        return json.dumps({"success": False, "error": f"File not found: {document_path}"})
    if doc_path.suffix.lower() != ".xlsx":
        return json.dumps({"success": False, "error": "Only .xlsx files are supported."})

    # Security: validate document path
    from core.sandbox import validate_document_path, SecurityError
    try:
        doc_path = validate_document_path(doc_path)
    except SecurityError as sec_err:
        return json.dumps({"success": False, "error": str(sec_err)})

    try:
        annotations: list[dict[str, Any]] = json.loads(annotations_json)
    except json.JSONDecodeError as exc:
        return json.dumps({"success": False, "error": f"Invalid annotations_json: {exc}"})

    if not isinstance(annotations, list) or len(annotations) == 0:
        return json.dumps({"success": False, "error": "annotations_json must be a non-empty JSON array."})

    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        xl = None
        wb = None
        annotated = 0
        errors: list[str] = []

        try:
            xl = win32com.client.Dispatch("Excel.Application")
            xl.Visible = False
            xl.DisplayAlerts = False
            wb = xl.Workbooks.Open(str(doc_path.resolve()))

            for ann in annotations:
                sheet_name: str = ann.get("sheet", "")
                cell_ref:   str = ann.get("cell", "A1")
                confidence: str = ann.get("confidence", "unverified").lower()
                source:     str = ann.get("source", "")
                note:       str = ann.get("note", "")

                if confidence not in _PROVENANCE_STYLES:
                    confidence = "unverified"

                style = _PROVENANCE_STYLES[confidence]

                try:
                    ws = wb.Worksheets(sheet_name) if sheet_name else wb.Worksheets(1)
                    cell = ws.Range(cell_ref)

                    # Background fill
                    cell.Interior.Pattern = 1        # xlSolid
                    cell.Interior.Color = style["bg"]

                    # Thin border on all four sides
                    for border_id in (7, 8, 9, 10):  # xlEdgeLeft/Right/Top/Bottom
                        border = cell.Borders(border_id)
                        border.LineStyle = 1         # xlContinuous
                        border.Weight = 2            # xlThin
                        border.Color = style["border"]

                    # Comment (delete existing first to avoid duplicates)
                    try:
                        cell.Comment.Delete()
                    except Exception:
                        pass

                    lines = [f"[{style['label']}]"]
                    if source:
                        lines.append(f"Source: {source}")
                    if note:
                        lines.append(note)
                    comment_text = "\n".join(lines)
                    cmt = cell.AddComment(comment_text)
                    cmt.Shape.Width  = 180
                    cmt.Shape.Height = max(40, 18 * len(lines))

                    annotated += 1
                except Exception as cell_exc:
                    errors.append(f"{cell_ref}: {cell_exc}")

            wb.Save()

            msg = f"✓ Applied provenance colors to {annotated} cell(s) in '{doc_path.name}'."
            if errors:
                msg += f" Skipped {len(errors)}: {'; '.join(errors[:3])}"
            return json.dumps({
                "success":   True,
                "annotated": annotated,
                "errors":    errors,
                "message":   msg,
            })
        finally:
            if wb is not None:
                try:
                    wb.Close(SaveChanges=False)
                except Exception:
                    pass
            if xl is not None:
                try:
                    xl.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    import asyncio
    return await asyncio.get_running_loop().run_in_executor(None, _run)
