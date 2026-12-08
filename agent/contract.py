"""Run data contract — see ARCHITECTURE §5. Schema: python -m agent.contract --schema"""

from __future__ import annotations

import hashlib
import json
import sys
import uuid
from collections.abc import Mapping
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent.settings import Config, load_settings

Rupees = Annotated[int, Field(ge=0, description="Whole rupees; no symbol, no decimals.")]
Intent = Literal["buy", "lookup", "question"]
Uom = Literal["pc", "pack", "g", "kg", "ml", "L"]
DecisionOnTotal = Literal["approve", "decline", "undecided"]
RunStatus = Literal["browsing", "at_summary", "answered", "unavailable", "blocked", "done"]
PaymentStatus = Literal[
    "not_allowed", "ready", "awaiting_approval", "approved", "paying", "paid", "declined", "no_answer", "over_budget"
]
PlanSource = Literal["planner", "reply"]

_STRICT = ConfigDict(extra="forbid")


class Item(BaseModel):
    model_config = _STRICT

    name: str = Field(min_length=1, description="As a shopper would search for it: lowercase, singular, English.")
    qty: float = Field(gt=0, description="Number of units of `uom`, as the user said it.")
    uom: Uom | None = None
    per_item_budget_inr: Rupees | None = None

    def key(self) -> str:
        return " ".join(self.name.lower().split())


class PlanUpdate(BaseModel):
    model_config = _STRICT

    reasoning: str = Field(description="Written first; quotes the deciding words.")
    intent: Intent
    items: list[Item] = Field(default_factory=list)
    max_budget_inr: Rupees | None = None
    questions: list[str] = Field(default_factory=list)
    decision_on_total: DecisionOnTotal | None = Field(
        default=None, description="Replies only; null for the first message."
    )


class RunnerReport(BaseModel):
    model_config = _STRICT

    reasoning: str
    kind: Literal["at_summary", "answered", "unavailable", "needs_signin", "blocked"]
    answer: str | None = None
    prices: list[dict[str, Any]] = Field(default_factory=list)
    unavailable_items: list[str] = Field(default_factory=list)


class SummaryLine(BaseModel):
    model_config = _STRICT

    name: str
    qty: float = Field(gt=0)
    line_total_inr: Rupees


class SummaryFacts(BaseModel):
    model_config = _STRICT

    lines: list[SummaryLine]
    delivery_inr: Rupees
    total_inr: Rupees
    pay_button_text: str


class PayOutcome(BaseModel):
    model_config = _STRICT

    reasoning: str
    kind: Literal["qr_shown", "total_changed", "gateway_error", "otp_required", "signed_out", "unknown"]
    new_total_inr: Rupees | None = None


