"""RunRequest — the run's single source of truth, written only by code — ARCHITECTURE §5.2."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent.schemas.common import FROZEN, STRICT, PaymentStatus, RunStatus, Rupees
from agent.schemas.page import PayOutcome, SummaryLine
from agent.schemas.plan import Plan, PlanHistoryEntry
from agent.settings import Config, load_settings


class User(BaseModel):
    model_config = FROZEN

    name: str
    phone: str = Field(min_length=1)


class Store(BaseModel):
    model_config = FROZEN

    name: str
    base_url: str


class Limits(BaseModel):
    model_config = FROZEN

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
    model_config = FROZEN

    run_id: str
    thread_id: str
    user: User
    store: Store
    limits: Limits = Field(default_factory=Limits.from_settings)


class Checkout(BaseModel):
    model_config = STRICT

    lines: list[SummaryLine]
    delivery_inr: Rupees
    total_inr: Rupees
    fingerprint: str = Field(min_length=1, description="Computed by code from page text, never by a model.")


class Approval(BaseModel):
    model_config = STRICT

    amount_inr: Rupees
    fingerprint: str = Field(min_length=1)
    reply_text: str


class PaymentAttempt(BaseModel):
    model_config = STRICT

    n: int = Field(ge=1)
    amount: Rupees
    outcome: PayOutcome | None = None  # None = clicked, result not seen yet (never re-pay on resume)


class Order(BaseModel):
    model_config = STRICT

    id: str
    total_inr: Rupees
    status: str


class Payment(BaseModel):
    model_config = STRICT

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
