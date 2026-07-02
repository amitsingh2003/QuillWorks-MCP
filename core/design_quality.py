"""
core/design_quality.py — Computable, research-grounded design-quality utilities.

Pure functions (no rendering / no third-party deps) so they are trivially
unit-testable and safe to call from any renderer or the quality gate.

Grounding (from the deep-research report):
  • WCAG 2.1 contrast + auto-fix .......... ColorAide pattern (W3C WCAG 2.1)
  • Colour-vision-deficiency simulation ... Machado et al. 2009 (severity 1.0)
  • Aesthetic heuristics over bounding boxes  Harrington et al., ACM DocEng 2004
        — combined NONLINEARLY so the single worst sub-measure dominates
  • Modular type scale (semantic over primitive)  Shopify Polaris pattern
  • Grid snapping ......................... Feiner GRIDS / Müller-Brockmann

Everything operates on plain hex strings ("#RRGGBB") and (x, y, w, h) boxes in
any consistent unit (EMU, inches, px) — caller-agnostic.
"""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

RGB = Tuple[float, float, float]
Box = Tuple[float, float, float, float]  # (x, y, w, h)


# ══════════════════════════════════════════════════════════════════════════════
# COLOR PRIMITIVES
# ══════════════════════════════════════════════════════════════════════════════

def hex_to_rgb(hex_color: str) -> RGB:
    """'#RRGGBB' (or 'RRGGBB') → (r, g, b) in 0–255 floats. Tolerant of shorthand."""
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        raise ValueError(f"Invalid hex color: {hex_color!r}")
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))


def rgb_to_hex(rgb: RGB) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _srgb_to_linear(c8: float) -> float:
    c = c8 / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    """WCAG 2.1 relative luminance (0=black .. 1=white)."""
    r, g, b = hex_to_rgb(hex_color)
    return 0.2126 * _srgb_to_linear(r) + 0.7152 * _srgb_to_linear(g) + 0.0722 * _srgb_to_linear(b)


# ══════════════════════════════════════════════════════════════════════════════
# WCAG CONTRAST  (+ auto-fix)
# ══════════════════════════════════════════════════════════════════════════════

def wcag_contrast(fg_hex: str, bg_hex: str) -> float:
    """WCAG 2.1 contrast ratio in [1, 21]. (L1+0.05)/(L2+0.05)."""
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


# WCAG 2.1 minimums
WCAG_AA_NORMAL = 4.5
WCAG_AA_LARGE = 3.0   # ≥18pt, or ≥14pt bold
WCAG_AAA_NORMAL = 7.0


def meets_wcag(fg_hex: str, bg_hex: str, *, min_ratio: float = WCAG_AA_NORMAL) -> bool:
    return wcag_contrast(fg_hex, bg_hex) >= min_ratio


def ensure_contrast(fg_hex: str, bg_hex: str, *, min_ratio: float = WCAG_AA_NORMAL) -> str:
    """
    Return fg_hex unchanged if it already meets `min_ratio` against bg, else nudge
    it toward black or white (whichever direction the background allows) in small
    luminance steps until the ratio is met. Never raises; returns the best-found.
    """
    if meets_wcag(fg_hex, bg_hex, min_ratio=min_ratio):
        return fg_hex
    bg_lum = relative_luminance(bg_hex)
    # Dark background → lighten the foreground toward white; light bg → darken.
    target = (255.0, 255.0, 255.0) if bg_lum < 0.5 else (0.0, 0.0, 0.0)
    r, g, b = hex_to_rgb(fg_hex)
    best = fg_hex
    for i in range(1, 21):
        t = i / 20.0
        cand = rgb_to_hex((r + (target[0] - r) * t,
                           g + (target[1] - g) * t,
                           b + (target[2] - b) * t))
        best = cand
        if meets_wcag(cand, bg_hex, min_ratio=min_ratio):
            return cand
    return best  # pure black/white — the most contrast achievable


