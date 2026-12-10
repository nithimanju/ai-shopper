"""Crash-after-yes resume with the SQLite checkpointer, on the real FreshCart (scripted models, no API calls).

A "crash" is the scripted runner raising at a chosen moment; run() then fails like a killed process would leave
it (the last finished step is saved). Calling run() again with the same message resumes in a fresh browser.
"""

import pytest

from agent import main
from agent.llm import llm
from agent.settings import Config
from tests.harness import MILK, RecordingChat, plan_json, policy, reply_json, then

MESSAGE = "order 1 L milk"


class Crash(RuntimeError):
    pass


def crash(_):
    raise Crash("process died")


def config(tmp_path):
    return Config.model_validate({"SHOPPER_CHECKPOINTER": "sqlite", "SHOPPER_CHECKPOINT_DB": str(tmp_path / "c.db")})


def run_once(shop, cfg, navigator, structured=(), replies=()):
    chat = RecordingChat(otp_replies=[shop.latest_otp] * 3, approval_replies=list(replies))
    models = llm.fake_models([plan_json("buy", MILK), *structured], navigator=[navigator] * 40)
    state = main.run_with(MESSAGE, chat, shop.url, config=cfg, models=models)
    return state, chat, models


def crash_when(condition):
    return then((condition, crash))


def test_crash_after_yes_resumes_and_pays_once_without_asking_again(shop, tmp_path):
    shop.reset()
    cfg = config(tmp_path)
    with pytest.raises(Crash):
        run_once(shop, cfg, crash_when(lambda b: b.approved), [reply_json("approve", MILK)], ["yes"])
    assert shop.orders() == []

    state, chat, models = run_once(shop, cfg, policy)  # same message: same thread, fresh browser
    assert state["runner_report"]["kind"] == "done"
    assert chat.approvals == [] and [o["total"] for o in shop.orders()] == [93]   # paid once, not asked again
    assert [a for _, a in chat.qrs] == [93]
    assert models.chat_model("anthropic", "reasoning").calls == []                # no planner on resume
    assert any(m["kind"] == "restart" for m in state["memory"])


def test_crash_after_the_pay_request_never_pays_again(shop, tmp_path):
    shop.reset()
    cfg = config(tmp_path)
    with pytest.raises(Crash):
        run_once(shop, cfg, crash_when(lambda b: b.path.startswith("/payment/")),
                 [reply_json("approve", MILK)], ["yes"])
    assert len(shop.orders()) == 1

    state, chat, _ = run_once(shop, cfg, policy)
    assert state["runner_report"]["kind"] == "blocked" and len(shop.orders()) == 1
    assert "did not pay again" in chat.said[-1] and "check your orders" in chat.said[-1]


def test_a_refused_payment_before_the_crash_does_not_block_paying(shop, tmp_path):
    shop.reset(pay_fail_once=True)
    cfg = config(tmp_path)
    with pytest.raises(Crash):
        run_once(shop, cfg, crash_when(lambda b: b.path == "/pay"), [reply_json("approve", MILK)], ["yes"])
    assert shop.orders() == []

    state, chat, _ = run_once(shop, cfg, policy)
    assert state["runner_report"]["kind"] == "done" and [o["total"] for o in shop.orders()] == [93]
    attempts = state["run"]["payment"]["attempts"]
    assert [a["refused"] for a in attempts] == [True, False] and chat.approvals == []


def test_a_finished_run_is_not_resumed(shop, tmp_path):
    shop.reset()
    cfg = config(tmp_path)
    first, _, _ = run_once(shop, cfg, policy, [reply_json("approve", MILK)], ["yes"])
    second, chat, models = run_once(shop, cfg, policy, [reply_json("approve", MILK)], ["yes"])
    assert first["runner_report"]["kind"] == second["runner_report"]["kind"] == "done"
    assert len(models.chat_model("anthropic", "reasoning").calls) == 2   # planned again, then the reply
    assert [o["total"] for o in shop.orders()] == [93, 93] and [a for a, _ in chat.approvals] == [93]


def test_memory_checkpointer_is_the_default():
    assert Config().checkpointer == "memory"  # the grader runs each scenario in a fresh process


def test_a_crash_after_paying_never_says_nothing_was_paid(shop):
    """Seen live (network outage after Pay): the apology must not claim "nothing was ordered or paid"."""
    shop.reset()
    chat = RecordingChat(otp_replies=[shop.latest_otp] * 3, approval_replies=["yes"])
    models = llm.fake_models([plan_json("buy", MILK), reply_json("approve", MILK)],
                             navigator=[crash_when(lambda b: b.path.startswith("/payment/"))] * 40)
    with pytest.raises(Crash):
        main.run_with(MESSAGE, chat, shop.url, config=Config(), models=models)
    assert len(shop.orders()) == 1 and chat.said[-1] == main.APOLOGY_AFTER_PAYMENT


def test_a_crash_before_paying_still_says_nothing_was_paid(shop):
    shop.reset()
    chat = RecordingChat(otp_replies=[shop.latest_otp] * 3, approval_replies=["yes"])
    models = llm.fake_models([plan_json("buy", MILK), reply_json("approve", MILK)],
                             navigator=[crash_when(lambda b: b.approved)] * 40)
    with pytest.raises(Crash):
        main.run_with(MESSAGE, chat, shop.url, config=Config(), models=models)
    assert shop.orders() == [] and chat.said[-1] == main.APOLOGY
