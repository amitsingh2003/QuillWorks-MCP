
from agents.ppt_design_agent import _auto_routing, get_ppt_design_enhancer
from models.presentation_models import PresentationSpec, SlideContent

# Recreate what happened
slides = [
    SlideContent(title='Project at a Glance', content='...'),
    SlideContent(title='Project Overview', content='...'),
    SlideContent(title='Technology Stack', content='...'),
]
spec = PresentationSpec(title='ms-office-automation-mcp', slides=slides)
_auto_routing(spec, 'blueprint')
for i, s in enumerate(spec.slides):
    print(f'Slide {i+1}: {s.title} -> layout: {s.layout}, _bg_alt: {getattr(s, "_bg_alt", None)}')

