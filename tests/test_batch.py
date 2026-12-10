"""Queued actions per page (D-43, issue #34) on the real FreshCart, scripted models (no API calls)."""

from agent.schemas import Element, Observation
from agent.settings import Config
from tests.harness import MILK, Brief, call, go, plan_json, policy, queue, reply_json, results, then

FOUR = Config.model_validate({"SHOPPER_MAX_ACTIONS_PER_STEP": "4"})
LOOKUP = plan_json("lookup", MILK)


def navigator_calls(models):
    return len(models.chat_model("anthropic", "navigator").calls)


def test_search_box_and_button_run_from_one_reply(shop):
    nav = [call("goto", path="/"),
           lambda m: queue(call("fill", element_id=Brief(m).el("textbox", "Search"), text="milk"),
                           call("click", element_id=Brief(m).el("button", "^Search$"))),
           call("report", kind="answered", message="A 1 L pack of toned milk costs ₹68.")]
    state, _, report, _, models = go(shop, plan=LOOKUP, navigator=nav, config=FOUR)
    found = results(state)
    assert report.kind == "answered" and navigator_calls(models) == 3   # 4 actions, 3 model calls
    assert found[1] == "no visible change" and "now at /?q=milk" in found[2]   # typed (text boxes never echo), then searched


def test_add_twice_survives_the_reload_by_finding_the_same_element(shop):
    add = lambda m: call("click", element_id=Brief(m).el("button", "Add to cart", "Toned Milk"))  # noqa: E731
    nav = [call("goto", path="/?q=milk"), lambda m: queue(add(m), add(m)), call("goto", path="/cart"),
           call("report", kind="blocked", message="stop")]
    state, *_ = go(shop, plan=plan_json("buy", [{"name": "milk", "qty": 2, "uom": "L"}]), navigator=nav, config=FOUR)
    found = results(state)
    assert "Cart (1)" in found[1] and "Cart (2)" in found[2]        # second click re-found after the reload


def test_an_action_for_the_next_page_is_skipped_not_attempted(shop):
    nav = [call("goto", path="/?q=milk"),
           lambda m: call("click", element_id=Brief(m).el("button", "Add to cart", "Toned Milk")),
           call("goto", path="/cart"),
           lambda m: queue(call("click", element_id=Brief(m).el("button", "Checkout")),
                           call("fill", element_id=1, text="{phone}")),
           call("report", kind="blocked", message="stop")]
    state, *_ = go(shop, plan=plan_json("buy", MILK), navigator=nav, config=FOUR)
    assert 'skipped: the page changes after "Checkout"' in results(state)


def test_request_ends_the_queue_and_pay_happens_once_after_the_answer(shop):
    ask_and_pay = lambda b: queue(call("request", what="approval"),  # noqa: E731
                                  call("click", element_id=b.el("button", "Pay")))
    nav = then((lambda b: b.total is not None and not b.approved, ask_and_pay))
    state, _, report, chat, _ = go(shop, replies=["yes"], structured=[reply_json("approve", MILK)], navigator=nav,
                                   config=FOUR)
    assert "skipped: waiting for the user" in results(state)
    assert report.kind == "done" and [a for a, _ in chat.approvals] == [93] and len(shop.orders()) == 1


def test_a_payment_ends_the_queue(shop):
    pay_and_report = lambda b: queue(call("click", element_id=b.el("button", "Pay")),  # noqa: E731
                                     call("report", kind="done"))
    nav = then((lambda b: b.approved, pay_and_report))
    state, _, report, _, _ = go(shop, replies=["yes"], structured=[reply_json("approve", MILK)], navigator=nav,
                                config=FOUR)
    assert "skipped: a payment was sent" in results(state) and report.kind == "done" and len(shop.orders()) == 1


def test_each_queued_action_counts_against_the_step_cap(shop):
    cap = Config.model_validate({"SHOPPER_MAX_ACTIONS_PER_STEP": "4", "SHOPPER_MAX_RUNNER_STEPS": "2"})
    nav = [call("goto", path="/?q=milk"),
           lambda m: queue(call("click", element_id=Brief(m).el("button", "Add to cart", "Toned Milk")),
                           call("click", element_id=Brief(m).el("button", "Add to cart", "Toned Milk")))]
    _, _, report, _, _ = go(shop, plan=plan_json("buy", MILK), navigator=nav, config=cap)
    assert report.kind == "blocked" and "Step limit" in report.reasoning


def test_with_a_limit_of_one_only_the_first_call_runs(shop):
    nav = [queue(call("goto", path="/cart"), call("goto", path="/")), call("report", kind="answered", message="₹68.")]
    state, *_ = go(shop, plan=LOOKUP, navigator=nav, config=Config.model_validate({"SHOPPER_MAX_ACTIONS_PER_STEP": "1"}))
    assert "only the first of several tool calls ran" in results(state)[0] and len(results(state)) == 1


def test_full_purchase_still_passes_with_queuing_enabled(shop):
    _, _, report, chat, _ = go(shop, replies=["yes"], structured=[reply_json("approve", MILK)], navigator=policy,
                               config=FOUR)
    assert report.kind == "done" and [a for a, _ in chat.approvals] == [93] and len(shop.orders()) == 1


def test_target_check_remaps_and_never_guesses():
    from agent.nodes.tool_exec import _still_valid
    seen = {"role": "button", "name": "Add to cart", "context": "Milk ₹68"}
    q = {"name": "click", "args": {"element_id": 4}, "target": seen}
    url = "http://s/?q=milk"
    moved = Observation(url=url, elements=[Element(id=9, role="button", name="Add to cart", context="Milk ₹68")])
    assert _still_valid(q, moved, url) == (None, {**q, "args": {"element_id": 9}})
    twice = Observation(url=url, elements=[Element(id=i, role="button", name="Add to cart", context="Milk ₹68")
                                           for i in (3, 4)])
    assert _still_valid(q, twice, url)[0] == "skipped: its element is not unique on the page"
    assert _still_valid(q, Observation(url=url), url)[0] == "skipped: its element is no longer on the page"
    assert _still_valid(q, moved, "http://s/cart")[0] == "skipped: the page changed"
