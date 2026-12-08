"""Shared test doubles: chat, scripted model replies, a small fake store."""

import itertools
import json

from langchain_core.messages import AIMessage

from agent.browser import FakeBrowser, FakeProduct

_ids = itertools.count(1)


class RecordingChat:
    profile = {"name": "Asha", "phone": "9000000001"}

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)

    def ask(self, question): ...
    def request_otp(self, phone): ...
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
