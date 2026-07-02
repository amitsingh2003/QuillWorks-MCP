"""
renderers/_subproc_html.py — isolated HTML → PNG render entry point.

Invoked as a fresh subprocess by html_render.render_html_to_png:

    python -m renderers._subproc_html <out_dir>

Reads ``<out_dir>/page.html`` + ``<out_dir>/params.json``
({width_px, height_px, device_scale}), renders with Playwright **in-process**
(safe here — a brand-new interpreter has no host asyncio loop to deadlock
against), and writes ``<out_dir>/out.png`` if produced.

See html_render.py for why a subprocess is required.
"""

import json
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        sys.stderr.write("usage: _subproc_html <out_dir>\n")
        return 2
    out_dir = Path(sys.argv[1])
    try:
        params = json.loads((out_dir / "params.json").read_text(encoding="utf-8"))
        html = (out_dir / "page.html").read_text(encoding="utf-8")
    except (ValueError, OSError) as e:
        sys.stderr.write(f"bad params: {e}\n")
        return 2

    from renderers.html_render import _render_html_inprocess

    png = _render_html_inprocess(
        html=html,
        width_px=int(params.get("width_px", 2560)),
        height_px=int(params.get("height_px", 1440)),
        device_scale=float(params.get("device_scale", 2.0)),
    )

    if not png:
        sys.stderr.write("render produced no png\n")
        return 1
    (out_dir / "out.png").write_bytes(png)
    return 0


if __name__ == "__main__":
    sys.exit(main())