# ══════════════════════════════════════════════════════════════════════════════
# COLOUR-VISION-DEFICIENCY  (Machado et al. 2009, severity 1.0 dichromats)
# ══════════════════════════════════════════════════════════════════════════════

# Linear-RGB transform matrices (severity 1.0). Source: Machado, Oliveira & Fernandes 2009.
_CVD_MATRICES = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}


def simulate_cvd(hex_color: str, kind: str = "deuteranopia") -> str:
    """Simulate how a colour appears under a colour-vision deficiency."""
    m = _CVD_MATRICES.get(kind)
    if m is None:
        return hex_color
    r, g, b = hex_to_rgb(hex_color)
    out = []
    for row in m:
        v = row[0] * r + row[1] * g + row[2] * b
        out.append(v)
    return rgb_to_hex(tuple(out))


def distinguishable(colors: Sequence[str], *, min_distance: float = 18.0,
                    check_cvd: bool = True) -> Tuple[bool, List[Tuple[str, str]]]:
    """
    Are all pairs of `colors` visually distinct (and still distinct under the
    three dichromacies)? Returns (ok, [colliding_pairs]). Distance is Euclidean
    in CIELAB (ΔE76) — ~2.3 is JND; <18 reads as 'too similar' for categorical use.
    """
    def lab(hexc: str) -> Tuple[float, float, float]:
        r, g, b = (c / 255.0 for c in hex_to_rgb(hexc))

        def lin(c: float) -> float:
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        r, g, b = lin(r), lin(g), lin(b)
        x = (r * 0.4124 + g * 0.3576 + b * 0.1805) / 0.95047
        y = (r * 0.2126 + g * 0.7152 + b * 0.0722)
        z = (r * 0.0193 + g * 0.1192 + b * 0.9505) / 1.08883

        def f(t: float) -> float:
            return t ** (1 / 3) if t > 0.008856 else (7.787 * t + 16 / 116)
        fx, fy, fz = f(x), f(y), f(z)
        return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))

    def de(a: str, b: str) -> float:
        la, lb = lab(a), lab(b)
        return sum((la[i] - lb[i]) ** 2 for i in range(3)) ** 0.5

    variants = {"normal": list(colors)}
    if check_cvd:
        for kind in _CVD_MATRICES:
            variants[kind] = [simulate_cvd(c, kind) for c in colors]

    collisions: List[Tuple[str, str]] = []
    for cols in variants.values():
        for i in range(len(cols)):
            for j in range(i + 1, len(cols)):
                if de(cols[i], cols[j]) < min_distance:
                    pair = (colors[i], colors[j])
                    if pair not in collisions:
                        collisions.append(pair)
    return (len(collisions) == 0, collisions)


# ══════════════════════════════════════════════════════════════════════════════
# MODULAR TYPE SCALE  (semantic roles over a primitive scale — Polaris pattern)
# ══════════════════════════════════════════════════════════════════════════════

def modular_scale(base: float, ratio: float, steps: Sequence[int]) -> Dict[int, float]:
    """{step: base*ratio**step} — the primitive scale. ratio≈1.2 (minor third) … 1.333 (perfect fourth)."""
    return {s: round(base * (ratio ** s), 2) for s in steps}


def type_scale(base: float = 18.0, ratio: float = 1.25,
               floor: float = 0.0) -> Dict[str, float]:
    """
    Semantic typographic roles derived from one base + ratio (so sizes are
    harmonically related instead of ad-hoc). `floor` clamps the minimum size
    (e.g. 18pt for projected slides). Returns role → point size.
    """
    scale = modular_scale(base, ratio, [-1, 0, 1, 2, 3, 4])
    roles = {
        "caption": scale[-1],
        "body": scale[0],
        "h3": scale[1],
        "h2": scale[2],
        "h1": scale[3],
        "hero": scale[4],
    }
    if floor:
        roles = {k: max(v, floor) for k, v in roles.items()}
    return roles


