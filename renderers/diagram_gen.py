"""
renderers/diagram_gen.py – Professional diagram generator for Word documents.

Generates architecture, flow, and component diagrams as PNG images
using Pillow. Designed to be embedded in Word docs via python-docx.

Diagram types:
  - Architecture layer diagram (shows module hierarchy)
  - Pipeline flow diagram (shows data flow through steps)
  - Component relationship diagram (shows connections)
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

# ══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════════════

# Default colors (professional blue theme)
_COLORS = {
    "primary": "#1B4F9B",
    "secondary": "#C0392B",
    "accent": "#2E86C1",
    "light": "#EBF5FB",
    "lighter": "#F8FBFD",
    "border": "#AED6F1",
    "text": "#1F2937",
    "muted": "#6B7280",
    "white": "#FFFFFF",
    "bg": "#FAFBFC",
    "arrow": "#5B7FA4",
    "success": "#27AE60",
    "warning": "#F39C12",
}

# Try to use a nice font, fall back to default
def _get_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    """Get a font, trying system fonts then falling back to default."""
    font_candidates = [
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    if bold:
        font_candidates = [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/calibrib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ] + font_candidates

    for path in font_candidates:
        try:
            return ImageFont.truetype(path, size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


def _hex_to_rgb(hex_str: str) -> Tuple[int, int, int]:
    """Convert '#RRGGBB' to (R, G, B) tuple."""
    h = hex_str.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


# ══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class DiagramBox:
    """A single box/node in a diagram."""
    label: str
    sublabel: str = ""
    color: str = ""  # override color
    icon: str = ""   # emoji/symbol prefix


@dataclass
class DiagramLayer:
    """A horizontal layer in an architecture diagram."""
    name: str
    boxes: List[DiagramBox] = field(default_factory=list)
    color: str = ""


@dataclass
class FlowStep:
    """A step in a flow/pipeline diagram."""
    label: str
    sublabel: str = ""
    color: str = ""


# ══════════════════════════════════════════════════════════════════════════════
# ARCHITECTURE LAYER DIAGRAM
# ══════════════════════════════════════════════════════════════════════════════

def generate_architecture_diagram(
    layers: List[DiagramLayer],
    title: str = "System Architecture",
    width: int = 1400,
    accent_color: str = "#1B4F9B",
) -> io.BytesIO:
    """
    Generate a layered architecture diagram.

    Each layer is a horizontal row with boxes for its components.
    Layers are stacked vertically with connecting lines.

    Returns: BytesIO containing PNG image data.
    """
    colors = _COLORS.copy()
    colors["primary"] = accent_color

    # Dimensions
    padding = 40
    layer_height = 90
    layer_gap = 20
    box_height = 55
    title_height = 60

    # Calculate total height
    total_height = title_height + padding + (layer_height + layer_gap) * len(layers) + padding
    img = Image.new("RGB", (width, total_height), _hex_to_rgb(colors["bg"]))
    draw = ImageDraw.Draw(img)

    font_title = _get_font(22, bold=True)
    font_layer = _get_font(13, bold=True)
    font_box = _get_font(12, bold=True)
    font_sub = _get_font(10)

    # Title
    title_bbox = draw.textbbox((0, 0), title, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    draw.text(
        ((width - title_w) // 2, padding),
        title,
        fill=_hex_to_rgb(colors["primary"]),
        font=font_title,
    )

    # Draw layers
    y_offset = title_height + padding
    layer_colors = ["#EBF5FB", "#FEF9E7", "#FDEDEC", "#E8F8F5", "#F4ECF7", "#FBEEE6"]

    for i, layer in enumerate(layers):
        layer_color = layer.color or layer_colors[i % len(layer_colors)]
        layer_y = y_offset + i * (layer_height + layer_gap)

        # Layer background (rounded rect)
        _draw_rounded_rect(
            draw,
            (padding, layer_y, width - padding, layer_y + layer_height),
            radius=12,
            fill=_hex_to_rgb(layer_color),
            outline=_hex_to_rgb(colors["border"]),
        )

        # Layer name (left side)
        draw.text(
            (padding + 15, layer_y + 8),
            layer.name.upper(),
            fill=_hex_to_rgb(colors["muted"]),
            font=font_layer,
        )

        # Boxes within the layer
        if layer.boxes:
            box_area_start = padding + 15
            box_area_width = width - 2 * padding - 30
            n_boxes = len(layer.boxes)
            box_width = min(180, (box_area_width - (n_boxes - 1) * 12) // n_boxes)
            total_boxes_width = n_boxes * box_width + (n_boxes - 1) * 12
            box_start_x = box_area_start + (box_area_width - total_boxes_width) // 2

            for j, box in enumerate(layer.boxes):
                bx = box_start_x + j * (box_width + 12)
                by = layer_y + 28
                box_color = box.color or colors["primary"]

                # Box (rounded)
                _draw_rounded_rect(
                    draw,
                    (bx, by, bx + box_width, by + box_height),
                    radius=8,
                    fill=_hex_to_rgb(colors["white"]),
                    outline=_hex_to_rgb(box_color),
                    outline_width=2,
                )

                # Box label
                label = box.label
                if box.icon:
                    label = f"{box.icon} {label}"
                label_bbox = draw.textbbox((0, 0), label, font=font_box)
                lw = label_bbox[2] - label_bbox[0]
                # Truncate if too wide
                while lw > box_width - 16 and len(label) > 5:
                    label = label[:-2] + "…"
                    label_bbox = draw.textbbox((0, 0), label, font=font_box)
                    lw = label_bbox[2] - label_bbox[0]

                draw.text(
                    (bx + (box_width - lw) // 2, by + 10),
                    label,
                    fill=_hex_to_rgb(box_color),
                    font=font_box,
                )

                # Sublabel
                if box.sublabel:
                    sub_bbox = draw.textbbox((0, 0), box.sublabel, font=font_sub)
                    sw = sub_bbox[2] - sub_bbox[0]
                    sub_text = box.sublabel
                    while sw > box_width - 12 and len(sub_text) > 5:
                        sub_text = sub_text[:-2] + "…"
                        sub_bbox = draw.textbbox((0, 0), sub_text, font=font_sub)
                        sw = sub_bbox[2] - sub_bbox[0]
                    draw.text(
                        (bx + (box_width - sw) // 2, by + 32),
                        sub_text,
                        fill=_hex_to_rgb(colors["muted"]),
                        font=font_sub,
                    )

        # Arrow between layers
        if i < len(layers) - 1:
            arrow_x = width // 2
            arrow_y_start = layer_y + layer_height + 2
            arrow_y_end = layer_y + layer_height + layer_gap - 2
            draw.line(
                [(arrow_x, arrow_y_start), (arrow_x, arrow_y_end)],
                fill=_hex_to_rgb(colors["arrow"]),
                width=2,
            )
            # Arrowhead
            draw.polygon(
                [(arrow_x - 5, arrow_y_end - 6), (arrow_x + 5, arrow_y_end - 6), (arrow_x, arrow_y_end)],
                fill=_hex_to_rgb(colors["arrow"]),
            )

    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(150, 150))
    buf.seek(0)
    return buf


# ══════════════════════════════════════════════════════════════════════════════
# PIPELINE FLOW DIAGRAM
# ══════════════════════════════════════════════════════════════════════════════

def generate_flow_diagram(
    steps: List[FlowStep],
    title: str = "Document Generation Pipeline",
    width: int = 1400,
    accent_color: str = "#1B4F9B",
) -> io.BytesIO:
    """
    Generate a horizontal flow/pipeline diagram.

    Steps are shown as connected boxes with arrows between them.

    Returns: BytesIO containing PNG image data.
    """
    colors = _COLORS.copy()
    colors["primary"] = accent_color

    padding = 40
    title_height = 55
    step_height = 70
    total_height = title_height + step_height + padding * 3

    img = Image.new("RGB", (width, total_height), _hex_to_rgb(colors["bg"]))
    draw = ImageDraw.Draw(img)

    font_title = _get_font(20, bold=True)
    font_step = _get_font(13, bold=True)
    font_sub = _get_font(10)

    # Title
    title_bbox = draw.textbbox((0, 0), title, font=font_title)
    title_w = title_bbox[2] - title_bbox[0]
    draw.text(
        ((width - title_w) // 2, padding),
        title,
        fill=_hex_to_rgb(colors["primary"]),
        font=font_title,
    )

    # Steps
    n = len(steps)
    if n == 0:
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        return buf

    arrow_width = 30
    available_width = width - 2 * padding - (n - 1) * arrow_width
    step_width = available_width // n
    y = title_height + padding

    step_colors = ["#1B4F9B", "#2E86C1", "#27AE60", "#F39C12", "#8E44AD", "#C0392B"]

    for i, step in enumerate(steps):
        x = padding + i * (step_width + arrow_width)
        sc = step.color or step_colors[i % len(step_colors)]

        # Step box (rounded, with colored top accent)
        _draw_rounded_rect(
            draw,
            (x, y, x + step_width, y + step_height),
            radius=10,
            fill=_hex_to_rgb(colors["white"]),
            outline=_hex_to_rgb(sc),
            outline_width=2,
        )

        # Top accent bar
        draw.rectangle(
            (x + 2, y + 2, x + step_width - 2, y + 6),
            fill=_hex_to_rgb(sc),
        )

        # Step number circle
        circle_x = x + 14
        circle_y = y + 15
        draw.ellipse(
            (circle_x - 10, circle_y - 10, circle_x + 10, circle_y + 10),
            fill=_hex_to_rgb(sc),
        )
        num_text = str(i + 1)
        num_bbox = draw.textbbox((0, 0), num_text, font=font_step)
        nw = num_bbox[2] - num_bbox[0]
        nh = num_bbox[3] - num_bbox[1]
        draw.text(
            (circle_x - nw // 2, circle_y - nh // 2 - 2),
            num_text,
            fill=_hex_to_rgb(colors["white"]),
            font=font_step,
        )

        # Label
        label = step.label
        label_bbox = draw.textbbox((0, 0), label, font=font_step)
        lw = label_bbox[2] - label_bbox[0]
        while lw > step_width - 40 and len(label) > 5:
            label = label[:-2] + "…"
            label_bbox = draw.textbbox((0, 0), label, font=font_step)
            lw = label_bbox[2] - label_bbox[0]
        draw.text(
            (x + 30, y + 18),
            label,
            fill=_hex_to_rgb(colors["text"]),
            font=font_step,
        )

        # Sublabel
        if step.sublabel:
            sub = step.sublabel
            sub_bbox = draw.textbbox((0, 0), sub, font=font_sub)
            sw = sub_bbox[2] - sub_bbox[0]
            while sw > step_width - 20 and len(sub) > 5:
                sub = sub[:-2] + "…"
                sub_bbox = draw.textbbox((0, 0), sub, font=font_sub)
                sw = sub_bbox[2] - sub_bbox[0]
            draw.text(
                (x + 12, y + 42),
                sub,
                fill=_hex_to_rgb(colors["muted"]),
                font=font_sub,
            )

        # Arrow to next step
        if i < n - 1:
            ax_start = x + step_width + 4
            ax_end = x + step_width + arrow_width - 4
            ay = y + step_height // 2
            draw.line(
                [(ax_start, ay), (ax_end, ay)],
                fill=_hex_to_rgb(colors["arrow"]),
                width=2,
            )
            # Arrowhead
            draw.polygon(
                [(ax_end - 7, ay - 5), (ax_end - 7, ay + 5), (ax_end, ay)],
                fill=_hex_to_rgb(colors["arrow"]),
            )

    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(150, 150))
    buf.seek(0)
    return buf


# ══════════════════════════════════════════════════════════════════════════════
# COMPONENT DIAGRAM (simpler, shows key connections)
# ══════════════════════════════════════════════════════════════════════════════

def generate_component_diagram(
    components: List[DiagramBox],
    connections: List[Tuple[int, int, str]],  # (from_idx, to_idx, label)
    title: str = "Component Overview",
    width: int = 1200,
    accent_color: str = "#1B4F9B",
) -> io.BytesIO:
    """
    Generate a component relationship diagram.

    Components are arranged in a grid with labeled connections.

    Returns: BytesIO containing PNG image data.
    """
    colors = _COLORS.copy()
    colors["primary"] = accent_color

    padding = 40
    title_height = 55
    comp_width = 160
    comp_height = 65
    h_gap = 60
    v_gap = 50

    # Arrange in grid (max 4 per row)
    cols = min(4, len(components))
    rows = (len(components) + cols - 1) // cols

    grid_width = cols * comp_width + (cols - 1) * h_gap
    grid_height = rows * comp_height + (rows - 1) * v_gap
    total_height = title_height + grid_height + padding * 3

    img = Image.new("RGB", (width, total_height), _hex_to_rgb(colors["bg"]))
    draw = ImageDraw.Draw(img)

    font_title = _get_font(20, bold=True)
    font_comp = _get_font(12, bold=True)
    font_sub = _get_font(9)
    font_conn = _get_font(9)

    # Title
    title_bbox = draw.textbbox((0, 0), title, font=font_title)
    tw = title_bbox[2] - title_bbox[0]
    draw.text(
        ((width - tw) // 2, padding),
        title,
        fill=_hex_to_rgb(colors["primary"]),
        font=font_title,
    )

    # Position components
    grid_start_x = (width - grid_width) // 2
    grid_start_y = title_height + padding + 10
    positions = []

    comp_colors = ["#1B4F9B", "#2E86C1", "#27AE60", "#F39C12", "#8E44AD", "#C0392B", "#1ABC9C", "#E74C3C"]

    for i, comp in enumerate(components):
        row = i // cols
        col = i % cols
        cx = grid_start_x + col * (comp_width + h_gap)
        cy = grid_start_y + row * (comp_height + v_gap)
        positions.append((cx, cy))

        cc = comp.color or comp_colors[i % len(comp_colors)]

        # Component box
        _draw_rounded_rect(
            draw,
            (cx, cy, cx + comp_width, cy + comp_height),
            radius=10,
            fill=_hex_to_rgb(colors["white"]),
            outline=_hex_to_rgb(cc),
            outline_width=2,
        )

        # Left accent bar
        draw.rectangle(
            (cx + 2, cy + 8, cx + 5, cy + comp_height - 8),
            fill=_hex_to_rgb(cc),
        )

        # Label
        label = comp.label
        label_bbox = draw.textbbox((0, 0), label, font=font_comp)
        lw = label_bbox[2] - label_bbox[0]
        while lw > comp_width - 20 and len(label) > 5:
            label = label[:-2] + "…"
            label_bbox = draw.textbbox((0, 0), label, font=font_comp)
            lw = label_bbox[2] - label_bbox[0]
        draw.text(
            (cx + 12, cy + 12),
            label,
            fill=_hex_to_rgb(cc),
            font=font_comp,
        )

        # Sublabel
        if comp.sublabel:
            sub = comp.sublabel
            sub_bbox = draw.textbbox((0, 0), sub, font=font_sub)
            sw = sub_bbox[2] - sub_bbox[0]
            while sw > comp_width - 16 and len(sub) > 5:
                sub = sub[:-2] + "…"
                sub_bbox = draw.textbbox((0, 0), sub, font=font_sub)
                sw = sub_bbox[2] - sub_bbox[0]
            draw.text(
                (cx + 12, cy + 34),
                sub,
                fill=_hex_to_rgb(colors["muted"]),
                font=font_sub,
            )

    # Draw connections
    for from_idx, to_idx, label in connections:
        if from_idx >= len(positions) or to_idx >= len(positions):
            continue
        fx, fy = positions[from_idx]
        tx, ty = positions[to_idx]

        # Calculate connection points (center of edges)
        from_cx = fx + comp_width // 2
        from_cy = fy + comp_height // 2
        to_cx = tx + comp_width // 2
        to_cy = ty + comp_height // 2

        # Determine which edge to connect from/to
        if abs(from_cx - to_cx) > abs(from_cy - to_cy):
            # Horizontal connection
            if from_cx < to_cx:
                start = (fx + comp_width, from_cy)
                end = (tx, to_cy)
            else:
                start = (fx, from_cy)
                end = (tx + comp_width, to_cy)
        else:
            # Vertical connection
            if from_cy < to_cy:
                start = (from_cx, fy + comp_height)
                end = (to_cx, ty)
            else:
                start = (from_cx, fy)
                end = (to_cx, ty + comp_height)

        draw.line([start, end], fill=_hex_to_rgb(colors["arrow"]), width=2)

        # Connection label at midpoint
        if label:
            mid_x = (start[0] + end[0]) // 2
            mid_y = (start[1] + end[1]) // 2
            draw.text(
                (mid_x + 3, mid_y - 12),
                label,
                fill=_hex_to_rgb(colors["muted"]),
                font=font_conn,
            )

    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(150, 150))
    buf.seek(0)
    return buf


# ══════════════════════════════════════════════════════════════════════════════
# HELPER: Draw rounded rectangle
# ══════════════════════════════════════════════════════════════════════════════

def _draw_rounded_rect(
    draw: ImageDraw.Draw,
    coords: Tuple[int, int, int, int],
    radius: int = 10,
    fill=None,
    outline=None,
    outline_width: int = 1,
) -> None:
    """Draw a rounded rectangle."""
    x0, y0, x1, y1 = coords
    # Use pieslice for corners + rectangles for body
    draw.rounded_rectangle(coords, radius=radius, fill=fill, outline=outline, width=outline_width)


# ══════════════════════════════════════════════════════════════════════════════
# HIGH-LEVEL: Build diagrams from workspace data
# ══════════════════════════════════════════════════════════════════════════════

def build_architecture_diagram_from_spec(spec_dict: dict, accent_color: str = "#1B4F9B") -> io.BytesIO:
    """
    Auto-generate an architecture diagram from document spec/workspace data.

    Reads sections and project structure to determine layers and components.
    If sections contain meaningful names, those are used; otherwise a generic
    layered diagram is produced based on detected file types.
    """
    sections = spec_dict.get("sections", [])
    title_text = spec_dict.get("title", "Project")

    # Try to extract meaningful layers from the spec sections
    # Look for headings that suggest architecture layers
    section_headings = [s.get("heading", "") for s in sections if s.get("heading")]

    # Attempt to derive layers from section content (look for component mentions)
    layers = _derive_layers_from_spec(spec_dict)

    if not layers:
        # Fallback: generic project layers based on common patterns
        layers = [
            DiagramLayer(
                name="Application Layer",
                boxes=[DiagramBox("Entry Points", "CLI / API"), DiagramBox("Configuration", "settings")],
            ),
            DiagramLayer(
                name="Business Logic",
                boxes=[DiagramBox("Core Modules", "domain logic"), DiagramBox("Services", "processing")],
            ),
            DiagramLayer(
                name="Data & Storage",
                boxes=[DiagramBox("Database", "persistence"), DiagramBox("Cache", "in-memory")],
            ),
        ]

    diagram_title = f"{title_text} — System Architecture"
    if len(diagram_title) > 60:
        diagram_title = "System Architecture"

    return generate_architecture_diagram(
        layers=layers,
        title=diagram_title,
        accent_color=accent_color,
    )


def _derive_layers_from_spec(spec_dict: dict) -> List[DiagramLayer]:
    """
    Derive architecture layers from workspace scan data in the spec.

    Looks at section content for mentions of directories, modules, frameworks.
    Returns empty list if not enough data to build a meaningful diagram.
    """
    sections = spec_dict.get("sections", [])
    all_content = " ".join(s.get("content", "") for s in sections).lower()

    # Detect technology keywords to build relevant layers
    layers: List[DiagramLayer] = []

    # Detect frontend layer
    frontend_boxes = []
    if any(kw in all_content for kw in ["react", "vue", "angular", "svelte", "nextjs", "next.js"]):
        frontend_boxes.append(DiagramBox("UI Framework", "components"))
    if any(kw in all_content for kw in ["html", "css", "tailwind", "scss", "styles"]):
        frontend_boxes.append(DiagramBox("Styling", "CSS/UI"))
    if any(kw in all_content for kw in ["pages", "routes", "router", "navigation"]):
        frontend_boxes.append(DiagramBox("Routing", "navigation"))
    if frontend_boxes:
        layers.append(DiagramLayer(name="Frontend / UI", boxes=frontend_boxes))

    # Detect API / server layer
    api_boxes = []
    if any(kw in all_content for kw in ["fastapi", "flask", "express", "django", "api", "endpoint", "controller"]):
        api_boxes.append(DiagramBox("API Layer", "endpoints"))
    if any(kw in all_content for kw in ["middleware", "auth", "authentication", "jwt", "oauth"]):
        api_boxes.append(DiagramBox("Auth / Middleware", "security"))
    if any(kw in all_content for kw in ["websocket", "grpc", "graphql"]):
        api_boxes.append(DiagramBox("Protocol Layer", "communication"))
    if api_boxes:
        layers.append(DiagramLayer(name="API / Server", boxes=api_boxes))

    # Detect business logic / services layer
    logic_boxes = []
    if any(kw in all_content for kw in ["service", "handler", "processor", "engine", "manager"]):
        logic_boxes.append(DiagramBox("Services", "business logic"))
    if any(kw in all_content for kw in ["model", "schema", "entity", "domain"]):
        logic_boxes.append(DiagramBox("Domain Models", "data structures"))
    if any(kw in all_content for kw in ["validator", "validation", "rule"]):
        logic_boxes.append(DiagramBox("Validation", "rules"))
    if any(kw in all_content for kw in ["worker", "queue", "task", "celery", "job"]):
        logic_boxes.append(DiagramBox("Workers", "async tasks"))
    if logic_boxes:
        layers.append(DiagramLayer(name="Business Logic", boxes=logic_boxes))

    # Detect data / storage layer
    data_boxes = []
    if any(kw in all_content for kw in ["database", "sql", "postgres", "mysql", "sqlite", "mongodb", "db"]):
        data_boxes.append(DiagramBox("Database", "persistence"))
    if any(kw in all_content for kw in ["cache", "redis", "memcache"]):
        data_boxes.append(DiagramBox("Cache", "fast access"))
    if any(kw in all_content for kw in ["storage", "s3", "blob", "file"]):
        data_boxes.append(DiagramBox("File Storage", "assets"))
    if data_boxes:
        layers.append(DiagramLayer(name="Data & Storage", boxes=data_boxes))

    # Detect infrastructure layer
    infra_boxes = []
    if any(kw in all_content for kw in ["docker", "container", "kubernetes", "k8s"]):
        infra_boxes.append(DiagramBox("Containers", "orchestration"))
    if any(kw in all_content for kw in ["ci/cd", "pipeline", "github actions", "jenkins", "deploy"]):
        infra_boxes.append(DiagramBox("CI/CD", "automation"))
    if any(kw in all_content for kw in ["monitoring", "logging", "metrics", "observability"]):
        infra_boxes.append(DiagramBox("Monitoring", "observability"))
    if infra_boxes:
        layers.append(DiagramLayer(name="Infrastructure", boxes=infra_boxes))

    return layers


def build_pipeline_diagram(accent_color: str = "#1B4F9B") -> io.BytesIO:
    """Generate a generic document generation pipeline flow diagram."""
    steps = [
        FlowStep("Scan", "Workspace files"),
        FlowStep("Analyze", "Structure & content"),
        FlowStep("Build", "Document spec"),
        FlowStep("Quality", "Validate & score"),
        FlowStep("Render", "Format output"),
        FlowStep("Output", "Final document"),
    ]

    return generate_flow_diagram(
        steps=steps,
        title="Document Generation Pipeline",
        accent_color=accent_color,
    )


def build_tool_flow_diagram(accent_color: str = "#1B4F9B") -> io.BytesIO:
    """Generate a generic tool request flow diagram."""
    steps = [
        FlowStep("User Request", "AI assistant"),
        FlowStep("Server", "Route to tool"),
        FlowStep("Handler", "Scan & build spec"),
        FlowStep("Quality", "Verify content"),
        FlowStep("Renderer", "Format document"),
        FlowStep("Approval", "Preview & save"),
    ]

    return generate_flow_diagram(
        steps=steps,
        title="Request Flow",
        accent_color=accent_color,
    )
