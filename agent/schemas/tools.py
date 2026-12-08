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
    text: str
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
    price_inr: Rupees


class ReportAnswerArgs(BaseModel):
    model_config = STRICT
    answer: str = Field(description="One or two sentences for the user; every price as digits with ₹.")
    prices: list[PriceQuote] = Field(default_factory=list)
    reasoning: str = _REASON


class ReportUnavailableArgs(BaseModel):
    model_config = STRICT
    items: list[str] = Field(min_length=1)
    alternatives: list[str] = Field(default_factory=list)
    reasoning: str = _REASON


class ReportNeedsSigninArgs(BaseModel):
    model_config = STRICT
    reasoning: str = _REASON


class ReportBlockedArgs(BaseModel):
    model_config = STRICT
    reason: str
    reasoning: str = _REASON


class ReportAtSummaryArgs(BaseModel):
    model_config = STRICT
    reasoning: str = _REASON
