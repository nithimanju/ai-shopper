"""Runner tool arguments (DTOs the model fills in) — docs/ARCHITECTURE §9.2. Every tool carries `reasoning`."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from agent.schemas.common import STRICT, Rupees

_REASON = Field(description="One sentence: why this action, quoting the page text or plan field that led to it.")


class ClickArgs(BaseModel):
    model_config = STRICT
    element_id: int = Field(ge=1, description="Id from the latest observation.")
    reasoning: str = _REASON


class FillArgs(BaseModel):
    model_config = STRICT
    element_id: int = Field(ge=1, description="Id of a text box in the latest observation.")
    text: str = Field(description='Text to type. Exactly "{phone}" or "{otp}" makes code type the user\'s mobile '
                                  "number or the code the user gave; you never type those yourself.")
    reasoning: str = _REASON


class ScrollArgs(BaseModel):
    model_config = STRICT
    direction: Literal["up", "down"]
    reasoning: str = _REASON


class GotoArgs(BaseModel):
    model_config = STRICT
    path: str = Field(description="A path on this store, e.g. /cart. Other sites are refused.")
    reasoning: str = _REASON


class PriceQuote(BaseModel):
    model_config = STRICT
    item: str
    pack: str = ""
    price_inr: Rupees = Field(description="Price of one pack, exactly as shown.")
    packs: int = Field(default=1, ge=1, description="Packs needed for the plan quantity (2 L with 1 L packs → 2).")


class _ReportFields(BaseModel):
    model_config = STRICT
    message: str | None = Field(default=None, description="answered: one or two sentences for the user, every price "
                                "as digits with ₹. blocked: what stopped you. Otherwise null.")
    items: list[str] = Field(default_factory=list, description="unavailable: the plan items not sold here.")
    alternatives: list[str] = Field(default_factory=list, description="unavailable: close products you saw.")
    prices: list[PriceQuote] = Field(default_factory=list, description="answered: the prices you read.")
    reasoning: str = _REASON


class ReportArgs(_ReportFields):
    """Lookups and questions."""

    kind: Literal["answered", "unavailable", "blocked"]


class ReportBuyArgs(_ReportFields):
    """Purchases: `done` also sends the payment QR (code)."""

    kind: Literal["done", "unavailable", "blocked"]


class RequestArgs(BaseModel):
    model_config = STRICT
    what: Literal["otp", "approval"] = Field(description="otp: after the site sent a code. approval: on the payment "
                                                         "summary, before paying.")
    reasoning: str = _REASON


class ReadPlaybookArgs(BaseModel):
    model_config = STRICT
    section: str = Field(description="A section name from the playbook table of contents.")
    reasoning: str = _REASON
