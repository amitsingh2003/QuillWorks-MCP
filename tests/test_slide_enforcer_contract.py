"""Contract test: slide_content_enforcer must preserve all rich SlideContent fields.

Regression guard for the bug where mermaid_diagrams (and similar non-text
fields like icon_items, metrics, table_data, comparison_columns) were silently
dropped when the enforcer rebuilt SlideContent objects during splits.

If any future change re-introduces a SlideContent(...) constructor that omits
a rich field, one of these assertions will fail.
"""
from __future__ import annotations

from agents.slide_content_enforcer import enforce_slide_limits
from models.presentation_models import (
    PresentationSpec, SlideContent, SlideStyle,
    MermaidDiagram, MetricItem, IconItem, ProcessStep,
    TimelineEntry, ComparisonColumn, TableData,
)


def _spec_with(slide: SlideContent) -> PresentationSpec:
    return PresentationSpec(
        title="t", subtitle="s", slides=[slide], style=SlideStyle(),
    )


def test_mermaid_diagrams_survive_enforcer():
    md = MermaidDiagram(code="flowchart LR\n  A --> B", caption="cap")
    slide = SlideContent(
        title="System Architecture",
        layout="title_content",
        content="How the pieces fit together.",
        mermaid_diagrams=[md],
    )
    out = enforce_slide_limits(_spec_with(slide))

    # At least one resulting slide must still carry the diagram.
    diagrams = [d for s in out.slides for d in (s.mermaid_diagrams or [])]
    assert diagrams, "mermaid_diagrams were dropped by enforce_slide_limits"
    assert diagrams[0].code == md.code
    assert diagrams[0].caption == md.caption


def test_mermaid_survives_even_when_content_is_long():
    """Diagram slides should NOT be paginated by the bullet splitter."""
    md = MermaidDiagram(code="flowchart TD\n  A --> B", caption="cap")
    long_bullets = "\n".join(f"- bullet {i} with some descriptive text" for i in range(20))
    slide = SlideContent(
        title="Big Slide",
        layout="title_content",
        content=long_bullets,
        mermaid_diagrams=[md],
    )
    out = enforce_slide_limits(_spec_with(slide))
    diagrams = [d for s in out.slides for d in (s.mermaid_diagrams or [])]
    assert diagrams, "diagram dropped when slide also had many bullets"


def test_metrics_survive_enforcer():
    metrics = [MetricItem(label="Tools", value="34", subtitle="x")]
    slide = SlideContent(title="At a Glance", layout="metrics", metrics=metrics)
    out = enforce_slide_limits(_spec_with(slide))
    all_metrics = [m for s in out.slides for m in (s.metrics or [])]
    assert all_metrics and all_metrics[0].value == "34"


def test_icon_items_survive_enforcer():
    icons = [IconItem(label="Python", description="lang", icon_shape="circle")]
    slide = SlideContent(title="Stack", layout="icon_grid", icon_items=icons)
    out = enforce_slide_limits(_spec_with(slide))
    all_icons = [i for s in out.slides for i in (s.icon_items or [])]
    assert all_icons and all_icons[0].label == "Python"


def test_process_steps_survive_enforcer():
    steps = [ProcessStep(title="Define", description="design")]
    slide = SlideContent(title="Flow", layout="process_flow", process_steps=steps)
    out = enforce_slide_limits(_spec_with(slide))
    all_steps = [p for s in out.slides for p in (s.process_steps or [])]
    assert all_steps and all_steps[0].title == "Define"


def test_timeline_entries_survive_enforcer():
    entries = [TimelineEntry(label="Now", title="X", description="y")]
    slide = SlideContent(title="Roadmap", layout="timeline", timeline_entries=entries)
    out = enforce_slide_limits(_spec_with(slide))
    all_entries = [t for s in out.slides for t in (s.timeline_entries or [])]
    assert all_entries and all_entries[0].title == "X"


def test_comparison_columns_survive_enforcer():
    cols = [ComparisonColumn(heading="A", items=["x", "y"])]
    slide = SlideContent(title="Compare", layout="comparison", comparison_columns=cols)
    out = enforce_slide_limits(_spec_with(slide))
    all_cols = [c for s in out.slides for c in (s.comparison_columns or [])]
    assert all_cols and all_cols[0].heading == "A"


def test_table_data_survives_enforcer():
    td = TableData(headers=["k", "v"], rows=[["a", "1"], ["b", "2"]])
    slide = SlideContent(title="Tbl", layout="table", table_data=td)
    out = enforce_slide_limits(_spec_with(slide))
    survivors = [s for s in out.slides if s.table_data]
    assert survivors and survivors[0].table_data.headers == ["k", "v"]
