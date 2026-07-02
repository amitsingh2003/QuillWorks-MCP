"""Quick test for code block rendering using table-based approach."""
from pathlib import Path
from renderers.word_renderer_docx import WordDocxRenderer
from models.document_models import DocumentSpec, DocumentSection, DocumentStyle

fence = "```"

content = f"""Here is some normal text explaining the architecture.

{fence}python
class MyClass:
    def __init__(self):
        self.value = 42

    def get_value(self):
        return self.value
{fence}

And here is more normal text after the code block.

{fence}
npm install express
node server.js
{fence}

Final paragraph with more explanation.
"""

spec = DocumentSpec(
    title="Code Block Test",
    subtitle="Testing table-based code blocks",
    sections=[
        DocumentSection(
            heading="Example Section",
            content=content,
        )
    ],
    style=DocumentStyle(accent_color="#7B2D8B"),
)

renderer = WordDocxRenderer()
out = Path(r"C:\Users\AmitSinghMAQSoftware\Desktop\MS MCP\outputs\code_block_test.docx")
path = renderer.render(spec, out)
print(f"Rendered: {path}")
import os
print(f"Size: {os.path.getsize(path)} bytes")
