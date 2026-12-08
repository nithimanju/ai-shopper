"""What the user wants: the model's proposal (PlanUpdate) and the applied plan with its history — ARCHITECTURE §5.1."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from agent.schemas.common import STRICT, DecisionOnTotal, Intent, Item, PlanSource, Rupees


class PlanUpdate(BaseModel):
    """Returned by the planner and the reply classifier (same format)."""

    model_config = STRICT

    reasoning: str = Field(description="Written first; quotes the deciding words.")
    intent: Intent
    items: list[Item] = Field(default_factory=list)
    max_budget_inr: Rupees | None = None
    questions: list[str] = Field(default_factory=list)
    decision_on_total: DecisionOnTotal | None = Field(
        default=None, description="Replies only; null for the first message."
    )


class Plan(BaseModel):
    model_config = STRICT

    intent: Intent
    items: list[Item] = Field(default_factory=list)
    max_budget_inr: Rupees | None = None
    questions: list[str] = Field(default_factory=list)


class ItemChange(BaseModel):
    model_config = STRICT

    name: str
    before: Item | None
    after: Item | None


class PlanDiff(BaseModel):
    model_config = STRICT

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
    model_config = STRICT

    source: PlanSource
    diff: PlanDiff | Literal["initial"]
    reasoning: str
    decision_on_total: DecisionOnTotal | None = None