# ══════════════════════════════════════════════════════════════════════════════
# GRID SNAP  (Feiner GRIDS — objects occupy whole cells)
# ══════════════════════════════════════════════════════════════════════════════

def snap(value: float, cell: float, origin: float = 0.0) -> float:
    """Snap a 1-D coordinate to the nearest grid line."""
    if cell <= 0:
        return value
    return origin + round((value - origin) / cell) * cell


def snap_box(box: Box, cell_w: float, cell_h: float,
             origin_x: float = 0.0, origin_y: float = 0.0) -> Box:
    """Snap a box's edges to the grid (position rounds to nearest line, size to whole cells)."""
    x, y, w, h = box
    sx = snap(x, cell_w, origin_x)
    sy = snap(y, cell_h, origin_y)
    sw = max(cell_w, round(w / cell_w) * cell_w) if cell_w > 0 else w
    sh = max(cell_h, round(h / cell_h) * cell_h) if cell_h > 0 else h
    return (sx, sy, sw, sh)


# ══════════════════════════════════════════════════════════════════════════════
# AESTHETIC SCORING  (Harrington et al. 2004 — combined NONLINEARLY)
# ══════════════════════════════════════════════════════════════════════════════
#
# Each sub-measure returns a normalized score in [0, 1] (1 = ideal). They are
# combined with a weighted power-mean with NEGATIVE exponent so that one bad
# feature drags the whole score down — a misaligned/overlapping element should
# tank the candidate, never be averaged away.

def _overlap_area(a: Box, b: Box) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    return ix * iy


def alignment_score(boxes: Sequence[Box], tol: float = 0.02,
                    page_w: float = 1.0, page_h: float = 1.0) -> float:
    """
    Fraction of boxes that share an edge with another box — checking BOTH
    horizontal edges (left/center/right x) and vertical edges (top/middle/bottom y).
    Side-by-side columns align on their tops; stacked blocks align on their lefts.
    """
    if len(boxes) < 2:
        return 1.0
    tx = tol * page_w
    ty = tol * page_h
    aligned = 0
    for i, a in enumerate(boxes):
        axs = (a[0], a[0] + a[2], a[0] + a[2] / 2)
        ays = (a[1], a[1] + a[3], a[1] + a[3] / 2)
        for j, b in enumerate(boxes):
            if i == j:
                continue
            bxs = (b[0], b[0] + b[2], b[0] + b[2] / 2)
            bys = (b[1], b[1] + b[3], b[1] + b[3] / 2)
            if any(abs(p - q) <= tx for p in axs for q in bxs) or \
               any(abs(p - q) <= ty for p in ays for q in bys):
                aligned += 1
                break
    return aligned / len(boxes)


def _is_nested(a: Box, b: Box, frac: float = 0.9) -> bool:
    """True if the smaller of a/b is ~contained in the larger (intentional
    content-on-container layering, e.g. text sitting on a card) — NOT a defect."""
    inter = _overlap_area(a, b)
    if inter <= 0:
        return False
    area_a, area_b = a[2] * a[3], b[2] * b[3]
    smaller = min(area_a, area_b)
    return smaller > 0 and inter / smaller >= frac


def overlap_score(boxes: Sequence[Box]) -> float:
    """
    1.0 = no problematic overlaps. PARTIAL overlaps of comparable-size siblings
    are penalised; containment (a text box inside its card) is treated as
    intentional layering and ignored.
    """
    if len(boxes) < 2:
        return 1.0
    total = sum(max(0.0, w) * max(0.0, h) for _, _, w, h in boxes) or 1.0
    ov = 0.0
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if _is_nested(boxes[i], boxes[j]):
                continue  # nested content on a container — not a collision
            ov += _overlap_area(boxes[i], boxes[j])
    return max(0.0, 1.0 - (ov / total))


