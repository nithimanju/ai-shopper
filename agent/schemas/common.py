"""Shared field types and the item DTO."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Rupees = Annotated[int, Field(ge=0, description="Whole rupees; no symbol, no decimals.")]
Intent = Literal["buy", "lookup", "question"]
Uom = Literal["pc", "pack", "g", "kg", "ml", "L"]
DecisionOnTotal = Literal["approve", "decline", "undecided"]
RunStatus = Literal["browsing", "at_summary", "answered", "unavailable", "blocked", "done"]
PaymentStatus = Literal[
    "not_allowed", "ready", "awaiting_approval", "approved", "paying", "paid", "declined", "no_answer", "over_budget"
]
PlanSource = Literal["planner", "reply"]

STRICT = ConfigDict(extra="forbid")
FROZEN = ConfigDict(extra="forbid", frozen=True)


class Item(BaseModel):
    model_config = STRICT

    name: str = Field(min_length=1, description="As a shopper would search for it: lowercase, singular, English.")
    qty: float = Field(gt=0, description="Number of units of `uom`, as the user said it.")
    uom: Uom | None = None
    per_item_budget_inr: Rupees | None = None

    def key(self) -> str:
        return " ".join(self.name.lower().split())
