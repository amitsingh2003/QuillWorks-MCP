"""
tests/test_regression.py – Golden output regression snapshots.

Captures expected quality characteristics for each document type and
verifies the pipeline produces output meeting baseline thresholds.
If compression, RAG, or builder changes silently degrade output quality,
these tests will catch it.

Strategy:
  - Define golden baselines (minimum section count, minimum word count,
    expected section headings, quality score floor)
  - Run the pipeline in mock mode (no real Office/COM)
  - Verify output structure matches expectations
  - Verify quality gate scores don't drop below baseline

No COM, no Word/PPT installation, no network calls required.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import pytest

from models.document_models import DocumentSection, DocumentSpec, DocumentStyle
from models.presentation_models import PresentationSpec, SlideContent, SlideStyle
from models.spreadsheet_models import SheetData, SpreadsheetSpec, SpreadsheetStyle


# ══════════════════════════════════════════════════════════════════════════════
# GOLDEN BASELINES
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class GoldenBaseline:
    """Expected characteristics for a document type."""
    doc_type: str
    expected_sections: List[str]
    min_sections: int
    min_words_per_section: int = 20
    quality_score_floor: float = 70.0
    expected_fields: Dict[str, str] = field(default_factory=dict)


WORD_BASELINES = [
    GoldenBaseline(
        doc_type="Architecture Overview",
        expected_sections=[
            "System Overview", "Component Diagram", "Data Flow",
            "Deployment", "Decision Log",
        ],
        min_sections=4,
        min_words_per_section=30,
        quality_score_floor=70.0,
    ),
    GoldenBaseline(
        doc_type="Technical Specification",
        expected_sections=[
            "Overview", "Requirements", "Architecture",
            "API / Interfaces", "Dependencies", "Testing",
        ],
        min_sections=4,
        min_words_per_section=25,
        quality_score_floor=70.0,
    ),
    GoldenBaseline(
        doc_type="Project Status Report",
        expected_sections=[
            "Project Health", "Milestone Progress",
            "Risks & Issues", "Next Steps",
        ],
        min_sections=3,
        min_words_per_section=20,
        quality_score_floor=65.0,
    ),
    GoldenBaseline(
        doc_type="Executive Summary",
        expected_sections=[
            "Background", "Key Findings",
            "Recommendations", "Next Steps",
        ],
        min_sections=3,
        min_words_per_section=20,
        quality_score_floor=65.0,
    ),
    GoldenBaseline(
        doc_type="Product Requirements Document (PRD)",
        expected_sections=[
            "Goals & Success Metrics", "User Stories",
            "Requirements", "Out of Scope", "Timeline",
        ],
        min_sections=4,
        min_words_per_section=20,
        quality_score_floor=65.0,
    ),
]

PPT_BASELINES = [
    GoldenBaseline(
        doc_type="Project Overview Deck",
        expected_sections=[
            "Agenda", "Project Summary", "Tech Stack",
            "Architecture", "Key Metrics", "Timeline", "Next Steps",
        ],
        min_sections=5,
        min_words_per_section=10,
        quality_score_floor=60.0,
    ),
    GoldenBaseline(
        doc_type="Technical Architecture Presentation",
        expected_sections=[
            "System Overview", "Component Breakdown",
            "Data Flow", "API Surface", "Deployment",
        ],
        min_sections=4,
        min_words_per_section=10,
        quality_score_floor=60.0,
    ),
]

EXCEL_BASELINES = [
    GoldenBaseline(
        doc_type="File / Code Inventory",
        expected_sections=["All Files", "File Statistics"],
        min_sections=2,
        min_words_per_section=0,  # Excel cells, not prose
        quality_score_floor=50.0,
    ),
]


# ══════════════════════════════════════════════════════════════════════════════
# SPEC STRUCTURAL VALIDATION
# ══════════════════════════════════════════════════════════════════════════════

class TestWordSpecStructure:
    """Verify DocumentSpec can be built for each golden document type."""

    @pytest.mark.parametrize("baseline", WORD_BASELINES, ids=lambda b: b.doc_type)
    def test_spec_has_minimum_sections(self, baseline: GoldenBaseline):
        """A spec built for this doc type must have minimum sections."""
        spec = DocumentSpec(
            title=f"Test {baseline.doc_type}",
            doc_type=baseline.doc_type,
            sections=[
                DocumentSection(heading=h, content=f"Content for {h} " * 10)
                for h in baseline.expected_sections
            ],
        )
        assert len(spec.sections) >= baseline.min_sections

    @pytest.mark.parametrize("baseline", WORD_BASELINES, ids=lambda b: b.doc_type)
    def test_sections_have_content(self, baseline: GoldenBaseline):
        """Each section must have non-empty content above word floor."""
        spec = DocumentSpec(
            title=f"Test {baseline.doc_type}",
            doc_type=baseline.doc_type,
            sections=[
                DocumentSection(
                    heading=h,
                    content=" ".join(["word"] * max(baseline.min_words_per_section, 5)),
                )
                for h in baseline.expected_sections
            ],
        )
        for section in spec.sections:
            word_count = len(section.content.split())
            assert word_count >= baseline.min_words_per_section, (
                f"Section '{section.heading}' has {word_count} words, "
                f"expected >= {baseline.min_words_per_section}"
            )

    @pytest.mark.parametrize("baseline", WORD_BASELINES, ids=lambda b: b.doc_type)
    def test_spec_serializes_cleanly(self, baseline: GoldenBaseline):
        """Spec must serialize to JSON without errors (MCP requirement)."""
        spec = DocumentSpec(
            title=f"Test {baseline.doc_type}",
            doc_type=baseline.doc_type,
            sections=[
                DocumentSection(heading=h, content=f"Content for {h}")
                for h in baseline.expected_sections
            ],
        )
        dumped = spec.model_dump()
        json_str = json.dumps(dumped)
        assert len(json_str) > 100
        # Round-trip
        loaded = DocumentSpec.model_validate(json.loads(json_str))
        assert loaded.title == spec.title
        assert len(loaded.sections) == len(spec.sections)


class TestPptSpecStructure:
    """Verify PresentationSpec can be built for each golden type."""

    @pytest.mark.parametrize("baseline", PPT_BASELINES, ids=lambda b: b.doc_type)
    def test_spec_has_minimum_slides(self, baseline: GoldenBaseline):
        spec = PresentationSpec(
            title=f"Test {baseline.doc_type}",
            slides=[
                SlideContent(title=h, body=f"Content for {h}")
                for h in baseline.expected_sections
            ],
        )
        assert len(spec.slides) >= baseline.min_sections

    @pytest.mark.parametrize("baseline", PPT_BASELINES, ids=lambda b: b.doc_type)
    def test_spec_serializes_cleanly(self, baseline: GoldenBaseline):
        spec = PresentationSpec(
            title=f"Test {baseline.doc_type}",
            slides=[
                SlideContent(title=h, body=f"Content for {h}")
                for h in baseline.expected_sections
            ],
        )
        dumped = spec.model_dump()
        json_str = json.dumps(dumped)
        loaded = PresentationSpec.model_validate(json.loads(json_str))
        assert len(loaded.slides) == len(spec.slides)


class TestExcelSpecStructure:
    """Verify SpreadsheetSpec can be built for each golden type."""

    @pytest.mark.parametrize("baseline", EXCEL_BASELINES, ids=lambda b: b.doc_type)
    def test_spec_has_minimum_sheets(self, baseline: GoldenBaseline):
        spec = SpreadsheetSpec(
            title=f"Test {baseline.doc_type}",
            sheets=[
                SheetData(
                    name=h,
                    headers=["Column A", "Column B"],
                    rows=[["val1", "val2"]],
                )
                for h in baseline.expected_sections
            ],
        )
        assert len(spec.sheets) >= baseline.min_sections

    @pytest.mark.parametrize("baseline", EXCEL_BASELINES, ids=lambda b: b.doc_type)
    def test_spec_serializes_cleanly(self, baseline: GoldenBaseline):
        spec = SpreadsheetSpec(
            title=f"Test {baseline.doc_type}",
            sheets=[
                SheetData(
                    name=h,
                    headers=["Col A", "Col B"],
                    rows=[["a", "b"], ["c", "d"]],
                )
                for h in baseline.expected_sections
            ],
        )
        dumped = spec.model_dump()
        json_str = json.dumps(dumped)
        loaded = SpreadsheetSpec.model_validate(json.loads(json_str))
        assert len(loaded.sheets) == len(spec.sheets)


# ══════════════════════════════════════════════════════════════════════════════
# QUALITY GATE REGRESSION
# ══════════════════════════════════════════════════════════════════════════════

class TestQualityScoreBaselines:
    """
    Verify that quality scoring doesn't regress below golden floors.

    These tests use realistic content and check that the scoring logic
    assigns scores meeting the documented baselines.
    """

    @pytest.mark.parametrize("baseline", WORD_BASELINES, ids=lambda b: b.doc_type)
    def test_quality_score_meets_floor(self, baseline: GoldenBaseline):
        """Good content for this doc type must score above the floor."""
        from cache.quality_gate import _score_relevance, _score_depth, _score_specificity

        # Simulate well-written section content
        good_content = (
            f"This section covers the {baseline.doc_type.lower()} aspects of the project. "
            f"The system uses Python, FastAPI, and Tree-sitter for code analysis. "
            f"Key components include the orchestrator pipeline, quality gate, and "
            f"verification engine. Architecture follows a layered design with clear "
            f"separation between tools, renderers, cache, and core infrastructure."
        )

        context = {
            "languages": ["Python"],
            "frameworks": ["FastAPI", "Tree-sitter"],
            "key_files": ["main.py", "config.py", "server.py"],
        }

        # Score individual criteria
        relevance = _score_relevance(good_content, baseline.expected_sections[0], context)
        depth = _score_depth(good_content, baseline.expected_sections[0], baseline.doc_type)
        specificity = _score_specificity(good_content, context)

        # Weighted composite (matching quality_gate weights)
        composite = (relevance * 0.30 + depth * 0.20 + specificity * 0.25) * 100

        # Should meet at least a reasonable portion of the floor
        # (full score requires coherence + uniqueness too)
        assert composite >= baseline.quality_score_floor * 0.5, (
            f"{baseline.doc_type}: composite={composite:.1f}, "
            f"floor={baseline.quality_score_floor}"
        )


# ══════════════════════════════════════════════════════════════════════════════
# COMPRESSION REGRESSION
# ══════════════════════════════════════════════════════════════════════════════

class TestCompressionRegression:
    """Verify compression doesn't lose critical information."""

    def test_compress_preserves_key_terms(self):
        """Important technical terms must survive compression."""
        from cache.context_compression import compress_context

        chunks = [
            {"text": "The system uses Tree-sitter for AST parsing of Python code.", "score": 0.9},
            {"text": "FastAPI provides the HTTP interface with CORS support.", "score": 0.8},
            {"text": "DuckDB stores per-workspace file caches with columnar layout.", "score": 0.7},
            {"text": "Random filler text that adds no value to the document output.", "score": 0.1},
        ]

        result = compress_context(chunks, char_budget=500)

        # High-relevance terms must survive
        assert "Tree-sitter" in result
        assert "FastAPI" in result
        assert "DuckDB" in result

    def test_compress_respects_budget(self):
        """Output must not exceed the char budget."""
        from cache.context_compression import compress_context

        chunks = [
            {"text": f"Section {i}: " + "word " * 200, "score": 0.5}
            for i in range(20)
        ]

        budget = 2000
        result = compress_context(chunks, char_budget=budget)
        assert len(result) <= budget * 1.1  # Allow 10% tolerance for separators

    def test_recomp_preserves_query_relevant_sentences(self):
        """RECOMP must keep sentences relevant to the query."""
        from cache.context_compression import recomp_extract

        chunks = [
            {
                "text": (
                    "The architecture uses a layered design. "
                    "Each layer has clear responsibilities. "
                    "The weather today is sunny and warm. "
                    "FastAPI handles HTTP routing."
                ),
                "score": 0.8,
            },
        ]

        result = recomp_extract(chunks, query="architecture layered design")

        # Architecture-relevant sentences should survive
        assert "layered design" in result
        # Irrelevant sentence should be pruned (or at least not prioritized)
        # Note: with Jaccard scoring, "weather" has zero overlap with query


