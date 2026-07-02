"""
cache/smart_content.py – Intelligent content builder for document generation.

Replaces the naive "single query + truncate" approach with:
  - Project-type auto-detection (web app, API server, library, CLI, etc.)
  - Multi-query RAG strategy with focused retrieval per section
  - Content quality scoring and filtering
  - Adaptive section generation based on what the codebase actually contains
  - Smart summarization instead of brute truncation
  - Deduplication across sections

This module is the bridge between raw RAG/CodeIntel data and the
spec builders in report_tools, ppt_tools, and excel_tools.
"""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# AUDIENCE PROFILES — control tone, depth, and code inclusion
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class AudienceProfile:
    """Controls content generation based on target audience."""
    name: str                           # e.g. "C-Suite / Leadership"
    include_code: bool = True           # whether to include code snippets
    code_max_lines: int = 20            # max lines per code block
    technical_depth: str = "high"       # "minimal", "moderate", "high", "full"
    tone: str = "technical"             # "executive", "professional", "technical", "tutorial"
    prefer_tables: bool = True          # prefer tables over bullet lists
    prefer_diagrams: bool = True        # prefer visual over text descriptions
    min_section_chars: int = 800        # minimum content per section
    max_section_chars: int = 4000       # maximum per section
    include_file_refs: bool = True      # show file paths and line numbers
    include_signatures: bool = True     # show function signatures
    explain_concepts: bool = False      # explain basic concepts (for onboarding)
    focus_on_outcomes: bool = False     # focus on business outcomes vs implementation
    budget_multiplier: float = 1.0     # scale total budget up/down


# Predefined audience configurations
_AUDIENCE_PROFILES: Dict[str, AudienceProfile] = {
    "c-suite": AudienceProfile(
        name="C-Suite / Leadership",
        include_code=False,
        code_max_lines=0,
        technical_depth="minimal",
        tone="executive",
        prefer_tables=True,
        prefer_diagrams=True,
        min_section_chars=600,
        max_section_chars=2500,
        include_file_refs=False,
        include_signatures=False,
        explain_concepts=False,
        focus_on_outcomes=True,
        budget_multiplier=0.8,
    ),
    "development": AudienceProfile(
        name="Development Team",
        include_code=True,
        code_max_lines=30,
        technical_depth="full",
        tone="technical",
        prefer_tables=True,
        prefer_diagrams=True,
        min_section_chars=1200,
        max_section_chars=5000,
        include_file_refs=True,
        include_signatures=True,
        explain_concepts=False,
        focus_on_outcomes=False,
        budget_multiplier=1.3,
    ),
    "clients": AudienceProfile(
        name="Clients / External Partners",
        include_code=False,
        code_max_lines=5,
        technical_depth="moderate",
        tone="professional",
        prefer_tables=True,
        prefer_diagrams=True,
        min_section_chars=800,
        max_section_chars=3000,
        include_file_refs=False,
        include_signatures=False,
        explain_concepts=True,
        focus_on_outcomes=True,
        budget_multiplier=1.0,
    ),
    "cross-functional": AudienceProfile(
        name="Cross-functional / Mixed Team",
        include_code=True,
        code_max_lines=15,
        technical_depth="moderate",
        tone="professional",
        prefer_tables=True,
        prefer_diagrams=True,
        min_section_chars=800,
        max_section_chars=3500,
        include_file_refs=True,
        include_signatures=True,
        explain_concepts=True,
        focus_on_outcomes=False,
        budget_multiplier=1.1,
    ),
    "auditors": AudienceProfile(
        name="Auditors / Compliance",
        include_code=True,
        code_max_lines=10,
        technical_depth="high",
        tone="professional",
        prefer_tables=True,
        prefer_diagrams=False,
        min_section_chars=1000,
        max_section_chars=4000,
        include_file_refs=True,
        include_signatures=True,
        explain_concepts=False,
        focus_on_outcomes=False,
        budget_multiplier=1.2,
    ),
    "onboarding": AudienceProfile(
        name="New Team Members / Onboarding",
        include_code=True,
        code_max_lines=25,
        technical_depth="high",
        tone="tutorial",
        prefer_tables=True,
        prefer_diagrams=True,
        min_section_chars=1200,
        max_section_chars=5000,
        include_file_refs=True,
        include_signatures=True,
        explain_concepts=True,
        focus_on_outcomes=False,
        budget_multiplier=1.4,
    ),
}


def resolve_audience_profile(audience_str: str) -> AudienceProfile:
    """Resolve an audience string to an AudienceProfile."""
    if not audience_str:
        return AudienceProfile(name="General", technical_depth="high", tone="technical")

    audience_lower = audience_str.lower()

    # Exact key match
    if audience_lower in _AUDIENCE_PROFILES:
        return _AUDIENCE_PROFILES[audience_lower]

    # Fuzzy match on keywords
    keyword_map = {
        "c-suite": ["c-suite", "leadership", "executive", "cxo", "board", "director", "vp"],
        "development": ["development", "developer", "engineering", "dev team", "technical team"],
        "clients": ["client", "external", "partner", "stakeholder", "customer"],
        "cross-functional": ["cross-functional", "mixed", "general", "all teams"],
        "auditors": ["auditor", "compliance", "security", "governance", "regulatory"],
        "onboarding": ["onboarding", "new team", "new member", "junior", "intern"],
    }

    for key, keywords in keyword_map.items():
        if any(kw in audience_lower for kw in keywords):
            return _AUDIENCE_PROFILES[key]

    # Default: professional technical audience
    return AudienceProfile(name=audience_str, technical_depth="high", tone="technical")


# ══════════════════════════════════════════════════════════════════════════════
# PROJECT TYPE DETECTION
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ProjectProfile:
    """Auto-detected project characteristics."""
    project_type: str = "general"           # web_app, api_server, library, cli, data_pipeline, mcp_server, etc.
    frameworks: List[str] = field(default_factory=list)  # detected frameworks
    languages: List[str] = field(default_factory=list)   # primary languages
    has_tests: bool = False
    has_ci_cd: bool = False
    has_docker: bool = False
    has_api: bool = False
    has_database: bool = False
    has_docs: bool = False
    entry_points: List[str] = field(default_factory=list)
    primary_purpose: str = ""               # one-sentence purpose from README/docstring


# Signals for project type detection (filename patterns → type hints)
_TYPE_SIGNALS = {
    "web_app": {
        "files": {"app.py", "wsgi.py", "asgi.py", "index.html", "index.tsx", "index.jsx",
                  "pages", "views.py", "urls.py", "routes", "wwwroot", "blazor"},
        "deps": {"flask", "django", "fastapi", "express", "react", "vue", "angular",
                 "next", "nuxt", "svelte", "streamlit", "gradio",
                 "microsoft.aspnetcore", "blazor", "razor"},
    },
    "api_server": {
        "files": {"server.py", "server.ts", "server.js", "api", "endpoints", "routes",
                  "controllers", "handlers", "program.cs", "startup.cs"},
        "deps": {"fastapi", "flask", "express", "hapi", "koa", "gin", "fiber",
                 "spring", "grpc",
                 "microsoft.aspnetcore", "microsoft.aspnetcore.mvc",
                 "microsoft.aspnetcore.webapi", "swashbuckle"},
    },
    "service_bus": {
        "files": {"endpointconfiguration", "handler.cs", "saga.cs", "message.cs"},
        "deps": {"nservicebus", "masstransit", "rebus", "easynetq", "rabbitmq.client",
                 "azure.messaging.servicebus"},
    },
    "library": {
        "files": {"setup.py", "setup.cfg", "pyproject.toml", "package.json", "cargo.toml",
                  "lib", "src", "__init__.py", "go.mod", "pom.xml", "build.gradle"},
        "deps": {"setuptools", "wheel", "twine", "npm", "yarn"},
    },
    "cli": {
        "files": {"cli.py", "cli.ts", "cli.js", "__main__.py", "main.py", "cmd", "program.cs"},
        "deps": {"click", "typer", "argparse", "commander", "yargs", "cobra", "clap",
                 "system.commandline", "mccaster.commandline"},
    },
    "data_pipeline": {
        "files": {"pipeline.py", "etl", "dag", "airflow", "transform", "extract"},
        "deps": {"pandas", "numpy", "spark", "airflow", "dbt", "prefect", "dagster",
                 "polars", "dask"},
    },
    "mcp_server": {
        "files": {"server.py", "tools"},
        "deps": {"mcp", "fastmcp", "model-context-protocol"},
    },
    "ml_ai": {
        "files": {"model.py", "train.py", "predict.py", "inference", "notebooks"},
        "deps": {"torch", "tensorflow", "keras", "scikit-learn", "transformers",
                 "openai", "langchain", "llamaindex",
                 "microsoft.ml", "ml.net", "tensorflow.net"},
    },
    "desktop_app": {
        "files": {"mainwindow.xaml", "app.xaml", "mainform.cs"},
        "deps": {"microsoft.wpf", "system.windows.forms", "avalonia", "maui"},
    },
    "cpp_app": {
        "files": {"cmakelists.txt", "conanfile.txt", "conanfile.py", "vcpkg.json",
                  "makefile", "meson.build"},
        "deps": {"boost", "qt6", "qt5", "fmt", "spdlog", "grpc", "opencv", "eigen",
                 "poco", "abseil"},
    },
    "ruby_app": {
        "files": {"gemfile", "rakefile", "config.ru"},
        "deps": {"rails", "sinatra", "rspec", "rake", "puma", "sidekiq", "devise"},
    },
    "php_app": {
        "files": {"composer.json", "artisan", "index.php"},
        "deps": {"laravel/framework", "symfony/symfony", "symfony/http-foundation",
                 "phpunit/phpunit", "doctrine/orm", "guzzlehttp/guzzle", "framework"},
    },
    "swift_app": {
        "files": {"package.swift", "podfile", "info.plist"},
        "deps": {"alamofire", "vapor", "rxswift", "swiftui", "snapkit", "kingfisher"},
    },
}

_FRAMEWORK_SIGNALS = {
    # Python
    "FastAPI": {"fastapi"},
    "Flask": {"flask"},
    "Django": {"django"},
    "FastMCP": {"fastmcp", "mcp"},
    "PyTorch": {"torch"},
    "TensorFlow": {"tensorflow"},
    "Pandas": {"pandas"},
    "SQLAlchemy": {"sqlalchemy"},
    "Pydantic": {"pydantic"},
    # JavaScript / TypeScript
    "Express.js": {"express"},
    "React": {"react", "react-dom"},
    "Next.js": {"next"},
    "Vue.js": {"vue"},
    "Angular": {"@angular/core"},
    "NestJS": {"@nestjs/core"},
    # .NET / C#
    "ASP.NET Core": {"microsoft.aspnetcore", "microsoft.aspnetcore.app",
                     "microsoft.aspnetcore.mvc"},
    "ASP.NET Web API": {"microsoft.aspnetcore.webapi", "system.web.http"},
    "Blazor": {"microsoft.aspnetcore.blazor", "microsoft.aspnetcore.components"},
    "Entity Framework Core": {"microsoft.entityframeworkcore",
                              "microsoft.entityframeworkcore.sqlserver"},
    "Entity Framework": {"entityframework"},
    "NServiceBus": {"nservicebus", "nservicebus.persistence.sql",
                    "nservicebus.transport.sql"},
    "MassTransit": {"masstransit"},
    "Dapper": {"dapper"},
    "AutoMapper": {"automapper"},
    "Autofac": {"autofac"},
    "Serilog": {"serilog"},
    "NLog": {"nlog"},
    "xUnit": {"xunit", "xunit.runner.visualstudio"},
    "NUnit": {"nunit"},
    "MSTest": {"mstest.testframework", "microsoft.visualstudio.testplatform"},
    "Swashbuckle (Swagger)": {"swashbuckle.aspnetcore"},
    "FluentValidation": {"fluentvalidation"},
    "MediatR": {"mediatr"},
    "Hangfire": {"hangfire"},
    "Polly": {"polly"},
    # Java
    "Spring Boot": {"spring-boot-starter", "org.springframework.boot"},
    "Spring Framework": {"spring-core", "org.springframework"},
    "Hibernate": {"hibernate-core", "org.hibernate"},
    "JUnit": {"junit", "junit-jupiter"},
    # Go
    "Gin": {"github.com/gin-gonic/gin"},
    "Echo": {"github.com/labstack/echo"},
    "Fiber": {"github.com/gofiber/fiber"},
    "Cobra": {"github.com/spf13/cobra"},
    # Rust
    "Actix Web": {"actix-web"},
    "Axum": {"axum"},
    "Tokio": {"tokio"},
    "Serde": {"serde"},
    # C++
    "Qt": {"qt", "qt5", "qt6", "qtcore", "qtwidgets"},
    "Boost": {"boost", "boost-asio", "boost-system", "boost-filesystem"},
    "POCO": {"poco", "pocofoundation"},
    "OpenCV": {"opencv", "opencv4"},
    "Eigen": {"eigen", "eigen3"},
    "gRPC (C++)": {"grpc"},
    "fmt": {"fmt"},
    "spdlog": {"spdlog"},
    "Google Test": {"gtest", "googletest"},
    "Abseil": {"abseil", "absl"},
    # Ruby
    "Rails": {"rails", "actionpack", "activerecord"},
    "Sinatra": {"sinatra"},
    "RSpec": {"rspec", "rspec-core"},
    "Sidekiq": {"sidekiq"},
    "Devise": {"devise"},
    # PHP
    "Laravel": {"laravel/framework", "illuminate/support"},
    "Symfony": {"symfony/symfony", "symfony/http-foundation", "symfony/console"},
    "Doctrine ORM": {"doctrine/orm", "doctrine/dbal"},
    "PHPUnit": {"phpunit/phpunit"},
    "Guzzle": {"guzzlehttp/guzzle"},
    # Swift / iOS
    "SwiftUI": {"swiftui"},
    "Vapor": {"vapor"},
    "Alamofire": {"alamofire"},
    "RxSwift": {"rxswift"},
    "Combine": {"combine"},
    # Kotlin
    "Ktor": {"io.ktor", "ktor-server-core"},
    "Jetpack Compose": {"androidx.compose.ui", "androidx.compose.material"},
    # Dart / Flutter
    "Flutter": {"flutter"},
    # Elixir
    "Phoenix": {"phoenix"},
    "Ecto": {"ecto"},
}


