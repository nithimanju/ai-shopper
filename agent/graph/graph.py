"""The run graph — see ARCHITECTURE §4. For now: START → planner → END; later nodes land with #7–#12."""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from agent.context import RunContext
from agent.nodes.planner import planner
from agent.state import RunState


def build_graph(checkpointer=None):
    graph = StateGraph(RunState, context_schema=RunContext)
    graph.add_node("planner", planner)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", END)
    return graph.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())
