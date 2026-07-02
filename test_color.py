
from renderers.ppt_renderer_pptx import PptxRenderer
from models.presentation_models import PresentationSpec, SlideContent

spec = PresentationSpec(
    title='Test',
    theme_id='blueprint',
    slides=[SlideContent(title='Test', layout='title_content', content='- Test bullet')]
)
spec._creative_theme = 'blueprint'

from pathlib import Path
r = PptxRenderer()
try:
    r.render(spec, Path('test_out.pptx'))
except Exception as e:
    print('Render failed:', e)
print('After render:', r._palette.text_primary)

