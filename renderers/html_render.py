"""
renderers/html_render.py — generic HTML/CSS → PNG renderer (Playwright/Chromium).

This is the "magazine-grade" rendering path: arbitrary HTML+CSS (gradients,
layered shadows, real typography, flexbox/grid) screenshotted to a PNG that can
be dropped onto a slide as a full-bleed image. python-pptx shapes can't reach
this fidelity; a browser can.

Mirrors renderers/mermaid/render_playwright.py exactly for the concurrency model:
the actual render runs in an ISOLATED SUBPROCESS because Playwright's sync API
deadlocks inside the MCP server's asyncio/stdio loop (Chromium never launches).
File-based I/O (no parent<->child pipes) + a hard timeout guarantee it can never
hang the caller. Returns None on any failure so callers degrade to native shapes.

Offline: no network is used — the HTML must be self-contained (inline CSS, system
fonts, data: URIs). No external stylesheets/fonts/scripts are loaded.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import threading
from typing import Optional

logger = logging.getLogger(__name__)

# Prevent concurrent Playwright launches which can deadlock Chromium on Windows
_RENDER_LOCK = threading.Lock()


def render_html_to_png(
    html: str,
    width_px: int = 2560,
    height_px: int = 1440,
    device_scale: float = 2.0,
    timeout_s: int = 60,
) -> Optional[bytes]:
    """Render a self-contained HTML string to PNG bytes (None on failure).

    Runs in an isolated subprocess (see module docstring). Default geometry is
    16:9 at 2× scale — ideal for a full-bleed slide background.
    """
    import subprocess
    import sys
    import tempfile

    params = {
        "width_px": int(width_px),
        "height_px": int(height_px),
        "device_scale": float(device_scale),
    }
    proj_root = Path(__file__).resolve().parents[1]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        with tempfile.TemporaryDirectory(prefix="html_render_") as td:
            tdp = Path(td)
            # HTML goes in its own file (can be large); params stays small JSON.
            (tdp / "page.html").write_text(html, encoding="utf-8")
            (tdp / "params.json").write_text(json.dumps(params), encoding="utf-8")
            
            with _RENDER_LOCK:
                proc = subprocess.run(
                    [sys.executable, "-m", "renderers._subproc_html", str(tdp)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    cwd=str(proj_root), timeout=timeout_s, creationflags=creationflags,
                )
            
            png_p = tdp / "out.png"
            if png_p.exists():
                return png_p.read_bytes()
            tail = proc.stderr.decode("utf-8", errors="replace")[-300:] if proc.stderr else ""
            logger.warning("HTML subprocess produced no PNG (rc=%s): %s", proc.returncode, tail)
            return None
    except subprocess.TimeoutExpired:
        logger.warning("HTML subprocess render timed out (%ss) — falling back", timeout_s)
        return None
    except Exception as e:
        logger.warning("HTML subprocess render failed: %s", e)
        return None


def _render_html_inprocess(
    html: str,
    width_px: int = 2560,
    height_px: int = 1440,
    device_scale: float = 2.0,
) -> Optional[bytes]:
    """In-process Playwright HTML render. MUST run with no host asyncio loop —
    use render_html_to_png() (subprocess-isolated) from any server context."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        logger.warning("Playwright not available: %s", e)
        return None

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(
                    viewport={"width": width_px, "height": height_px},
                    device_scale_factor=device_scale,
                )
                page.set_content(html, wait_until="load")
                # Give web/system fonts + CSS gradients a beat to settle.
                try:
                    page.wait_for_timeout(150)
                except Exception:
                    pass
                return page.screenshot(
                    clip={"x": 0, "y": 0, "width": width_px, "height": height_px}
                )
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as e:
        logger.warning("Playwright HTML render failed: %s", e)
        return None
