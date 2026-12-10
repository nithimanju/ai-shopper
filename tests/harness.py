"""Test harness: the scripted user and model, page readers, and run() on the real FreshCart (no API calls).

- The user is `RecordingChat` (records what the agent says and asks; scripted replies).
- The models are scripted: `plan_json` / `reply_json` for structured calls, `call` for runner tool calls.
- `policy` plays a sensible runner from the step brief alone; `then(...)` overrides single steps.
- `go(shop, ...)` runs one purchase or lookup through `run()` on the real shop (the `shop` fixture in conftest).
"""

import itertools
import json
import re
from urllib.parse import urlparse

from langchain_core.messages import AIMessage

from agent import main
from agent.llm import llm
from agent.schemas import RunnerReport, RunRequest
from agent.settings import Config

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


def queue(*messages):
    """One runner reply holding several tool calls, in order (D-43)."""
    return AIMessage(content="", tool_calls=[c for m in messages for c in m.tool_calls])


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


# --- runner policy and run() on the real shop ----------------------------------------

MILK = [{"name": "milk", "qty": 1, "uom": "L"}]


def block(brief: str, tag: str) -> str:
    return brief.split(f"<{tag}>")[1].split(f"</{tag}>")[0]


class Brief:
    """The parts of one step brief a test policy needs."""

    def __init__(self, messages):
        text = text_of(messages[-1])
        self.page, self.memory = block(text, "page"), block(text, "memory")
        history = block(text, "history").strip()
        self.last = history.splitlines()[-1] if history != "(none yet)" else ""
        self.plan = json.loads(block(text, "plan"))
        self.path = urlparse(re.search(r"URL: (\S+)", self.page)[1]).path
        total = re.search(r"Total ₹(\d+)", self.page)
        self.total = int(total[1]) if total and self.path == "/checkout" else None
        cart = re.search(r'link "Cart \((\d+)\)"', self.page)
        self.cart = int(cart[1]) if cart else 0
        self.wanted = int(sum(item["qty"] for item in self.plan["items"]))

    def el(self, role, name, context=""):
        return element_id(self.page, role, name, context)

    @property
    def approved(self) -> bool:
        return bool(self.total and re.search(rf"₹{self.total} .*→ approved", self.memory))


def policy(messages):
    b = Brief(messages)
    item = b.plan["items"][0]["name"] if b.plan["items"] else ""
    if b.path.startswith("/payment/"):
        return call("report", kind="done")
    if b.path == "/pay":  # gateway error / total changed / OTP needed
        return call("click", element_id=b.el("link", "Back|Review"))
    if b.path == "/login":
        if "mobile number" in b.last:
            return call("click", element_id=b.el("button", "Send OTP"))
        return call("fill", element_id=b.el("textbox", "Mobile"), text="{phone}")
    if b.path == "/verify":
        if "request otp" in b.last:
            return call("fill", element_id=b.el("textbox", "OTP"), text="{otp}")
        if "{otp}" in b.last:
            return call("click", element_id=b.el("button", "Verify"))
        return call("request", what="otp")
    if b.total and b.cart == b.wanted:
        if not b.approved:
            return call("request", what="approval")
        if b.el("textbox", "OTP"):  # a fresh OTP is needed to pay
            if "request otp" in b.last:
                return call("fill", element_id=b.el("textbox", "OTP"), text="{otp}")
            if 'click link "Send OTP"' in b.last:
                return call("request", what="otp")
            if "{otp}" not in b.last:
                return call("click", element_id=b.el("link", "Send OTP"))
        return call("click", element_id=b.el("button", "Pay"))
    if b.cart >= b.wanted:
        return call("goto", path="/checkout")
    add = b.el("button", "Add to cart", item)
    return call("click", element_id=add) if add and b.path == "/" else call("goto", path=f"/?q={item}")


def then(*steps):
    """Run `policy` until the first step's condition holds, then the given steps in order, then `policy` again.

    Each step is (condition(Brief) -> bool, action(Brief) -> AIMessage).
    """
    pending = list(steps)

    def navigator(messages):
        b = Brief(messages)
        if pending and pending[0][0](b):
            return pending.pop(0)[1](b)
        return policy(messages)

    return navigator


def go(shop, *, plan=None, replies=(), structured=(), otp=None, chaos=None, navigator=policy, config=None,
       message="order milk"):
    """One run() on the real shop. Returns (state, run, report, chat, models)."""
    shop.reset(**(chaos or {}))
    chat = RecordingChat(otp_replies=list(otp) if otp is not None else [shop.latest_otp] * 3,
                         approval_replies=list(replies))
    nav = navigator if isinstance(navigator, list) else [navigator] * 40
    models = llm.fake_models([plan or plan_json("buy", MILK), *structured], navigator=nav)
    state = main.run_with(message, chat, shop.url, config=config or Config(), models=models)
    report = RunnerReport.model_validate(state["runner_report"]) if state.get("runner_report") else None
    return state, RunRequest.model_validate(state["run"]), report, chat, models


def results(state):
    return [a["result"] for a in state.get("actions") or []]


def briefs(models):
    return [text_of(c[-1]) for c in models.chat_model("anthropic", "navigator").calls]