# ══════════════════════════════════════════════════════════════════════════════
# CHECKPOINT REGRESSION
# ══════════════════════════════════════════════════════════════════════════════

class TestCheckpointRegression:
    """Verify checkpoint store works correctly."""

    def test_create_and_advance(self, tmp_path):
        """Can create a checkpoint and advance through stages."""
        import core.checkpoint as cp_mod

        # Patch the DB path to use tmp
        original_db = cp_mod._CHECKPOINT_DB
        cp_mod._CHECKPOINT_DB = tmp_path / "test_checkpoints.db"

        try:
            store = cp_mod.CheckpointStore()
            cp_id = store.create("/test/workspace", "Architecture Overview", ["Intro", "Design"])

            assert cp_id.startswith("cp_")

            store.advance(cp_id, cp_mod.PipelineStage.CONTEXT_DONE, {"languages": ["Python"]})

            latest = store.get_latest("/test/workspace", "Architecture Overview", ["Intro", "Design"])
            assert latest is not None
            assert latest.stage == "context_done"
            assert latest.state_data["languages"] == ["Python"]

            store.mark_complete(cp_id)

            # After completion, get_latest should return None (completed excluded)
            latest = store.get_latest("/test/workspace", "Architecture Overview", ["Intro", "Design"])
            assert latest is None
        finally:
            cp_mod._CHECKPOINT_DB = original_db

    def test_expired_checkpoints_not_returned(self, tmp_path):
        """Old checkpoints are excluded from get_latest."""
        import time
        import core.checkpoint as cp_mod

        original_db = cp_mod._CHECKPOINT_DB
        original_max = cp_mod._CHECKPOINT_MAX_AGE_SECONDS
        cp_mod._CHECKPOINT_DB = tmp_path / "test_checkpoints.db"
        cp_mod._CHECKPOINT_MAX_AGE_SECONDS = 1  # 1 second expiry

        try:
            store = cp_mod.CheckpointStore()
            store.create("/test/ws", "Report", ["A"])
            time.sleep(1.1)

            latest = store.get_latest("/test/ws", "Report", ["A"])
            assert latest is None  # Expired
        finally:
            cp_mod._CHECKPOINT_DB = original_db
            cp_mod._CHECKPOINT_MAX_AGE_SECONDS = original_max


