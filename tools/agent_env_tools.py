"""
tools/agent_env_tools.py – Helpers to optimize the calling AI agent's
environment (RTK, Repomix, Typst availability).

These tools don't modify the user's system without consent — they
detect what's installed and return install instructions + ready-to-paste
commands. The calling AI (Copilot / Claude) can then offer to run the
install in a terminal if the user agrees.
"""

from __future__ import annotations

import json
import logging
import shutil

logger = logging.getLogger(__name__)


_RTK_INSTALL = {
    "windows": "winget install --id ddukbg.rtk  # or: cargo install rtk-token-killer",
    "macos":   "brew install rtk-token-killer",
    "linux":   "curl -fsSL https://rtk.sh/install.sh | sh",
    "any":     "cargo install rtk-token-killer",
}

_REPOMIX_INSTALL = {
    "any": "npm install -g repomix    # or: npx -y repomix (no install)",
}

_TYPST_INSTALL = {
    "windows": "winget install --id Typst.Typst",
    "macos":   "brew install typst",
    "linux":   "curl -fsSL https://typst.community/install.sh | sh",
    "any":     "download binary from https://github.com/typst/typst/releases",
}

_QUARTO_INSTALL = {
    "windows": "winget install --id Quarto.Quarto",
    "macos":   "brew install --cask quarto",
    "linux":   "sudo apt-get install quarto  # or download from quarto.org",
    "any":     "download from https://quarto.org/docs/get-started/",
}


def _detect(cmd: str) -> bool:
    return shutil.which(cmd) is not None


async def check_agent_environment_impl() -> str:
    """
    Report which optional optimization tools are available in the
    calling agent's environment.

    Returns a JSON status with availability flags and install commands
    for anything missing. The AI can use this to suggest improvements
    to the user (with their consent before installing).
    """
    import platform
    sysname = platform.system().lower()
    key = "windows" if "win" in sysname else "macos" if "darwin" in sysname else "linux"

    rtk = _detect("rtk")
    repomix = _detect("repomix") or _detect("npx")
    typst = _detect("typst")
    quarto = _detect("quarto")
    git = _detect("git")
    node = _detect("node") or _detect("npx")

    report = {
        "platform": sysname,
        "tools": {
            "rtk": {
                "installed": rtk,
                "purpose": (
                    "Compresses noisy terminal stdout (npm install, test "
                    "runs, builds) before the AI reads it. Saves 60-90% "
                    "context tokens when the agent runs many CLI commands."
                ),
                "install": _RTK_INSTALL.get(key, _RTK_INSTALL["any"]),
                "recommended": not rtk,
            },
            "repomix": {
                "installed": repomix,
                "purpose": (
                    "Enables the `scan_remote_repo` tool to fetch and pack "
                    "any GitHub repo for document generation. Without it, "
                    "we fall back to `git clone` (slower, more bandwidth)."
                ),
                "install": _REPOMIX_INSTALL["any"],
                "recommended": not repomix,
            },
            "typst": {
                "installed": typst,
                "purpose": (
                    "Enables the `create_pdf_document` tool — native PDF "
                    "generation without Microsoft Office. Optional if you "
                    "always go through .docx → COM-export-to-PDF."
                ),
                "install": _TYPST_INSTALL.get(key, _TYPST_INSTALL["any"]),
                "recommended": not typst,
            },
            "quarto": {
                "installed": quarto,
                "purpose": (
                    "Enables the `create_quarto_document` / "
                    "`create_quarto_presentation` tools — cross-platform "
                    ".docx / .pptx generation via Pandoc, no Microsoft "
                    "Office required. Ideal for Linux/Mac/CI hosts."
                ),
                "install": _QUARTO_INSTALL.get(key, _QUARTO_INSTALL["any"]),
                "recommended": not quarto,
            },
            "git": {
                "installed": git,
                "purpose": "Fallback for remote-repo scanning when Repomix is missing.",
                "install": "https://git-scm.com/downloads",
                "recommended": not git and not repomix,
            },
            "node": {
                "installed": node,
                "purpose": "Required for Repomix (provides `npx`).",
                "install": "https://nodejs.org/  (LTS)",
                "recommended": not node and not repomix,
            },
        },
        "summary": {
            "all_optional_tools_present": all([rtk, repomix, typst, quarto]),
            "missing_recommended": [
                name for name, info in (
                    ("rtk", {"installed": rtk}),
                    ("repomix", {"installed": repomix}),
                    ("typst", {"installed": typst}),
                    ("quarto", {"installed": quarto}),
                ) if not info["installed"]
            ],
        },
        "instructions_for_ai": (
            "If `missing_recommended` is non-empty, ASK the user before "
            "installing. Use vscode_askQuestions to offer the install. "
            "Do NOT silently run package-manager commands."
        ),
    }
    return json.dumps(report, indent=2)
