"""Quick test of the _add_rich_runs regex fix."""
import re

def test_rich_runs(text: str):
    # New sanitization (only strips empty markers)
    text = re.sub(r'\*{4,}', '', text)
    text = re.sub(r'\*\*\s+\*\*', '', text)

    pattern = re.compile(
        r'(\*\*\*[^*]+\*\*\*'
        r'|\*\*[^*]+\*\*'
        r'|\*[^*]+\*'
        r'|`[^`]+`)'
    )
    parts = pattern.split(text)

    result = []
    for part in parts:
        if not part:
            continue
        if part.startswith("***") and part.endswith("***") and len(part) > 6:
            result.append(("BOLD-ITALIC", part[3:-3]))
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            result.append(("BOLD", part[2:-2]))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            result.append(("ITALIC", part[1:-1]))
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            result.append(("CODE", part[1:-1]))
        else:
            clean = re.sub(r'\*{2,}', '', part).strip()
            if clean:
                result.append(("TEXT", clean))
    return result


# Test cases
tests = [
    "**Component Tests**: Disk Space, Embedding Engine, Hooks",
    "**Renderer Output**: Mock Renderer",
    "**Embedding Engine**: Tests with sentence_transformers mocked out.",
    "**Mock Renderer**: Test create_word_document_impl with COM renderer replaced",
    "Normal text with **bold** and *italic* words",
    "****empty markers**** should be cleaned",
    "Just plain text no formatting",
]

for t in tests:
    print(f"INPUT:  {t}")
    print(f"OUTPUT: {test_rich_runs(t)}")
    print()
