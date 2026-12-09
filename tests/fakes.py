"""Shared test doubles: chat, scripted model replies, a small fake store, page-reading fakes."""

import itertools
import json
import re

from langchain_core.messages import AIMessage

from agent.browser import FakeBrowser, FakeProduct

_ids = itertools.count(1)


class RecordingChat:
    profile = {"name": "Asha", "phone": "9000000001"}

    def __init__(self, otp_replies=None):
        self.said = []
        self.otp_asks = []
        self._otp_replies = list(otp_replies or [])

    def say(self, text):
        self.said.append(text)

    def ask(self, question): ...

    def request_otp(self, phone):
        self.otp_asks.append(phone)
        reply = self._otp_replies.pop(0) if self._otp_replies else None
        return reply(phone) if callable(reply) else reply

    def request_approval(self, amount_inr, summary): ...
    def send_payment_qr(self, png_bytes, amount_inr): ...


def plan_json(intent="buy", items=None, questions=None, **extra):
    body = {"reasoning": "test reasoning", "intent": intent,
            "items": items if items is not None else [{"name": "onion", "qty": 1, "uom": "kg"}],
            "max_budget_inr": None, "questions": questions or [], "decision_on_total": None}
    return json.dumps({**body, **extra})


def call(name, **args):
    """An AIMessage with one tool call (what the runner model returns)."""
    args.setdefault("reasoning", f"{name} because the test says so")
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{next(_ids)}", "type": "tool_call"}])


def store(**kwargs):
    products = {
        "onion-1kg": FakeProduct("Red Onion 1 kg", 40),
        "salt-1kg": FakeProduct("Iodised Salt 1 kg", 28),
        "atta-5kg": FakeProduct("Wheat Flour 5 kg", 260),
    }
    return FakeBrowser(products=products, **kwargs)


# --- reading rendered pages in tests ---------------------------------------------

_ELEMENT = re.compile(r'^\[(\d+)\] (\S+) "([^"]*)"(?: \((.*)\))?$', re.M)


def text_of(message) -> str:
    content = message.content
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content if isinstance(b, dict))


def elements(text: str) -> list[tuple[int, str, str, str]]:
    return [(int(i), role, name, ctx or "") for i, role, name, ctx in _ELEMENT.findall(text)]


def element_id(text: str, role: str, name_pattern: str, context_pattern: str = "") -> int | None:
    for i, r, name, ctx in elements(text):
        if r == role and re.search(name_pattern, name, re.I) and re.search(context_pattern, ctx, re.I):
            return i
    return None


def sign_in_reader(messages):
    """Fake for the sign-in reader model: classifies the page it was shown (test-side heuristics only)."""
    page = text_of(messages[-1])
    errors = re.findall(r"^Error: (.+)$", page, re.M)
    phone = element_id(page, "textbox", "mobile|phone")
    if phone:
        kind, box, button = "phone_form", phone, element_id(page, "button", "send|otp|code")
    elif element_id(page, "textbox", "otp|code"):
        kind, box, button = "otp_form", element_id(page, "textbox", "otp|code"), element_id(page, "button", "verify|confirm")
    else:
        kind, box, button = "signed_in", None, None
    return json.dumps({"reasoning": f"test reader saw {kind}", "kind": kind, "input_id": box, "submit_id": button,
                       "error": errors[0] if errors else None})