def detect_project_profile(files: List[dict], workspace_data: dict) -> ProjectProfile:
    """
    Auto-detect project type, frameworks, and characteristics from files.

    Examines file names, directory structure, imports, and config files
    to build a comprehensive project profile.
    """
    profile = ProjectProfile()
    file_names = {f.get("name", "").lower() for f in files}
    file_paths = {f.get("path", "").lower() for f in files}
    dir_names = set()
    for p in file_paths:
        parts = Path(p).parts
        for part in parts[:-1]:  # exclude filename
            dir_names.add(part.lower())

    extensions = Counter(f.get("extension", "").lower() for f in files if f.get("extension"))

    # Detect languages
    lang_map = {
        ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
        ".cs": "C#", ".java": "Java", ".go": "Go", ".rs": "Rust",
        ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".kt": "Kotlin",
        ".cpp": "C++", ".cxx": "C++", ".cc": "C++", ".hpp": "C++",
        ".c": "C", ".h": "C",
        ".scala": "Scala", ".lua": "Lua", ".dart": "Dart",
        ".ex": "Elixir", ".exs": "Elixir", ".erl": "Erlang",
        ".hs": "Haskell", ".ml": "OCaml", ".jl": "Julia",
        ".sh": "Shell", ".ps1": "PowerShell", ".r": "R",
    }
    for ext, count in extensions.most_common(5):
        if ext in lang_map:
            profile.languages.append(lang_map[ext])

    # Collect all dependency/import names from content
    all_deps: Set[str] = set()
    all_imports: Set[str] = set()
    readme_content = ""

    for f in files:
        content = f.get("content", "") or ""
        name_lower = f.get("name", "").lower()

        # Extract imports from Python files
        if name_lower.endswith(".py"):
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("import "):
                    mod = line.split()[1].split(".")[0]
                    all_imports.add(mod.lower())
                elif line.startswith("from "):
                    parts = line.split()
                    if len(parts) >= 2:
                        mod = parts[1].split(".")[0]
                        all_imports.add(mod.lower())

        # Extract `using` namespaces from C# files
        elif name_lower.endswith(".cs"):
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("using ") and line.endswith(";"):
                    # using NServiceBus; → "nservicebus"
                    # using Microsoft.AspNetCore.Mvc; → "microsoft.aspnetcore.mvc" + "microsoft.aspnetcore"
                    ns = line[6:-1].strip().split("=")[-1].strip()
                    if ns and not ns.startswith("static "):
                        full = ns.lower()
                        all_imports.add(full)
                        # Also add the first 1-3 segments for partial matching
                        parts = full.split(".")
                        for i in range(1, min(len(parts) + 1, 4)):
                            all_imports.add(".".join(parts[:i]))

        # Extract `import` from Java files
        elif name_lower.endswith(".java"):
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("import ") and line.endswith(";"):
                    pkg = line[7:-1].strip().split("=")[-1].strip()
                    if pkg.startswith("static "):
                        pkg = pkg[7:].strip()
                    all_imports.add(pkg.lower())
                    # Add prefixes for partial matching
                    parts = pkg.lower().split(".")
                    for i in range(1, min(len(parts) + 1, 4)):
                        all_imports.add(".".join(parts[:i]))

        # Extract imports from Go files
        elif name_lower.endswith(".go"):
            # Match: import "github.com/..."  OR  import ( "x" "y" )
            for match in re.finditer(r'"([\w./\-]+)"', content):
                imp = match.group(1).lower()
                if "/" in imp or "." in imp:
                    all_imports.add(imp)

        # Extract `use` statements from Rust files
        elif name_lower.endswith(".rs"):
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("use ") and line.endswith(";"):
                    crate = line[4:-1].strip().split("::")[0]
                    all_imports.add(crate.lower())

        # Extract deps from requirements.txt / pyproject.toml / package.json
        if name_lower in ("requirements.txt", "pipfile"):
            for line in content.split("\n"):
                dep = line.strip().split("==")[0].split(">=")[0].split("[")[0].strip().lower()
                if dep and not dep.startswith("#"):
                    all_deps.add(dep)
        elif name_lower == "package.json":
            # Simple JSON extraction of dependency names
            for match in re.finditer(r'"([\w@/.-]+)"\s*:', content):
                all_deps.add(match.group(1).lower())
        elif name_lower == "pyproject.toml":
            for line in content.split("\n"):
                # Match dependency lines like: "fastapi>=0.100"
                m = re.match(r'^\s*"?([\w-]+)', line)
                if m:
                    all_deps.add(m.group(1).lower())
        elif name_lower.endswith(".csproj") or name_lower.endswith(".vbproj") or name_lower.endswith(".fsproj"):
            # .NET project files: <PackageReference Include="..." Version="..." />
            for match in re.finditer(r'<PackageReference\s+Include\s*=\s*"([\w.\-]+)"', content):
                pkg = match.group(1).lower()
                all_deps.add(pkg)
                # Also add prefix segments
                parts = pkg.split(".")
                for i in range(1, min(len(parts) + 1, 4)):
                    all_deps.add(".".join(parts[:i]))
            # Also <ProjectReference> for solution-level project deps
            for match in re.finditer(r'<ProjectReference\s+Include\s*=\s*"([^"]+)"', content):
                proj = Path(match.group(1)).stem.lower()
                all_deps.add(proj)
        elif name_lower == "packages.config":
            # Legacy NuGet: <package id="..." version="..." />
            for match in re.finditer(r'<package\s+id\s*=\s*"([\w.\-]+)"', content):
                pkg = match.group(1).lower()
                all_deps.add(pkg)
                parts = pkg.split(".")
                for i in range(1, min(len(parts) + 1, 4)):
                    all_deps.add(".".join(parts[:i]))
        elif name_lower == "pom.xml":
            # Maven: <artifactId>...</artifactId> nested inside <dependency>
            for match in re.finditer(r"<artifactId>\s*([\w.\-]+)\s*</artifactId>", content):
                all_deps.add(match.group(1).lower())
            for match in re.finditer(r"<groupId>\s*([\w.\-]+)\s*</groupId>", content):
                all_deps.add(match.group(1).lower())
        elif name_lower in ("build.gradle", "build.gradle.kts"):
            # Gradle: implementation 'group:artifact:version' OR implementation("group:artifact:version")
            for match in re.finditer(r"""['"]([\w.\-]+:[\w.\-]+)(?::[\w.\-]+)?['"]""", content):
                full = match.group(1).lower()
                all_deps.add(full)
                # Also add just the artifact name (after the colon)
                if ":" in full:
                    all_deps.add(full.split(":", 1)[1])
        elif name_lower == "go.mod":
            # Go modules: require github.com/foo/bar v1.2.3
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("require "):
                    line = line[8:].strip()
                # Match a path-like token at start of line
                m = re.match(r"([\w./\-]+)\s+v?[\d.]+", line)
                if m:
                    all_deps.add(m.group(1).lower())
        elif name_lower in ("cargo.toml",):
            # Rust: under [dependencies] section, key = "version"
            in_deps_section = False
            for line in content.split("\n"):
                stripped = line.strip()
                if stripped.startswith("[") and stripped.endswith("]"):
                    in_deps_section = "dependencies" in stripped.lower()
                    continue
                if in_deps_section:
                    m = re.match(r"([\w\-]+)\s*=", stripped)
                    if m:
                        all_deps.add(m.group(1).lower())
        elif name_lower == "gemfile":
            # Ruby: gem 'rails', '~> 7.0'
            for match in re.finditer(r"""gem\s+['"]([\w\-]+)['"]""", content):
                all_deps.add(match.group(1).lower())
        elif name_lower == "gemfile.lock":
            # Ruby lockfile lists resolved gems with leading spaces
            for match in re.finditer(r"^\s{4}([\w\-]+)\s+\(", content, re.MULTILINE):
                all_deps.add(match.group(1).lower())
        elif name_lower == "composer.json":
            # PHP: "require": { "vendor/pkg": "^1.0" }
            for match in re.finditer(r'"([\w\-]+/[\w\-]+)"\s*:', content):
                pkg = match.group(1).lower()
                all_deps.add(pkg)
                if "/" in pkg:
                    all_deps.add(pkg.split("/", 1)[1])
        elif name_lower == "package.swift":
            # Swift Package Manager: .package(url: "https://github.com/foo/bar", ...)
            for match in re.finditer(r'\.package\([^)]*url:\s*"([^"]+)"', content):
                repo = match.group(1).rstrip("/").rstrip(".git")
                name = repo.rsplit("/", 1)[-1].lower()
                if name:
                    all_deps.add(name)
        elif name_lower == "podfile":
            # CocoaPods: pod 'Alamofire', '~> 5.0'
            for match in re.finditer(r"""pod\s+['"]([\w\-]+)['"]""", content):
                all_deps.add(match.group(1).lower())
        elif name_lower == "cmakelists.txt":
            # CMake: find_package(Qt6 REQUIRED) / add_library(name ...)
            for match in re.finditer(r"find_package\s*\(\s*([\w\-]+)", content, re.IGNORECASE):
                all_deps.add(match.group(1).lower())
        elif name_lower == "vcpkg.json":
            # vcpkg: "dependencies": ["fmt", "boost-asio", {"name": "..."}]
            in_deps = False
            for line in content.split("\n"):
                stripped = line.strip()
                if '"dependencies"' in stripped:
                    in_deps = True
                    continue
                if in_deps:
                    if "]" in stripped:
                        in_deps = False
                    m = re.search(r'"(?:name"\s*:\s*")?([\w\-]+)"', stripped)
                    if m and m.group(1) not in {"name", "version"}:
                        all_deps.add(m.group(1).lower())
        elif name_lower in ("conanfile.txt", "conanfile.py"):
            # Conan: requires = "boost/1.80" or [requires] section
            for match in re.finditer(r"([\w\-]+)/[\d.]+", content):
                all_deps.add(match.group(1).lower())
        elif name_lower in ("mix.exs",):
            # Elixir: {:phoenix, "~> 1.7"}
            for match in re.finditer(r"\{\s*:([\w_]+)\s*,", content):
                all_deps.add(match.group(1).lower())
        elif name_lower == "pubspec.yaml":
            # Dart/Flutter: under dependencies: → name: version
            in_deps = False
            for line in content.split("\n"):
                if re.match(r"^(dev_)?dependencies\s*:", line):
                    in_deps = True
                    continue
                if in_deps:
                    if line and not line.startswith(" ") and not line.startswith("\t"):
                        in_deps = False
                        continue
                    m = re.match(r"\s+([\w_]+)\s*:", line)
                    if m and m.group(1) not in {"sdk", "version"}:
                        all_deps.add(m.group(1).lower())

        # Capture README
        if name_lower.startswith("readme"):
            readme_content = content

    combined_deps = all_deps | all_imports

    # Score project types
    type_scores: Dict[str, float] = defaultdict(float)
    for ptype, signals in _TYPE_SIGNALS.items():
        # File name matches
        for sig_file in signals["files"]:
            if sig_file in file_names or sig_file in dir_names:
                type_scores[ptype] += 2.0
        # Dependency matches
        for sig_dep in signals["deps"]:
            if sig_dep in combined_deps:
                type_scores[ptype] += 3.0

    if type_scores:
        profile.project_type = max(type_scores, key=type_scores.get)

    # Detect frameworks
    for fw_name, fw_deps in _FRAMEWORK_SIGNALS.items():
        if fw_deps & combined_deps:
            profile.frameworks.append(fw_name)

    # Detect characteristics
    profile.has_tests = bool(
        {"test", "tests", "spec", "specs", "__tests__"} & dir_names
        or any("test" in n or "spec" in n for n in file_names)
        or {"xunit", "nunit", "mstest.testframework", "junit", "junit-jupiter"} & combined_deps
    )
    profile.has_ci_cd = bool(
        {".github", ".gitlab-ci.yml", "jenkinsfile", ".circleci"} & (file_names | dir_names)
    )
    profile.has_docker = bool(
        {"dockerfile", "docker-compose.yml", "docker-compose.yaml", ".dockerignore"} & file_names
    )
    profile.has_api = bool(
        {"api", "endpoints", "routes", "controllers", "handlers"} & dir_names
        or "fastapi" in combined_deps or "flask" in combined_deps or "express" in combined_deps
        or any(d.startswith("microsoft.aspnetcore") for d in combined_deps)
        or "nservicebus" in combined_deps or "masstransit" in combined_deps
        or any(d.startswith("spring-") for d in combined_deps)
    )
    profile.has_database = bool(
        {"models", "migrations", "schema", "entities", "repositories"} & dir_names
        or {"sqlalchemy", "prisma", "mongoose", "sequelize", "typeorm",
            "dapper", "entityframework", "hibernate-core"} & combined_deps
        or any(d.startswith("microsoft.entityframework") for d in combined_deps)
    )
    profile.has_docs = any(
        f.get("name", "").lower().startswith("readme") or f.get("extension", "").lower() in {".md", ".rst"}
        for f in files
    )

    # Detect entry points (language-agnostic)
    entry_filenames = {
        "main.py", "app.py", "server.py", "index.ts", "index.js",
        "cli.py", "__main__.py",
        # .NET
        "program.cs", "startup.cs",
        # Java
        "main.java", "application.java",
        # Go
        "main.go",
        # Rust
        "main.rs", "lib.rs",
    }
    for f in files:
        name = f.get("name", "").lower()
        if name in entry_filenames or name.endswith(".sln") or name.endswith(".csproj"):
            profile.entry_points.append(f.get("path", name))

    # Extract purpose from README first paragraph
    if readme_content:
        profile.primary_purpose = _extract_purpose(readme_content)

    return profile


