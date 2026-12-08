"""What the models read from the shop's pages — ARCHITECTURE §5.4."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from agent.schemas.common import STRICT, Rupees


class RunnerReport(BaseModel):
    model_config = STRICT

    reasoning: str
    kind: Literal["at_summary", "answered", "unavailable", "needs_signin", "blocked"]
    answer: str | None = None
    prices: list[dict[str, Any]] = Field(default_factory=list)
    unavailable_items: list[str] = Field(default_factory=list)


class SummaryLine(BaseModel):
    model_config = STRICT

    name: str
    qty: float = Field(gt=0)
    line_total_inr: Rupees


class SummaryFacts(BaseModel):
    model_config = STRICT

    lines: list[SummaryLine]
    delivery_inr: Rupees
    total_inr: Rupees
    pay_button_text: str


class PayOutcome(BaseModel):
    model_config = STRICT

    reasoning: str
    kind: Literal["qr_shown", "total_changed", "gateway_error", "otp_required", "signed_out", "unknown"]
    new_total_inr: Rupees | None = None
