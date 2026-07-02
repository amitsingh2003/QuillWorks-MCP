#!/usr/bin/env python3
"""
scripts/generate_scip_index.py – Generate SCIP index for enhanced code intelligence.

This script automates SCIP index generation for the workspace.
The resulting .scip/index.scip file enables ~95%+ precision in
call graph resolution (vs ~85% without it).

Usage:
    python scripts/generate_scip_index.py [workspace_path]

    # Or in CI (GitHub Actions example):
    - name: Generate SCIP index
      run: |
        pip install scip-python
        python scripts/generate_scip_index.py .

Supported languages and their indexers:
    Python:     scip-python (pip install scip-python)
    TypeScript: @sourcegraph/scip-typescript (npm i -g @sourcegraph/scip-typescript)
    Java:       scip-java (via semanticdb + scip-semanticdb)
    Go:         scip-go (go install github.com/sourcegraph/scip-go@latest)
    C#:         scip-dotnet (dotnet tool install -g scip-dotnet)
    Rust:       rust-analyzer (via cargo install rust-analyzer)

The script auto-detects the primary language and runs the appropriate indexer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def detect_language(workspace: Path) -> str:
    """Detect the primary language of the workspace."""
    indicators = {
        "python": ["pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile"],
        "typescript": ["tsconfig.json", "package.json"],
        "javascript": ["package.json", "jsconfig.json"],
        "go": ["go.mod", "go.sum"],
        "java": ["pom.xml", "build.gradle", "build.gradle.kts"],
        "csharp": [],  # detected by .csproj/.sln
        "rust": ["Cargo.toml"],
    }

    # Check for indicator files
    for lang, files in indicators.items():
        for f in files:
            if (workspace / f).exists():
                return lang

    # Check for .csproj / .sln
    if list(workspace.glob("*.csproj")) or list(workspace.glob("*.sln")):
        return "csharp"

    # Count file extensions
    ext_counts: dict[str, int] = {}
    for fp in workspace.rglob("*"):
        if fp.is_file() and ".git" not in fp.parts:
            ext = fp.suffix.lower()
            ext_counts[ext] = ext_counts.get(ext, 0) + 1

    ext_to_lang = {
        ".py": "python", ".ts": "typescript", ".tsx": "typescript",
        ".js": "javascript", ".jsx": "javascript",
        ".go": "go", ".java": "java", ".cs": "csharp", ".rs": "rust",
    }

    best_lang = "python"
    best_count = 0
    for ext, count in ext_counts.items():
        lang = ext_to_lang.get(ext)
        if lang and count > best_count:
            best_lang = lang
            best_count = count

    return best_lang


def generate_python_index(workspace: Path) -> bool:
    """Generate SCIP index for Python using scip-python."""
    if not shutil.which("scip-python"):
        print("Installing scip-python...")
        result = subprocess.run(
            [sys.executable, "-m", "pip", "install", "scip-python"],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            print(f"Failed to install scip-python: {result.stderr}")
            return False

    output_dir = workspace / ".scip"
    output_dir.mkdir(exist_ok=True)
    output_file = output_dir / "index.scip"

    print(f"Generating SCIP index for Python workspace: {workspace}")
    result = subprocess.run(
        ["scip-python", "index", str(workspace), "--output", str(output_file)],
        capture_output=True, text=True, cwd=str(workspace),
    )

    if result.returncode != 0:
        # Try alternative invocation
        result = subprocess.run(
            [sys.executable, "-m", "scip_python", "index", ".", "--output", str(output_file)],
            capture_output=True, text=True, cwd=str(workspace),
        )

    if result.returncode == 0 and output_file.exists():
        size_kb = output_file.stat().st_size / 1024
        print(f"SCIP index generated: {output_file} ({size_kb:.1f} KB)")
        return True
    else:
        print(f"SCIP index generation failed: {result.stderr or result.stdout}")
        return False


def generate_typescript_index(workspace: Path) -> bool:
    """Generate SCIP index for TypeScript using scip-typescript."""
    if not shutil.which("scip-typescript"):
        print("Installing @sourcegraph/scip-typescript...")
        result = subprocess.run(
            ["npm", "install", "-g", "@sourcegraph/scip-typescript"],
            capture_output=True, text=True, shell=True,
        )
        if result.returncode != 0:
            print(f"Failed to install scip-typescript: {result.stderr}")
            return False

    output_dir = workspace / ".scip"
    output_dir.mkdir(exist_ok=True)
    output_file = output_dir / "index.scip"

    print(f"Generating SCIP index for TypeScript workspace: {workspace}")
    result = subprocess.run(
        ["scip-typescript", "index", "--output", str(output_file)],
        capture_output=True, text=True, cwd=str(workspace), shell=True,
    )

    if result.returncode == 0 and output_file.exists():
        size_kb = output_file.stat().st_size / 1024
        print(f"SCIP index generated: {output_file} ({size_kb:.1f} KB)")
        return True
    else:
        print(f"SCIP index generation failed: {result.stderr or result.stdout}")
        return False


def generate_go_index(workspace: Path) -> bool:
    """Generate SCIP index for Go using scip-go."""
    if not shutil.which("scip-go"):
        print("Install scip-go: go install github.com/sourcegraph/scip-go@latest")
        return False

    output_dir = workspace / ".scip"
    output_dir.mkdir(exist_ok=True)
    output_file = output_dir / "index.scip"

    print(f"Generating SCIP index for Go workspace: {workspace}")
    result = subprocess.run(
        ["scip-go", "--output", str(output_file)],
        capture_output=True, text=True, cwd=str(workspace),
    )

    if result.returncode == 0 and output_file.exists():
        size_kb = output_file.stat().st_size / 1024
        print(f"SCIP index generated: {output_file} ({size_kb:.1f} KB)")
        return True
    else:
        print(f"SCIP index generation failed: {result.stderr or result.stdout}")
        return False


def generate_csharp_index(workspace: Path) -> bool:
    """Generate SCIP index for C# using scip-dotnet."""
    if not shutil.which("scip-dotnet"):
        print("Install scip-dotnet: dotnet tool install -g scip-dotnet")
        return False

    output_dir = workspace / ".scip"
    output_dir.mkdir(exist_ok=True)
    output_file = output_dir / "index.scip"

    print(f"Generating SCIP index for C# workspace: {workspace}")
    result = subprocess.run(
        ["scip-dotnet", "index", "--output", str(output_file)],
        capture_output=True, text=True, cwd=str(workspace),
    )

    if result.returncode == 0 and output_file.exists():
        size_kb = output_file.stat().st_size / 1024
        print(f"SCIP index generated: {output_file} ({size_kb:.1f} KB)")
        return True
    else:
        print(f"SCIP index generation failed: {result.stderr or result.stdout}")
        return False


GENERATORS = {
    "python": generate_python_index,
    "typescript": generate_typescript_index,
    "javascript": generate_typescript_index,  # scip-typescript handles both
    "go": generate_go_index,
    "csharp": generate_csharp_index,
}


def main() -> int:
    workspace = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()

    if not workspace.is_dir():
        print(f"Error: {workspace} is not a directory")
        return 1

    lang = detect_language(workspace)
    print(f"Detected primary language: {lang}")

    generator = GENERATORS.get(lang)
    if not generator:
        print(f"No SCIP indexer available for {lang}")
        print("Supported: python, typescript, javascript, go, csharp")
        return 1

    success = generator(workspace)

    if success:
        print("\n✓ SCIP index ready. The MCP server will automatically use it")
        print("  for precise cross-file symbol resolution on next document generation.")
        print(f"\n  Index location: {workspace / '.scip' / 'index.scip'}")
        print("  Add .scip/ to .gitignore (index is machine-specific)")
        return 0
    else:
        print("\n✗ SCIP index generation failed.")
        print("  The system will continue using heuristic resolution (~85% precision).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
