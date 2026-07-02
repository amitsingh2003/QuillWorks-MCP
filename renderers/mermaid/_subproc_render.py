"""
renderers/mermaid/_subproc_render.py — isolated Mermaid render entry point.

Invoked as a fresh subprocess by render_playwright.render_mermaid_assets:

    python -m renderers.mermaid._subproc_render <out_dir>

Reads a JSON params object from ``<out_dir>/params.json``
({code, width_px, height_px, theme, background, device_scale}), renders the
diagram with Playwright **in-process** (safe here — a brand-new interpreter has
no host asyncio loop to deadlock against), and writes:

    <out_dir>/out.png   (raster, if produced)
    <out_dir>/out.svg   (vector, if produced)

Why a subprocess: Playwright's sync API hangs forever when run inside the MCP
server's asyncio/stdio event loop (Chromium never launches). Running it in its
own process sidesteps that entirely, and the parent enforces a hard timeout.
"""

import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        sys.stderr.write("usage: _subproc_render <out_dir>\n")
        return 2
    out_dir = Path(sys.argv[1])
    try:
        params = json.loads((out_dir / "params.json").read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        sys.stderr.write(f"bad params: {e}\n")
        return 2

    from renderers.mermaid.render_playwright import _render_assets_inprocess

    assets = _render_assets_inprocess(
        code=params.get("code", ""),
        width_px=int(params.get("width_px", 2260)),
        height_px=int(params.get("height_px", 1036)),
        theme=params.get("theme", "default"),
        background=params.get("background", "transparent"),
        device_scale=float(params.get("device_scale", 2.0)),
        css=params.get("css", ""),
    )

    if not assets:
        sys.stderr.write("render produced no assets\n")
        return 1
    if assets.get("png"):
        (out_dir / "out.png").write_bytes(assets["png"])
    if assets.get("svg"):
        (out_dir / "out.svg").write_text(assets["svg"], encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
