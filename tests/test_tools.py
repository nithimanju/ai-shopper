"""Runner tool registry: fixed order, intent-gated report_at_summary, schemas usable by both providers."""

from agent.tools import SPECS, specs_for, tools_for


def names(intent):
    return [t["function"]["name"] for t in tools_for(intent)]


def test_lookup_and_question_cannot_report_reaching_payment():
    for intent in ("lookup", "question"):
        assert "report_at_summary" not in names(intent)
    assert names("buy")[-1] == "report_at_summary"


def test_order_is_stable_and_definitions_are_cached():
    assert tools_for("buy") is tools_for("buy")  # same object every call → byte-stable prompt-cache prefix
    assert names("lookup") == ["click", "fill", "scroll", "goto", "report_answer", "report_unavailable",
                               "report_needs_signin", "report_blocked"]


def test_every_tool_requires_reasoning_and_forbids_extra_fields():
    for spec in SPECS.values():
        schema = spec.args.model_json_schema()
        assert "reasoning" in schema["properties"], spec.name
        assert schema.get("additionalProperties") is False, spec.name


def test_definitions_bind_on_claude_payload():
    from langchain_anthropic import ChatAnthropic

    model = ChatAnthropic(model="claude-sonnet-5-5", api_key="x")
    payload = model._get_request_payload(["hi"], **model.bind_tools(list(tools_for("buy")), parallel_tool_calls=False).kwargs)
    assert [t["name"] for t in payload["tools"]] == names("buy")
    assert payload["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert specs_for("buy")[0].report_kind is None and SPECS["report_answer"].report_kind == "answered"
