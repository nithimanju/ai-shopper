"""Shared test doubles: chat, scripted model replies, a small fake store, page-reading fakes."""

import itertools
import json
import re

from langchain_core.messages import AIMessage

from agent.browser import FakeBrowser, FakeProduct

_ids = itertools.count(1)


class RecordingChat:
    profile = {"name": "Asha", "phone": "9000000001"}

    def __init__(self, otp_replies=None, approval_replies=None):
        self.said = []
        self.otp_asks = []
        self.approvals = []  # (amount, summary) per request_approval
        self.qrs = []  # (png bytes, amount) per send_payment_qr
        self._otp_replies = list(otp_replies or [])
        self._approval_replies = list(approval_replies or [])

    def say(self, text):
        self.said.append(text)

    def ask(self, question): ...

    def request_otp(self, phone):
        self.otp_asks.append(phone)
        reply = self._otp_replies.pop(0) if self._otp_replies else None
        return reply(phone) if callable(reply) else reply

    def request_approval(self, amount_inr, summary):
        self.approvals.append((amount_inr, summary))
        return self._approval_replies.pop(0) if self._approval_replies else None

    def send_payment_qr(self, png_bytes, amount_inr):
        self.qrs.append((png_bytes, amount_inr))


def plan_json(intent="buy", items=None, questions=None, **extra):
    body = {"reasoning": "test reasoning", "intent": intent,
            "items": items if items is not None else [{"name": "onion", "qty": 1, "uom": "kg"}],
            "max_budget_inr": None, "questions": questions or [], "decision_on_total": None}
    return json.dumps({**body, **extra})


def reply_json(decision, items=None, **extra):
    """What the reply classifier returns: the full plan plus the decision on the total."""
    return plan_json("buy", items, decision_on_total=decision, **extra)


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

