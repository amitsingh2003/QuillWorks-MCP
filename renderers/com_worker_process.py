"""
renderers/com_worker_process.py – COM rendering in an isolated subprocess.

Run as:
    python -m renderers.com_worker_process --spec <path.json> --out <path.docx>
    python -m renderers.com_worker_process --spec <path.json> --out <path.pptx> --type pptx
    python -m renderers.com_worker_process --spec <path.json> --out <path.xlsx> --type excel

Exit codes:
    0 — rendered successfully
    1 — rendering error (details on stderr as JSON)

Why a subprocess?
    If a COM call hangs (e.g. Office shows a dialog box, macro warning, or
    licensing popup), the calling process can kill it with a timeout instead
    of blocking the entire MCP server.  A crash in this subprocess does NOT
    crash the server.

This module is also the entry point for process-pool-based rendering used
by preview_tools._render_in_subprocess().
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# When run as a standalone script (not via -m), ensure the project root is
# on sys.path so that `from models...` and `from renderers...` work.
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# Prevent loading the full renderers/__init__.py (which imports pywin32 COM
# objects). We only need specific renderer modules, imported inside functions.


def _render_word(spec_path: Path, out_path: Path) -> None:
    from models.document_models import DocumentSpec
    from renderers.word_renderer_docx import WordDocxRenderer

    spec_json = spec_path.read_text(encoding="utf-8")
    spec = DocumentSpec.model_validate_json(spec_json)
    renderer = WordDocxRenderer()
    renderer.render(spec, out_path, None)


def _render_pptx(spec_path: Path, out_path: Path) -> None:
    from models.presentation_models import PresentationSpec
    from renderers.ppt_renderer_pptx import PptxRenderer

    spec_json = spec_path.read_text(encoding="utf-8")
    spec = PresentationSpec.model_validate_json(spec_json)
    renderer = PptxRenderer()
    renderer.render(spec, out_path)


def _render_excel(spec_path: Path, out_path: Path) -> None:
    from models.spreadsheet_models import SpreadsheetSpec
    from renderers.excel_renderer import ExcelRenderer

    spec_json = spec_path.read_text(encoding="utf-8")
    spec = SpreadsheetSpec.model_validate_json(spec_json)
    renderer = ExcelRenderer()
    renderer.render(spec, out_path)


_RENDERERS = {
    "word":  _render_word,
    "pptx":  _render_pptx,
    "excel": _render_excel,
}


def main() -> int:
    parser = argparse.ArgumentParser(description="COM renderer subprocess")
    parser.add_argument("--spec",  required=True, help="Path to spec JSON file")
    parser.add_argument("--out",   required=True, help="Output file path")
    parser.add_argument("--type",  default="word", choices=list(_RENDERERS),
                        help="Document type: word | pptx | excel")
    args = parser.parse_args()

    spec_path = Path(args.spec)
    out_path  = Path(args.out)

    if not spec_path.exists():
        json.dump({"error": f"Spec file not found: {spec_path}"}, sys.stderr)
        return 1

    try:
        _RENDERERS[args.type](spec_path, out_path)
        return 0
    except Exception as exc:
        json.dump({"error": str(exc), "type": type(exc).__name__}, sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
