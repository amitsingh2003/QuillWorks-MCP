"""Inspect saved document to check if new code block styling is applied."""
import zipfile
import re
import sys
from pathlib import Path

docx_path = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\AmitSinghMAQSoftware\Downloads\MS_MCP_Architecture_Overview_Dev_v4.docx"

with zipfile.ZipFile(docx_path) as z:
    with z.open("word/document.xml") as f:
        content = f.read().decode("utf-8")

print(f"=== {Path(docx_path).name} ===")
print(f"Document size: {len(content)} chars")
print()
print("Code block indicators:")
print(f"  Dark background (#1E1E2E): {'1E1E2E' in content}")
print(f"  Light gray bg (#F0F2F5):   {'F0F2F5' in content}")
print(f"  Pygments blue (#569CD6):   {'569CD6' in content}")
print(f"  Pygments orange (#CE9178): {'CE9178' in content}")
print(f"  Pygments yellow (#DCDCAA): {'DCDCAA' in content}")
print()
print(f"Tables: {len(re.findall(r'<w:tbl>', content))}")
print(f"Raw triple-backticks in content: {content.count(chr(96)*3)}")
print(f"Consolas font references: {content.count('Consolas')}")

# Look for any text starting with backticks
backtick_texts = re.findall(r'<w:t[^>]*>([^<]*' + chr(96) * 3 + r'[^<]*)</w:t>', content)
if backtick_texts:
    print(f"\nFound backtick runs in document text:")
    for t in backtick_texts[:5]:
        print(f"  → {repr(t)}")
