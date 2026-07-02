import re

with open(r'C:\Users\AmitSinghMAQSoftware\.gemini\antigravity\brain\975990a8-7ff8-4adb-877e-eb70c2fe0c66\master_design_themes.md', 'r', encoding='utf-8') as f:
    content = f.read()

themes = []
for match in re.finditer(r'### \d+\.\s+([^\n]+)', content):
    title = match.group(1).strip()
    # Remove emoji at the end
    title = re.sub(r'\s*[🔴🟡🟢].*$', '', title)
    
    # Generate an ID
    tid = title.lower().replace(' / ', '_').replace(' ', '_').replace('-', '_').replace('(', '').replace(')', '').replace("'", '')
    if 'blueprint' in tid or 'neobrutalism' in tid or 'dark_academia' in tid:
        continue # Already implemented
    themes.append((tid, title))

out = """
from themes.ppt_theme_engine import PptCreativeTheme
from themes import register_theme

# Placeholder for all future themes we researched.
# TODO: Implement CSS overrides and asset generation for these.
"""

for tid, tname in themes:
    out += f"""
{tid} = PptCreativeTheme(
    name="{tid}",
    display_name="{tname}",
    category="future_themes",
    description="Future theme placeholder for {tname}.",
    mood_hint="Adapt to {tname} style.",
    title_hero_css_override="/* TODO: Implement {tname} */",
    section_hero_css_override="/* TODO: Implement {tname} */",
    content_header_css_override="/* TODO: Implement {tname} */",
    closing_hero_css_override="/* TODO: Implement {tname} */",
    accent_color="#000000",
    background_color="#FFFFFF",
    text_color="#000000",
    heading_font="Arial",
    body_font="Arial"
)
register_theme({tid})
"""

with open(r'c:\Users\AmitSinghMAQSoftware\Desktop\MS MCP\themes\future_themes.py', 'w', encoding='utf-8') as f:
    f.write(out)

print(f'Generated {len(themes)} themes.')