def _first_sentence(docstring: str, max_len: int = 120) -> str:
    """Extract the first meaningful sentence from a docstring.

    Handles multi-line docstrings by taking only the first line/sentence,
    avoiding mid-sentence truncation and double-space artifacts.
    """
    if not docstring:
        return ""
    # Take first line only (multi-line docstrings have \\n between lines)
    first_line = docstring.split("\n")[0].strip()
    # If first line ends with a period, use it as-is
    if first_line.endswith("."):
        return first_line[:max_len]
    # Otherwise try to find first sentence boundary
    period_pos = first_line.find(". ")
    if period_pos > 0:
        return first_line[:period_pos + 1]
    # Truncate at max_len but at word boundary
    if len(first_line) <= max_len:
        return first_line
    truncated = first_line[:max_len].rsplit(" ", 1)[0]
    return truncated.rstrip(",;:-—") + "…"


def _extract_purpose(readme: str) -> str:
    """Extract the primary purpose statement from a README file."""
    # Strip HTML tags first
    readme = re.sub(r"<[^>]+>", " ", readme)
    readme = re.sub(r"\s+", " ", readme)

    lines = readme.strip().split("\n")
    purpose_lines = []
    in_paragraph = False

    for line in lines:
        stripped = line.strip()

        # Skip headings, badges, empty lines at the top
        if stripped.startswith("#"):
            if in_paragraph:
                break  # hit next heading
            continue
        if stripped.startswith("![") or stripped.startswith("[!["):
            continue
        if not stripped:
            if in_paragraph:
                break  # end of first paragraph
            continue

        # Skip lines that are mostly HTML artifacts or badges
        if stripped.startswith(("<", "[![", "![")) or len(stripped) < 5:
            continue

        in_paragraph = True
        purpose_lines.append(stripped)

        if len(" ".join(purpose_lines)) > 200:
            break

    purpose = " ".join(purpose_lines)
    # Clean up markdown formatting
    purpose = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", purpose)
    purpose = re.sub(r"[*_`]", "", purpose)
    # Truncate at first sentence boundary if long
    if len(purpose) > 150:
        sent_end = purpose.find(". ", 50)
        if sent_end > 0:
            purpose = purpose[:sent_end + 1]
    return purpose[:200]


# ══════════════════════════════════════════════════════════════════════════════
# MULTI-QUERY RAG STRATEGY
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ContentBlock:
    """A scored, deduplicated content block ready for document sections."""
    file_path: str
    file_name: str
    text: str
    relevance: float
    category: str       # "overview", "architecture", "api", "testing", etc.
    chunk_index: int = 0


# Specialized RAG query templates per content category
RAG_QUERY_TEMPLATES = {
    "overview": [
        "project purpose description what this does main functionality",
        "README overview introduction getting started",
    ],
    "architecture": [
        "architecture system design components modules structure",
        "main entry point application bootstrap initialization startup",
        "class inheritance base model registry factory pattern",
    ],
    "api_surface": [
        "API endpoint route handler request response",
        "function signature public interface export method",
        "tool definition schema parameter input output",
    ],
    "data_models": [
        "data model schema class fields properties validation",
        "database table entity relationship model",
        "pydantic basemodel dataclass type definition",
    ],
    "configuration": [
        "configuration settings environment variable config",
        "setup installation requirements dependencies",
    ],
    "testing": [
        "test case unit test integration test fixture mock",
        "test coverage assertion expect verify validate",
    ],
    "error_handling": [
        "error handling exception try catch recovery",
        "logging warning debug trace error",
    ],
    "security": [
        "authentication authorization security permission role",
        "validation sanitize escape input boundary",
    ],
    "deployment": [
        "deployment docker container build pipeline CI CD",
        "infrastructure environment production staging",
    ],
    "dependencies": [
        "dependency requirement package import library module",
        "version compatibility third party external",
    ],
}


def multi_query_rag(
    rag_engine,
    categories: List[str],
    top_k_per_query: int = 8,
    min_relevance: float = 0.05,
    dedup_threshold: float = 0.8,
) -> Dict[str, List[ContentBlock]]:
    """
    Execute multiple focused RAG queries and return categorized, deduplicated results.

    Instead of one broad query, runs 2-3 targeted queries per category and
    merges results with quality filtering and deduplication.

    HyDE queries are batched concurrently (max 3 in flight) to cut latency.

    Args:
        rag_engine: The LocalRAGEngine instance (must be indexed).
        categories: Which content categories to retrieve.
        top_k_per_query: Results per individual query.
        min_relevance: Minimum relevance score to keep.
        dedup_threshold: Text overlap threshold for deduplication.

    Returns:
        Dict mapping category → sorted list of ContentBlocks.
    """
    if not rag_engine.is_indexed:
        return {}

    from concurrent.futures import ThreadPoolExecutor, as_completed as _as_completed
    import threading as _threading

    # Semaphore: max 3 concurrent HyDE calls at once
    _hyde_sem = _threading.Semaphore(3)

    def _run_query(query_text: str) -> List[dict]:
        """Execute a single RAG query (HyDE with semaphore, fallback to hybrid)."""
        try:
            with _hyde_sem:
                return rag_engine.hyde_query(query_text, top_k=top_k_per_query)
        except AttributeError:
            return rag_engine.query(query_text, top_k=top_k_per_query)

    # Collect all (category, query_text) pairs
    all_queries: List[tuple] = []
    for category in categories:
        for query_text in RAG_QUERY_TEMPLATES.get(category, []):
            all_queries.append((category, query_text))

    # Execute all queries concurrently (bounded by semaphore)
    raw_by_category: Dict[str, List[dict]] = {c: [] for c in categories}
    with ThreadPoolExecutor(max_workers=min(len(all_queries), 6),
                            thread_name_prefix="hyde") as pool:
        future_to_cat = {
            pool.submit(_run_query, q): cat
            for cat, q in all_queries
        }
        for future in _as_completed(future_to_cat):
            cat = future_to_cat[future]
            try:
                raw_by_category[cat].extend(future.result())
            except Exception as exc:
                logger.debug("RAG query failed for category '%s': %s", cat, exc)

    results: Dict[str, List[ContentBlock]] = {}
    seen_texts: Set[str] = set()  # fingerprints for dedup

    for category in categories:
        category_blocks: List[ContentBlock] = []

        for r in raw_by_category.get(category, []):
            score = r.get("score", 0)
            if score < min_relevance:
                continue

            text = r.get("text", "").strip()
            if not text:
                continue

            # Deduplication: check if we've seen very similar text
            fingerprint = _text_fingerprint(text)
            if fingerprint in seen_texts:
                continue

            # Check overlap with existing blocks
            is_dup = False
            for existing_fp in seen_texts:
                if _fingerprint_overlap(fingerprint, existing_fp) > dedup_threshold:
                    is_dup = True
                    break
            if is_dup:
                continue

            seen_texts.add(fingerprint)

            category_blocks.append(ContentBlock(
                file_path=r.get("file_path", ""),
                file_name=r.get("file_name", ""),
                text=text,
                relevance=score,
                category=category,
                chunk_index=r.get("chunk_index", 0),
            ))

        # Sort by relevance, keep best
        category_blocks.sort(key=lambda b: b.relevance, reverse=True)
        results[category] = category_blocks[:top_k_per_query]

    return results


def _text_fingerprint(text: str) -> str:
    """Create a fingerprint from the first and last 100 chars."""
    clean = re.sub(r"\s+", " ", text.lower().strip())
    return clean[:100] + "||" + clean[-100:] if len(clean) > 200 else clean


def _fingerprint_overlap(fp1: str, fp2: str) -> float:
    """Estimate text overlap from fingerprints using word overlap."""
    words1 = set(fp1.split())
    words2 = set(fp2.split())
    if not words1 or not words2:
        return 0.0
    intersection = words1 & words2
    return len(intersection) / min(len(words1), len(words2))


# ══════════════════════════════════════════════════════════════════════════════
# SMART SUMMARIZATION
# ══════════════════════════════════════════════════════════════════════════════

def summarize_blocks(
    blocks: List[ContentBlock],
    max_chars: int = 2000,
    style: str = "narrative",
) -> str:
    """
    Intelligently summarize content blocks into section text.

    Instead of just truncating, this:
      - Prioritizes higher-relevance blocks
      - Groups related content from the same file
      - Preserves code structure when relevant
      - Creates proper paragraph flow

    Args:
        blocks: Sorted content blocks from multi_query_rag.
        max_chars: Character budget for the output.
        style: "narrative" for prose, "bullets" for bullet list, "code" for code-focused.

    Returns:
        Formatted text suitable for a document section.
    """
    if not blocks:
        return ""

    if style == "bullets":
        return _summarize_as_bullets(blocks, max_chars)
    elif style == "code":
        return _summarize_as_code(blocks, max_chars)
    else:
        return _summarize_as_narrative(blocks, max_chars)


def _summarize_as_narrative(blocks: List[ContentBlock], max_chars: int) -> str:
    """Build narrative text from content blocks, grouped by file."""
    # Group by file for coherent paragraphs
    by_file: Dict[str, List[ContentBlock]] = {}
    for b in blocks:
        by_file.setdefault(b.file_name, []).append(b)

    parts: List[str] = []
    chars_used = 0

    for file_name, file_blocks in by_file.items():
        if chars_used >= max_chars:
            break

        # Sort blocks within file by chunk_index for reading order
        file_blocks.sort(key=lambda b: b.chunk_index)

        file_text_parts = []
        for block in file_blocks:
            remaining = max_chars - chars_used
            if remaining <= 50:
                break

            text = _clean_for_document(block.text)
            if len(text) > remaining:
                text = _smart_truncate(text, remaining)

            file_text_parts.append(text)
            chars_used += len(text) + 2

        if file_text_parts:
            combined = "\n\n".join(file_text_parts)
            parts.append(f"**{file_name}**\n{combined}")

    return "\n\n".join(parts)


