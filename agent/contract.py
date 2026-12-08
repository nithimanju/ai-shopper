"""Run logic over the DTOs in agent.schemas: build, update and check the RunRequest — ARCHITECTURE §5.

Schema export: python -m agent.contract --schema > docs/contract.schema.json
"""

from __future__ import annotations

import hashlib
import json
import sys
import uuid
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

from agent.schemas import (
    ItemChange,
    Limits,
    PayOutcome,
    Plan,
    PlanDiff,
    PlanHistoryEntry,
    PlanSource,
    PlanUpdate,
    RequestInfo,
    RunnerReport,
    RunRequest,
    RunResult,
    Store,
    SummaryFacts,
    User,
)
from agent.settings import Config, load_settings


def idempotency_key(phone: str, shop_url: str, message: str) -> str:
    return f"{phone}|{shop_url.rstrip('/')}|{' '.join(message.split())}"


def thread_id_for(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_run_id() -> str:
    return f"r_{uuid.uuid4().hex[:12]}"


def _plan_from(update: PlanUpdate) -> Plan:
    return Plan(intent=update.intent, items=update.items, max_budget_inr=update.max_budget_inr, questions=update.questions)


def resolve_store_name(shop_url: str, config: Config | None = None) -> str:
    """SHOPPER_STORE_NAME if set, else the shop URL's host."""
    config = config or load_settings()
    return config.store_name or urlparse(shop_url).netloc or shop_url


def new_run_request(
    update: PlanUpdate,
    profile: Mapping[str, Any],
    shop_url: str,
    message: str,
    *,
    store_name: str | None = None,
    limits: Limits | None = None,
    config: Config | None = None,
    run_id: str | None = None,
) -> RunRequest:
    """User details come from the chat profile; the planner's `decision_on_total` is ignored."""
    phone = str(profile["phone"])
    request = RequestInfo(
        run_id=run_id or new_run_id(),
        thread_id=thread_id_for(idempotency_key(phone, shop_url, message)),
        user=User(name=str(profile.get("name", "")), phone=phone),
        store=Store(name=store_name or resolve_store_name(shop_url, config), base_url=shop_url.rstrip("/")),
        limits=limits or Limits.from_settings(config),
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