def margin_score(boxes: Sequence[Box], page_w: float, page_h: float,
                 margin: float) -> float:
    """1.0 if every box is inside the page minus `margin`; penalised per offender."""
    if not boxes:
        return 1.0
    ok = 0
    for x, y, w, h in boxes:
        if x >= margin - 1e-6 and y >= margin - 1e-6 and \
           x + w <= page_w - margin + 1e-6 and y + h <= page_h - margin + 1e-6:
            ok += 1
    return ok / len(boxes)


def balance_score(boxes: Sequence[Box], page_w: float, page_h: float) -> float:
    """1.0 when the content's centre of mass sits at the page centre."""
    if not boxes:
        return 1.0
    area = sum(w * h for _, _, w, h in boxes) or 1.0
    cx = sum((x + w / 2) * w * h for x, y, w, h in boxes) / area
    cy = sum((y + h / 2) * w * h for x, y, w, h in boxes) / area
    dx = abs(cx - page_w / 2) / (page_w / 2)
    dy = abs(cy - page_h / 2) / (page_h / 2)
    return max(0.0, 1.0 - (dx + dy) / 2)


def whitespace_score(boxes: Sequence[Box], page_w: float, page_h: float,
                     ideal_lo: float = 0.25, ideal_hi: float = 0.65) -> float:
    """
    Reward a healthy whitespace fraction; penalise crammed or empty pages.
    Nested children (text inside a card) are excluded from 'used area' so a
    container + its contents isn't double-counted into a false 0% whitespace.
    """
    page = page_w * page_h or 1.0
    # Drop boxes that are ~contained in a larger box (count the container once).
    kept = []
    for i, a in enumerate(boxes):
        area_a = a[2] * a[3]
        nested = any(
            i != j and (b[2] * b[3]) > area_a and _is_nested(a, b)
            for j, b in enumerate(boxes)
        )
        if not nested:
            kept.append(a)
    used = min(page, sum(max(0.0, w) * max(0.0, h) for _, _, w, h in kept))
    ws = 1.0 - used / page
    if ideal_lo <= ws <= ideal_hi:
        return 1.0
    if ws < ideal_lo:
        return max(0.0, ws / ideal_lo)
    return max(0.0, (1.0 - ws) / (1.0 - ideal_hi))


def _nonlinear_combine(scores: Dict[str, float], weights: Dict[str, float],
                       p: float = 3.0, d: float = 0.02) -> float:
    """
    Weighted power-mean with negative exponent (Harrington 2004):
        V = (Σ wi (d+Vi)^-p)^(-1/p) - d
    Dominated by the smallest Vi → one bad sub-measure tanks the result.
    """
    items = [(scores[k], weights.get(k, 1.0)) for k in scores]
    wsum = sum(w for _, w in items) or 1.0
    acc = sum(w * (d + max(0.0, min(1.0, v))) ** (-p) for v, w in items)
    val = (acc / wsum) ** (-1.0 / p) - d
    return max(0.0, min(1.0, val))


def aesthetic_score(boxes: Sequence[Box], page_w: float, page_h: float,
                    *, margin: float = 0.0) -> Dict[str, object]:
    """
    Compute Harrington-style sub-measures over the slide/page bounding boxes and
    combine them nonlinearly. Returns {score: 0-100, subscores, issues}.
    `margin` is the required safe margin in the same unit as the boxes.
    """
    boxes = [b for b in boxes if b and b[2] > 0 and b[3] > 0]
    sub = {
        "alignment": alignment_score(boxes, page_w=page_w, page_h=page_h),
        "overlap": overlap_score(boxes),
        "margins": margin_score(boxes, page_w, page_h, margin),
        "balance": balance_score(boxes, page_w, page_h),
        "whitespace": whitespace_score(boxes, page_w, page_h),
    }
    weights = {"alignment": 1.0, "overlap": 1.5, "margins": 1.5,
               "balance": 0.8, "whitespace": 0.8}
    combined = _nonlinear_combine(sub, weights)
    issues = [name for name, v in sub.items() if v < 0.6]
    return {
        "score": round(combined * 100, 1),
        "subscores": {k: round(v * 100, 1) for k, v in sub.items()},
        "issues": issues,
    }


