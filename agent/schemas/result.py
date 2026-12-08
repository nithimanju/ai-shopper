"""RunResult — what a finished run reports — ARCHITECTURE §5.3."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from agent.schemas.common import STRICT
from agent.schemas.plan import PlanHistoryEntry
from agent.schemas.run import Order, PaymentAttempt


class RunResult(BaseModel):
    model_config = STRICT

    run_id: str
    status: Literal["paid", "answered", "declined", "no_answer", "over_budget", "unavailable", "blocked", "failed"]
    answer: str | None = None
    order: Order | None = None
    approvals: list[dict[str, Any]] = Field(default_factory=list)
    otps_requested: int = 0
    pay_attempts: list[PaymentAttempt] = Field(default_factory=list)
    plan_history: list[PlanHistoryEntry] = Field(default_factory=list)
    decision_trail: list[dict[str, Any]] = Field(default_factory=list)
