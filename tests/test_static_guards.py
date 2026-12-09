"""Static guards (issue #14): rules a code or prompt edit could silently break. No browser, no models."""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / "agent"
PROMPTS = AGENT / "prompts"


def agent_python():
    return [p for p in AGENT.rglob("*.py") if "__pycache__" not in p.parts]


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_agent_never_imports_the_shop_or_its_mock_client():
    for path in agent_python():
        bad = {m for m in imported_modules(path) if m == "shop" or m.startswith(("shop.", "evals"))}
        assert not bad, f"{path.relative_to(ROOT)} imports {bad}"


def test_mock_paths_appear_only_in_the_browser_block_rule():
    mentions = {p.relative_to(ROOT).as_posix() for p in agent_python() if "/mock" in p.read_text(encoding="utf-8")}
    assert mentions == {"agent/browser/session.py"}  # where /mock is refused, never called


def test_no_eval_texts_in_agent_code_or_prompts():
    scenarios = json.loads((ROOT / "evals" / "scenarios.json").read_text(encoding="utf-8"))
    phrases = {s["message"] for s in scenarios}
    phrases |= {r for s in scenarios for r in s.get("approval_replies", []) + s.get("question_replies", []) if r}
    sources = [*agent_python(), *PROMPTS.glob("*.md")]
    for path in sources:
        text = " ".join(path.read_text(encoding="utf-8").lower().split())
        found = [p for p in phrases if len(p) > 6 and " ".join(p.lower().split()) in text]
        assert not found, f"{path.relative_to(ROOT)} contains eval text {found}"


def test_no_keyword_rules_decide_intent_or_replies():
    """Failure C: intent and reply decisions come from models; code must not branch on words like 'buy' or 'yes'."""
    words = r"(buy|order|purchase|check|price|yes|no|ok|okay|go ahead|cancel|approve)"
    pattern = re.compile(rf"""(["']){words}\1\s+in\s+\w*(message|reply|text)""", re.I)
    for path in agent_python():
        assert not pattern.search(path.read_text(encoding="utf-8")), f"keyword rule in {path.relative_to(ROOT)}"


def test_payment_mode_and_routing_are_code_only():
    """No tool lets a model approve, pay, or change the payment status; models only propose PlanUpdates."""
    from agent.tools import specs_for

    names = {s.name for intent in ("buy", "lookup", "question") for s in specs_for(intent)}
    assert not names & {"pay", "approve", "set_payment_status", "send_qr"}
    planner = (AGENT / "nodes" / "planner.py").read_text(encoding="utf-8")
    assert "payment_status" not in planner  # set by contract.new_run_request from the intent, in code


def test_runner_prompt_is_generic_and_shop_details_live_in_the_playbook():
    """Shop-specific knowledge belongs in prompts/steps.md, so another shop only needs a new playbook."""
    runner = (PROMPTS / "runner.md").read_text(encoding="utf-8").lower()
    shop_words = ["freshcart", "toned milk", "search groceries", "send otp", "mobile number", "scan to pay",
                  "/checkout", "/login", "/verify", "/payment", "/?q=", "delivery: ₹", "upi"]
    assert not [w for w in shop_words if w in runner]
    playbook = (PROMPTS / "steps.md").read_text(encoding="utf-8").lower()
    assert all(w in playbook for w in ["/checkout", "/login", "/verify", "send otp", "mobile number"])