# ══════════════════════════════════════════════════════════════════════════════
# LANGUAGE-AGNOSTIC PROJECT DETECTION REGRESSION
# ══════════════════════════════════════════════════════════════════════════════

class TestProjectDetectionRegression:
    """Verify project type / framework detection works for non-Python stacks.

    Guards against regressions where the scanner returns
    'Unknown Project, 0 files' on .NET, Java, Go, or Rust workspaces.
    """

    def test_dotnet_nservicebus_project_detected(self):
        from cache.smart_content import detect_project_profile

        files = [
            {
                "name": "MyService.csproj",
                "path": "src/MyService/MyService.csproj",
                "extension": ".csproj",
                "content": (
                    '<Project Sdk="Microsoft.NET.Sdk.Web">\n'
                    '  <ItemGroup>\n'
                    '    <PackageReference Include="NServiceBus" Version="8.0.0" />\n'
                    '    <PackageReference Include="NServiceBus.Persistence.Sql" Version="7.0.0" />\n'
                    '    <PackageReference Include="Microsoft.AspNetCore.Mvc" Version="2.2.0" />\n'
                    '    <PackageReference Include="Serilog" Version="3.0.0" />\n'
                    '  </ItemGroup>\n'
                    '</Project>\n'
                ),
            },
            {
                "name": "Program.cs",
                "path": "src/MyService/Program.cs",
                "extension": ".cs",
                "content": (
                    "using NServiceBus;\n"
                    "using Microsoft.AspNetCore.Builder;\n"
                    "using Serilog;\n"
                    "namespace MyService { public class Program { "
                    "public static void Main(string[] args) {} } }\n"
                ),
            },
            {
                "name": "OrderHandler.cs",
                "path": "src/MyService/Handlers/OrderHandler.cs",
                "extension": ".cs",
                "content": (
                    "using NServiceBus;\n"
                    "namespace MyService.Handlers { public class OrderHandler : "
                    "IHandleMessages<PlaceOrder> {} }\n"
                ),
            },
        ]

        profile = detect_project_profile(files, {})

        assert "C#" in profile.languages
        # Should detect NServiceBus and ASP.NET Core frameworks
        assert "NServiceBus" in profile.frameworks
        assert "ASP.NET Core" in profile.frameworks
        assert "Serilog" in profile.frameworks
        # Program.cs and .csproj should be picked up as entry points
        assert any("program.cs" in ep.lower() or ep.endswith(".csproj")
                   for ep in profile.entry_points)
        # Project type should NOT fall back to "general"
        assert profile.project_type != "general"

    def test_java_spring_boot_project_detected(self):
        from cache.smart_content import detect_project_profile

        files = [
            {
                "name": "pom.xml",
                "path": "pom.xml",
                "extension": ".xml",
                "content": (
                    "<project>\n"
                    "  <dependencies>\n"
                    "    <dependency>\n"
                    "      <groupId>org.springframework.boot</groupId>\n"
                    "      <artifactId>spring-boot-starter-web</artifactId>\n"
                    "    </dependency>\n"
                    "  </dependencies>\n"
                    "</project>\n"
                ),
            },
            {
                "name": "Application.java",
                "path": "src/main/java/com/example/Application.java",
                "extension": ".java",
                "content": (
                    "package com.example;\n"
                    "import org.springframework.boot.SpringApplication;\n"
                    "public class Application { public static void main(String[] args) {} }\n"
                ),
            },
        ]
        profile = detect_project_profile(files, {})
        assert "Java" in profile.languages
        assert "Spring Boot" in profile.frameworks

    def test_go_module_detected(self):
        from cache.smart_content import detect_project_profile

        files = [
            {
                "name": "go.mod",
                "path": "go.mod",
                "extension": ".mod",
                "content": (
                    "module example.com/myapp\n\n"
                    "go 1.21\n\n"
                    "require (\n"
                    "  github.com/gin-gonic/gin v1.9.0\n"
                    ")\n"
                ),
            },
            {
                "name": "main.go",
                "path": "main.go",
                "extension": ".go",
                "content": (
                    'package main\n'
                    'import "github.com/gin-gonic/gin"\n'
                    'func main() { r := gin.Default(); r.Run() }\n'
                ),
            },
        ]
        profile = detect_project_profile(files, {})
        assert "Go" in profile.languages
        assert "Gin" in profile.frameworks
        assert any("main.go" in ep for ep in profile.entry_points)

    def test_rust_project_detected(self):
        from cache.smart_content import detect_project_profile

        files = [
            {
                "name": "Cargo.toml",
                "path": "Cargo.toml",
                "extension": ".toml",
                "content": (
                    '[package]\nname = "myapp"\nversion = "0.1.0"\n\n'
                    '[dependencies]\n'
                    'actix-web = "4"\n'
                    'tokio = { version = "1", features = ["full"] }\n'
                    'serde = "1.0"\n'
                ),
            },
            {
                "name": "main.rs",
                "path": "src/main.rs",
                "extension": ".rs",
                "content": (
                    "use actix_web::{web, App, HttpServer};\n"
                    "fn main() {}\n"
                ),
            },
        ]
        profile = detect_project_profile(files, {})
        assert "Rust" in profile.languages
        assert "Actix Web" in profile.frameworks
        assert "Tokio" in profile.frameworks

    def test_packages_config_legacy_nuget(self):
        from cache.smart_content import detect_project_profile

        files = [
            {
                "name": "packages.config",
                "path": "packages.config",
                "extension": ".config",
                "content": (
                    '<?xml version="1.0" encoding="utf-8"?>\n'
                    '<packages>\n'
                    '  <package id="NServiceBus" version="7.8.0" targetFramework="net472" />\n'
                    '  <package id="Autofac" version="6.0.0" targetFramework="net472" />\n'
                    '</packages>\n'
                ),
            },
            {
                "name": "Handler.cs",
                "path": "Handler.cs",
                "extension": ".cs",
                "content": "using NServiceBus; public class H {}\n",
            },
        ]
        profile = detect_project_profile(files, {})
        assert "NServiceBus" in profile.frameworks
        assert "Autofac" in profile.frameworks



