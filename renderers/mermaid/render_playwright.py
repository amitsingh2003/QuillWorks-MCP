"""
renderers/mermaid/render_playwright.py — Playwright-based Mermaid → PNG renderer.

Uses a real browser (Chromium) to render Mermaid.js diagrams with pixel-perfect
quality. This is the PRIMARY rendering path because:
  - Actual font metrics (no guessing character widths)
  - Proper edge routing via dagre/elkjs
  - All diagram types supported (flowchart, sequence, class, ER, pie, etc.)
  - Transparent backgrounds for compositing over any slide color
  - 2x device scale for retina-quality output

Offline by default: the Mermaid library is vendored at
``renderers/mermaid/vendor/mermaid.min.js`` and injected directly into the page,
so no network/CDN call is made. If the vendored asset is missing it falls back
to loading the pinned CDN build (requires internet).

Falls back gracefully overall: if Playwright/Chromium is unavailable, callers
catch the ``None`` return and use the native Pillow / python-pptx backend.

Installation:
    pip install playwright
    playwright install chromium
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Vendored Mermaid library — injected into the page so rendering is fully offline.
_VENDOR_JS = Path(__file__).parent / "vendor" / "mermaid.min.js"
_mermaid_js_cache: Optional[str] = None

# CDN fallback (pinned) — only used if the vendored asset is absent.
_MERMAID_CDN = "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"


def _load_mermaid_js() -> Optional[str]:
    """Read the vendored Mermaid bundle once and cache it. None if unavailable."""
    global _mermaid_js_cache
    if _mermaid_js_cache is None:
        try:
            _mermaid_js_cache = _VENDOR_JS.read_text(encoding="utf-8")
        except OSError:
            logger.warning(
                "Vendored mermaid.min.js not found at %s — falling back to CDN",
                _VENDOR_JS,
            )
            _mermaid_js_cache = ""
    return _mermaid_js_cache or None


# JS run inside the page: configure Mermaid and render the .mermaid element.
# Returns when rendering has fully settled, so the caller can screenshot safely.
_RENDER_JS = """
async ({ theme, css }) => {
  mermaid.initialize({
    startOnLoad: false,
    theme: theme,
    themeCSS: css || '',
    securityLevel: 'loose',
    // htmlLabels:false → labels render as native SVG <text>, not HTML
    // <foreignObject>. Word/PowerPoint's SVG engine cannot render foreignObject,
    // so without this the embedded vector shows shapes but no text.
    htmlLabels: false,
    themeVariables: {
      fontSize: '14px',
      fontFamily: 'Segoe UI, Calibri, Arial, sans-serif'
    },
    flowchart: { curve: 'basis', padding: 20, htmlLabels: false },
    sequence: { mirrorActors: true, bottomMarginAdj: 10 }
  });
  await mermaid.run({ querySelector: '#mermaid-container .mermaid' });
}
"""


def render_mermaid_assets(
    code: str,
    width_px: int = 2260,
    height_px: int = 1036,
    theme: str = "default",
    background: str = "transparent",
    device_scale: float = 2.0,
) -> Optional[dict]:
    """Render Mermaid code and return ``{"png": bytes, "svg": str | None}``.

    Runs the actual Playwright render in an **isolated subprocess**. Playwright's
    sync API must not run inside a host asyncio event loop — doing so (e.g. inside
    the MCP server, which drives an asyncio/stdio loop) deadlocks: Chromium never
    launches and the worker parks forever. A fresh subprocess has its own clean
    interpreter with no host loop, so the sync API is safe there. A hard timeout
    guarantees this can never hang the caller again.

    Returns None on any failure (caller falls back to Pillow / native shapes).
    """
    import subprocess
    import sys
    import tempfile

    params = {
        "code": code, "width_px": width_px, "height_px": height_px,
        "theme": theme, "background": background, "device_scale": device_scale,
        "css": css,
    }
    # Project root = .../renderers/mermaid/render_playwright.py -> parents[2]
    proj_root = Path(__file__).resolve().parents[2]
    # NO parent<->child pipes: params go in via a file, results come out via files,
    # and the child's std streams are detached (DEVNULL / a log file). Pipes here
    # deadlock inside the MCP server's stdio runtime — a Chromium grandchild
    # inherits the pipe handle, so communicate() never sees EOF and hangs even
    # past the timeout. File I/O removes that entire failure mode and lets the
    # hard timeout actually fire.
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        with tempfile.TemporaryDirectory(prefix="mmd_render_") as td:
            tdp = Path(td)
            (tdp / "params.json").write_text(json.dumps(params), encoding="utf-8")
            with open(tdp / "stderr.log", "wb") as errf:
                proc = subprocess.run(
                    [sys.executable, "-m", "renderers.mermaid._subproc_render", str(tdp)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errf,
                    cwd=str(proj_root), timeout=90, creationflags=creationflags,
                )
            out: dict = {}
            png_p = tdp / "out.png"
            svg_p = tdp / "out.svg"
            if png_p.exists():
                out["png"] = png_p.read_bytes()
            if svg_p.exists():
                out["svg"] = svg_p.read_text(encoding="utf-8")
            if not out:
                tail = ""
                try:
                    tail = (tdp / "stderr.log").read_text(encoding="utf-8", errors="replace")[-300:]
                except Exception:
                    pass
                logger.warning("Mermaid subprocess produced no assets (rc=%s): %s",
                               proc.returncode, tail)
            return out or None
    except subprocess.TimeoutExpired:
        logger.warning("Mermaid subprocess render timed out (90s) — falling back")
        return None
    except Exception as e:
        logger.warning("Mermaid subprocess render failed: %s", e)
        return None


def _render_assets_inprocess(
    code: str,
    width_px: int = 2260,
    height_px: int = 1036,
    theme: str = "default",
    background: str = "transparent",
    device_scale: float = 2.0,
) -> Optional[dict]:
    """In-process Playwright render (``{"png", "svg"}``). MUST be called from a
    process/thread with no running asyncio loop — use render_mermaid_assets()
    (which isolates this in a subprocess) from any async/server context."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        logger.warning("Playwright not available: %s", e)
        return None

    mermaid_js = _load_mermaid_js()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                return _render_on_browser(
                    browser, code, mermaid_js,
                    width_px, height_px, theme, background, device_scale,
                )
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as e:
        logger.warning("Playwright Mermaid render failed: %s", e)
        return None


