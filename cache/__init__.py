"""cache/__init__.py"""
from .workspace_cache import WorkspaceCache, get_cache
from .rag_engine import LocalRAGEngine, get_rag_engine
from .code_intel import extract_code_structure, extract_workspace_intel, get_workspace_summary

try:
    from .ast_engine import (
        parse_file,
        parse_workspace,
        get_workspace_ast,
        refresh_file,
        CodeSymbol,
        FileAST,
        WorkspaceAST,
    )
    from .language_grammars import get_language_for_file, is_supported
    from .graph_rag import CodeGraph, get_code_graph, rebuild_code_graph
    from .graph_persistence import GraphPersistence
    from .graph_community import detect_communities, expand_query_via_graph, expand_for_section
    from .scip_index import ScipIndex, get_scip_index
    from .graph_queries import (
        query_architecture,
        query_api_surface,
        query_tests,
        query_dependencies,
        query_components,
        verify_document_claims,
    )
except ImportError:
    # tree-sitter / networkx are optional dependencies (install with: pip install .[ast,graph])
    pass

try:
    from .git_tracker import GitTracker, get_git_tracker
except ImportError:
    # gitpython is an optional dependency (install with: pip install .[graph])
    pass

try:
    from .verification_engine import VerificationEngine, get_verification_engine, drop_verification_engine
except ImportError:
    # verification_engine depends on graph_rag (networkx) + ast_engine (tree-sitter)
    pass

__all__ = [
    "WorkspaceCache",
    "get_cache",
    "LocalRAGEngine",
    "get_rag_engine",
    "extract_code_structure",
    "extract_workspace_intel",
    "get_workspace_summary",
    # Phase 1: AST Engine
    "parse_file",
    "parse_workspace",
    "get_workspace_ast",
    "refresh_file",
    "CodeSymbol",
    "FileAST",
    "WorkspaceAST",
    "get_language_for_file",
    "is_supported",
    # Phase 2: GraphRAG
    "CodeGraph",
    "get_code_graph",
    "rebuild_code_graph",
    "query_architecture",
    "query_api_surface",
    "query_tests",
    "query_dependencies",
    "query_components",
    "verify_document_claims",
    # Phase 3: Git Tracker
    "GitTracker",
    "get_git_tracker",
    # Phase 4: Verification Engine
    "VerificationEngine",
    "get_verification_engine",
    "drop_verification_engine",
]