class User(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    phone: str = Field(min_length=1)


class Store(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    base_url: str


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_runner_steps: int
    max_otps: int
    max_pay_attempts: int
    max_plan_changes: int
    wall_clock_s: int

    @classmethod
    def from_settings(cls, config: Config | None = None) -> Limits:
        config = config or load_settings()
        return cls(**{name: getattr(config, name) for name in cls.model_fields})


class RequestInfo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: str
    thread_id: str
    user: User
    store: Store
    limits: Limits = Field(default_factory=Limits.from_settings)


class Plan(BaseModel):
    model_config = _STRICT

    intent: Intent
    items: list[Item] = Field(default_factory=list)
    max_budget_inr: Rupees | None = None
    questions: list[str] = Field(default_factory=list)


class ItemChange(BaseModel):
    model_config = _STRICT

    name: str
    before: Item | None
    after: Item | None


class PlanDiff(BaseModel):
    model_config = _STRICT

    intent: tuple[Intent, Intent] | None = None
    items_added: list[Item] = Field(default_factory=list)
    items_removed: list[Item] = Field(default_factory=list)
    items_changed: list[ItemChange] = Field(default_factory=list)
    max_budget_inr: tuple[Rupees | None, Rupees | None] | None = None
    questions_added: list[str] = Field(default_factory=list)

    @property
    def items_differ(self) -> bool:
        return bool(self.items_added or self.items_removed or self.items_changed)

    @property
    def empty(self) -> bool:
        return not (self.intent or self.items_differ or self.max_budget_inr or self.questions_added)


class PlanHistoryEntry(BaseModel):
    model_config = _STRICT

    source: PlanSource
    diff: PlanDiff | Literal["initial"]
    reasoning: str
    decision_on_total: DecisionOnTotal | None = None


class Checkout(BaseModel):
    model_config = _STRICT

    lines: list[SummaryLine]
    delivery_inr: Rupees
    total_inr: Rupees
    fingerprint: str = Field(min_length=1, description="Computed by code from page text, never by a model.")


class Approval(BaseModel):
    model_config = _STRICT

    amount_inr: Rupees
    fingerprint: str = Field(min_length=1)
    reply_text: str


class PaymentAttempt(BaseModel):
    model_config = _STRICT

    n: int = Field(ge=1)
    amount: Rupees
    outcome: PayOutcome | None = None  # None = clicked, result not seen yet (never re-pay on resume)


class Order(BaseModel):
    model_config = _STRICT

    id: str
    total_inr: Rupees
    status: str


class Payment(BaseModel):
    model_config = _STRICT

    attempts: list[PaymentAttempt] = Field(default_factory=list)
    order: Order | None = None
    qr_sent: bool = False


_NO_PAY_INTENTS = ("lookup", "question")
_TERMINAL_FOR_NON_BUY = ("not_allowed", "declined")


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    request: RequestInfo
    plan: Plan
    plan_history: list[PlanHistoryEntry] = Field(default_factory=list)
    status: RunStatus = "browsing"
    checkout: Checkout | None = None
    payment_status: PaymentStatus
    approval: Approval | None = None
    asks_for_total: dict[int, int] = Field(default_factory=dict)
    payment: Payment = Field(default_factory=Payment)
    otps_requested: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _payment_status_is_consistent(self) -> RunRequest:
        if self.plan.intent in _NO_PAY_INTENTS and self.payment_status not in _TERMINAL_FOR_NON_BUY:
            raise ValueError(f"intent {self.plan.intent!r} cannot have payment_status {self.payment_status!r}")
        if self.payment_status in ("approved", "paying", "paid") and self.approval is None:
            raise ValueError(f"payment_status {self.payment_status!r} requires an approval")
        return self


class RunResult(BaseModel):
    model_config = _STRICT

    run_id: str
    status: Literal["paid", "answered", "declined", "no_answer", "over_budget", "unavailable", "blocked", "failed"]
    answer: str | None = None
    order: Order | None = None
    approvals: list[dict[str, Any]] = Field(default_factory=list)
    otps_requested: int = 0
    pay_attempts: list[PaymentAttempt] = Field(default_factory=list)
    plan_history: list[PlanHistoryEntry] = Field(default_factory=list)
    decision_trail: list[dict[str, Any]] = Field(default_factory=list)


def idempotency_key(phone: str, shop_url: str, message: str) -> str:
    return f"{phone}|{shop_url.rstrip('/')}|{' '.join(message.split())}"


def thread_id_for(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _plan_from(update: PlanUpdate) -> Plan:
    return Plan(intent=update.intent, items=update.items, max_budget_inr=update.max_budget_inr, questions=update.questions)


def new_run_request(
    update: PlanUpdate,
    profile: Mapping[str, Any],
    shop_url: str,
    message: str,
    *,
    store_name: str | None = None,
    limits: Limits | None = None,
) -> RunRequest:
    """User details come from the chat profile; the planner's `decision_on_total` is ignored."""
    phone = str(profile["phone"])
    request = RequestInfo(
        run_id=f"r_{uuid.uuid4().hex[:12]}",
        thread_id=thread_id_for(idempotency_key(phone, shop_url, message)),
        user=User(name=str(profile.get("name", "")), phone=phone),
        store=Store(name=store_name or load_settings().store_name or urlparse(shop_url).netloc or shop_url,
                    base_url=shop_url.rstrip("/")),
        limits=limits or Limits.from_settings(),
    )
    return RunRequest(
        request=request,
        plan=_plan_from(update),
        plan_history=[PlanHistoryEntry(source="planner", diff="initial", reasoning=update.reasoning)],
        payment_status="ready" if update.intent == "buy" else "not_allowed",
    )


def diff_plans(before: Plan, after: Plan) -> PlanDiff:
    old = {item.key(): item for item in before.items}
    new = {item.key(): item for item in after.items}
    return PlanDiff(
        intent=(before.intent, after.intent) if before.intent != after.intent else None,
        items_added=[new[k] for k in new if k not in old],
        items_removed=[old[k] for k in old if k not in new],
        items_changed=[ItemChange(name=k, before=old[k], after=new[k]) for k in new if k in old and old[k] != new[k]],
        max_budget_inr=(before.max_budget_inr, after.max_budget_inr)
        if before.max_budget_inr != after.max_budget_inr else None,
        questions_added=[q for q in after.questions if q not in before.questions],
    )


def apply_plan_update(run: RunRequest, update: PlanUpdate, source: PlanSource = "reply") -> tuple[RunRequest, PlanDiff]:
    """Rules: ARCHITECTURE §5.2. Returns a new RunRequest; `request` is never touched."""
    new_plan = _plan_from(update)
    diff = diff_plans(run.plan, new_plan)
    approval, payment_status = run.approval, run.payment_status

    if update.intent != "buy":
        approval = None
        payment_status = "not_allowed" if run.payment_status == "not_allowed" else "declined"
    elif run.payment_status == "not_allowed":
        new_plan = new_plan.model_copy(update={"intent": run.plan.intent})  # cannot be upgraded to a purchase
    elif diff.items_differ and run.payment_status not in ("paid", "paying"):
        approval, payment_status = None, "ready"

    entry = PlanHistoryEntry(source=source, diff=diff, reasoning=update.reasoning, decision_on_total=update.decision_on_total)
    updated = run.model_copy(
        update={
            "plan": new_plan,
            "plan_history": [*run.plan_history, entry],
            "approval": approval,
            "payment_status": payment_status,
        }
    )
    return RunRequest.model_validate(updated.model_dump()), diff


def plan_changes(run: RunRequest) -> int:
    return sum(1 for e in run.plan_history if isinstance(e.diff, PlanDiff) and e.diff.items_differ)


def payment_allowed(run: RunRequest) -> bool:
    """ARCHITECTURE §5.2 payment rule."""
    return (
        run.payment_status == "approved"
        and run.approval is not None
        and run.checkout is not None
        and run.approval.amount_inr == run.checkout.total_inr
        and run.approval.fingerprint == run.checkout.fingerprint
    )


EXPORTED = (PlanUpdate, RunRequest, RunnerReport, SummaryFacts, PayOutcome, RunResult)


def json_schema() -> dict[str, Any]:
    return {
        "$comment": "Generated by `python -m agent.contract --schema`. Do not edit by hand.",
        "models": {model.__name__: model.model_json_schema() for model in EXPORTED},
    }


if __name__ == "__main__":
    if sys.argv[1:] != ["--schema"]:
        sys.exit("usage: python -m agent.contract --schema > docs/contract.schema.json")
    print(json.dumps(json_schema(), indent=2, ensure_ascii=False))
