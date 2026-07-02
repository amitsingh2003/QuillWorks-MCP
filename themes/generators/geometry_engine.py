import math
import random

def generate_warli_svg() -> str:
    """
    Parametric procedural generation of Warli art using SSS/SAS trigonometric congruence.
    Returns an SVG string containing randomly generated Warli human/animal figures
    scattered across the canvas.
    """
    width = 1280
    height = 720
    
    svg = f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" style="position: absolute; top: 0; left: 0; z-index: 0;">'
    svg += f'<rect width="100%" height="100%" fill="#8c3b28"/>' # Terracotta background
    
    # Warli white color
    color = "#F5F5DC"
    
    def generate_human(cx, cy, scale=1.0):
        # Anchor point is the waist (cx, cy)
        # Upper triangle (torso)
        # Lower triangle (pelvis/skirt)
        h = 30 * scale
        w = 30 * scale
        
        # Upper torso (inverted triangle)
        svg_str = f'<polygon points="{cx},{cy} {cx-w/2},{cy-h} {cx+w/2},{cy-h}" fill="none" stroke="{color}" stroke-width="{2*scale}" stroke-linejoin="round"/>'
        # Lower torso (upright triangle)
        svg_str += f'<polygon points="{cx},{cy} {cx-w/2},{cy+h} {cx+w/2},{cy+h}" fill="none" stroke="{color}" stroke-width="{2*scale}" stroke-linejoin="round"/>'
        
        # Head (Circle)
        head_r = 10 * scale
        svg_str += f'<circle cx="{cx}" cy="{cy - h - head_r}" r="{head_r}" fill="{color}"/>'
        
        # Arms (Lines from top corners of upper triangle)
        # We use trig to angle them
        arm_len = 25 * scale
        angle_l = math.radians(random.uniform(120, 180))
        angle_r = math.radians(random.uniform(0, 60))
        
        lx1, ly1 = cx - w/2, cy - h
        lx2, ly2 = lx1 + arm_len * math.cos(angle_l), ly1 - arm_len * math.sin(angle_l)
        svg_str += f'<line x1="{lx1}" y1="{ly1}" x2="{lx2}" y2="{ly2}" stroke="{color}" stroke-width="{2*scale}" stroke-linecap="round"/>'
        
        rx1, ry1 = cx + w/2, cy - h
        rx2, ry2 = rx1 + arm_len * math.cos(angle_r), ry1 - arm_len * math.sin(angle_r)
        svg_str += f'<line x1="{rx1}" y1="{ry1}" x2="{rx2}" y2="{ry2}" stroke="{color}" stroke-width="{2*scale}" stroke-linecap="round"/>'
        
        # Legs (Lines from bottom corners of lower triangle)
        leg_len = 30 * scale
        lx1_leg, ly1_leg = cx - w/2, cy + h
        lx2_leg, ly2_leg = lx1_leg, ly1_leg + leg_len
        svg_str += f'<line x1="{lx1_leg}" y1="{ly1_leg}" x2="{lx2_leg}" y2="{ly2_leg}" stroke="{color}" stroke-width="{2*scale}" stroke-linecap="round"/>'
        
        rx1_leg, ry1_leg = cx + w/2, cy + h
        rx2_leg, ry2_leg = rx1_leg, ry1_leg + leg_len
        svg_str += f'<line x1="{rx1_leg}" y1="{ry1_leg}" x2="{rx2_leg}" y2="{ry2_leg}" stroke="{color}" stroke-width="{2*scale}" stroke-linecap="round"/>'
        
        return svg_str

    # Generate a village scene (stochastic distribution)
    # Circle dances (Tarpa dance)
    center_x, center_y = 640, 360
    radius = 200
    num_dancers = 24
    
    for i in range(num_dancers):
        angle = (2 * math.pi * i) / num_dancers
        px = center_x + radius * math.cos(angle)
        py = center_y + radius * math.sin(angle)
        svg += generate_human(px, py, scale=0.8)
        
    # Scattered figures
    for _ in range(15):
        px = random.uniform(100, 1180)
        py = random.uniform(100, 620)
        # Simple collision avoidance with center circle
        if math.dist((px, py), (center_x, center_y)) > radius + 50:
            svg += generate_human(px, py, scale=random.uniform(0.7, 1.2))

    # Add geometric borders
    svg += f'<rect x="20" y="20" width="{width-40}" height="{height-40}" fill="none" stroke="{color}" stroke-width="4"/>'
    svg += f'<rect x="30" y="30" width="{width-60}" height="{height-60}" fill="none" stroke="{color}" stroke-width="1" stroke-dasharray="5,5"/>'

    svg += '</svg>'
    
    return svg
