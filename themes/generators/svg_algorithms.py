import random
from typing import Tuple

def generate_noise_gradient(color1: str, color2: str, color3: str, intensity: float = 1.0) -> str:
    """Generates a fluid, noisy gradient background using SVG feTurbulence (Holographic/Aurora/Liquid)"""
    return f"""
    <div style="position:absolute;top:0;left:0;width:100%;height:100%;z-index:0;background:linear-gradient(45deg, {color1}, {color2}, {color3});overflow:hidden;">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" style="width:100%;height:100%;opacity:{0.6 * intensity};mix-blend-mode:overlay;">
            <filter id="noise">
                <feTurbulence type="fractalNoise" baseFrequency="0.01 0.05" numOctaves="3" result="warp"/>
                <feDisplacementMap xChannelSelector="R" yChannelSelector="G" scale="30" in="SourceGraphic" in2="warp"/>
            </filter>
            <rect width="100" height="100" filter="url(#noise)" fill="{color2}" opacity="0.5"/>
        </svg>
    </div>
    """

def generate_grid_system(bg_color: str, line_color: str, cell_size: int = 80) -> str:
    """Generates a strict mathematical grid (Swiss/Blueprint/Technical)"""
    return f"""
    <div style="position:absolute;top:0;left:0;width:100%;height:100%;z-index:0;background:{bg_color};">
        <svg width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">
            <defs>
                <pattern id="grid" width="{cell_size}" height="{cell_size}" patternUnits="userSpaceOnUse">
                    <path d="M {cell_size} 0 L 0 0 0 {cell_size}" fill="none" stroke="{line_color}" stroke-width="1"/>
                </pattern>
            </defs>
            <rect width="100%" height="100%" fill="url(#grid)" />
        </svg>
    </div>
    """

def generate_folk_geometry(bg_color: str, motif_color: str, style: str = "warli") -> str:
    """Generates procedural Indian folk geometry (Warli triangles, Kolam knots, Art Deco arches)"""
    svg_paths = ""
    random.seed(42) # Deterministic for consistent rendering
    
    if style == "warli":
        # Procedurally place random tribal motifs (triangles meeting at apex)
        for _ in range(30):
            x = random.randint(50, 1230)
            y = random.randint(50, 670)
            s = random.randint(15, 30)
            svg_paths += f'<polygon points="{x},{y} {x-s},{y-s*2} {x+s},{y-s*2}" fill="{motif_color}" opacity="0.8"/>'
            svg_paths += f'<polygon points="{x},{y} {x-s},{y+s*2} {x+s},{y+s*2}" fill="{motif_color}" opacity="0.8"/>'
    elif style == "kolam":
        # Procedurally generate Eulerian paths/knots
        for i in range(5):
            for j in range(3):
                cx, cy = 200 + i*200, 150 + j*200
                svg_paths += f'<path d="M {cx-40} {cy} Q {cx-40} {cy-40} {cx} {cy-40} T {cx+40} {cy} T {cx} {cy+40} T {cx-40} {cy}" fill="none" stroke="{motif_color}" stroke-width="4"/>'
                svg_paths += f'<circle cx="{cx}" cy="{cy}" r="4" fill="{motif_color}"/>'
    else: # Default Art Deco / General
        for i in range(8):
            cx = 160 * i
            svg_paths += f'<circle cx="{cx}" cy="720" r="100" fill="none" stroke="{motif_color}" stroke-width="2"/>'
            svg_paths += f'<circle cx="{cx}" cy="720" r="150" fill="none" stroke="{motif_color}" stroke-width="4"/>'
            
    return f"""
    <div style="position:absolute;top:0;left:0;width:100%;height:100%;z-index:0;background:{bg_color};">
        <svg width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">
            {svg_paths}
        </svg>
    </div>
    """

def generate_memphis_chaos(bg_color: str, palette: list[str]) -> str:
    """Generates chaotic, randomized vector primitives (Memphis, Anti-Design)"""
    svg_paths = ""
    random.seed(99)
    for _ in range(40):
        x, y = random.randint(0, 1280), random.randint(0, 720)
        c = random.choice(palette)
        shape_type = random.choice(["circle", "rect", "triangle", "zigzag"])
        if shape_type == "circle":
            svg_paths += f'<circle cx="{x}" cy="{y}" r="{random.randint(20, 80)}" fill="{c}" />'
        elif shape_type == "rect":
            w, h = random.randint(40, 150), random.randint(40, 150)
            svg_paths += f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}" transform="rotate({random.randint(0,90)} {x} {y})" />'
        elif shape_type == "triangle":
            s = random.randint(30, 100)
            svg_paths += f'<polygon points="{x},{y} {x+s},{y+s} {x-s},{y+s}" fill="{c}" transform="rotate({random.randint(0,360)} {x} {y})"/>'
        else:
            svg_paths += f'<path d="M {x} {y} l 20 20 l 20 -20 l 20 20 l 20 -20" fill="none" stroke="{c}" stroke-width="8"/>'
            
    return f"""
    <div style="position:absolute;top:0;left:0;width:100%;height:100%;z-index:0;background:{bg_color};">
        <svg width="100%" height="100%" xmlns="http://www.w3.org/2000/svg">
            {svg_paths}
        </svg>
    </div>
    """

def get_generator(category: str, params: dict):
    """Returns a lambda that generates the HTML for the given aesthetic category."""
    if category == "noise":
        return lambda: generate_noise_gradient(params.get("c1", "#000"), params.get("c2", "#555"), params.get("c3", "#FFF"), params.get("intensity", 1.0))
    elif category == "grid":
        return lambda: generate_grid_system(params.get("bg", "#FFF"), params.get("line", "#000"), params.get("size", 80))
    elif category == "folk":
        return lambda: generate_folk_geometry(params.get("bg", "#FFF"), params.get("motif", "#000"), params.get("style", "warli"))
    elif category == "chaos":
        return lambda: generate_memphis_chaos(params.get("bg", "#FFF"), params.get("palette", ["#000", "#FFF"]))
    else:
        # Default fallback is a simple solid background with subtle gradient
        return lambda: f'<div style="position:absolute;top:0;left:0;width:100%;height:100%;z-index:0;background:linear-gradient(135deg, {params.get("bg", "#FFF")}, #000);"></div>'
