"""
agents/__init__.py – Multi-Agent Architecture for MS MCP.

Provides specialized agents that collaborate to produce high-quality,
hallucination-free documents:

    - Orchestrator: Routes requests, manages workflow, coordinates agents
    - Context Agent: Retrieves grounded code context via AST + Graph
    - Builder Agent: Constructs document specs from verified data
    - Reviewer Agent: Validates content before delivery

All agents run locally, in-process. No external API calls.
"""

from .orchestrator import Orchestrator, get_orchestrator
from .context_agent import ContextAgent, get_context_agent
from .builder_agent import BuilderAgent, get_builder_agent
from .reviewer_agent import ReviewerAgent, get_reviewer_agent
from .agent_handoff import AgentHandoff, build_handoff
from .ppt_design_agent import (
    PptDesignReviewer,
    PptDesignEnhancer,
    get_ppt_design_reviewer,
    get_ppt_design_enhancer,
    review_presentation,
    enhance_presentation,
    get_palette,
    PALETTES,
)
from .slide_content_enforcer import enforce_slide_limits

__all__ = [
    "Orchestrator",
    "get_orchestrator",
    "ContextAgent",
    "get_context_agent",
    "BuilderAgent",
    "get_builder_agent",
    "ReviewerAgent",
    "get_reviewer_agent",
    "AgentHandoff",
    "build_handoff",
    "PptDesignReviewer",
    "PptDesignEnhancer",
    "get_ppt_design_reviewer",
    "get_ppt_design_enhancer",
    "review_presentation",
    "enhance_presentation",
    "get_palette",
    "PALETTES",
    "enforce_slide_limits",
]
