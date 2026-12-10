"""Prompt files load as LangChain templates with the master prompt inserted once."""

import json
import re

import pytest

from agent.llm.llm import load_prompt

VARS = {"planner": {"store_name", "message"},
        "runner": {"store_name", "max_steps", "max_actions", "plan_json", "memory", "rules", "history", "step", "observation"},
        "reply": {"store_name", "plan_json", "total_inr", "reply"}}


@pytest.mark.parametrize("name", sorted(VARS))
def test_prompt_renders_with_master_prompt_once(name):
    template = load_prompt(name)
    assert set(template.input_variables) == VARS[name]
    system, user = template.format_messages(**{v: "X" for v in VARS[name]})
    assert system.type == "system" and user.type == "human"
    assert system.content.count("# Rules for every step") == 1
    assert len(re.findall(r"^You are ", system.content, flags=re.M)) == 1
    assert "{{" not in system.content and "{master_prompt}" not in system.content


@pytest.mark.parametrize("name", sorted(VARS))
def test_system_prompt_is_stable_across_inputs(name):
    """Cache prefix: only the user message may change with the input."""
    template = load_prompt(name)
    base = {v: "same" for v in VARS[name]}
    first = template.format_messages(**base)
    fixed_per_config = {"store_name", "max_steps", "max_actions"}
    varying = {**base, **{v: f"different {v}" for v in VARS[name] - fixed_per_config}}
    second = template.format_messages(**varying)
    assert first[0].content == second[0].content
    assert first[1].content != second[1].content


def test_planner_examples_are_valid_json():
    system = load_prompt("planner").format_messages(store_name="S", message="m")[0].content
    examples = [b for b in re.findall(r"```json\n(.*?)```", system, flags=re.S) if '"string"' not in b]
    assert len(examples) >= 5
    for block in examples:
        assert list(json.loads(block))[0] == "reasoning"


def test_reply_examples_are_valid_json_with_a_decision():
    system = load_prompt("reply").format_messages(store_name="S", plan_json="{}", total_inr="1", reply="r")[0].content
    examples = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", system, flags=re.S) if '"string"' not in b]
    decisions = [e["decision_on_total"] for e in examples if "decision_on_total" in e]
    assert len(decisions) >= 9 and set(decisions) == {"approve", "decline", "undecided"}
    assert all(list(e)[0] == "reasoning" for e in examples if "decision_on_total" in e)


def test_runner_prompt_shows_no_text_json_tool_calls():
    """Gemini flash-lite copied `{"tool": ..., "args": ...}` lines as plain text instead of calling functions (D-38)."""
    system = load_prompt("runner").format_messages(**{v: "X" for v in VARS["runner"]})[0].content
    assert '{"tool"' not in system and "exactly one function call" in system