def render_mermaid_png(
    code: str,
    width_px: int = 2260,
    height_px: int = 1036,
    theme: str = "default",
    background: str = "transparent",
    device_scale: float = 2.0,
) -> Optional[bytes]:
    """Render Mermaid code to PNG bytes (None on failure). See render_mermaid_assets."""
    assets = render_mermaid_assets(
        code, width_px, height_px, theme, background, device_scale
    )
    return assets.get("png") if assets else None


def _render_on_browser(
    browser,
    code: str,
    mermaid_js: Optional[str],
    width_px: int,
    height_px: int,
    theme: str,
    background: str,
    device_scale: float,
    css: str,
) -> Optional[dict]:
    """Render a single diagram on an already-launched browser (same thread)."""
    page = None
    try:
        page = browser.new_page(
            viewport={"width": width_px, "height": height_px},
            device_scale_factor=device_scale,
        )

        # Minimal page containing just the diagram source. The Mermaid library
        # itself is injected separately (see add_script_tag below) so we never
        # have to embed a 3 MB blob inside the HTML string — and never risk a
        # stray "</script>" inside the minified bundle breaking the markup.
        html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
  body {{
    margin: 0;
    padding: 0;
    background: {background};
    display: flex;
    align-items: center;
    justify-content: center;
    width: {width_px}px;
    height: {height_px}px;
    overflow: hidden;
  }}
  #mermaid-container {{ max-width: 100%; max-height: 100%; }}
  #mermaid-container svg {{ max-width: {width_px}px; max-height: {height_px}px; }}
</style>
</head>
<body>
<div id="mermaid-container">
  <pre class="mermaid">
{_escape_html(code)}
  </pre>
</div>
</body>
</html>"""

        page.set_content(html, wait_until="load")

        # Inject the Mermaid library — vendored (offline) or CDN fallback.
        if mermaid_js:
            page.add_script_tag(content=mermaid_js)
        else:
            page.add_script_tag(url=_MERMAID_CDN)

        # Configure + render, awaiting full completion before screenshotting.
        page.evaluate(_RENDER_JS, {"theme": theme, "css": css})

        # Capture the native SVG markup (vector) + a PNG raster of the same node.
        svg_markup = None
        svg_element = page.query_selector("#mermaid-container svg")
        if svg_element:
            try:
                svg_markup = svg_element.evaluate("el => el.outerHTML")
            except Exception:
                svg_markup = None
            png_bytes = svg_element.screenshot(
                type="png",
                omit_background=(background == "transparent"),
            )
        else:
            container = page.query_selector("#mermaid-container")
            if container:
                png_bytes = container.screenshot(
                    type="png",
                    omit_background=(background == "transparent"),
                )
            else:
                png_bytes = page.screenshot(
                    type="png",
                    omit_background=(background == "transparent"),
                    full_page=False,
                )

        return {"png": png_bytes, "svg": svg_markup}

    except Exception as e:
        logger.warning("Playwright Mermaid render failed: %s", e)
        return None
    finally:
        if page:
            try:
                page.close()
            except Exception:
                pass


def _escape_html(text: str) -> str:
    """Escape HTML special characters in Mermaid code."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
