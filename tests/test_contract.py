"""agent.domain.contract + agent.schemas: RunRequest is the single source of truth; only code moves money-related fields."""

import json

import pytest
from pydantic import ValidationError

from agent.domain import contract as c
from agent import schemas as s

PROFILE = {"name": "Asha", "phone": "9000000001"}
SHOP = "http://127.0.0.1:5050"
MESSAGE = "get me a litre of milk please"


def plan_update(**overrides) -> s.PlanUpdate:
    fields = {
        "reasoning": "\"get me\" asks to obtain an item, so buy.",
        "intent": "buy",
        "items": [{"name": "milk", "qty": 1, "uom": "L"}],
    }
    return s.PlanUpdate.model_validate({**fields, **overrides})


def buy_run() -> s.RunRequest:
    return c.new_run_request(plan_update(), PROFILE, SHOP, MESSAGE)


def at_summary(run: s.RunRequest, total=93, fingerprint="fp-93") -> s.RunRequest:
    checkout = s.Checkout(lines=[{"name": "Toned Milk 1 L", "qty": 1, "line_total_inr": total - 25}],
                          delivery_inr=25, total_inr=total, fingerprint=fingerprint)
    return run.model_copy(update={"checkout": checkout, "status": "at_summary"})


def approved(run: s.RunRequest, amount=93, fingerprint="fp-93") -> s.RunRequest:
    approval = s.Approval(amount_inr=amount, fingerprint=fingerprint, reply_text="go ahead")
    return s.RunRequest.model_validate({**run.model_dump(), "approval": approval.model_dump(), "payment_status": "approved"})


# --- new_run_request -------------------------------------------------------


def test_buy_starts_ready_and_lookup_starts_not_allowed():
    assert buy_run().payment_status == "ready"
    for intent in ("lookup", "question"):
        run = c.new_run_request(plan_update(intent=intent), PROFILE, SHOP, MESSAGE)
        assert run.payment_status == "not_allowed"


def test_user_details_come_from_profile_and_thread_id_is_stable():
    run = buy_run()
    assert run.request.user == s.User(name="Asha", phone="9000000001")
    assert run.request.store.base_url == SHOP
    again = c.new_run_request(plan_update(), PROFILE, SHOP + "/", "get me  a litre of milk please")
    assert run.request.thread_id == again.request.thread_id     # same user + store + message
    assert run.request.run_id != again.request.run_id            # but a new run
    assert len(run.request.thread_id) == 64
    assert run.plan_history[0].diff == "initial"


def test_planner_decision_on_total_is_ignored():
    run = c.new_run_request(plan_update(decision_on_total="approve"), PROFILE, SHOP, MESSAGE)
    assert run.approval is None and run.payment_status == "ready"


# --- validators -----------------------------------------------------------


def test_request_is_immutable():
    run = buy_run()
    with pytest.raises(ValidationError):
        run.request.user = s.User(name="Mallory", phone="1")
    with pytest.raises(ValidationError):
        run.request.limits.max_otps = 9


@pytest.mark.parametrize("bad", [{"max_budget_inr": 9.5}, {"max_budget_inr": -1},
                                 {"items": [{"name": "milk", "qty": 1, "per_item_budget_inr": 60.5}]},
                                 {"items": [{"name": "milk", "qty": 0}]}, {"items": [{"name": "", "qty": 1}]},
                                 {"intent": "purchase"}, {"surprise": True}])
def test_plan_update_rejects_bad_values(bad):
    with pytest.raises(ValidationError):
        plan_update(**bad)


def test_lookup_cannot_hold_a_payment_status():
    run = c.new_run_request(plan_update(intent="lookup"), PROFILE, SHOP, MESSAGE)
    with pytest.raises(ValidationError):
        run.payment_status = "approved"
    with pytest.raises(ValidationError):
        s.RunRequest.model_validate({**run.model_dump(), "payment_status": "ready"})


def test_approved_requires_an_approval():
    with pytest.raises(ValidationError):
        s.RunRequest.model_validate({**buy_run().model_dump(), "payment_status": "approved"})


# --- apply_plan_update ------------------------------------------------------


