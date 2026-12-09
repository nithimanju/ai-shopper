"""The run graph — see docs/ARCHITECTURE §4:

START → planner → runner ⇄ tool_exec ⇄ human → … → finish → END
"""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from agent.graph.context import RunContext
from agent.graph.routing import (
    route_after_human,
    route_after_planner,
    route_after_tool_exec,
)
from agent.graph.state import RunState
from agent.nodes.finish import finish
from agent.nodes.human import human
from agent.nodes.planner import planner
from agent.nodes.runner import runner
from agent.nodes.tool_exec import tool_exec


def build_graph(checkpointer=None):
    graph = StateGraph(RunState, context_schema=RunContext)
    graph.add_node("planner", planner)
    graph.add_node("runner", runner)
    graph.add_node("tool_exec", tool_exec)
    graph.add_node("human", human)
    graph.add_node("finish", finish)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", route_after_planner, ["runner", "finish"])
    graph.add_edge("runner", "tool_exec")
    graph.add_conditional_edges("tool_exec", route_after_tool_exec, ["runner", "human", "finish"])
    graph.add_conditional_edges("human", route_after_human, ["runner", "finish"])
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())