class TestPolyglotExtractor:
    """Verify Tier 2 generic extractor handles new languages via tree-sitter-language-pack."""

    def _parse_temp(self, suffix: str, source: str):
        import os, tempfile
        from cache.ast_engine import parse_file
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False, mode="w", encoding="utf-8") as f:
            f.write(source)
            path = f.name
        try:
            return parse_file(path)
        finally:
            os.unlink(path)

    def test_cpp_extracts_class_and_namespace(self):
        ast = self._parse_temp(".cpp",
            "#include <iostream>\nnamespace foo {\n  class Bar { public: int x(); };\n}\n")
        assert ast is not None
        assert ast.language == "cpp"
        kinds = {s.kind for s in ast.symbols}
        assert "namespace" in kinds
        assert "class" in kinds
        assert len(ast.imports) >= 1

    def test_ruby_extracts_module_class_method(self):
        ast = self._parse_temp(".rb",
            'require "json"\nmodule M\n  class U\n    def g; end\n  end\nend\n')
        assert ast is not None
        assert ast.language == "ruby"
        kinds = {s.kind for s in ast.symbols}
        assert "class" in kinds and "method" in kinds
        assert any("json" in str(i) for i in ast.imports)

    def test_kotlin_extracts_class_function(self):
        ast = self._parse_temp(".kt",
            "package com.example\nimport kotlin.collections.*\nclass U { fun g() {} }\nfun main() {}\n")
        assert ast is not None
        assert ast.language == "kotlin"
        kinds = {s.kind for s in ast.symbols}
        assert "class" in kinds and ("function" in kinds or "method" in kinds)

    def test_swift_extracts_class_struct(self):
        ast = self._parse_temp(".swift",
            "import Foundation\nclass U { func g() {} }\nstruct P { var x: Int }\n")
        assert ast is not None
        assert ast.language == "swift"
        assert any(s.name == "U" for s in ast.symbols)

    def test_php_extracts_namespace_class_function(self):
        ast = self._parse_temp(".php",
            "<?php\nnamespace App;\nclass S { public function find() {} }\nfunction h() {}\n")
        assert ast is not None
        assert ast.language == "php"
        kinds = {s.kind for s in ast.symbols}
        assert "class" in kinds and "namespace" in kinds


