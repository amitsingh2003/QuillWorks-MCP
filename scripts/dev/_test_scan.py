"""Quick test: does scan_workspace_impl work on the testing proj?"""
import sys, os, asyncio, json
print("1-start", flush=True)

# Point to the installed site-packages
sp = r"C:\Users\AmitSinghMAQSoftware\AppData\Roaming\uv\tools\ms-office-automation-mcp\Lib\site-packages"
sys.path.insert(0, sp)
os.chdir(sp)

print("2-importing workspace_tools...", flush=True)
from tools.workspace_tools import scan_workspace_impl

print("3-imported, running scan...", flush=True)
r = asyncio.run(scan_workspace_impl(r"c:\Users\AmitSinghMAQSoftware\Desktop\testing proj"))
d = json.loads(r)
print(f"4-scan OK: {len(d.get('files', []))} files", flush=True)
