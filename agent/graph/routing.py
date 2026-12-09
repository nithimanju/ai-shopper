"""Routing between nodes: plain Python over the state, no LLM, no I/O — docs/ARCHITECTURE §4.2."""

from __future__ import annotations

from agent.graph.state import RunState


def route_after_planner(state: RunState) -> str:
    """A plan with nothing to buy or look up ends at once; otherwise the runner starts."""
    return "finish" if state.get("runner_report") else "runner"


def route_after_tool_exec(state: RunState) -> str:
    """A report ends the run; a human tool call pauses it for the user; otherwise another runner turn."""
    if state.get("runner_report"):
        return "finish"
    return "human" if state.get("pending") else "runner"


def route_after_human(state: RunState) -> str:
    return "finish" if state.get("runner_report") else "runner"
