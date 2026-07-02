import json
from themes.future_themes import THEME_CATALOG
from themes.themed_hero_slides import _themed_page, _DEFAULT_TITLE_CSS

theme = THEME_CATALOG['warli']
css = theme.title_hero_css_override
if not css or 'TODO:' in css:
    css = _DEFAULT_TITLE_CSS

body = theme.algorithmic_generator() + '''
    <div class=\"wrap\">
        <div class=\"title\">Test Title</div>
    </div>
'''
html = _themed_page(theme, css, body)
with open('debug.html', 'w', encoding='utf-8') as f:
    f.write(html)