def _summarize_as_bullets(blocks: List[ContentBlock], max_chars: int) -> str:
    """Build bullet-point summary from content blocks."""
    bullets: List[str] = []
    chars_used = 0

    for block in blocks:
        if chars_used >= max_chars:
            break

        # Extract the most meaningful line/sentence from the block
        summary_line = _extract_key_sentence(block.text)
        bullet = f"- **{block.file_name}**: {summary_line}"

        if len(bullet) > (max_chars - chars_used):
            if (max_chars - chars_used) > 80:
                bullet = bullet[:max_chars - chars_used - 3] + "..."
            else:
                break

        bullets.append(bullet)
        chars_used += len(bullet) + 1

    return "\n".join(bullets)


def _summarize_as_code(blocks: List[ContentBlock], max_chars: int) -> str:
    """Build code-focused summary preserving structure."""
    parts: List[str] = []
    chars_used = 0

    for block in blocks:
        if chars_used >= max_chars:
            break

        text = block.text
        remaining = max_chars - chars_used

        # Preserve code blocks
        if _looks_like_code(text):
            if len(text) > remaining:
                text = _smart_truncate(text, remaining)
            parts.append(f"**{block.file_name}**:\n```\n{text}\n```")
        else:
            clean = _clean_for_document(text)
            if len(clean) > remaining:
                clean = _smart_truncate(clean, remaining)
            parts.append(f"**{block.file_name}**: {clean}")

        chars_used += len(parts[-1]) + 2

    return "\n\n".join(parts)


def _clean_for_document(text: str) -> str:
    """Clean text for inclusion in a document section."""
    # Remove excessive blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Remove trailing whitespace
    lines = [line.rstrip() for line in text.split("\n")]
    # Remove comment-only lines that don't add value
    cleaned = []
    for line in lines:
        stripped = line.strip()
        # Keep meaningful comments but skip separator lines
        if stripped and all(c in "# -=_*/" for c in stripped):
            continue
        cleaned.append(line)
    return "\n".join(cleaned).strip()


def _smart_truncate(text: str, max_chars: int) -> str:
    """Truncate text at a natural boundary (sentence/line end)."""
    if len(text) <= max_chars:
        return text

    # Try to break at paragraph boundary
    truncated = text[:max_chars]
    para_break = truncated.rfind("\n\n")
    if para_break > max_chars * 0.6:
        return truncated[:para_break].rstrip()

    # Try to break at line boundary
    line_break = truncated.rfind("\n")
    if line_break > max_chars * 0.7:
        return truncated[:line_break].rstrip()

    # Try to break at sentence boundary
    for sep in (". ", ".\n", "! ", "? "):
        sent_break = truncated.rfind(sep)
        if sent_break > max_chars * 0.7:
            return truncated[:sent_break + 1].rstrip()

    # Last resort: break at word boundary
    word_break = truncated.rfind(" ")
    if word_break > max_chars * 0.8:
        return truncated[:word_break] + "..."

    return truncated[:max_chars - 3] + "..."


def _extract_key_sentence(text: str) -> str:
    """
    Extract the single most informative human-readable sentence from a code block.

    Priority order:
      1. Module-level docstring (triple-quoted, first occurrence)
      2. Inline # comment that reads as prose (≥30 chars)
      3. Any line that is clearly natural English (starts with capital letter,
         no parens, no assignment operator, no trailing colon)
      4. Any line that is descriptive (starts with known description words)
      5. Skip all def/class/import/assignment lines completely

    For pure code blocks (no prose found), returns "" so the caller can
    fall back to using the file_name as the bullet label.
    """
    import re as _re

    # ── Pass 1: extract docstring content (most valuable) ──────────────────
    # Match triple-quoted docstrings (complete: both opening and closing """
    # may appear in the same 500-char chunk, or the chunk may START inside
    # a docstring — handle both cases)
    ds_match = _re.search(r'"""(.*?)"""', text, _re.DOTALL)
    if not ds_match:
        ds_match = _re.search(r"'''(.*?)'''", text, _re.DOTALL)
    if ds_match:
        ds_text = ds_match.group(1).strip()
        for ds_line in ds_text.split("\n"):
            ds_line = ds_line.strip()
            if len(ds_line) >= 20:
                return ds_line[:200]

    # Chunk may START inside a docstring (opening """ is before this chunk).
    # In that case, the first few lines before any code are docstring prose.
    pre_code_lines = []
    for ln in text.split("\n"):
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.startswith(("def ", "class ", "import ", "from ", "@", "#!", "return ")):
            break
        if stripped.startswith('"""') or stripped.startswith("'''"):
            break  # we hit end of docstring or a new one — stop
        pre_code_lines.append(stripped)

    # If first pre-code line looks like prose (capital, no code chars), use it
    if pre_code_lines:
        candidate = pre_code_lines[0]
        if (len(candidate) >= 20 and candidate[0].isupper()
                and "(" not in candidate[:40] and " = " not in candidate):
            return candidate[:200]

    lines = [l.strip() for l in text.split("\n") if l.strip()]

    # Code-line patterns to skip entirely
    _CODE_PREFIXES = (
        "def ", "class ", "import ", "from ", "return ", "if ", "elif ",
        "else:", "for ", "while ", "try:", "except", "with ", "raise ",
        "yield ", "async ", "@", "#!", "//", "/*", "*/", ">>",
        "self.", "cls.", "__", "lambda ", "assert ",
    )
    _CODE_CHARS = set("={}[]<>|&^%$")

    def _is_code_line(line: str) -> bool:
        if any(line.startswith(p) for p in _CODE_PREFIXES):
            return True
        # Lines with assignment operators are code
        if " = " in line and not line[0].isupper():
            return True
        # Lines ending with code-typical chars
        if line.endswith((":", "{", "}", "(", ")", ";", ",")):
            return True
        # High density of code characters
        code_char_count = sum(1 for c in line if c in _CODE_CHARS)
        if code_char_count > 4:
            return True
        return False

    # ── Pass 2: inline # comments that read as prose ────────────────────────
    for line in lines:
        if line.startswith("#") and not line.startswith("#!"):
            comment = line.lstrip("# ").strip()
            if len(comment) >= 30 and comment[0].isupper() and "(" not in comment:
                return comment[:200]

    # ── Pass 3: natural English sentences (capital start, no code noise) ────
    for line in lines:
        if _is_code_line(line):
            continue
        if len(line) < 25:
            continue
        # Starts with capital letter (likely prose, not code)
        if line[0].isupper() and "(" not in line[:40]:
            return line[:200]

    # ── Pass 4: description-word heuristic ──────────────────────────────────
    _DESC_STARTS = (
        "this ", "the ", "a ", "an ", "provides ", "implements ", "handles ",
        "manages ", "contains ", "represents ", "used to ", "responsible ",
        "builds ", "generates ", "creates ", "processes ", "stores ",
    )
    for line in lines:
        if _is_code_line(line):
            continue
        if len(line) >= 20:
            low = line.lower()
            if any(low.startswith(w) for w in _DESC_STARTS):
                return line[:200]

    # ── No prose found: signal caller by returning "" ────────────────────────
    return ""


def _looks_like_code(text: str) -> bool:
    """Heuristic: does this text look like code?"""
    code_indicators = 0
    lines = text.split("\n")
    for line in lines[:10]:
        stripped = line.strip()
        if stripped.startswith(("def ", "class ", "function ", "const ", "let ", "var ", "import ", "from ")):
            code_indicators += 1
        if "(" in stripped and ")" in stripped:
            code_indicators += 0.5
        if stripped.endswith((":", "{", ";", "}")):
            code_indicators += 0.5

    return code_indicators >= 3


# ══════════════════════════════════════════════════════════════════════════════
# RAG-DRIVEN SLIDE BULLET EXTRACTION
# ══════════════════════════════════════════════════════════════════════════════

# Function words that read as dangling when a sentence is cut mid-clause.
_DANGLING_TAIL = (
    "the", "a", "an", "of", "and", "or", "to", "for", "with", "across",
    "from", "in", "on", "that", "which", "by", "as", "at", "is", "are",
)


def _polish_bullet(text: str, max_len: int = 85) -> str:
    """
    Final cleanup of a single slide bullet — deterministic, no LLM.

    Removes any leaked internal annotations (relevance/score), strips stray
    list markers, normalizes whitespace + capitalization, truncates on a word
    boundary, trims dangling trailing function words, and rejects bullets that
    are too generic to be slide-worthy (bare 'X module' echoes, single words).

    Returns "" when the bullet should be dropped.
    """
    import re as _re

    t = (text or "").strip()
    if not t:
        return ""

    # Strip leaked internal scoring/debug annotations like "(relevance: 0.02)".
    t = _re.sub(r"\s*\((?:relevance|score|sim|tf-?idf)\s*[:=][^)]*\)", "", t, flags=_re.I)
    # Strip leading list markers / bullets carried in from source text.
    t = _re.sub(r"^[\-*••\s]+", "", t)
    # Drop a leading "path/to/file.py – " or "module.py: " prefix.
    t = _re.sub(r"^[\w./\\-]+\.\w{1,4}\s*[–\-:]\s*", "", t)
    t = _re.sub(r"\s+", " ", t).strip()
    if not t:
        return ""

    # Word-boundary truncation (the caller may already truncate; redo cleanly).
    if len(t) > max_len:
        cut = t[:max_len].rsplit(" ", 1)[0].rstrip(",;:") or t[:max_len]
        t = cut + "…"

    # Trim dangling trailing function words left by truncation. Loop so that
    # consecutive danglers ("… shared across the") fully resolve.
    _dangle = _re.compile(
        r"[\s,;:]+(" + "|".join(_DANGLING_TAIL) + r")\s*…?$", _re.I
    )
    for _ in range(4):
        new = _dangle.sub("…", t)
        if new == t:
            break
        t = new
    t = t.strip()
    if not t:
        return ""

    # Capitalize first character.
    t = t[0].upper() + t[1:]

    # Reject non-informative bullets: bare "<name> module" echoes (incl. test
    # files) with no verb/detail, or anything that reduced to a single word.
    low = t.lower().rstrip("…").strip()
    if low.endswith(" module") and (len(low.split()) <= 3 or low.startswith("test ")):
        return ""
    if len(low.split()) < 2:
        return ""

    return t