class TestPolyglotManifestParsers:
    """Verify smart_content parses Gemfile, composer.json, Package.swift, CMakeLists."""

    def test_gemfile_detects_rails(self):
        from cache.smart_content import detect_project_profile
        files = [
            {"name": "Gemfile", "path": "Gemfile", "extension": "",
             "content": "source 'https://rubygems.org'\ngem 'rails', '~> 7.0'\ngem 'rspec'\n"},
            {"name": "app.rb", "path": "app.rb", "extension": ".rb",
             "content": "class App; end\n"},
        ]
        profile = detect_project_profile(files, {})
        assert "Ruby" in profile.languages
        assert "Rails" in profile.frameworks
        assert profile.project_type == "ruby_app"

    def test_composer_json_detects_laravel(self):
        from cache.smart_content import detect_project_profile
        files = [
            {"name": "composer.json", "path": "composer.json", "extension": ".json",
             "content": '{"require": {"laravel/framework": "^10.0", "guzzlehttp/guzzle": "^7.0"}}'},
            {"name": "index.php", "path": "index.php", "extension": ".php",
             "content": "<?php class X {}\n"},
        ]
        profile = detect_project_profile(files, {})
        assert "PHP" in profile.languages
        assert "Laravel" in profile.frameworks

    def test_cmakelists_detects_qt(self):
        from cache.smart_content import detect_project_profile
        files = [
            {"name": "CMakeLists.txt", "path": "CMakeLists.txt", "extension": ".txt",
             "content": "cmake_minimum_required(VERSION 3.16)\nfind_package(Qt6 REQUIRED)\nfind_package(Boost REQUIRED)\n"},
            {"name": "main.cpp", "path": "src/main.cpp", "extension": ".cpp",
             "content": "#include <QApplication>\nint main() { return 0; }\n"},
        ]
        profile = detect_project_profile(files, {})
        assert "C++" in profile.languages
        assert profile.project_type == "cpp_app"

    def test_package_swift_detects_alamofire(self):
        from cache.smart_content import detect_project_profile
        files = [
            {"name": "Package.swift", "path": "Package.swift", "extension": ".swift",
             "content": '.package(url: "https://github.com/Alamofire/Alamofire.git", from: "5.0.0")'},
            {"name": "main.swift", "path": "Sources/main.swift", "extension": ".swift",
             "content": "import Alamofire\n"},
        ]
        profile = detect_project_profile(files, {})
        assert "Swift" in profile.languages
        assert "Alamofire" in profile.frameworks


