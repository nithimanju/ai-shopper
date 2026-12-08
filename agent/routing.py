"""Routing between nodes: plain Python over the state, no LLM, no I/O — docs/ARCHITECTURE §4.2.

Built so far: the runner loop. Later issues replace END with finish / sign_in / verify_summary.
"""

from __future__ import annotations

from langgraph.graph import END

from agent.state import RunState


def route_after_tool_exec(state: RunState) -> str:
    """Runner finished (any report, or a code-made `blocked`) → END for now; otherwise another runner turn."""
    return END if state.get("runner_report") else "runner"
