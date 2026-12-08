from langgraph.graph import END

from agent.routing import route_after_tool_exec


def test_runner_continues_until_a_report_exists():
    assert route_after_tool_exec({}) == "runner"
    assert route_after_tool_exec({"runner_report": None}) == "runner"
    assert route_after_tool_exec({"runner_report": {"kind": "answered"}}) == END