def get_slide_bullets_from_blocks(
    blocks: List["ContentBlock"],
    max_bullets: int = 4,
    max_bullet_len: int = 85,
    min_relevance: float = 0.0,
    category: str = "",
) -> List[dict]:
    """
    Convert the top-N RAG-scored ContentBlocks into clean slide bullets.

    This is the bridge between the RAG relevance layer and the presentation layer.
    RAG scores (TF-IDF cosine similarity) decide:
      - WHAT content appears on a slide (highest-scoring blocks win)
      - HOW MUCH content (up to max_bullets, but only above min_relevance)
      - which blocks are skipped (low relevance, code-only, duplicates)

    Category-aware filtering:
      - non-testing categories skip test_*.py blocks
      - testing category prefers test_*.py blocks

    Returns a list of dicts: [{text, relevance, file_name, is_code}]
    sorted by relevance descending. Length <= max_bullets.
    """
    if not blocks:
        return []

    _IS_TEST_FILE = lambda fn: fn.startswith("test_") or fn.endswith("_test.py")

    # Internal infrastructure files that should never appear in content slides.
    # This list covers: RAG engine internals, code intel pipeline, caching layer,
    # and build artifacts — anything that is the MCP server's own implementation.
    _INFRA_FILES = frozenset({
        "smart_content.py", "rag_engine.py", "code_intel.py", "graph_rag.py",
        "graph_queries.py", "ast_engine.py", "semantic_chunker.py",
        "language_grammars.py", "embedding_engine.py", "workspace_cache.py",
        "startup_cache.py", "file_watcher.py", "file_watcher_v2.py",
        "context_compression.py", "verification_engine.py",
        "com_thread.py", "com_resilience.py", "com_pool.py",
        "worker_pool.py", "cancellation.py", "tracing.py",
        "scan_manifest.py", "metrics.py", "health.py", "dedup.py",
        "crash_handler.py", "sandbox.py",
    })

    # Also exclude files in infrastructure subdirectories by path prefix
    _INFRA_DIRS = ("cache/", "core/", "build/")

    def _is_infra(block: "ContentBlock") -> bool:
        if block.file_name in _INFRA_FILES:
            return True
        fp = block.file_path.replace("\\", "/")
        return any(fp.startswith(d) or f"/{d}" in fp for d in _INFRA_DIRS)

    _PREFER_TEST = category in ("testing",)

    seen_summaries: set[str] = set()
    results: list[dict] = []

    def _try_blocks(block_list: list, allow_test: bool) -> None:
        for block in block_list:
            if block.relevance < min_relevance:
                break
            if len(results) >= max_bullets:
                break

            # Always skip internal infrastructure files
            if _is_infra(block):
                continue

            is_test = _IS_TEST_FILE(block.file_name)

            # Category-aware test file filter
            if is_test and not _PREFER_TEST and not allow_test:
                continue

            key = _extract_key_sentence(block.text)
            if not key or len(key) < 15:
                key = _describe_block_from_context(block)
            if not key or len(key) < 10:
                continue

            sig = re.sub(r"\s+", " ", key.lower())[:60]
            if sig in seen_summaries:
                continue
            seen_summaries.add(sig)

            key = re.sub(r'\*{1,3}([^*]+)\*{1,3}', r'\1', key)
            key = re.sub(r'`([^`]+)`', r'\1', key)
            key = re.sub(r'\*{1,3}', '', key).strip()
            key = key.replace("\x00", "").strip()

            # Final deterministic polish — strips debug leaks, truncates on a
            # word boundary, drops dangling words, rejects generic echoes.
            key = _polish_bullet(key, max_len=max_bullet_len)
            if not key:
                continue

            results.append({
                "text": key,
                "relevance": block.relevance,
                "file_name": block.file_name,
                "is_code": _looks_like_code(block.text),
            })

    # First pass: strict filter (no test files for non-testing categories)
    _try_blocks(blocks, allow_test=False)

    # Second pass: if we didn't get enough, relax the test-file filter
    if len(results) < max_bullets:
        _try_blocks(blocks, allow_test=True)

    return results


def _describe_block_from_context(block: "ContentBlock") -> str:
    """
    Generate a slide-worthy description for a code block that has no prose.

    Strategy:
      1. Look for def/class lines and extract function/class name + context
      2. Use the file_name to infer purpose (e.g. 'word_renderer.py' → Word doc renderer)
      3. Combine with any short comment in the block
    """
    import re as _re

    lines = [l.strip() for l in block.text.split("\n") if l.strip()]

    # Look for a class with a docstring on next line
    for i, line in enumerate(lines):
        if line.startswith("class ") and i + 1 < len(lines):
            class_name = _re.match(r'class\s+(\w+)', line)
            next_line = lines[i + 1] if i + 1 < len(lines) else ""
            if class_name and next_line and not next_line.startswith(("def ", "class ", "import ")):
                # Next line might be docstring or description
                desc = next_line.strip('"""\'').strip()
                if len(desc) > 15:
                    return f"{class_name.group(1)}: {desc[:80]}"

    # Look for def with inline comment
    for line in lines:
        m = _re.match(r'def\s+(\w+)\s*\(', line)
        if m:
            fn_name = m.group(1)
            if not fn_name.startswith("_") and not fn_name.startswith("test_"):
                # Convert snake_case to readable
                readable = fn_name.replace("_", " ").capitalize()
                return f"{readable} — from {block.file_name}"

    # Fall back: file_name → human-readable module description.
    # NEVER leak internal relevance/scoring into user-facing slides, and skip
    # names that carry no slide-worthy meaning (test files, generic entrypoints,
    # doc indexes) — a bare file-name echo is worse than one fewer bullet.
    fn_low = block.file_name.lower()
    if fn_low.startswith("test_") or fn_low.endswith("_test.py"):
        return ""
    stem = block.file_name.rsplit(".", 1)[0].replace("_", " ").replace("-", " ").strip()
    _GENERIC_STEMS = {"index", "init", "main", "readme", "setup", "conftest", "__init__"}
    if not stem or stem.lower() in _GENERIC_STEMS or len(stem) < 4:
        return ""
    return f"{stem.capitalize()} module"


def build_rag_slide_content(
    blocks: List["ContentBlock"],
    heading: str,
    max_bullets: int = 4,
    category: str = "",
) -> str:
    """
    Build the content string for a presentation slide from RAG-scored blocks.

    The first bullet comes from the highest-relevance block. Each subsequent
    bullet is the key insight from the next-best block. Layout:

        - <top insight 1>   (from highest-relevance block)
        - <top insight 2>
        - <top insight 3>
        - <top insight 4>

    Returns a clean string ready for SlideContent.content.
    """
    bullets = get_slide_bullets_from_blocks(
        blocks, max_bullets=max_bullets, category=category
    )
    if not bullets:
        return ""

    lines = [f"- {b['text']}" for b in bullets]
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# ADAPTIVE SECTION GENERATION
# ══════════════════════════════════════════════════════════════════════════════

def get_recommended_sections(
    profile: ProjectProfile,
    doc_type: str = "Project Report",
) -> List[str]:
    """
    Recommend document sections based on project profile and document type.

    Instead of always generating the same sections, adapts to what
    the codebase actually contains.
    """
    # Base sections everyone gets
    sections = ["overview"]

    # Project-type specific sections
    type_sections = {
        "web_app": ["architecture", "api_surface", "data_models", "configuration", "deployment"],
        "api_server": ["architecture", "api_surface", "data_models", "error_handling", "security", "configuration"],
        "library": ["overview", "api_surface", "data_models", "dependencies", "testing"],
        "cli": ["overview", "architecture", "configuration", "dependencies"],
        "data_pipeline": ["architecture", "data_models", "configuration", "dependencies", "deployment"],
        "mcp_server": ["architecture", "api_surface", "data_models", "configuration", "dependencies"],
        "ml_ai": ["architecture", "data_models", "configuration", "dependencies", "testing"],
        "general": ["architecture", "api_surface", "configuration", "dependencies"],
    }
    sections.extend(type_sections.get(profile.project_type, type_sections["general"]))

    # Add conditional sections based on project characteristics
    if profile.has_tests and "testing" not in sections:
        sections.append("testing")
    if profile.has_docker and "deployment" not in sections:
        sections.append("deployment")
    if profile.has_api and "api_surface" not in sections:
        sections.insert(2, "api_surface")
    if profile.has_database and "data_models" not in sections:
        sections.insert(3, "data_models")

    # Document-type overrides
    if doc_type in ("Technical Specification", "Architecture Overview"):
        if "security" not in sections:
            sections.append("security")
        if "error_handling" not in sections:
            sections.append("error_handling")
    elif doc_type in ("Executive Summary", "Project Status Report"):
        # Keep it lighter for exec audiences
        sections = [s for s in sections if s not in ("error_handling", "security", "data_models")]

    # Deduplicate while preserving order
    seen = set()
    unique = []
    for s in sections:
        if s not in seen:
            seen.add(s)
            unique.append(s)

    return unique


# Section heading mapping (category → human-readable heading)
SECTION_HEADINGS = {
    "overview": "Project Overview",
    "architecture": "Architecture & Components",
    "api_surface": "API Surface & Interfaces",
    "data_models": "Data Models & Schemas",
    "configuration": "Configuration & Settings",
    "testing": "Testing & Quality",
    "error_handling": "Error Handling & Resilience",
    "security": "Security & Access Control",
    "deployment": "Deployment & Infrastructure",
    "dependencies": "Dependencies & Requirements",
}


def get_section_heading(category: str) -> str:
    """Get the human-readable heading for a content category."""
    return SECTION_HEADINGS.get(category, category.replace("_", " ").title())


# ══════════════════════════════════════════════════════════════════════════════
# CONTENT BUDGET ALLOCATION
# ══════════════════════════════════════════════════════════════════════════════

def allocate_char_budget(
    sections: List[str],
    total_budget: int = 20000,
    profile: Optional[ProjectProfile] = None,
) -> Dict[str, int]:
    """
    Intelligently allocate character budget across sections.

    Higher-priority sections (architecture, API) get more budget.
    Adaptive to project type — an API server's API section gets more
    budget than a CLI tool's.
    """
    # Base weights per section
    base_weights = {
        "overview": 1.5,
        "architecture": 2.0,
        "api_surface": 1.8,
        "data_models": 1.5,
        "configuration": 1.0,
        "testing": 1.2,
        "error_handling": 1.0,
        "security": 1.0,
        "deployment": 1.0,
        "dependencies": 0.8,
    }

    # Boost weights based on project type
    if profile:
        boosts = {
            "api_server": {"api_surface": 1.5, "error_handling": 1.3},
            "web_app": {"architecture": 1.3, "api_surface": 1.3},
            "library": {"api_surface": 1.5, "data_models": 1.3},
            "mcp_server": {"api_surface": 1.5, "architecture": 1.3},
            "data_pipeline": {"data_models": 1.5, "configuration": 1.3},
        }
        type_boosts = boosts.get(profile.project_type, {})
        for section, boost in type_boosts.items():
            if section in base_weights:
                base_weights[section] = base_weights.get(section, 1.0) * boost

    # Calculate allocations
    total_weight = sum(base_weights.get(s, 1.0) for s in sections)
    allocations = {}
    for section in sections:
        weight = base_weights.get(section, 1.0)
        allocations[section] = int(total_budget * weight / total_weight)

    return allocations


# ══════════════════════════════════════════════════════════════════════════════
# HIGH-LEVEL BUILDER
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class EnrichedSection:
    """A fully built section with heading, content, and metadata."""
    heading: str
    content: str
    category: str
    level: int = 1
    subsections: List["EnrichedSection"] = field(default_factory=list)
    # Structured tables (dict form: {headers: [...], rows: [[...]], caption: ""}).
    # Converted to models.document_models.SectionTable by preview_tools before
    # being passed to the renderer. Kept as Dict here to avoid a cross-package
    # import cycle (cache → models) at module import time.
    tables: List[Dict] = field(default_factory=list)