def test_reply_without_changes_keeps_approval_and_records_history():
    run = approved(at_summary(buy_run()))
    new, diff = c.apply_plan_update(run, plan_update(reasoning="\"ok\" agrees.", decision_on_total="approve"))
    assert diff.empty
    assert new.approval == run.approval and new.payment_status == "approved"
    assert new.plan_history[-1].source == "reply" and new.plan_history[-1].decision_on_total == "approve"
    assert new.request == run.request


def test_item_change_clears_approval_and_is_recorded():
    run = approved(at_summary(buy_run()))
    update = plan_update(items=[{"name": "Milk", "qty": 2, "uom": "L"}, {"name": "bread", "qty": 1, "uom": "pack"}],
                         decision_on_total="undecided")
    new, diff = c.apply_plan_update(run, update)
    assert [i.name for i in diff.items_added] == ["bread"]
    assert diff.items_changed[0].before.qty == 1 and diff.items_changed[0].after.qty == 2
    assert new.approval is None and new.payment_status == "ready"
    assert c.plan_changes(new) == 1
    assert new.request == run.request


def test_silently_dropped_item_is_detected():
    run = at_summary(c.new_run_request(
        plan_update(items=[{"name": "milk", "qty": 1, "uom": "L"}, {"name": "bread", "qty": 1}]), PROFILE, SHOP, MESSAGE))
    new, diff = c.apply_plan_update(run, plan_update(decision_on_total="approve"))   # bread missing
    assert [i.name for i in diff.items_removed] == ["bread"]
    assert new.payment_status == "ready" and new.approval is None


def test_budget_from_reply_is_applied_but_does_not_clear_payment_by_itself():
    run = at_summary(buy_run())
    new, diff = c.apply_plan_update(run, plan_update(max_budget_inr=90, decision_on_total="approve"))
    assert diff.max_budget_inr == (None, 90)
    assert new.plan.max_budget_inr == 90 and new.payment_status == "ready"   # routing compares 93 > 90


def test_intent_away_from_buy_declines():
    new, _ = c.apply_plan_update(approved(at_summary(buy_run())), plan_update(intent="lookup"))
    assert new.payment_status == "declined" and new.approval is None


def test_not_allowed_is_permanent():
    run = c.new_run_request(plan_update(intent="lookup"), PROFILE, SHOP, MESSAGE)
    new, _ = c.apply_plan_update(run, plan_update(intent="buy", decision_on_total="approve"))
    assert new.payment_status == "not_allowed"
    assert new.plan.intent == "lookup"


# --- payment_allowed --------------------------------------------------------


def test_payment_allowed_only_with_matching_total_and_fingerprint():
    run = at_summary(buy_run())
    assert not c.payment_allowed(run)                                   # not approved
    assert c.payment_allowed(approved(run))
    assert not c.payment_allowed(approved(at_summary(buy_run(), total=103)))          # price changed
    assert not c.payment_allowed(approved(at_summary(buy_run(), fingerprint="fp-other")))  # cart changed
    assert not c.payment_allowed(approved(buy_run()))                   # no checkout read yet


# --- serialisation ------------------------------------------------------------


def _only_builtins(value) -> bool:
    if isinstance(value, dict):
        return all(isinstance(k, (str, int)) and _only_builtins(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return all(_only_builtins(v) for v in value)
    return value is None or isinstance(value, (str, int, float, bool))


def test_run_round_trips_and_state_has_no_pydantic_objects():
    run, _ = c.apply_plan_update(approved(at_summary(buy_run())),
                                 plan_update(items=[{"name": "milk", "qty": 2, "uom": "L"}]))
    run = run.model_copy(update={"asks_for_total": {93: 1}})
    dumped = run.model_dump()
    state = {"message": MESSAGE, "run": dumped, "actions": [], "memory": [], "decision_trail": []}
    assert _only_builtins(state)
    assert s.RunRequest.model_validate(dumped) == run
    assert s.RunRequest.model_validate(json.loads(run.model_dump_json())) == run   # JSON turns int keys into str

    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    serde = JsonPlusSerializer()
    assert serde.loads_typed(serde.dumps_typed(state)) == state


def test_json_schema_export():
    schema = c.json_schema()
    assert set(schema["models"]) == {"PlanUpdate", "RunRequest", "RunnerReport", "ActionRecord", "MemoryItem"}
    plan_update_schema = schema["models"]["PlanUpdate"]
    assert plan_update_schema["required"][:2] == ["reasoning", "intent"]
