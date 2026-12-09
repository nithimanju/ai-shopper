"""The run graph — see docs/ARCHITECTURE §4. Built so far:

START → planner → runner ⇄ tool_exec → (sign_in → enter_otp ⇄) → runner … → END
"""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from agent.context import RunContext
from agent.nodes.planner import planner
from agent.nodes.runner import runner
from agent.nodes.sign_in import enter_otp, sign_in
from agent.nodes.tool_exec import tool_exec
from agent.routing import (
    route_after_enter_otp,
    route_after_sign_in,
    route_after_tool_exec,
)
from agent.state import RunState

# The payment node (#11) isn't built yet; a signed-out-while-paying run ends there for now.
_AFTER_SIGN_IN = {"enter_otp": "enter_otp", "runner": "runner", "payment": END, END: END}


def build_graph(checkpointer=None):
    graph = StateGraph(RunState, context_schema=RunContext)
    graph.add_node("planner", planner)
    graph.add_node("runner", runner)
    graph.add_node("tool_exec", tool_exec)
    graph.add_node("sign_in", sign_in)
    graph.add_node("enter_otp", enter_otp)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "runner")
    graph.add_edge("runner", "tool_exec")
    graph.add_conditional_edges("tool_exec", route_after_tool_exec, {"runner": "runner", "sign_in": "sign_in", END: END})
    graph.add_conditional_edges("sign_in", route_after_sign_in, _AFTER_SIGN_IN)
    graph.add_conditional_edges("enter_otp", route_after_enter_otp, _AFTER_SIGN_IN)
    return graph.compile(checkpointer=checkpointer if checkpointer is not None else InMemorySaver())