def build_enriched_content(
    files: List[dict],
    workspace_data: dict,
    doc_type: str = "Project Report",
    total_budget: int = 20000,
    min_relevance: float = 0.03,
    top_k_per_query: int = 10,
    extra_context: str = "",
    audience: str = "",
) -> Tuple[ProjectProfile, List[EnrichedSection], str]:
    """
    Build high-quality, enriched content for any document type.

    This is the main entry point that replaces the naive approach in
    report_tools._build_spec_from_scan.

    Args:
        files: Workspace file dicts
        workspace_data: Full scan result
        doc_type: Type of document being generated
        total_budget: Maximum chars for all content
        min_relevance: Minimum RAG relevance threshold (lower = broader)
        top_k_per_query: Results per RAG query (higher = more content)
        audience: Target audience (e.g. "Development Team", "C-Suite / Leadership")

    Returns:
        (profile, sections, executive_summary)
    """
    # Resolve audience profile for content adaptation
    audience_profile = resolve_audience_profile(audience)
    logger.info("Audience profile: %s (depth=%s, code=%s, tone=%s)",
                audience_profile.name, audience_profile.technical_depth,
                audience_profile.include_code, audience_profile.tone)

    # Scale budget based on audience
    total_budget = int(total_budget * audience_profile.budget_multiplier)
    # Step 1: Detect project characteristics
    profile = detect_project_profile(files, workspace_data)
    logger.info(
        "Project profile: type=%s, languages=%s, frameworks=%s",
        profile.project_type, profile.languages, profile.frameworks,
    )

    # Step 2: Determine which sections to generate
    recommended = get_recommended_sections(profile, doc_type)
    logger.info("Recommended sections: %s", recommended)

    # Step 3: Allocate character budgets
    budgets = allocate_char_budget(recommended, total_budget, profile)

    # Step 4: Build index and run retrieval
    # Priority: Hybrid Search Engine (enterprise) → Legacy TF-IDF RAG (fallback)
    rag_content: Dict[str, List[ContentBlock]] = {}
    hybrid_sections: Optional[List] = None
    workspace_path = workspace_data.get("workspace_path", ".")

    # ── Try Hybrid Search Engine first (enterprise-grade) ────────────────────
    try:
        from cache.hybrid_search import get_hybrid_engine
        from cache.interactive_retrieval import (
            InteractiveContentBuilder,
            build_retrieval_plan,
        )

        hybrid_engine = get_hybrid_engine(workspace_path)

        # Index workspace if not already indexed.
        # Skip if a background thread is already indexing (would block ~minutes
        # waiting for the SQLite write lock). Content enrichment will fall back
        # to the non-hybrid path and the index will be ready on the next call.
        if not hybrid_engine.is_indexed:
            if hybrid_engine.indexing_in_progress:
                # A background thread (from workspace_tools._scan_workspace_internal)
                # already holds the indexing lock. Calling index_workspace() here
                # would block for minutes waiting for the SQLite write lock to be
                # released. Skip it — is_indexed stays False, the if-block below is
                # skipped, and the caller falls back to the non-hybrid RAG path.
                # The index will be ready (warm hit) on the next tool call.
                logger.info(
                    "Hybrid indexing in progress in background — "
                    "skipping to avoid blocking; will use non-hybrid content for this request."
                )
            else:
                file_dicts = [
                    {"path": f.get("path", ""), "name": f.get("name", ""),
                     "content": f.get("content", ""), "extension": f.get("extension", ""),
                     "size_bytes": f.get("size_bytes", 0)}
                    for f in files if f.get("content")
                ]
                hybrid_engine.index_workspace(file_dicts)

        if hybrid_engine.is_indexed:
            # Build retrieval plan from recommended sections
            section_specs = [
                {"heading": get_section_heading(cat), "category": cat}
                for cat in recommended
            ]
            plan = build_retrieval_plan(
                workspace_path=workspace_path,
                sections=section_specs,
                workspace_data=workspace_data,
                total_budget=total_budget,
            )
            plan.project_profile = profile

            # Execute interactive retrieval loop
            builder = InteractiveContentBuilder(workspace_path)
            hybrid_sections = builder.build_content(plan, workspace_data=workspace_data)

            # Convert to ContentBlocks for compatibility with downstream builders
            for section in hybrid_sections:
                cat = section.category
                blocks = []
                for r in section.source_results:
                    blocks.append(ContentBlock(
                        file_path=r.file_path,
                        file_name=r.file_name,
                        text=r.text,
                        relevance=r.score,
                        category=cat,
                        chunk_index=0,
                    ))
                if blocks:
                    rag_content[cat] = blocks

            stats = hybrid_engine.get_stats()
            logger.info(
                "Hybrid search: %d files, %d chunks, %d symbols indexed. "
                "Retrieved content for %d sections.",
                stats.total_files, stats.total_chunks, stats.total_symbols,
                len([s for s in hybrid_sections if s.content]),
            )

    except Exception as exc:
        logger.warning("Hybrid search engine error: %s", exc)

    # Step 5: Enhance with Code Intel
    code_intel: Dict = {}
    try:
        from cache.code_intel import extract_workspace_intel
        file_dicts = [
            {"path": f.get("path", ""), "name": f.get("name", ""), "content": f.get("content", "")}
            for f in files if f.get("content")
        ]
        code_intel = extract_workspace_intel(file_dicts)
    except Exception as exc:
        logger.debug("Code intel failed (non-fatal): %s", exc)

    # Step 6: Build sections with smart summarization
    project_name = workspace_data.get("project_name", "Unknown Project")
    total_files = workspace_data.get("total_files", 0)
    scanned_files = workspace_data.get("scanned_files", 0)
    source_files = [f for f in files if f.get("extension", "").lower() in
                    {".py", ".js", ".ts", ".tsx", ".jsx", ".cs", ".java", ".go", ".rs", ".cpp", ".c", ".h", ".rb", ".php"}]
    config_files = [f for f in files if f.get("extension", "").lower() in
                    {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml"}]
    doc_files = [f for f in files if f.get("extension", "").lower() in {".md", ".txt", ".rst"}]

    sections: List[EnrichedSection] = []

    for category in recommended:
        budget = budgets.get(category, 1500)
        # Enforce minimum content per section based on audience.
        # Scale the floor by budget_multiplier so audience scaling actually applies.
        scaled_min = int(audience_profile.min_section_chars * audience_profile.budget_multiplier)
        budget = max(budget, scaled_min)
        heading = get_section_heading(category)
        blocks = rag_content.get(category, [])

        # Check if hybrid search produced content for this section
        hybrid_content_for_section = ""
        if hybrid_sections:
            for hs in hybrid_sections:
                if hs.category == category and hs.content:
                    hybrid_content_for_section = hs.content
                    break

        # Strategy: ALWAYS use dedicated builders for structured sections.
        # Hybrid content is used as supplementary detail (appended) OR as
        # fallback for generic sections where no dedicated builder exists.
        # This ensures tables, code examples, and proper prose are always generated.
        builder_content = ""
        if category == "overview":
            builder_content = _build_overview_section(
                profile, project_name, workspace_data, source_files, config_files, doc_files, blocks, budget
            )
        elif category == "architecture":
            builder_content = _build_architecture_section(blocks, code_intel, budget)
        elif category == "api_surface":
            builder_content = _build_api_section(blocks, code_intel, budget)
        elif category == "data_models":
            builder_content = _build_data_models_section(blocks, code_intel, budget)
        elif category == "dependencies":
            builder_content = _build_dependencies_section(blocks, files, budget)
        elif category == "testing":
            builder_content = _build_testing_section(blocks, code_intel, files, budget)
        elif category == "configuration":
            builder_content = _build_configuration_section(blocks, files, budget)

        # Merge: builder provides structure, hybrid adds specificity.
        # Builders are intentionally concise summaries — they rarely fill 80%
        # of budget by design. Append hybrid specifics whenever they exist
        # and add meaningful detail.
        if builder_content and hybrid_content_for_section:
            if len(hybrid_content_for_section) > 200:
                # Append hybrid specifics (file refs, signatures) after builder prose
                content = builder_content + "\n\n### Implementation Details\n\n" + hybrid_content_for_section
            else:
                content = builder_content
        elif builder_content:
            content = builder_content
        elif hybrid_content_for_section:
            content = hybrid_content_for_section
        else:
            # Generic section — write prose summary, not raw dumps
            content = _build_generic_section(category, heading, blocks, budget, extra_context=extra_context)

        if content:
            # Apply audience-aware post-processing
            content = _adapt_content_for_audience(content, category, audience_profile)
            sections.append(EnrichedSection(
                heading=heading,
                content=content,
                category=category,
            ))

    # Step 7: Build executive summary
    exec_summary = _build_executive_summary(profile, project_name, total_files, scanned_files,
                                             source_files, config_files, doc_files, rag_content)
    # Apply audience-aware adaptation so exec summary matches the rest of the doc
    if exec_summary:
        exec_summary = _adapt_content_for_audience(exec_summary, "overview", audience_profile)

    return profile, sections, exec_summary


# ══════════════════════════════════════════════════════════════════════════════
# AUDIENCE-AWARE CONTENT ADAPTATION
# ══════════════════════════════════════════════════════════════════════════════

def _adapt_content_for_audience(content: str, category: str, audience: AudienceProfile) -> str:
    """
    Post-process section content based on audience profile.

    - Strips or limits code blocks for non-technical audiences
    - Removes file path references for executive audiences
    - Caps content length per section
    - Ensures minimum content depth
    """
    if not content:
        return content

    lines = content.split("\n")
    output_lines: List[str] = []
    i = 0
    code_blocks_included = 0

    while i < len(lines):
        line = lines[i]

        # Handle fenced code blocks
        if line.strip().startswith("```"):
            # Collect the entire code block
            code_lines = [line]
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < len(lines):
                code_lines.append(lines[i])  # closing ```
                i += 1

            # Decide whether to include based on audience
            if not audience.include_code:
                # Replace code block with a summary note for non-technical audiences
                if audience.tone == "executive":
                    output_lines.append("*(Technical implementation details available in developer documentation)*")
                    output_lines.append("")
                # For clients/professional — skip silently
                continue

            # Limit code block length
            actual_code = code_lines[1:-1]  # exclude ``` markers
            if len(actual_code) > audience.code_max_lines and audience.code_max_lines > 0:
                trimmed = actual_code[:audience.code_max_lines]
                trimmed.append(f"    # ... ({len(actual_code) - audience.code_max_lines} more lines)")
                code_lines = [code_lines[0]] + trimmed + [code_lines[-1]]

            # Limit total code blocks per section
            code_blocks_included += 1
            if code_blocks_included <= 3:  # max 3 code blocks per section
                output_lines.extend(code_lines)
            else:
                output_lines.append("*(Additional code examples omitted for brevity)*")
                output_lines.append("")
            continue

        # Handle file path references for non-technical audiences
        if not audience.include_file_refs:
            # Remove standalone file path references like "(`path/to/file.py`)"
            line = re.sub(r'\s*\(`[^`]+\.(py|js|ts|cs|go|rs|java|rb|php|cpp|c|h)`\)', '', line)
            # Remove "in file.py" references
            line = re.sub(r'\s+in\s+`[^`]+\.(py|js|ts|cs|go|rs|java|rb|php|cpp|c|h)`', '', line)

        # Handle function signatures for non-technical audiences
        if not audience.include_signatures:
            # Simplify "`function_name(param1, param2)` — description" to just the description
            sig_match = re.match(r'^-\s*`[^`]+\([^)]*\)`\s*[—–-]\s*(.+)$', line)
            if sig_match:
                line = f"- {sig_match.group(1)}"

        output_lines.append(line)
        i += 1

    result = "\n".join(output_lines)

    # Enforce maximum length
    if len(result) > audience.max_section_chars:
        # Truncate at a paragraph boundary
        truncated = result[:audience.max_section_chars]
        last_para = truncated.rfind("\n\n")
        if last_para > audience.max_section_chars * 0.6:
            result = truncated[:last_para]
        else:
            last_nl = truncated.rfind("\n")
            if last_nl > audience.max_section_chars * 0.8:
                result = truncated[:last_nl]
            else:
                result = truncated

    return result.strip()


def _build_overview_section(
    profile: ProjectProfile,
    project_name: str,
    workspace_data: dict,
    source_files: list,
    config_files: list,
    doc_files: list,
    blocks: List[ContentBlock],
    budget: int,
) -> str:
    """Build a professional project overview with proper prose."""
    lines: List[str] = []

    # Opening paragraph — natural language description
    type_desc = {
        "web_app": "a web application",
        "api_server": "an API server",
        "library": "a reusable software library",
        "cli": "a command-line application",
        "data_pipeline": "a data processing pipeline",
        "mcp_server": "a Model Context Protocol (MCP) server",
        "ml_ai": "a machine learning application",
        "general": "a software project",
    }
    ptype = type_desc.get(profile.project_type, "a software project")

    lang_text = ""
    if profile.languages:
        lang_text = f" built with {' and '.join(profile.languages[:3])}"
    fw_text = ""
    if profile.frameworks:
        fw_text = f", leveraging the {', '.join(profile.frameworks[:4])} framework{'s' if len(profile.frameworks) > 1 else ''}"

    lines.append(
        f"{project_name} is {ptype}{lang_text}{fw_text}. "
        f"The codebase comprises {workspace_data.get('total_files', 0)} files including "
        f"{len(source_files)} source modules, {len(config_files)} configuration files, "
        f"and {len(doc_files)} documentation files."
    )

    # Purpose paragraph — from README (cleaned of HTML/BOM)
    if profile.primary_purpose:
        purpose_clean = re.sub(r"<[^>]+>", "", profile.primary_purpose).strip()
        purpose_clean = re.sub(r"[\ufeff\u200b]", "", purpose_clean)
        purpose_clean = re.sub(r"\s+", " ", purpose_clean).strip()
        # Only include if it's a real descriptive sentence
        if len(purpose_clean) > 40 and ". " in purpose_clean:
            first_end = purpose_clean.find(". ")
            if first_end > 0:
                purpose_clean = purpose_clean[:first_end + 1]
            lines.append("")
            lines.append(purpose_clean)

    # Key capabilities paragraph
    traits: List[str] = []
    if profile.has_tests:
        traits.append("an automated test suite for quality assurance")
    if profile.has_ci_cd:
        traits.append("CI/CD pipeline integration for continuous delivery")
    if profile.has_docker:
        traits.append("Docker containerization for consistent deployments")
    if profile.has_api:
        traits.append("a comprehensive API layer for external integration")
    if profile.has_database:
        traits.append("a structured database layer for data persistence")
    if traits:
        lines.append("")
        lines.append("The project incorporates " + ", ".join(traits) + ".")

    # Project structure summary
    if profile.entry_points:
        lines.append("")
        ep_text = ", ".join(f"`{ep}`" for ep in profile.entry_points[:4])
        lines.append(f"Primary entry points: {ep_text}.")

    return "\n".join(lines)


def _build_architecture_section(
    blocks: List[ContentBlock],
    code_intel: Dict,
    budget: int,
) -> str:
    """Build architecture section with proper prose, organized by layers/modules."""
    parts: List[str] = []

    if not code_intel:
        if blocks:
            return summarize_blocks(blocks, max_chars=budget, style="narrative")
        return "The system architecture follows a modular design with separation of concerns across multiple packages."

    # Group files into logical layers/modules by directory
    layers: Dict[str, Dict[str, list]] = {}  # layer → {file → structures}
    for path, structure in code_intel.items():
        # Determine layer from path
        path_parts = Path(path).parts
        if len(path_parts) > 1:
            layer = path_parts[0]
        else:
            layer = "root"
        layers.setdefault(layer, {})[structure.file_name] = structure

    # Layer descriptions (for known patterns)
    layer_descriptions = {
        "core": "Core Infrastructure",
        "cache": "Caching and Intelligence",
        "renderers": "Document Rendering",
        "tools": "MCP Tool Handlers",
        "models": "Data Models",
        "templates": "Document Templates",
        "agents": "AI Agent Orchestration",
        "tests": "Test Suite",
        "root": "Application Entry Points",
    }

    # Opening paragraph
    total_classes = sum(len(s.classes) for s in code_intel.values())
    total_functions = sum(len(s.functions) for s in code_intel.values())
    parts.append(
        f"The system is organized into {len(layers)} logical modules containing "
        f"{total_classes} classes and {total_functions} functions. "
        f"Each module encapsulates a specific area of responsibility."
    )

    # Add architecture summary table
    parts.append("")
    parts.append("| Module | Purpose | Files | Classes | Functions |")
    parts.append("|--------|---------|-------|---------|-----------|")
    for layer_key in sorted(layers.keys(), key=lambda k: list(layer_descriptions.keys()).index(k) if k in layer_descriptions else 99):
        layer_files = layers[layer_key]
        layer_name = layer_descriptions.get(layer_key, layer_key.replace("_", " ").title())
        lc = sum(len(s.classes) for s in layer_files.values())
        lf = sum(len(s.functions) for s in layer_files.values())
        parts.append(f"| {layer_name} | {layer_key}/ | {len(layer_files)} | {lc} | {lf} |")

    chars_used = sum(len(p) for p in parts)

    # Describe each layer with a summary paragraph
    for layer_key in sorted(layers.keys(), key=lambda k: list(layer_descriptions.keys()).index(k) if k in layer_descriptions else 99):
        if chars_used >= budget * 0.9:
            break

        layer_files = layers[layer_key]
        layer_name = layer_descriptions.get(layer_key, layer_key.replace("_", " ").title())

        # Count components in this layer
        layer_classes = []
        layer_fns = []
        for structure in layer_files.values():
            layer_classes.extend(structure.classes)
            layer_fns.extend(structure.functions)

        # Build layer description
        layer_parts: List[str] = []
        layer_parts.append(f"### {layer_name}")

        # One-sentence description of the layer
        if layer_key == "core":
            layer_parts.append("Provides foundational infrastructure including threading, resilience, health monitoring, and worker pool management.")
        elif layer_key == "cache":
            layer_parts.append("Implements intelligent caching, RAG-based retrieval, AST parsing, semantic chunking, and content quality evaluation.")
        elif layer_key == "renderers":
            layer_parts.append("Handles document generation across Word, PowerPoint, and Excel formats with professional styling and formatting.")
        elif layer_key == "tools":
            layer_parts.append("Exposes MCP tool handlers that orchestrate scanning, preview, creation, and approval workflows.")
        elif layer_key == "models":
            layer_parts.append("Defines Pydantic data models for document specifications, presentation structures, and spreadsheet schemas.")
        elif layer_key == "agents":
            layer_parts.append("Coordinates AI-driven content generation through builder, context, and reviewer agents.")
        else:
            file_count = len(layer_files)
            layer_parts.append(f"Contains {file_count} module{'s' if file_count != 1 else ''} providing {layer_key.replace('_', ' ')} functionality.")

        # Key classes in this layer (top 4, with docstring if available)
        notable_classes = [c for c in layer_classes if c.name and not c.name.startswith("_")][:4]
        if notable_classes:
            layer_parts.append("")
            layer_parts.append("Key components:")
            for cls in notable_classes:
                if not cls.name.strip():
                    continue
                desc = _first_sentence(cls.docstring, 80) if cls.docstring else f"Implements {cls.name.replace('_', ' ').lower()} logic"
                layer_parts.append(f"- **{cls.name}** — {desc}")

            # Add a code snippet showing class structure (first class with methods)
            if chars_used < budget * 0.7:
                example_cls = notable_classes[0]
                if example_cls.name and example_cls.name.strip():
                    public_methods = [m for m in (example_cls.methods or []) if not m.name.startswith("_")][:4]
                    if public_methods:
                        layer_parts.append("")
                        layer_parts.append(f"```python")
                        bases_text = f"({', '.join(example_cls.bases[:2])})" if example_cls.bases else ""
                        layer_parts.append(f"class {example_cls.name}{bases_text}:")
                        for m in public_methods:
                            params = ", ".join(p.name for p in (m.params or [])[:3]) if hasattr(m, 'params') and m.params else "self"
                            ret = f" -> {m.return_type}" if hasattr(m, 'return_type') and m.return_type else ""
                            layer_parts.append(f"    def {m.name}({params}){ret}: ...")
                        layer_parts.append("```")

        section_text = "\n".join(layer_parts)
        if chars_used + len(section_text) < budget:
            parts.append("")
            parts.append(section_text)
            chars_used += len(section_text) + 2

    return "\n".join(parts)


def _build_api_section(
    blocks: List[ContentBlock],
    code_intel: Dict,
    budget: int,
) -> str:
    """Build API section organized by module with clear descriptions."""
    parts: List[str] = []
    chars_used = 0

    if not code_intel:
        if blocks:
            return summarize_blocks(blocks, max_chars=budget, style="narrative")
        return "API surface documentation is not available for this workspace."

    # Collect public API by module (skip internal/private)
    api_by_module: Dict[str, Dict[str, list]] = {}
    for path, structure in code_intel.items():
        module_name = structure.file_name.replace(".py", "").replace("_", " ").title()

        public_fns = [fn for fn in structure.functions if not fn.name.startswith("_")]
        public_cls = [cls for cls in structure.classes if not cls.name.startswith("_")]

        if public_fns or public_cls:
            api_by_module[module_name] = {
                "functions": public_fns,
                "classes": public_cls,
                "path": path,
            }

    # Opening paragraph
    total_public_fns = sum(len(m["functions"]) for m in api_by_module.values())
    total_public_cls = sum(len(m["classes"]) for m in api_by_module.values())
    intro = (
        f"The project exposes {total_public_fns} public functions and "
        f"{total_public_cls} public classes across {len(api_by_module)} modules. "
        f"Below is a summary of the key interfaces organized by module."
    )
    parts.append(intro)
    chars_used += len(intro)

    # Sort modules: prioritize tools and models
    priority_order = ["tools", "models", "renderers", "core", "cache", "agents"]
    def module_sort_key(name: str) -> int:
        name_lower = name.lower()
        for i, prefix in enumerate(priority_order):
            if prefix in name_lower:
                return i
        return 99

    sorted_modules = sorted(api_by_module.keys(), key=module_sort_key)

    for module_name in sorted_modules[:10]:
        if chars_used >= budget * 0.9:
            break

        module_data = api_by_module[module_name]
        section_lines: List[str] = [f"### {module_name}"]

        # Classes with brief descriptions
        for cls in module_data["classes"][:3]:
            if not cls.name:
                continue
            desc = _first_sentence(cls.docstring, 100) if cls.docstring else f"Provides {cls.name.replace('_', ' ').lower()} functionality"
            public_methods = [m for m in cls.methods if not m.name.startswith("_")]
            method_count = len(public_methods)
            section_lines.append(f"- **{cls.name}**: {desc} ({method_count} public methods)")

        # Functions with brief descriptions (top 5)
        notable_fns = [f for f in module_data["functions"][:5] if f.name and f.name.strip()]
        if notable_fns:
            for fn in notable_fns:
                desc = _first_sentence(fn.docstring) if fn.docstring else f"Handles {fn.name.replace('_', ' ')}"
                ret_text = f" Returns `{fn.return_type}`." if fn.return_type and fn.return_type.strip() else ""
                section_lines.append(f"- `{fn.name}()` — {desc}{ret_text}")

        # Add a code example showing key function signatures (for dev audiences)
        if notable_fns and chars_used < budget * 0.7:
            sig_lines = []
            for fn in notable_fns[:3]:
                params = ", ".join(p.name for p in (fn.params or [])[:4]) if hasattr(fn, 'params') and fn.params else ""
                ret = f" -> {fn.return_type}" if fn.return_type and fn.return_type.strip() else ""
                sig_lines.append(f"def {fn.name}({params}){ret}: ...")
            if sig_lines:
                section_lines.append("")
                section_lines.append("```python")
                section_lines.extend(sig_lines)
                section_lines.append("```")

        section_text = "\n".join(section_lines)
        if chars_used + len(section_text) < budget:
            parts.append("")
            parts.append(section_text)
            chars_used += len(section_text) + 2

    return "\n".join(parts)


def _build_data_models_section(
    blocks: List[ContentBlock],
    code_intel: Dict,
    budget: int,
) -> str:
    """Build data models section with proper descriptions of each model."""
    parts: List[str] = []
    chars_used = 0

    if not code_intel:
        if blocks:
            return summarize_blocks(blocks, max_chars=budget, style="narrative")
        return "No data models were detected in this workspace."

    model_keywords = {"BaseModel", "Model", "Schema", "Spec", "Config", "Settings", "Data"}
    models_found: List[tuple] = []  # (module_name, cls)

    for path, structure in code_intel.items():
        for cls in structure.classes:
            is_model = any(
                base in model_keywords or "Model" in base or "Base" in base
                for base in cls.bases
            )
            if not is_model and not cls.name.endswith(("Spec", "Schema", "Model", "Config", "Data")):
                continue
            models_found.append((structure.file_name, cls))

    if not models_found:
        return "No structured data models (Pydantic, dataclass) were detected in this workspace."

    # Opening paragraph
    module_names = set(m[0] for m in models_found)
    intro = (
        f"The project defines {len(models_found)} data models across "
        f"{len(module_names)} module{'s' if len(module_names) != 1 else ''}. "
        f"These models use Pydantic BaseModel for runtime validation and serialization."
    )
    parts.append(intro)
    chars_used += len(intro)

    # Group by module
    by_module: Dict[str, list] = {}
    for fname, cls in models_found:
        by_module.setdefault(fname.replace(".py", "").replace("_", " ").title(), []).append(cls)

    for module_name, classes in by_module.items():
        if chars_used >= budget * 0.9:
            break

        section_lines: List[str] = [f"### {module_name}"]

        for cls in classes[:5]:
            if not cls.name:
                continue
            desc = _first_sentence(cls.docstring, 120) if cls.docstring else f"Defines the {cls.name.replace('_', ' ')} structure"
            # Filter out empty bases and common framework bases that get flagged
            real_bases = [b for b in cls.bases if b and b.strip()]
            base_text = f" (extends {', '.join(real_bases)})" if real_bases else ""
            section_lines.append(f"- **{cls.name}**{base_text}: {desc}")

        section_text = "\n".join(section_lines)
        if chars_used + len(section_text) < budget:
            parts.append("")
            parts.append(section_text)
            chars_used += len(section_text) + 2

    return "\n".join(parts)


def _build_dependencies_section(
    blocks: List[ContentBlock],
    files: List[dict],
    budget: int,
) -> str:
    """Build dependencies section with categorized dependency table."""
    parts: List[str] = []
    all_deps: List[str] = []

    # Parse requirements files
    for f in files:
        name = f.get("name", "").lower()
        content = f.get("content", "") or ""
        if not content:
            continue

        if name == "requirements.txt":
            for line in content.split("\n"):
                line = line.strip()
                if line and not line.startswith("#"):
                    all_deps.append(line)

    if not all_deps:
        return "No dependency manifest (requirements.txt, package.json) was found in this workspace."

    # Opening paragraph
    parts.append(
        f"The project declares **{len(all_deps)}** external dependencies. "
        f"Key libraries are categorized by purpose below."
    )

    # Categorize dependencies
    categories: Dict[str, List[str]] = {
        "Document Generation": [],
        "Web Framework": [],
        "Data Validation": [],
        "Testing": [],
        "Utilities": [],
    }

    category_keywords = {
        "Document Generation": ["docx", "pptx", "xlsxwriter", "openpyxl", "python-docx", "python-pptx", "docxtpl", "pywin32", "comtypes"],
        "Web Framework": ["fastapi", "uvicorn", "starlette", "flask", "fastmcp", "mcp", "httpx", "aiohttp"],
        "Data Validation": ["pydantic", "marshmallow", "attrs", "dataclasses"],
        "Testing": ["pytest", "coverage", "hypothesis", "mock", "faker"],
    }

    for dep in all_deps:
        dep_name = dep.split("==")[0].split(">=")[0].split("[")[0].strip().lower()
        categorized = False
        for cat, keywords in category_keywords.items():
            if any(kw in dep_name for kw in keywords):
                categories[cat].append(dep)
                categorized = True
                break
        if not categorized:
            categories["Utilities"].append(dep)

    # ONE consolidated table (category → key packages) instead of a separate
    # table per category. Five small tables on one page reads as clutter; a
    # single grouped table is far more scannable. Versions are omitted here
    # (they live in pyproject.toml) since an overview cares about *what*, not
    # exact pins.
    def _pkg_name(d: str) -> str:
        return d.split("==")[0].split(">=")[0].split("<=")[0].split("[")[0].strip()

    parts.append("")
    parts.append("| Category | Key Packages |")
    parts.append("|----------|--------------|")
    for cat_name, cat_deps in categories.items():
        if not cat_deps:
            continue
        names = ", ".join(_pkg_name(d) for d in cat_deps[:8])
        if len(cat_deps) > 8:
            names += f", +{len(cat_deps) - 8} more"
        parts.append(f"| {cat_name} | {names} |")

    return "\n".join(parts)


def _build_testing_section(
    blocks: List[ContentBlock],
    code_intel: Dict,
    files: List[dict],
    budget: int,
) -> str:
    """Build a testing section describing test coverage and methodology."""
    parts: List[str] = []

    # Count test files and test functions
    test_files = [f for f in files if f.get("name", "").lower().startswith("test_")
                  or f.get("name", "").lower().endswith("_test.py")
                  or "test" in f.get("path", "").lower().split("/")]
    test_functions = 0
    test_classes = 0
    test_module_descriptions: Dict[str, str] = {}

    if code_intel:
        for path, structure in code_intel.items():
            if "test" in path.lower():
                fns = [fn for fn in structure.functions if fn.name.startswith("test_")]
                test_functions += len(fns)
                test_classes += len([cls for cls in structure.classes if cls.name.startswith("Test")])

                # Extract what each test file tests
                for cls in structure.classes:
                    if cls.name.startswith("Test") and cls.docstring:
                        clean_name = structure.file_name.replace("test_", "").replace(".py", "").replace("_", " ").title()
                        test_module_descriptions[clean_name] = _first_sentence(cls.docstring, 100)

    # Opening paragraph
    if test_files:
        parts.append(
            f"The project maintains a comprehensive test suite with {len(test_files)} test files "
            f"containing {test_functions} test functions"
            f"{f' and {test_classes} test classes' if test_classes else ''}. "
            f"Tests are organized using the pytest framework with fixtures for dependency injection "
            f"and isolated test environments."
        )
    else:
        parts.append("The project does not have a dedicated test suite at this time.")
        return "\n".join(parts)

    # Testing methodology
    parts.append("")
    parts.append("### Testing Methodology")
    parts.append(
        "The test suite employs a combination of unit testing, integration testing, and mock-based "
        "validation. Each module is tested in isolation using pytest fixtures, ensuring that "
        "changes to one component do not silently break others."
    )

    # Describe test coverage areas
    categories: Dict[str, List[str]] = {}
    for f in test_files:
        name = f.get("name", "")
        clean_name = name.replace("test_", "").replace(".py", "").replace("_", " ").title()
        if "model" in name.lower():
            categories.setdefault("Model Validation", []).append(clean_name)
        elif "render" in name.lower():
            categories.setdefault("Renderer Output", []).append(clean_name)
        elif "pipeline" in name.lower() or "integration" in name.lower():
            categories.setdefault("Pipeline Integration", []).append(clean_name)
        elif "quality" in name.lower() or "gate" in name.lower():
            categories.setdefault("Quality Assurance", []).append(clean_name)
        else:
            categories.setdefault("Component Tests", []).append(clean_name)

    if categories:
        parts.append("")
        parts.append("### Coverage Areas")
        parts.append("")
        parts.append("| Category | Test Modules | Count |")
        parts.append("|----------|-------------|-------|")
        for cat_name, items in categories.items():
            items_text = ", ".join(items[:4])
            parts.append(f"| {cat_name} | {items_text} | {len(items)} |")

    # Test descriptions from docstrings
    if test_module_descriptions:
        parts.append("")
        parts.append("### Key Test Modules")
        for module_name, desc in list(test_module_descriptions.items())[:5]:
            parts.append(f"- **{module_name}**: {desc}")

    # Quality practices
    parts.append("")
    parts.append("### Quality Practices")
    parts.append(
        "The testing infrastructure supports automated validation across the full document "
        "generation pipeline. Tests verify correct rendering output, model validation, "
        "sandbox security boundaries, and content quality scoring."
    )

    return "\n".join(parts)


def _build_configuration_section(
    blocks: List[ContentBlock],
    files: List[dict],
    budget: int,
) -> str:
    """Build configuration section describing settings and environment."""
    parts: List[str] = []

    config_files = [f for f in files if f.get("name", "").lower() in
                    ("config.py", "settings.py", ".env", ".env.example", "pyproject.toml",
                     "setup.cfg", "pytest.ini", "tox.ini")]

    if not config_files:
        return "Configuration is managed through standard Python module conventions."

    parts.append(
        f"The project uses **{len(config_files)}** configuration files to manage "
        f"application behavior, environment settings, and build parameters."
    )

    # Describe each config file as a table
    config_descriptions = {
        "config.py": "Application settings including output directories, timeout values, and feature flags",
        "settings.py": "Runtime configuration for the application environment",
        "pyproject.toml": "Project metadata, build system configuration, and tool settings",
        "pytest.ini": "Test runner configuration and pytest options",
        ".env": "Environment-specific variables (not committed to version control)",
        ".env.example": "Template for required environment variables",
        "setup.cfg": "Package distribution and tool configuration",
        "tox.ini": "Multi-environment test automation settings",
    }

    parts.append("")
    parts.append("| File | Purpose |")
    parts.append("|------|---------|")
    for f in config_files:
        name = f.get("name", "")
        desc = config_descriptions.get(name.lower(), f"Configuration for {name}")
        parts.append(f"| {name} | {desc} |")

    # Extract key settings from config.py if available
    for f in config_files:
        if f.get("name", "").lower() == "config.py":
            content = f.get("content", "") or ""
            if content:
                # Parse simple assignments
                settings = []
                for line in content.split("\n"):
                    line = line.strip()
                    if "=" in line and not line.startswith("#") and not line.startswith("import"):
                        if not line.startswith("def ") and not line.startswith("class "):
                            # Extract setting name and value
                            parts_split = line.split("=", 1)
                            if len(parts_split) == 2:
                                setting_name = parts_split[0].strip()
                                setting_val = parts_split[1].strip()
                                if setting_name.isupper() or setting_name[0].isupper():
                                    settings.append((setting_name, setting_val))

                if settings:
                    # Bulleted list rather than a 2-column table — these parsed
                    # name=value pairs are minor detail and don't warrant a table.
                    parts.append("")
                    parts.append("### Key Application Settings")
                    for name, val in settings[:8]:
                        val_display = val[:60] + "..." if len(val) > 60 else val
                        parts.append(f"- `{name}` = `{val_display}`")
            break

    return "\n".join(parts)


def _build_generic_section(
    category: str,
    heading: str,
    blocks: List[ContentBlock],
    budget: int,
    extra_context: str = "",
) -> str:
    """Build a generic section with proper prose (not raw code dumps)."""
    if not blocks:
        # If we have a reflexion hint, use it to craft a meaningful fallback
        if extra_context:
            return (
                f"This section covers {heading.lower()}. "
                f"Improvement guidance: {extra_context[:300]}"
            )
        return f"This section covers {heading.lower()}. No specific content was detected in the automated analysis."

    # RECOMP: compress blocks to only keep sentences relevant to this section's heading
    try:
        from cache.context_compression import recomp_extract as _recomp
        _chunks = [{"text": b.text} for b in blocks]
        _query = (extra_context + " " + heading + " " + category).strip()
        _compressed = _recomp(_chunks, _query, char_budget=budget)
        if _compressed and len(_compressed) > 80:
            # Build prose from the compressed, query-relevant sentences
            _prefix = (
                f"[Guidance: {extra_context[:200]}]\n\n"
                if extra_context else ""
            )
            return _prefix + _compressed[:budget]
    except Exception as _rc_exc:
        logger.debug("RECOMP skipped for '%s': %s", heading, _rc_exc)

    # Extract meaningful descriptions from blocks (skip raw code)
    descriptions: List[str] = []
    for block in blocks[:6]:
        text = block.text.strip()
        # Skip blocks that are pure code
        if _looks_like_code(text):
            continue
        # Extract the most meaningful sentence/description
        key_line = _extract_key_sentence(text)
        if key_line and len(key_line) > 20:
            descriptions.append(key_line)

    if not descriptions:
        return f"The {heading.lower()} capabilities are implemented across multiple modules in this project."

    # Build prose from descriptions
    parts: List[str] = []
    parts.append(f"The project implements the following {category.replace('_', ' ')} capabilities:")
    parts.append("")
    for desc in descriptions[:5]:
        # Clean up the description
        clean = re.sub(r"<[^>]+>", "", desc).strip()
        clean = re.sub(r"\s+", " ", clean)
        if clean:
            parts.append(f"- {clean}")

    return "\n".join(parts)


def _build_executive_summary(
    profile: ProjectProfile,
    project_name: str,
    total_files: int,
    scanned_files: int,
    source_files: list,
    config_files: list,
    doc_files: list,
    rag_content: Dict[str, List[ContentBlock]],
) -> str:
    """Build a rich, project-specific executive summary."""
    parts = []

    # Opening sentence with project type context
    type_desc = {
        "web_app": "web application",
        "api_server": "API server",
        "library": "software library",
        "cli": "command-line tool",
        "data_pipeline": "data pipeline",
        "mcp_server": "MCP (Model Context Protocol) server",
        "ml_ai": "machine learning / AI application",
        "general": "software project",
    }
    ptype = type_desc.get(profile.project_type, "software project")

    parts.append(
        f"**{project_name}** is a {ptype} comprising **{total_files}** files, "
        f"of which **{scanned_files}** were analyzed in this report."
    )

    # Technology summary
    tech_parts = []
    if profile.languages:
        tech_parts.append(f"primarily written in {' and '.join(profile.languages[:3])}")
    if profile.frameworks:
        tech_parts.append(f"built with {', '.join(profile.frameworks[:3])}")
    if tech_parts:
        parts.append("The project is " + ", ".join(tech_parts) + ".")

    # Composition
    parts.append(
        f"It contains **{len(source_files)}** source files, "
        f"**{len(config_files)}** configuration files, and "
        f"**{len(doc_files)}** documentation files."
    )

    # Key characteristics
    traits = []
    if profile.has_tests:
        traits.append("an automated test suite")
    if profile.has_ci_cd:
        traits.append("CI/CD pipeline configuration")
    if profile.has_docker:
        traits.append("Docker containerization")
    if profile.has_api:
        traits.append("API endpoints")
    if profile.has_database:
        traits.append("a database layer")
    if traits:
        parts.append("Key features include " + ", ".join(traits) + ".")

    # Purpose from README (cleaned of HTML/markdown/BOM artifacts)
    if profile.primary_purpose:
        purpose_clean = re.sub(r"<[^>]+>", "", profile.primary_purpose).strip()
        purpose_clean = re.sub(r"[\ufeff\u200b]", "", purpose_clean)  # strip BOM/zero-width
        purpose_clean = re.sub(r"\s+", " ", purpose_clean).strip()
        # Only use if it looks like a real sentence (has a verb-like structure)
        if len(purpose_clean) > 40 and ". " in purpose_clean:
            # Take just the first sentence
            first_sent_end = purpose_clean.find(". ")
            if first_sent_end > 0:
                purpose_clean = purpose_clean[:first_sent_end + 1]
            if not purpose_clean.startswith(("<", "\ufeff")):
                parts.append(purpose_clean)

    return "\n\n".join(parts)
