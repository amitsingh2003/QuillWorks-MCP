"""Quick diagnostic: find runtime blockers preventing the MCP server from working."""
import sys
import traceback

print("=== Runtime Dependency Check ===\n")

# 1. pywin32
try:
    import win32com.client
    print("[OK] pywin32 / win32com.client")
except ImportError as e:
    print(f"[BLOCKER] pywin32: {e}")

# 2. fastembed
try:
    from fastembed import TextEmbedding
    print("[OK] fastembed")
except ImportError:
    print("[WARN] fastembed not installed (TF-IDF fallback used)")

# 3. pydantic + settings
try:
    import pydantic
    print(f"[OK] pydantic {pydantic.__version__}")
except ImportError as e:
    print(f"[BLOCKER] pydantic: {e}")

try:
    import pydantic_settings
    print("[OK] pydantic-settings")
except ImportError as e:
    print(f"[BLOCKER] pydantic-settings: {e}")

# 4. mcp/fastmcp
try:
    import mcp
    print("[OK] mcp (FastMCP)")
except ImportError as e:
    print(f"[BLOCKER] mcp/fastmcp: {e}")

# 5. tree-sitter
try:
    import tree_sitter
    print("[OK] tree-sitter")
except ImportError as e:
    print(f"[BLOCKER] tree-sitter: {e}")

# 6. Document libraries
for pkg, mod in [("python-docx", "docx"), ("python-pptx", "pptx"), ("openpyxl", "openpyxl")]:
    try:
        __import__(mod)
        print(f"[OK] {pkg}")
    except ImportError:
        print(f"[WARN] {pkg} missing")

print("\n=== COM Automation Test ===\n")

# 8. Word COM
try:
    import win32com.client
    word = win32com.client.Dispatch("Word.Application")
    word.Visible = False
    word.Quit()
    print("[OK] Word COM automation works")
except Exception as e:
    print(f"[BLOCKER] Word COM failed: {type(e).__name__}: {e}")

# 9. PowerPoint COM
try:
    import win32com.client
    ppt = win32com.client.Dispatch("PowerPoint.Application")
    ppt.Quit()
    print("[OK] PowerPoint COM automation works")
except Exception as e:
    print(f"[BLOCKER] PowerPoint COM failed: {type(e).__name__}: {e}")

# 10. Excel COM
try:
    import win32com.client
    xl = win32com.client.Dispatch("Excel.Application")
    xl.Visible = False
    xl.Quit()
    print("[OK] Excel COM automation works")
except Exception as e:
    print(f"[BLOCKER] Excel COM failed: {type(e).__name__}: {e}")

print("\n=== Workspace Scan Test ===\n")

# 11. Full scan
try:
    import asyncio
    import json
    from tools.workspace_tools import scan_workspace_impl
    result = asyncio.run(scan_workspace_impl("."))
    data = json.loads(result)
    if "error" in data:
        print(f"[FAIL] Scan error: {data['error']}")
    else:
        print(f"[OK] Scan: {data.get('total_files', '?')} total files, "
              f"project={data.get('project_name', '?')}, "
              f"scanned={len(data.get('files', []))} content files")
except Exception as e:
    print(f"[FAIL] scan_workspace_impl: {type(e).__name__}: {e}")
    traceback.print_exc()

print("\n=== Preview Pipeline Test ===\n")

# 12. Test preview pipeline (the main path users call)
try:
    import asyncio
    import json
    from tools.preview_tools import scan_and_preview_with_quality_impl
    result = asyncio.run(scan_and_preview_with_quality_impl(".", doc_type="word"))
    data = json.loads(result)
    if "error" in data:
        print(f"[FAIL] Preview error: {data['error']}")
    else:
        print(f"[OK] Preview pipeline completed")
        print(f"     Quality score: {data.get('quality_score', '?')}")
        print(f"     Confidence: {data.get('confidence_score', '?')}")
        print(f"     Sections: {data.get('sections_count', len(data.get('sections', [])))}")
        for s in data.get("sections", [])[:5]:
            print(f"       - {s.get('heading', '?')} (score: {s.get('score', '?')})")
        md_path = data.get("md_preview_path", "")
        if md_path:
            print(f"     Preview: {md_path}")
except Exception as e:
    print(f"[FAIL] scan_and_preview_with_quality: {type(e).__name__}: {e}")
    traceback.print_exc()

print("\n=== Render Test (Word to temp) ===\n")

# 13. Test the COM renderer subprocess
try:
    import json
    import tempfile
    import subprocess
    from pathlib import Path
    
    # Minimal spec
    spec = {
        "title": "Test Doc",
        "subtitle": "Blocker Check",
        "sections": [{"heading": "Test", "content": "Hello world.", "bullet_points": []}],
        "style": {"accent_color": "#2B579A", "heading_font": "Calibri", "body_font": "Calibri", "body_size": 11},
    }
    
    spec_path = Path(tempfile.mktemp(suffix=".json"))
    out_path = Path(tempfile.mktemp(suffix=".docx"))
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    
    proc = subprocess.run(
        [sys.executable, "-m", "renderers.com_worker_process", "--spec", str(spec_path), "--out", str(out_path), "--type", "word"],
        capture_output=True, text=True, timeout=30,
    )
    
    if proc.returncode == 0 and out_path.exists():
        size = out_path.stat().st_size
        print(f"[OK] COM worker rendered {size} bytes -> {out_path.name}")
        out_path.unlink(missing_ok=True)
    else:
        print(f"[FAIL] COM worker exit={proc.returncode}")
        if proc.stderr:
            print(f"       stderr: {proc.stderr[:500]}")
    
    spec_path.unlink(missing_ok=True)
except Exception as e:
    print(f"[FAIL] COM worker subprocess: {type(e).__name__}: {e}")
    traceback.print_exc()

print("\n=== Done ===")
