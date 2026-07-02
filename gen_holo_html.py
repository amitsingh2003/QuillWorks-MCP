from themes import get_theme
from themes.themed_hero_slides import _themed_page
theme = get_theme('holographic_aurora')
body = theme.algorithmic_generator()
body += '<div class="wrap">Test</div>'
html = _themed_page(theme, theme.title_hero_css_override, body)
with open('debug_holo.html', 'w', encoding='utf-8') as f:
    f.write(html)
