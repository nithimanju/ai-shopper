"""Runner tool registry: seven generic tools, purchase-only request and report(done), schemas usable by both providers."""

from agent.tools import spec_named, specs_for, tools_for


def names(intent):
    return [t["function"]["name"] for t in tools_for(intent)]


def test_lookup_and_question_cannot_request_or_report_done():
    for intent in ("lookup", "question"):
        assert "request" not in names(intent)
        kinds = spec_named(intent, "report").args.model_json_schema()["properties"]["kind"]["enum"]
        assert kinds == ["answered", "unavailable", "blocked"]
    kinds = spec_named("buy", "report").args.model_json_schema()["properties"]["kind"]["enum"]
    assert "done" in kinds and "answered" not in kinds


def test_order_is_stable_and_definitions_are_cached():
    assert tools_for("buy") is tools_for("buy")  # same object every call → byte-stable prompt-cache prefix
    assert names("lookup") == ["click", "fill", "scroll", "goto", "read_playbook", "report"]
    assert names("buy") == ["click", "fill", "scroll", "goto", "read_playbook", "request", "report"]


def test_every_tool_requires_reasoning_and_forbids_extra_fields():
    for spec in {*specs_for("buy"), *specs_for("lookup")}:
        schema = spec.args.model_json_schema()
        assert "reasoning" in schema["properties"], spec.name
        assert schema.get("additionalProperties") is False, spec.name


def test_definitions_bind_on_claude_payload():
    from langchain_anthropic import ChatAnthropic

    model = ChatAnthropic(model="claude-sonnet-5-5", api_key="x")
    payload = model._get_request_payload(["hi"], **model.bind_tools(list(tools_for("buy")), parallel_tool_calls=False).kwargs)
    assert [t["name"] for t in payload["tools"]] == names("buy")
    assert payload["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert spec_named("buy", "request").kind == "human" and spec_named("lookup", "request") is None


def test_gemini_is_forced_to_call_a_function_and_gets_inlined_schemas():
    from langchain_google_genai import ChatGoogleGenerativeAI

    from agent.llm import llm

    class Recorder:
        def bind_tools(self, tools, **kwargs):
            self.kwargs = kwargs
            return self

    gemini, claude = Recorder(), Recorder()
    llm._tools_builder(tools_for("buy"))("google", gemini)
    llm._tools_builder(tools_for("buy"))("anthropic", claude)
    assert gemini.kwargs == {"tool_choice": "any"}                 # Gemini: always a real function call
    assert claude.kwargs == {"parallel_tool_calls": False}         # Claude: auto (forced choice breaks thinking)

    bound = ChatGoogleGenerativeAI(model="gemini-3.1-flash-lite", api_key="x").bind_tools(
        list(tools_for("lookup")), tool_choice="any")
    assert bound.kwargs["tool_choice"] == "any"  # langchain-google-genai turns this into function_calling_config ANY
    report = next(t for t in tools_for("lookup") if t["function"]["name"] == "report")["function"]["parameters"]
    assert "$defs" not in str(report) and "$ref" not in str(report)
    assert report["properties"]["prices"]["items"]["properties"]["price_inr"]["type"] == "integer"