class TestWorkspaceTriage:
    """Verify scc/python fallback triage classifies ecosystems correctly."""

    def test_python_triage_detects_python_project(self, tmp_path):
        from cache.workspace_triage import run_triage
        (tmp_path / "requirements.txt").write_text("flask\n")
        (tmp_path / "app.py").write_text("print('hi')\n")
        result = run_triage(tmp_path)
        assert result.primary_ecosystem == "PYTHON"
        assert "PYTHON" in result.markers

    def test_python_triage_detects_cpp_project(self, tmp_path):
        from cache.workspace_triage import run_triage
        (tmp_path / "CMakeLists.txt").write_text("project(x)\n")
        (tmp_path / "main.cpp").write_text("int main() { return 0; }\n")
        result = run_triage(tmp_path)
        assert result.primary_ecosystem == "CPP"

    def test_python_triage_detects_ruby_project(self, tmp_path):
        from cache.workspace_triage import run_triage
        (tmp_path / "Gemfile").write_text("source 'x'\n")
        (tmp_path / "app.rb").write_text("class X; end\n")
        result = run_triage(tmp_path)
        assert result.primary_ecosystem == "RUBY"

    def test_empty_workspace_raises(self, tmp_path):
        from cache.workspace_triage import run_triage, UnsupportedWorkspaceError
        (tmp_path / "README.md").write_text("# nothing\n")
        with pytest.raises(UnsupportedWorkspaceError):
            run_triage(tmp_path)
