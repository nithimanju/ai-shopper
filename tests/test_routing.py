from agent.graph.routing import route_after_human, route_after_planner, route_after_tool_exec


def test_after_tool_exec():
    assert route_after_tool_exec({}) == "runner"
    assert route_after_tool_exec({"runner_report": None, "pending": None}) == "runner"
    assert route_after_tool_exec({"pending": {"what": "otp"}}) == "human"
    assert route_after_tool_exec({"runner_report": {"kind": "answered"}}) == "finish"


def test_after_human():
    assert route_after_human({"pending": None}) == "runner"
    assert route_after_human({"runner_report": {"kind": "declined"}}) == "finish"


def test_after_planner():
    assert route_after_planner({"run": {}}) == "runner"
    assert route_after_planner({"runner_report": {"kind": "answered"}}) == "finish"  # nothing to shop for