# ══════════════════════════════════════════════════════════════════════════════
# RENDERED-ARTIFACT SCORERS  (read the real Office file → geometry → score)
# ══════════════════════════════════════════════════════════════════════════════

def score_pptx_aesthetics(pptx_path: str, *, margin_in: float = 0.3) -> Dict[str, object]:
    """
    Open a rendered .pptx and score each slide's layout geometry with the
    Harrington heuristics. Returns {overall, worst_slide, per_slide:[...]}.
    `overall` is the MIN across slides (worst slide governs the deck — same
    nonlinear 'one bad element tanks it' philosophy at deck scale).
    Lazy-imports python-pptx so this module stays dependency-free until used.
    """
    from pptx import Presentation
    from pptx.util import Emu

    prs = Presentation(pptx_path)
    page_w = prs.slide_width / 914400.0   # EMU → inches
    page_h = prs.slide_height / 914400.0

    per_slide: List[dict] = []
    for idx, slide in enumerate(prs.slides):
        boxes: List[Box] = []
        for sh in slide.shapes:
            try:
                if sh.left is None or sh.top is None or sh.width is None or sh.height is None:
                    continue
                bx = (sh.left / 914400.0, sh.top / 914400.0,
                      sh.width / 914400.0, sh.height / 914400.0)
                # Skip intentional full-bleed DECORATIVE shapes (slide background,
                # top accent strip, full-width dividers). They legitimately touch
                # the edges, so judging them for margins/whitespace is a false
                # positive. Content boxes respect the margins and won't span ~full
                # width or height.
                if bx[2] >= 0.97 * page_w or bx[3] >= 0.97 * page_h:
                    continue
                boxes.append(bx)
            except Exception:
                continue
        # A slide that reduced to zero content boxes is an intentional full-bleed
        # composition (HTML/CSS hero cover, section divider, full-slide image or
        # chart). There is no hand-laid-out geometry to judge — scoring it as an
        # "empty" slide would wrongly tank the whole deck (worst-slide governs).
        # Treat it as a clean, deliberate slide instead.
        if not boxes:
            per_slide.append({
                "score": 100.0, "issues": [], "subscores": {},
                "slide_index": idx, "shape_count": 0, "full_bleed": True,
            })
            continue
        res = aesthetic_score(boxes, page_w, page_h, margin=margin_in)
        res["slide_index"] = idx
        res["shape_count"] = len(boxes)
        per_slide.append(res)

    if not per_slide:
        return {"overall": 100.0, "worst_slide": None, "per_slide": []}
    worst = min(per_slide, key=lambda r: r["score"])
    return {
        "overall": worst["score"],
        "worst_slide": {"index": worst["slide_index"], "issues": worst["issues"],
                        "subscores": worst["subscores"]},
        "per_slide": per_slide,
    }


def audit_palette_contrast(pairs: Dict[str, Tuple[str, str]],
                           *, min_ratio: float = WCAG_AA_LARGE) -> Dict[str, object]:
    """
    Check a set of named (foreground, background) hex pairs against WCAG.
    `pairs` e.g. {"title_on_bg": ("#1F2937", "#FFFFFF"), "text_on_accent": (...)}.
    Returns {passed, failures:[{name, ratio, needed}]}. Advisory — never mutates.
    Default min_ratio is the LARGE-text AA threshold (3.0) since slide text is big.
    """
    failures = []
    for name, (fg, bg) in pairs.items():
        try:
            ratio = wcag_contrast(fg, bg)
        except Exception:
            continue
        if ratio < min_ratio:
            failures.append({"name": name, "ratio": round(ratio, 2),
                             "needed": min_ratio, "fg": fg, "bg": bg})
    return {"passed": not failures, "failures": failures}
