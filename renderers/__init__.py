"""renderers/__init__.py — genuinely lazy package exports.

Previously this eagerly imported every renderer at package load. That meant any
`import renderers.<x>` (e.g. the Word renderer) also pulled in the PPT/Excel
renderers and their transitive deps — including numpy, whose import is very slow
on some setups (AV / cloud-synced venv). On the MCP stdio server that turned a
simple create_word_document into a multi-minute stall.

Now each name is imported on first access via PEP 562 __getattr__, so
`from renderers.word_renderer_docx import WordDocxRenderer` pays only for what it
actually uses. Optional renderers that fail to import (missing pywin32/Office)
resolve to None, preserving the old graceful-degradation behaviour.
"""

import importlib

# attribute name -> submodule that defines it
_LAZY_EXPORTS = {
    "compute_spec_diff": ".diff_renderer",
    "SpecDiff": ".diff_renderer",
    "should_full_rerender": ".diff_renderer",
    "COMPool": ".com_pool",
    "get_com_pool": ".com_pool",
    "WordDocxRenderer": ".word_renderer_docx",
    "PptxRenderer": ".ppt_renderer_pptx",
    "ExcelRenderer": ".excel_renderer",
    "XlsxRenderer": ".excel_renderer_openpyxl",
}

# Optional renderers may be unavailable (no pywin32/Office); resolve to None.
_OPTIONAL = {"COMPool", "get_com_pool", "WordDocxRenderer", "PptxRenderer",
             "ExcelRenderer", "XlsxRenderer"}

__all__ = list(_LAZY_EXPORTS)


def __getattr__(name: str):
    module = _LAZY_EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module 'renderers' has no attribute {name!r}")
    try:
        mod = importlib.import_module(module, __name__)
        return getattr(mod, name)
    except (ImportError, AttributeError):
        if name in _OPTIONAL:
            return None
        raise


def __dir__():
    return sorted(__all__)
