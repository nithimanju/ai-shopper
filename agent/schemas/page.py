"""What the models read from the shop's pages — ARCHITECTURE §5.4."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from agent.schemas.common import STRICT, Rupees


class Element(BaseModel):
    """One interactive element the runner can act on, addressed by `id`."""

    model_config = STRICT

    id: int = Field(ge=1)
    role: str
    name: str
    context: str = ""


class Observation(BaseModel):
    """What the runner sees of the current page — docs/ARCHITECTURE §9.3."""

    model_config = STRICT

    url: str
    title: str = ""
    text: str = ""
    elements: list[Element] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class SignInPage(BaseModel):
    """What the sign-in reader sees: which form is shown and which element ids to use — docs/ARCHITECTURE §10."""

    model_config = STRICT

    reasoning: str
    kind: Literal["phone_form", "otp_form", "signed_in", "other"]
    input_id: int | None = Field(default=None, description="Text box for the phone number or the code.")
    submit_id: int | None = Field(default=None, description="Button that sends the form.")
    error: str | None = Field(default=None, description="Error text shown on the page, if any.")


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
