import math
import random

def generate_heatmap_svg() -> str:
    """
    Procedural Quantization / Matrix Engine mockup.
    Generates a Heatmap data visualization aesthetic.
    """
    width = 1280
    height = 720
    
    svg = f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" xmlns="http://www.w3.org/2000/svg" style="position: absolute; top: 0; left: 0; z-index: 0;">'
    svg += f'<rect width="100%" height="100%" fill="#000022"/>' # Deep blue base
    
    # Generate data nodes
    nodes = [(random.randint(200, 1080), random.randint(100, 620), random.uniform(0.5, 2.0)) for _ in range(15)]
    
    # Render discrete quantized grid cells
    cell_size = 20
    for y in range(0, height, cell_size):
        for x in range(0, width, cell_size):
            cx = x + cell_size/2
            cy = y + cell_size/2
            
            # Calculate inverse-square influence
            influence = 0
            for nx, ny, weight in nodes:
                dist_sq = (cx - nx)**2 + (cy - ny)**2
                if dist_sq < 1: dist_sq = 1
                influence += weight * (10000 / dist_sq)
                
            if influence > 0.1:
                # Color map (Heatmap: Blue -> Green -> Yellow -> Red)
                if influence > 2.0:
                    c = "#ff0000" # Red (Hot)
                elif influence > 1.0:
                    c = "#ffff00" # Yellow
                elif influence > 0.5:
                    c = "#00ff00" # Green
                else:
                    c = "#00ffff" # Cyan (Cold)
                
                opacity = min(1.0, influence * 0.5)
                svg += f'<rect x="{x}" y="{y}" width="{cell_size-1}" height="{cell_size-1}" fill="{c}" opacity="{opacity}"/>'

    svg += '</svg>'
    return svg
