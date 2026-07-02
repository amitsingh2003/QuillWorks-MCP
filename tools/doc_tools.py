"""
tools/doc_tools.py – Document metadata management and cross-document linking.

Provides two capabilities:

1. update_document_metadata
   Sets COM BuiltInDocumentProperties (Title, Author, Company, Subject, Keywords,
   Category) on any .docx / .pptx / .xlsx file.  These properties are visible in
   Windows Explorer, SharePoint metadata columns, and the Office File > Info pane.
   Setting them makes documents first-class assets rather than anonymous blobs.

2. add_related_documents
   Queries the SQLite document registry (cache/document_registry.py) to find the
   most semantically relevant documents and appends:
     • Word  (.docx) → "Related Documents" section with a styled table + hyperlinks
     • PPT   (.pptx) → "Related Documents" slide with a formatted list
   This creates the "Workspace" feeling — every generated document carries a live
   cross-reference to its sibling documents.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Header colour for the related-documents table (Word)
_TABLE_HEADER_BG = "#1E3A5F"   # dark navy
_TABLE_HEADER_FG = "#FFFFFF"   # white
_TABLE_ROW_ALT   = "#EBF3FB"   # light blue alternating row


from core.constants import hex_to_office_color as _hex_to_bgr


# ══════════════════════════════════════════════════════════════════════════════
# 1. update_document_metadata
# ══════════════════════════════════════════════════════════════════════════════

async def update_document_metadata_impl(
    file_path: str,
    title: str = "",
    author: str = "",
    company: str = "",
    subject: str = "",
    keywords: str = "",
    category: str = "",
    comments: str = "",
) -> str:
    """
    Set Office BuiltInDocumentProperties on a Word, PowerPoint, or Excel file.

    Updated properties appear in:
      • Windows Explorer → Details pane
      • SharePoint / OneDrive metadata columns
      • Office File > Info pane (Title, Author, etc.)
      • Search index (Windows Search / SharePoint indexer picks these up)

    Only non-empty arguments are written — existing values are preserved for
    any field left blank.

    Args:
        file_path: Absolute path to a .docx / .pptx / .xlsx file.
        title:     Document title (e.g. "Q3 2025 Status Report").
        author:    Author name.
        company:   Company / organisation.
        subject:   Subject / department (e.g. "Engineering").
        keywords:  Comma-separated search terms (e.g. "Q3,Finance,Confidential").
        category:  Category / type (e.g. "Status Report").
        comments:  Free-text comments shown in the Properties dialog.

    Returns:
        JSON: {"success": true, "updated": ["Title", …], "message": "…"}
    """
    path = Path(file_path)
    if not path.exists():
        return json.dumps({"success": False, "error": f"File not found: {file_path}"})

    ext = path.suffix.lower()
    if ext not in (".docx", ".pptx", ".xlsx"):
        return json.dumps({"success": False, "error": f"Unsupported type: {ext}"})

    # Security: validate document path is a real Office file
    from core.sandbox import validate_document_path, SecurityError
    try:
        path = validate_document_path(file_path)
    except SecurityError as sec_err:
        return json.dumps({"success": False, "error": str(sec_err)})

    props: dict[str, str] = {
        k: v for k, v in {
            "Title":    title,
            "Author":   author,
            "Company":  company,
            "Subject":  subject,
            "Keywords": keywords,
            "Category": category,
            "Comments": comments,
        }.items() if v
    }

    if not props:
        return json.dumps({"success": False, "error": "No metadata fields provided — pass at least one non-empty value."})

    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        app = None
        obj = None
        try:
            updated: list[str] = []
            errors: list[str] = []

            if ext == ".docx":
                app = win32com.client.Dispatch("Word.Application")
                app.Visible = False
                obj = app.Documents.Open(str(path.resolve()))
                bp = obj.BuiltinDocumentProperties

            elif ext == ".pptx":
                app = win32com.client.Dispatch("PowerPoint.Application")
                obj = app.Presentations.Open(str(path.resolve()), WithWindow=False)
                bp = obj.BuiltInDocumentProperties

            else:  # .xlsx
                app = win32com.client.Dispatch("Excel.Application")
                app.Visible = False
                app.DisplayAlerts = False
                obj = app.Workbooks.Open(str(path.resolve()))
                bp = obj.BuiltinDocumentProperties

            for prop_name, value in props.items():
                try:
                    bp(prop_name).Value = value
                    updated.append(prop_name)
                except Exception as e:
                    errors.append(f"{prop_name}: {e}")

            if ext == ".docx":
                obj.Save()
            elif ext == ".pptx":
                obj.Save()
            else:
                obj.Save()

            msg = f"✓ Updated {len(updated)} properties on '{path.name}': {', '.join(updated)}."
            if errors:
                msg += f" Skipped (read-only in this Office version): {'; '.join(errors[:3])}"

            return json.dumps({
                "success":  True,
                "updated":  updated,
                "skipped":  errors,
                "message":  msg,
            })

        finally:
            if obj is not None:
                try:
                    if ext == ".docx":
                        obj.Close(SaveChanges=False)
                    elif ext == ".pptx":
                        obj.Close()
                    else:
                        obj.Close(SaveChanges=False)
                except Exception:
                    pass
            if app is not None:
                try:
                    app.Quit()
                except Exception:
                    pass
            pythoncom.CoUninitialize()

    import asyncio
    return await asyncio.get_running_loop().run_in_executor(None, _run)


# ══════════════════════════════════════════════════════════════════════════════
# 2. add_related_documents
# ══════════════════════════════════════════════════════════════════════════════

async def add_related_documents_impl(
    file_path: str,
    query: str = "",
    max_related: int = 5,
    section_title: str = "Related Documents",
) -> str:
    """
    Append a "Related Documents" section (Word) or slide (PPT) using the registry.

    Searches the document registry (SQLite FTS5) to find the most relevant
    previously generated documents and cross-links them into the current file:

      • Word  → page break + Heading 2 + styled table (Title | Type | Date | Path)
                 with clickable hyperlinks on each file path
      • PPT   → new slide at end with formatted bullet list of related documents

    Args:
        file_path:     Absolute path to a .docx or .pptx file.
        query:         FTS5 search query to find related docs (e.g. "Q3 Revenue").
                       If empty, the filename stem is used as the query.
        max_related:   Maximum number of related documents to include (default 5).
        section_title: Title of the appended section / slide (default: "Related Documents").

    Returns:
        JSON: {"success": true, "related_count": N, "related": […], "message": "…"}
    """
    path = Path(file_path)
    if not path.exists():
        return json.dumps({"success": False, "error": f"File not found: {file_path}"})

    ext = path.suffix.lower()
    if ext not in (".docx", ".pptx"):
        return json.dumps({"success": False, "error": "add_related_documents supports .docx and .pptx only."})

    # ── Query the registry ────────────────────────────────────────────────────
    try:
        from cache.document_registry import search_documents_impl, list_all_documents_impl

        search_q = query.strip() or path.stem.replace("_", " ").replace("-", " ")
        raw = await search_documents_impl(search_q, file_type="", limit=max_related + 5)
        result = json.loads(raw)
        candidates: list[dict[str, Any]] = result.get("results", [])
    except Exception as exc:
        logger.warning("Registry query failed, falling back to list_all: %s", exc)
        try:
            raw = await list_all_documents_impl(file_type="", limit=max_related + 5)
            result = json.loads(raw)
            candidates = result.get("documents", [])
        except Exception as exc2:
            return json.dumps({"success": False, "error": f"Registry unavailable: {exc2}"})

    # Exclude self and non-existent files
    self_path = str(path.resolve())
    related = [
        d for d in candidates
        if d.get("file_path") != self_path
        and Path(d.get("file_path", "")).exists()
    ][:max_related]

    if not related:
        return json.dumps({
            "success": True,
            "related_count": 0,
            "related": [],
            "message": "No related documents found in the registry. "
                       "Generate and approve more documents first, then call register_document to enrich them.",
        })

    try:
        if ext == ".docx":
            return await _append_related_word(path, related, section_title)
        else:
            return await _append_related_ppt(path, related, section_title)
    except Exception as exc:
        logger.error("add_related_documents failed: %s", exc, exc_info=True)
        return json.dumps({"success": False, "error": str(exc)})


# ── Word: append related documents table ─────────────────────────────────────

async def _append_related_word(
    doc_path: Path,
    related: list[dict[str, Any]],
    section_title: str,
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

            # ── Insert page break + heading ───────────────────────────────────
            end = doc.Content.End - 1
            rng = doc.Range(end, end)
            rng.InsertBreak(7)              # wdPageBreak = 7
            rng = doc.Range(doc.Content.End - 1, doc.Content.End - 1)

            rng.Text = section_title
            try:
                rng.Style = doc.Styles("Heading 1")
            except Exception:
                rng.Font.Bold = True
                rng.Font.Size = 16
            rng.InsertParagraphAfter()

            # ── Intro sentence ────────────────────────────────────────────────
            intro_rng = doc.Range(doc.Content.End - 1, doc.Content.End - 1)
            intro_rng.Text = (
                "The following documents were generated in the same project context "
                "and may contain complementary information:"
            )
            intro_rng.Font.Size = 10
            intro_rng.Font.Italic = True
            intro_rng.InsertParagraphAfter()
            intro_rng = doc.Range(doc.Content.End - 1, doc.Content.End - 1)
            intro_rng.InsertParagraphAfter()

            # ── Create table ─────────────────────────────────────────────────
            table_rng = doc.Range(doc.Content.End - 1, doc.Content.End - 1)
            num_rows = len(related) + 1     # +1 for header
            tbl = doc.Tables.Add(table_rng, num_rows, 4)

            try:
                tbl.Style = "Table Grid"
            except Exception:
                pass
            tbl.AllowAutoFit = True

            # Set column widths (Title, Type, Date, Path)
            col_widths = [160.0, 45.0, 75.0, 160.0]
            for ci, w in enumerate(col_widths, 1):
                tbl.Columns(ci).Width = w

            # Header row
            headers = ["Document", "Type", "Date", "File Path"]
            header_row = tbl.Rows(1)
            header_row.HeadingFormat = True

            for ci, h in enumerate(headers, 1):
                cell = tbl.Cell(1, ci)
                cell.Range.Text = h
                cell.Range.Font.Bold = True
                cell.Range.Font.Size = 10
                cell.Range.Font.Color.RGB = _hex_to_bgr(_TABLE_HEADER_FG)
                cell.Shading.BackgroundPatternColor = _hex_to_bgr(_TABLE_HEADER_BG)

            # Data rows
            for ri, doc_info in enumerate(related, 2):
                title = doc_info.get("title") or Path(doc_info.get("filename", "")).stem
                ftype = doc_info.get("file_type", "").upper()
                date  = (doc_info.get("created_at") or "")[:10]
                fpath = doc_info.get("file_path", "")
                fname = doc_info.get("filename", fpath)

                tbl.Cell(ri, 1).Range.Text = title
                tbl.Cell(ri, 2).Range.Text = ftype
                tbl.Cell(ri, 3).Range.Text = date

                # Alternating row colour
                if ri % 2 == 0:
                    for ci in range(1, 5):
                        tbl.Cell(ri, ci).Shading.BackgroundPatternColor = _hex_to_bgr(_TABLE_ROW_ALT)

                # Path cell as hyperlink
                path_cell = tbl.Cell(ri, 4)
                try:
                    doc.Hyperlinks.Add(
                        Anchor=path_cell.Range,
                        Address=fpath,
                        TextToDisplay=fname,
                    )
                    path_cell.Range.Font.Size = 9
                except Exception:
                    path_cell.Range.Text = fname
                    path_cell.Range.Font.Size = 9

            # Set body font size for all data rows
            for ri in range(2, num_rows + 1):
                for ci in [1, 2, 3]:
                    tbl.Cell(ri, ci).Range.Font.Size = 10

            doc.Save()

            return json.dumps({
                "success": True,
                "related_count": len(related),
                "related": [{"title": d.get("title"), "file_path": d.get("file_path")} for d in related],
                "message": (
                    f"✓ Appended '{section_title}' section to '{doc_path.name}' "
                    f"with {len(related)} related document(s)."
                ),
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


# ── PPT: append related documents slide ──────────────────────────────────────

async def _append_related_ppt(
    doc_path: Path,
    related: list[dict[str, Any]],
    section_title: str,
) -> str:
    import pythoncom
    import win32com.client

    def _run() -> str:
        pythoncom.CoInitialize()
        ppt_app = None
        prs = None
        try:
            ppt_app = win32com.client.Dispatch("PowerPoint.Application")
            prs = ppt_app.Presentations.Open(str(doc_path.resolve()), WithWindow=False)

            slide_w = prs.PageSetup.SlideWidth

            # Add blank slide at end (ppLayoutBlank = 12)
            new_idx = prs.Slides.Count + 1
            prs.Slides.Add(new_idx, 12)
            slide = prs.Slides(new_idx)

            # Title text box
            title_box = slide.Shapes.AddTextbox(1, 40, 20, slide_w - 80, 55)
            title_box.Name = "RelatedDocsTitle"
            tf = title_box.TextFrame
            tf.TextRange.Text = section_title
            tf.TextRange.Font.Bold = True
            tf.TextRange.Font.Size = 24
            tf.TextRange.Font.Color.RGB = _hex_to_bgr(_TABLE_HEADER_BG)
            tf.TextRange.ParagraphFormat.Alignment = 1  # ppAlignLeft

            # Separator line (thin rectangle)
            sep = slide.Shapes.AddShape(1, 40, 78, slide_w - 80, 3)
            sep.Fill.ForeColor.RGB = _hex_to_bgr(_TABLE_HEADER_BG)
            sep.Fill.Solid()
            sep.Line.Visible = False

            # Intro blurb
            intro_box = slide.Shapes.AddTextbox(1, 40, 88, slide_w - 80, 30)
            intro_tf = intro_box.TextFrame
            intro_tf.TextRange.Text = "Generated in the same project context — may contain complementary information."
            intro_tf.TextRange.Font.Size = 11
            intro_tf.TextRange.Font.Italic = True
            intro_tf.TextRange.Font.Color.RGB = _hex_to_bgr("#666666")

            # Document list
            list_top  = 125.0
            row_h     = 42.0
            col_widths = [slide_w * 0.40, 70.0, 80.0, slide_w * 0.30]
            col_lefts  = [40.0]
            for w in col_widths[:-1]:
                col_lefts.append(col_lefts[-1] + w + 10)

            # Column headers
            col_headers = ["Document", "Type", "Date", "Filename"]
            for ci, (lbl, lft, wid) in enumerate(zip(col_headers, col_lefts, col_widths)):
                hb = slide.Shapes.AddTextbox(1, lft, list_top, wid, 22)
                hb.TextFrame.TextRange.Text = lbl
                hb.TextFrame.TextRange.Font.Size = 10
                hb.TextFrame.TextRange.Font.Bold = True
                hb.TextFrame.TextRange.Font.Color.RGB = _hex_to_bgr(_TABLE_HEADER_BG)

            # Data rows
            for ri, doc_info in enumerate(related):
                row_top = list_top + 26 + ri * row_h
                title   = doc_info.get("title") or Path(doc_info.get("filename", "?")).stem
                ftype   = doc_info.get("file_type", "").upper()
                date    = (doc_info.get("created_at") or "")[:10]
                fname   = doc_info.get("filename", "")

                row_bg = "#F5F9FF" if ri % 2 == 0 else "#FFFFFF"

                for val, lft, wid in zip(
                    [title, ftype, date, fname],
                    col_lefts,
                    col_widths,
                ):
                    rb = slide.Shapes.AddTextbox(1, lft, row_top, wid, row_h - 4)
                    rb.Fill.Visible = True
                    rb.Fill.ForeColor.RGB = _hex_to_bgr(row_bg)
                    rb.Fill.Solid()
                    rb.Line.Visible = False
                    rtf = rb.TextFrame
                    rtf.TextRange.Text = str(val)
                    rtf.TextRange.Font.Size = 10
                    rtf.TextRange.Font.Color.RGB = _hex_to_bgr("#1A1A2E")
                    rtf.VerticalAnchor = 3  # msoAnchorMiddle
                    rtf.WordWrap = True

            prs.Save()

            return json.dumps({
                "success": True,
                "related_count": len(related),
                "related": [{"title": d.get("title"), "file_path": d.get("file_path")} for d in related],
                "message": (
                    f"✓ Added '{section_title}' slide (slide {new_idx}) to '{doc_path.name}' "
                    f"with {len(related)} related document(s)."
                ),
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
