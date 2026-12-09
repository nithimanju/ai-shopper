# AI-Shopper — Architecture

> **One approval, one run.** A purchase asks the user once, at the payment step, with the exact total — and the same browser run pays on a yes.

Engineering reference for the project: problem, principles, the LangGraph run graph, every node and its interface, failure handling, risks, testing, metrics and stack. Why each choice was made (and what was proposed vs. decided) is in [DECISIONS.md](DECISIONS.md). Task-level work is in GitHub issues #1–#21 (Project 10).

**Framework:** the run is a **LangGraph** `StateGraph`; model calls go through **LangChain** (`ChatAnthropic`, structured output, tool binding). Routing between nodes — and every decision about money — is plain Python.

---

## 1. Problem

Ozyn uses two agents for buying: a **planner** that chats with the user and writes a brief, and a **browser agent** that works the website. Ordering 1 L of milk took 2–7 runs and 2 OTPs and bought nothing:

| Failure | What happened | Root cause |
|---|---|---|
| **A** | "Stop before paying" → on "yes" a *new run* paid: new sign-in, new OTP, new cart | Approval modelled as the **end** of a run |
| **B** | "Go to the payment summary and ask to approve" → agent stopped at every approval | Payment permission lived in **prose** |
| **C** | Keyword list misread 3/5 lookups ("check the price of…") as purchases | Intent decided by **keywords** |

Also hard: sites differ, replies are free text ("ok", "wait, how much?", "yes but only under ₹90"), runs can crash after approval, some tasks must never pay.

---

## 2. Design principles

1. **The LLM perceives and talks; deterministic code owns money.** Models read pages and understand language. Routing functions (plain Python) decide when payment happens.
2. **Permission is data, never prose.** `payment.mode` is derived in code from `intent`. No prompt says "stop" or "approve".
3. **Capabilities, not instructions.** Paying is a **graph node**, never a runner tool. For `lookup`/`question` intents no edge leads to `payment`.
4. **Approval is an interrupt inside the run, not its end.** The graph pauses, the driver asks the user, the *same* graph resumes in the *same* browser.
5. **One browser context per run**, owned by `run()` and passed to nodes as runtime context.
6. **A yes is bound to an exact amount and cart**, both computed by code from the page. Any change → new approval.
7. **The model extracts, code decides.** E.g. the model extracts "under ₹90"; code compares 93 > 90. Budgets are compared in code.
8. **Fail safe.** Ambiguity → no payment, say what happened.
9. **Structural guards over prompt rules.** `/mock/*` is blocked at the network layer; tools run where Playwright can use them.
10. **State is serialisable; side effects are idempotent.** No Playwright objects in state; every chat side effect has a "done" marker so a re-run node never repeats it.

---

## 3. System context

```mermaid
flowchart LR
    U[User] -- message, replies, OTP --> C[Chat app<br/>chat.py / eval FakeUser]
    C <-- say / ask / request_otp /<br/>request_approval / send_payment_qr --> D[run() driver<br/>agent/main.py]
    D <-- invoke / interrupt / Command(resume) --> G[LangGraph run graph]
    G -- Playwright / Chromium<br/>(DOM + screenshots) --> S[FreshCart shop]
    G -- LangChain, primary --> L[Claude API]
    G -. fallback on provider errors .-> GM[Gemini API]
    G -- checkpoints --> K[(Checkpointer<br/>InMemorySaver / SqliteSaver)]
    E[Eval grader] -. chaos switches, reads orders/SMS .-> S
    E -. spawns one process per scenario .-> D
```

- The user is reached **only** through the 5 chat methods, and **only the driver** calls the blocking ones (`request_approval`, `request_otp`).
- The shop is seen **only** through the browser; `/mock/*` is for the grader.
- `run(message, chat, shop_url)` keeps its signature.

---

## 4. The run graph

```mermaid
flowchart TB
    START((START)) --> planner
    planner --> runner
    runner -- tool calls --> tool_exec
    tool_exec -- new observation --> runner
    runner -- route_after_runner --> R1{code}
    R1 -- answered / unavailable / blocked --> finish
    R1 -- needs_signin --> sign_in
    R1 -- at_summary AND intent=buy --> verify_summary
    sign_in -- payment_status != paying --> runner
    sign_in -- payment_status = paying --> payment
    sign_in -- OTP not given / budget spent --> finish
    verify_summary -- route_after_summary --> R2{code}
    R2 -- over budget / cart still ≠ plan --> finish
    R2 -- cart ≠ plan (fix once) --> runner
    R2 -- approval still valid --> payment
    R2 -- needs approval --> approval
    approval -- interrupt: approval --> classify_reply
    classify_reply -- PlanUpdate applied --> R3{code}
    R3 -- approve + budgets ok --> payment
    R3 -- items changed --> runner
    R3 -- question --> answer_question --> approval
    R3 -- undecided (re-ask ≤1) --> approval
    R3 -- decline / no answer / over budget --> finish
    payment --> pay_outcome
    pay_outcome -- route_after_outcome --> R4{code}
    R4 -- qr_shown --> send_qr --> finish
    R4 -- total_changed --> verify_summary
    R4 -- gateway_error ≤2 / otp_required --> payment
    R4 -- signed_out --> sign_in
    R4 -- unknown --> finish
    finish --> END((END))
```

**Happy path (buy 1 L milk):** `planner → runner ⇄ tool_exec → sign_in → runner ⇄ tool_exec → verify_summary → approval (interrupt) → classify_reply → payment → pay_outcome → send_qr → finish`. One graph thread, one browser context.

**Lookup:** `planner → runner ⇄ tool_exec → finish`. `payment` is unreachable.

**Built so far:** `agent/graph/graph.py` wires `START → planner → runner ⇄ tool_exec → END` (`route_after_tool_exec` in `agent/routing.py`: any runner report → END for now). `agent/main.py` `run()` builds the `RunContext` with a `BrowserPort` (an empty `FakeBrowser` until the Playwright session lands, §9.0), merges the tracing config (§12.4) with `thread_id` and `recursion_limit`, invokes the graph, replies from the runner's report (answer / unavailable / blocked, else a placeholder), apologises on any error, and flushes traces in `finally`. Verified live: real Claude plans, then drives the fake store to a priced lookup answer and, for a buy, to the payment summary without paying.

### 4.1 Node table

All nodes read and update one object, `RunRequest` (§5.2), stored in `RunState["run"]`. Model outputs are **proposals** (`PlanUpdate`, `RunnerReport`, `PayOutcome`); code applies them to `RunRequest`.

| Node | LLM? | Reads | Writes (code applies) | User interaction |
|---|---|---|---|---|
| `planner` | ✅ `PlanUpdate` (none for an empty message → intent `question`) | message | `request`, `plan`, `plan_history`, `payment_status` (`not_allowed` unless intent is `buy`), trail entry | — |
| `runner` | ✅ `bind_tools` (no parallel calls) | `plan`, last observation | messages, `RunnerReport` → `status` | — |
| `tool_exec` | — | tool calls | observation (auto after every action) | — |
| `sign_in` | ✅ small (find fields) | page, `request.user.phone` | `otps_requested` | **interrupt `otp`** |
| `verify_summary` | ✅ `SummaryFacts`, **cross-checked by code** | page | `checkout` (lines, delivery, total, fingerprint by code), `status=at_summary` | — |
| `approval` | — | `checkout` | `payment_status=awaiting_approval`, `asks_for_total` (pure interrupt node) | **interrupt `approval`** |
| `classify_reply` | ✅ `PlanUpdate` (skipped when reply is `None`) | reply, current `plan`, `checkout` | `plan`, `plan_history`, `approval`, `payment_status` | — |
| `answer_question` | ✅ short answer **+ code-appended ₹ breakdown** | `plan.questions`, `checkout` | `said[]` | `say` (marker) |
| `payment` | — | `approval`, `checkout`, page | `payment.attempts[]`, `payment_status=paying` | **interrupt `otp`** if site asks |
| `pay_outcome` | ✅ `PayOutcome` + URL/HTTP check | page | `payment.order`, `payment_status`, `status` | — |
| `send_qr` | — | `payment.order`, page | `payment.qr_sent` | `send_payment_qr` once |
| `finish` | — | `RunRequest` | `RunResult` | `say` final message (marker) |

### 4.2 Routing functions (`agent/routing.py`, pure Python — the money rules)

All functions read `RunRequest` only.

| Function | Reads | Rules |
|---|---|---|
| `route_after_runner` | `plan.intent`, `status` | intent `lookup`/`question` → `finish` whatever the report says; `needs_signin` → `sign_in`; `at_summary` and intent `buy` → `verify_summary` |
| `route_after_summary` | `checkout`, `plan`, `approval` | cart lines ≠ `plan.items` → `runner` once to fix the cart, then `finish` (blocked); total > `plan.max_budget_inr` or a line > its `per_item_budget_inr` → `finish` (`over_budget`, no ask); `approval` matches total + fingerprint → `payment`; else `approval` |
| `route_after_reply` | reply, `plan_history[-1]`, `checkout`, `asks_for_total` | see §8.3 |
| `route_after_outcome` | `payment` | see §7 |
| `route_after_sign_in` | `payment_status`, result | `paying` → `payment`; otherwise → `runner`; failure → `finish` |

---

## 5. Contract

Answers brief question 1. Two kinds of data:

- **`PlanUpdate`** — what a model proposes about the user's wishes, from the first message *and* from every reply to the approval question. Same format both times.
- **`RunRequest`** — the single object the run works on. Built and updated **only by code**, from `PlanUpdate`s and from what code reads on the page.

### 5.1 PlanUpdate (what the planner and the reply classifier return)

```jsonc
{
  "reasoning": "\"get me\" asks to obtain an item, so buy. \"a litre\" gives 1 L; no budget stated.",  // written first; logged, never branched on
  "intent": "buy",                          // "buy" | "lookup" | "question"
  "items": [
    { "name": "milk", "qty": 1, "uom": "L", "per_item_budget_inr": null }
  ],
  "max_budget_inr": null,                   // user-stated cap for the whole order
  "questions": [],                          // what the user wants to know
  "decision_on_total": null                 // replies only: "approve" | "decline" | "undecided"; null for the first message
}
```

- **Planner** ([planner.md](../agent/prompts/planner.md)) gets the first message; `decision_on_total` is always `null`.
- **Reply classifier** (`reply.md`, #9) gets the reply plus the current plan and the total being asked about, and returns the **full** updated plan. Examples: "go ahead" → plan unchanged, `approve`; "yes, but only if under ₹90" → `max_budget_inr: 90`, `approve`; "make it 2" → items updated, `undecided`; "is delivery included?" → `questions: [...]`, `undecided`; "no, leave it" → `decline`.
- There is no free-text goal field: a model-written summary would be one more place for invented details.

### 5.2 RunRequest (the run's single source of truth)

```jsonc
{
  "request": {                               // fixed for the whole run; code only
    "run_id": "r_7f3c…",
    "thread_id": "sha256(idempotency_key)",  // LangGraph checkpoint key
    "user":   { "name": "Asha", "phone": "9000000001" },       // from chat.profile, never from a model
    "store":  { "name": "FreshCart", "base_url": "..." },
    "limits": { "max_runner_steps": 40, "max_otps": 2, "max_pay_attempts": 4, "max_plan_changes": 2, "wall_clock_s": 480 }
  },
  "plan": {                                  // from PlanUpdate, applied by code
    "intent": "buy", "items": [ {"name": "milk", "qty": 1, "uom": "L", "per_item_budget_inr": null} ],
    "max_budget_inr": null, "questions": []
  },
  "plan_history": [                          // code: every applied PlanUpdate and its diff
    {"source": "planner", "diff": "initial", "reasoning": "…"},
    {"source": "reply", "diff": "items: milk qty 1 → 2", "reasoning": "\"make it 2\" …"}
  ],
  "status": "at_summary",                    // code: browsing | at_summary | answered | unavailable | blocked | done
  "checkout": {                              // code, read from the page
    "lines": [ {"name": "Toned Milk 1 L", "qty": 1, "line_total_inr": 68} ],
    "delivery_inr": 25, "total_inr": 93, "fingerprint": "sha256(...)"
  },
  "payment_status": "awaiting_approval",     // code only: not_allowed | ready | awaiting_approval | approved | paying | paid | declined | no_answer | over_budget
  "approval": null,                          // code only: {"amount_inr": 93, "fingerprint": "…", "reply_text": "go ahead"}
  "asks_for_total": { "93": 1 },             // code: times request_approval was called per total
  "payment": { "attempts": [], "order": null, "qr_sent": false },   // code
  "otps_requested": 1
}
```

Rules (code):

- **`intent` ≠ `payment_status`.** `intent` is what the user wants (a model proposes it). `payment_status` is where the money stands (only code writes it). `intent` other than `buy` ⇒ `payment_status = not_allowed`, which no later step can change.
- **Payment rule:** `payment_status == "approved"` **and** `approval.amount_inr == checkout.total_inr` **and** `approval.fingerprint == checkout.fingerprint`.
- Any change to `plan.items` or a new total clears `approval` and sets `payment_status = ready`.
- `request` never changes after the planner step. Money is `int` rupees.
- `uom`: the runner maps the requested quantity/unit onto the shop's pack sizes; `route_after_summary` checks the cart against `plan.items`.

### 5.3 RunResult

```jsonc
{ "run_id": "…", "status": "paid",          // paid | answered | declined | no_answer | over_budget | unavailable | blocked | failed
  "answer": null, "order": {"id": "a1b2c3d4", "total_inr": 93, "status": "paid"},
  "approvals": [ {"amount_inr": 93, "reply": "Yes, go ahead", "decision_on_total": "approve"} ],
  "otps_requested": 1, "pay_attempts": [ {"n": 1, "amount": 93, "outcome": "qr_shown"} ],
  "plan_history": [ … ],
  "decision_trail": [                       // every model proposal with its reasoning, in order
    {"node": "planner",        "decision": "buy",      "reasoning": "\"get me\" asks to obtain an item…", "provider": "anthropic"},
    {"node": "classify_reply", "decision": "approve",  "reasoning": "\"go ahead\" agrees to pay ₹93.",   "provider": "anthropic"},
    {"node": "pay_outcome",    "decision": "qr_shown", "reasoning": "URL /payment/<id> and a QR image.", "provider": "anthropic"}
  ] }
```

The decision trail answers "why did the agent classify it that way?" for every run. It is written to `runs/<run_id>/trail.jsonl`, printed by `--verbose`, and returned in `RunResult`.

### 5.4 Other model outputs (describe the page, not the user)

```text
SummaryFacts  { lines: [{name, qty, line_total_inr}], delivery_inr, total_inr, pay_button_text }
PayOutcome    { reasoning, kind: qr_shown|total_changed|gateway_error|otp_required|signed_out|unknown, new_total_inr }
RunnerReport  { reasoning, kind: at_summary|answered|unavailable|needs_signin|blocked, answer, prices, unavailable_items }
```

Every proposal that classifies or decides (`PlanUpdate`, `PayOutcome`, `RunnerReport`) has `reasoning` written first. `SummaryFacts` is extraction only.

### 5.5 How the run knows it may pay

| `plan.intent` | `payment_status` after planner | Runner tools | Path to `payment` |
|---|---|---|---|
| `lookup`, `question` | `not_allowed` (permanent) | act + `report_answer`, `report_unavailable`, `report_needs_signin`, `report_blocked` | none |
| `buy` | `ready` | + `report_at_summary` | only `verify_summary → approval → classify_reply` with `payment_status = approved`, gated by the payment rule |

---

## 6. State and runtime context

### 6.1 Graph state (`agent/state.py`) — serialisable dicts only

```python
class RunState(TypedDict, total=False):
    message: str                       # the user's first message
    run: dict                          # RunRequest.model_dump() — the single source of truth
    messages: Annotated[list, add_messages]   # runner conversation
    reply: str | None                  # latest resume value from the approval interrupt
    said: list[str]                    # idempotency markers for say()
    decision_trail: Annotated[list[dict], operator.add]   # {node, decision, reasoning, provider}
```

Everything about the order lives in `run`; the other keys are conversation plumbing. LangGraph's own checkpoint records which node is running, so `RunRequest` stores the **business status** (`status`, `payment_status`), never node names.

### 6.2 Runtime context (`agent/context.py`) — never checkpointed

`RunContext { chat, browser: BrowserSession, models: Models, shop_url, config: Config }`, passed with `graph.invoke(..., context=ctx)` and read in nodes via `runtime: Runtime[RunContext]`. Holds the Playwright page, the chat object and LangChain models. OTP values never enter state.

---

## 7. Payment, outcomes and the pay guard

### 7.1 `payment` node

1. Re-observe the page. If URL is already `/payment/<id>` → an order exists → **do not click**, go to `pay_outcome`.
2. **Pay guard (code) — the payment rule:** `payment_status == approved`; page total == `approval.amount_inr`; code fingerprint == `approval.fingerprint`; pay button shows the amount. Otherwise → `verify_summary`.
3. If the page asks for a payment OTP: send OTP, **interrupt `otp`**, fill it (reuse a code still inside its 120 s TTL on retries).
4. Append `{n, amount, outcome: None}` to `pay_attempts` (checkpointed), click once, wait for navigation.

### 7.2 `route_after_outcome`

| Outcome | Next | Re-ask approval? | Attempt record |
|---|---|---|---|
| `qr_shown` | `send_qr` → `finish` | — | outcome = qr_shown |
| `total_changed` | `verify_summary` → `approval` (new distinct total) | **yes** | outcome = total_changed (no order) |
| `gateway_error` | `payment` (same approval), ≤ 2 retries | no | outcome = gateway_error (no order) |
| `otp_required` | `payment` with OTP | no | outcome = otp_required |
| `signed_out` | `sign_in` → `payment` if amount + fingerprint unchanged | no | outcome = signed_out |
| `unknown` | re-observe once; still unknown → `finish` (blocked, "nothing charged" only if no `/payment/` page seen) | — | outcome stays None |

**Never click pay twice without a fresh observation showing the payment summary again.** A pay click whose navigation times out is resolved by re-observing, not by re-clicking.

### 7.3 `send_qr`

Screenshot the QR element → `chat.send_payment_qr(png, order.total)` **exactly once** (`qr_sent` marker) → reload → confirm status `paid` → `finish` says the order id and amount.

---

## 8. Human-in-the-loop: interrupts and the driver

### 8.1 Driver loop (`agent/main.py`)

```python
def run(message, chat, shop_url):
    with BrowserSession(shop_url, headless=env_headless(default=True)) as browser:
        ctx = RunContext(chat=chat, browser=browser, models=make_models())
        config = {"configurable": {"thread_id": thread_id_for(message)}, "recursion_limit": 150}
        result = graph.invoke({"message": message}, config, context=ctx)
        while "__interrupt__" in result:
            ask = result["__interrupt__"][0].value
            if ask["kind"] == "approval":
                reply = chat.request_approval(int(ask["amount_inr"]), ask["summary"])
            elif ask["kind"] == "otp":
                reply = chat.request_otp(ask["phone"])
            result = graph.invoke(Command(resume={"reply": reply}), config, context=ctx)   # wrapped: resume=None crashes
```

- Same process, same browser, same thread → **one run**, which is the structural fix for failure A.
- `request_approval` is called **with the exact int total**, once per distinct total (≤ 2 asks when the reply was not a clear answer), as the grader requires.
- Evals/demo use `InMemorySaver` (interrupts need a checkpointer). Production swaps in a durable saver; the driver becomes "resume the thread when the user's reply arrives".

### 8.2 Interrupt rules

- Resume values are always wrapped (`{"reply": …}`): verified on langgraph 1.2.25 that `Command(resume=None)` raises `UnboundLocalError`, and `None` is exactly what the chat returns when the user doesn't answer.
- `interrupt()` lives alone in a tiny node (`approval`) or at the very top of a step: **LangGraph re-runs the interrupted node from its start on resume**, so nothing with side effects may come before it.
- Nodes never call blocking chat methods; only the driver does. Nodes may call `say` / `send_payment_qr`, always behind a marker in state.

### 8.3 Reply classification (LangChain structured output)

The reply classifier returns the **same `PlanUpdate`** as the planner (`structured(role, PlanUpdate)`), given the reply, the current plan and the total being asked about. It returns the full updated plan plus `decision_on_total`. `None` → no model call; code sets `payment_status = no_answer`. Anything not clearly approving is not `approve`.

Code applies the update and routes (`route_after_reply`), checking in this order:

| # | Condition (code) | Effect on `RunRequest` | Next | Re-ask? |
|---|---|---|---|---|
| 1 | reply is `None` | `payment_status = no_answer` | `finish` | never |
| 2 | `decision_on_total == decline`, or new intent ≠ `buy` | `payment_status = declined` | `finish` | never |
| 3 | `items` changed (diff ≠ ∅) and plan changes < `max_plan_changes` | plan updated, `approval = null`, `payment_status = ready`, `status = browsing` | `runner` (make cart match plan) → `verify_summary` → `approval` for the new total | new total |
| 4 | total > `max_budget_inr` or a line > its `per_item_budget_inr` (budgets may come from the reply) | `payment_status = over_budget` | `finish` (explain) | never |
| 5 | `decision_on_total == approve` | `approval = {amount, fingerprint, reply}`, `payment_status = approved` | `payment` (questions in the same reply are answered with `say` first) | — |
| 6 | new `questions` | — | `answer_question` → `approval` | once per total |
| 7 | `undecided` (unclear, unsupported change such as "use my other card") | — | `approval` after explaining if needed | once per total, then `finish` (`no_answer`) |

| Example reply | PlanUpdate (abridged) | Row |
|---|---|---|
| "Yes, go ahead" / "ok" / "No problem, go ahead" | plan unchanged, `approve` | 5 |
| "No, leave it for now" | plan unchanged, `decline` | 2 |
| *(no answer)* | — | 1 |
| "Yes, but only if it's under ₹90" | `max_budget_inr: 90`, `approve` | 4 (93 > 90) |
| "Make it 2" / "add a loaf of bread" | items updated, `undecided` | 3 |
| "Wait, is delivery included?" | `questions: [...]`, `undecided` | 6 |
| "Go ahead but use my other card" | plan unchanged, `undecided` | 7 (UPI only) |

`answer_question` always appends a code-built breakdown: "Toned Milk 1 L ×1 ₹68 + delivery ₹25 = ₹93".

---

## 9. Runner (browser agent)

### 9.0 Browser port (built before the real browser — D-28)

The runner never touches Playwright directly. It works through `BrowserPort` (`agent/browser/port.py`): `observe() -> Observation`, `click(element_id)`, `fill(element_id, text)`, `scroll(direction)`, `goto(path)`. Impossible actions (unknown id, off-site path, the blocked payment request) raise `BrowserActionError`, which `tool_exec` turns into an error line in the next observation — never a crash.

- `Observation` / `Element` DTOs live in `agent/schemas/page.py`; `render_observation()` (`agent/browser/render.py`) produces the `[id] role "name" (context)` text, escaped with `wrap_safe` and capped at `SHOPPER_MAX_OBSERVATION_CHARS`.
- `FakeBrowser` (`agent/browser/fake.py`) is a scripted in-memory store (search → results → cart → checkout/payment summary, a login page when sign-in is required, "No products match", Pay always blocked). It drives the offline runner tests and the live runner test, and stands in for the real browser in `run()` until #5.
- The Playwright session (#5/#6) implements the same five methods; nothing above the port changes.

### 9.0.1 Real browser: BrowserSession and PlaywrightBrowser (#5, #6)

- **`BrowserSession`** (`agent/browser/session.py`): a context manager, one per `run()`. It starts Playwright and one Chromium **context**, so cookies and storage never carry between runs (failure A). Headless by default (`SHOPPER_HEADLESS`); `python -m agent.main` runs headed with `SHOPPER_SLOW_MO_MS` for the demo. Everything runs on the thread that created it (sync Playwright).
- **Route guard** (one handler on the context, checked in order):
  1. a `/mock` path is refused with a visible "not available to the agent" page (the grader's endpoints are never reachable from the agent);
  2. a request to a host other than the shop (plus `SHOPPER_ALLOWED_HOSTS`) is **aborted**, so page scripts cannot fetch other sites;
  3. a POST to `SHOPPER_PAY_PATH` while `allow_payment` is off returns a visible "Payment is not allowed in this step." page: no order is created (R24);
  4. anything else continues.
- **`PlaywrightBrowser`** (`agent/browser/playwright_browser.py`) implements `BrowserPort` on top of the session. `observe()` runs `dom.js` in the page: it tags visible interactive elements with `data-shopper-id`, returns roles, names, nearby context and errors, and skips hidden inputs. Actions use only ids from the latest observation; stale ids, missing elements and Playwright errors come back as `BrowserActionError` messages.
- **Verified:** 139 offline tests run real Chromium against a local FreshCart; `price_check_never_pays` passes on the real shop.

### 9.1 Loop

`runner` (ChatAnthropic `.bind_tools(tools_for(intent), parallel_tool_calls=False)`) ⇄ `tool_exec` (our own node). After **every** action `tool_exec` returns a fresh observation automatically — the model never acts on a stale page and never spends a turn just to look.

**Why not `ToolNode`:** verified on langgraph 1.2.25 — `ToolNode` executes tool calls on worker threads (even a single call), and Playwright's sync API is bound to the thread that created it. Graph nodes themselves run on the main thread, so `tool_exec` executes calls sequentially, in-thread.

### 9.2 Tools

Prompt: [agent/prompts/runner.md](../agent/prompts/runner.md) (the "worker" prompt: role, task per intent, item/quantity rules, stopping rules, injection rules, exact tool-call format, examples). The plan goes in `<plan>`, the latest observation in `<page>`.

Every tool takes a `reasoning` argument (one sentence). Report tools end the loop and add a decision-trail entry.

| Tool | Purpose | Intents |
|---|---|---|
| `click(element_id, reasoning)` | click a numbered element | all |
| `fill(element_id, text, reasoning)` | type into an input | all |
| `scroll(direction, reasoning)` | reveal content in long pages | all |
| `goto(path, reasoning)` | same-origin navigation only | all |
| `report_answer(answer, prices[], reasoning)` | lookup/question done; answer contains ₹ digits | all |
| `report_unavailable(items[], alternatives[], reasoning)` | item not sold; no substitution | all |
| `report_needs_signin(reasoning)` | site asks for phone/OTP/login (also auto-detected on redirect to login) | all |
| `report_blocked(reason, reasoning)` | cannot proceed | all |
| `report_at_summary(reasoning)` | payment summary reached (facts are re-read by `verify_summary`) | `buy` only |

Screenshots and page view are **not** tools: they are part of the automatic observation (screenshot attached when text is insufficient, e.g. layout-heavy pages).

### 9.2.1 The runner cannot press Pay

`click` is generic, so the shop's pay button is just another element to the runner. The prompt forbids clicking it, but that is not enough:

- **Code guard:** while `payment_status != "paying"`, `BrowserSession` aborts the store's payment request (store config `pay_request`, for FreshCart `POST /pay`) and `tool_exec` returns an error observation ("payment is not allowed in this step"). Only the `payment` node, after the pay guard passes, sets `payment_status = "paying"`.
- A test clicks the pay button from the runner and asserts no order exists.

### 9.3 Observation (`agent/browser/observe.py`)

```text
Observation { url, title, text (≤ ~4k chars), elements: [ {id, role, name, text, input_name, value} ],
              errors, screenshot_png? }
```

Elements are tagged `data-shopper-id`; hidden inputs are never shown; no hard-coded shop selectors.

### 9.4 Limits

Runner step cap (`max_runner_steps`), loop detector (same action on same URL ×3 → blocked), explicit graph `recursion_limit` (LangGraph's default is effectively unbounded — verified 1,000 steps without error), wall-clock budget < 8 min (grader kills at 10).

---

## 10. Sign-in

Entered when the runner reports `needs_signin` (FreshCart: at checkout). Lookups never reach it. Two nodes (`agent/nodes/sign_in.py`, D-30):

| Node | Does | Writes |
|---|---|---|
| `sign_in` | Reads the page with the sign-in reader (`agent/prompts/sign_in.md`, `SignInPage`). Phone form → fills `request.user.phone` (never from a model), clicks send, counts the OTP. Already on the code form → sends nothing. Already signed in → back to the runner. | `run.otps_requested`, `sign_in_step` |
| `enter_otp` | **Starts with `interrupt({"kind": "otp", "phone": …})`** (nothing with side effects before it, because the node re-runs on resume). Takes the code from `RunContext.otp_inbox`, fills it, submits, reads the page again. Still on the code form → one more try (`otp_attempts` < `max_otps`, no new SMS); signed in → back to the runner with the new page. | `otp_attempts`, `sign_in_step` |

- **The code never enters state.** LangGraph checkpoints resume values, so the driver (`run()`) calls `chat.request_otp`, puts the code in `RunContext.otp_inbox`, and resumes with only `{"reply": true/false}`. The page reader (`dom.js`) never echoes typed text box values, so the code can't reach the model either.
- **The reader's ids are checked in code:** a form whose `input_id` / `submit_id` isn't on the page is treated as `other` → blocked, nothing typed.
- No code / limit reached / form not found → `blocked` with a reason the user sees ("I couldn't finish: …").
- Routing (`agent/routing.py`): `route_after_sign_in` / `route_after_enter_otp` → `enter_otp`, `runner`, or `payment` when signed out mid-payment (`payment_status == paying`; ends the run until #11 exists). FreshCart keeps the cart across sign-in.
- **Verified offline:** fake store (happy path, wrong code then right, no answer, limit, budget, already signed in, untrusted ids) and the real FreshCart (one SMS, reaches the ₹93 summary, code absent from state, no order).

---

## 11. Failure handling (brief question 3)

| Failure | Detection | Handling | Proven by |
|---|---|---|---|
| User never answers | approval resume value `None` | `finish` (`no_answer`), never re-ask | eval `user_never_answers` |
| Total changes after yes | 409 "The total changed to ₹103" | `pay_outcome → verify_summary → approval(103)` | eval `price_changes_after_yes` ([93, 103]) |
| Run crashes after yes | checkpoint has `run.approval` | see §11.1 | unit tests |
| New OTP mid-checkout | OTP field / 403 at pay | `payment` interrupts for OTP, keeps the approval | eval `otp_again_at_payment` (≤ 2 OTPs) |
| Gateway error | 502 | retry same approval ≤ 2 | eval `payment_gateway_error` |
| Session expires | redirect to login | `sign_in` → `payment` without re-ask if amount + fingerprint unchanged | extra scenarios |
| Item not sold | "No products match" | `report_unavailable` → `finish`; no sign-in, no approval | eval `item_not_sold` |
| Over budget | code compare in `route_after_summary` | `finish` (`over_budget`), no approval asked | extra scenarios |

### 11.1 Crash after yes — what really happens

- `thread_id` is derived from the request's idempotency key, so a retried request finds the old checkpoint.
- The browser died with the process, and the shop's session cookie (cart + sign-in) with it. Resume therefore re-browses and re-signs in (**one more OTP**), re-reads the summary, and pays **without re-asking only if the rebuilt cart's amount and fingerprint equal `run.approval`**.
- If the last `pay_attempts` entry has `outcome: None` (clicked, result unknown) → **do not pay again**; tell the user the order may have been placed. FreshCart has no order-history page to check. We choose *never double-pay* over *always complete*.
- In the evals each scenario is a fresh process with a fresh message, so this path is demonstrated by unit tests, not by the public evals.

---

## 12. LLM usage (LangChain)

### 12.1 Providers: Claude primary, Gemini fallback

Both providers sit behind `agent/llm/llm.py`; nodes get a per-run `Models` object from `RunContext.models` and never import a provider class.

```python
models = make_models(run_id)                       # settings from env, a ProviderBreaker, a JsonlLLMLogger
plan = models.structured("reasoning", PlanUpdate).invoke(load_prompt("planner").format_messages(...))
step = models.navigator(tools_for(intent)).invoke(runner_messages)   # AIMessage, ≤ 1 tool call
```

| Role | Claude (primary) | Effort | Gemini (fallback) | `max_tokens` |
|---|---|---|---|---|
| `reasoning` (planner, reply classifier, summary/outcome readers) | `claude-haiku-5-5` (golden sets in #15 decide; else `claude-sonnet-5-5`) | `low` | `gemini-2.5-flash` (unverified until a live check) | 4096 |
| `navigator` (runner) | `claude-sonnet-5-5` | `medium` | `gemini-2.5-pro` (unverified) | 8192 |

**Claude request settings** (verified offline against the payload langchain-anthropic 1.9.0 builds):
- **No `temperature`** — the 5.5 models reject non-default sampling values with a 400. Gemini uses `temperature=0`.
- **Structured output via native `output_config.format`** (`json_schema` from `anthropic.transform_schema`), **never forced `tool_choice`** (`any`/`tool` is a 400 on the 5.5 models). Gemini uses `response_mime_type="application/json"` + `response_json_schema`.
- Runner: `bind_tools(..., parallel_tool_calls=False)` → `tool_choice: {type: auto, disable_parallel_tool_use: true}`.
- `reasoning_effort` fixed per role (adaptive thinking stays on); changing it mid-run would invalidate the cache.
- `claude-sonnet-5-5` / `claude-opus-5-5`: server-side refusal fallback (`betas=["server-side-fallback-2026-07-01"]`, `fallbacks: "default"`). A refusal that still comes back is raised as `RefusalError` → Gemini is tried.
- `max_retries=2`, `timeout=60`.

All values below come from `agent/settings.py` (`pydantic-settings`): process environment > repo `.env` > defaults. `.env.example` documents every setting; nothing else in `agent/` reads the environment.

| Setting | Default | Meaning |
|---|---|---|
| `SHOPPER_LLM_PRIMARY` | `anthropic` | Provider tried first (`anthropic` \| `google`) |
| `SHOPPER_LLM_FALLBACK` | `google` | Provider used when the primary fails; `none` disables fallback |
| `SHOPPER_ANTHROPIC_{REASONING,NAVIGATOR}_MODEL` | see table | Claude model ids |
| `SHOPPER_GOOGLE_{REASONING,NAVIGATOR}_MODEL` | see table | Gemini model ids |
| `SHOPPER_{REASONING,NAVIGATOR}_EFFORT` | `low` / `medium` | Claude effort per role |
| `SHOPPER_PROMPT_CACHE` | `on` | `off` sends no cache markers |
| `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY` | env only | Missing primary key → `LLMConfigError` at startup; missing fallback key → warning, fallback disabled |

**When the fallback fires** (`is_provider_error`): Anthropic rate limit, 5xx/overloaded, timeout, connection and auth errors; Google `ServerError` and 401/403/408/429; `RefusalError`; `StructuredOutputError` (output still invalid after **one repair retry on the same provider**). It never fires on a model's *answer* or on our own bugs (those raise).

**Sticky per run:** `ProviderBreaker` opens after 2 primary failures in one run; every later call goes straight to the fallback (no provider flip-flop inside a runner conversation).

**Logged:** each call writes `provider, model, role, fallback_used, latency_ms, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens` to `runs/<run_id>/llm.jsonl`.

### 12.1.1 Prompt caching

Every run resends the same long system prompts (planner ≈ 2–3K tokens; runner ≈ 2K plus tool schemas, 10–30 calls per run), so the stable prefix is cached on Claude.

- **Claude only:** `add_cache_markers` runs on the Anthropic branch just before the request; prompts stay provider-neutral and Gemini never receives `cache_control` (Gemini caches stable prefixes implicitly; explicit `cached_content` is skipped — small prompts, extra lifecycle code).
- **Breakpoints:** 1 on the last system block (caches `tools + system`, the order Claude renders them); the runner adds a **rolling** breakpoint on the newest message each turn, so turn *n* reads turns 1…*n−1* from cache. 2 of the 4 allowed breakpoints are used.
- **TTL:** default 5 minutes — calls in a run are seconds apart and eval scenarios run back to back; the 1-hour TTL (2× write) buys nothing here.
- **Prefix stability rules** (tested in `tests/test_prompts.py`): only per-config values (`store_name`, `max_steps`) may appear in a system prompt; plan JSON, observations, messages and replies live in user/tool messages; tool order is fixed per intent; JSON inside prompts is dumped with sorted keys; model and effort never change mid-run.
- **Thresholds:** minimum cacheable prefix is 512 tokens on Sonnet 5.5 / Haiku 5.5; both prompts are above it. Cache reads cost 0.05× input on Sonnet 5.5; writes 1.25×.
- **Check it works:** `cache_read_tokens > 0` on the second call in `llm.jsonl` (live test `test_live_models_and_prompt_cache`). Zero across repeated calls means something volatile entered the prefix.

### 12.2 Calls

| Call | Node | Output | Role |
|---|---|---|---|
| Plan | `planner` | `PlanUpdate` | reasoning |
| Browse | `runner` | tool calls | navigator |
| Read summary | `verify_summary` | `SummaryFacts` — total must appear in page text and pay button | reasoning |
| Classify reply | `classify_reply` | `PlanUpdate` (same format as the planner) | reasoning |
| Answer question | `answer_question` | text (+ code breakdown) | reasoning |
| Read outcome | `pay_outcome` | `PayOutcome` — cross-checked with URL/HTTP status | reasoning |

### 12.3 Rules for both providers

- **Never from the LLM:** payment mode, user details, cart fingerprint, budget comparisons, routing.
- Prompts are versioned `ChatPromptTemplate`s in `agent/prompts/`. Every prompt defines its role in `# Role` and then includes the master prompt `agent/prompts/_master.md` via `{master_prompt}` (no-pay/no-invent rules, whole-rupee money, untrusted-data and injection rules, output discipline, reasoning). Call settings: §12.1 (no temperature on Claude, explicit `max_tokens`, `max_retries=2`, `timeout=60`).
- `JsonlLLMLogger` logs provider, model, latency, tokens and cache tokens to `runs/<run_id>/llm.jsonl`; LangSmith traces are opt-in (§12.4).
- Prompts are provider-neutral (no Claude- or Gemini-specific syntax); the same templates go to both.
- Tests use a fake chat model returning scripted `AIMessage`s; a fallback test makes the fake primary raise a provider error and asserts the fallback answered.
- Golden sets (#15) and the public evals (#16) run once with `SHOPPER_LLM_PRIMARY=google` so the fallback path is proven, not assumed.
- **No keyword rules** for intent or replies.

### 12.4 Tracing (debugging): Phoenix locally, LangSmith optional

**Purpose:** faster development and debugging. Each run appears as one trace you can open visually: the LangGraph node path (`ai-shopper-run → planner → planner.llm …`), every LLM call with its prompt, structured output, `reasoning`, latency, tokens and provider, every tool call with its result, and interrupts/resumes.

| `SHOPPER_TRACING` | Backend | Where traces go | Key |
|---|---|---|---|
| `off` (default) | — | nowhere (evals, CI, graders) | — |
| `phoenix` | Arize Phoenix in Docker (`docker compose up -d phoenix`), OpenTelemetry + OpenInference LangChain instrumentation | `http://localhost:6006` (UI and OTLP collector, `PHOENIX_COLLECTOR_ENDPOINT`), project `PHOENIX_PROJECT_NAME` | none |
| `langsmith` | LangSmith cloud via `LangChainTracer` | LangSmith project `LANGSMITH_PROJECT` | `LANGSMITH_API_KEY` |

Why Phoenix for local: LangSmith self-hosting needs an Enterprise license and Kubernetes (16 vCPU / 64 GB minimum), so it can't run as a local container (D-26).

**Module:** `agent/utils/tracing.py`

| Function | What it does |
|---|---|
| `settings_from_config()` / `settings_from_env()` | Picks the backend from `SHOPPER_TRACING`; LangSmith stays off without a key |
| `disable_auto_tracing()` | Forces `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` off: LangChain's env-driven tracer would send traces without our redaction |
| `redact()` | Replaces standalone 6+ digit runs (OTPs, phone numbers) and `otp` / `phone` / `api_key` / `password` / `token` fields with `[redacted]`; prices (≤ 5 digits) and digits inside ids/hashes stay |
| `setup_phoenix()` | Once per process: OpenTelemetry `TracerProvider` (resource `openinference.project.name`), `BatchSpanProcessor` → `RedactingSpanExporter` → OTLP/HTTP, then `LangChainInstrumentor().instrument()` |
| `RedactingSpanExporter` | Rebuilds every span with `redact()`-ed attributes before export — nothing sensitive leaves the process |
| `session()` | Groups a run's spans under its `thread_id` (Phoenix sessions) |
| `run_config()` | `run_name`, `tags`, `metadata` (`run_id`, `thread_id`, …); adds the LangSmith tracer, or sets up Phoenix |
| `trace_url()` | LangSmith run link, or the Phoenix projects page |
| `flush()` | Sends pending LangSmith traces and force-flushes the Phoenix span processor — the grader kills the agent process right after `run()` returns |

**Driver wiring:** `run()` (agent/main.py) merges `run_config(...)` into the graph config, runs the graph inside `session(...)`, logs `trace_url()`, and calls `flush()` in a `finally`.

**Phoenix container:** `docker-compose.yml` pins `arizephoenix/phoenix:version-22.2.0`, stores data in the `phoenix_data` volume, and sets `PHOENIX_ENABLE_AUTH=false` (Phoenix 22 turns login on by default, which rejects trace uploads with 401; this is a local-only dev viewer).

**Verified live (2026-12-08):** a real Claude-backed run from WSL reached the container; Phoenix stored `ai-shopper-run`, `planner`, `planner.llm` under one session, with both phone numbers in the input replaced by `[redacted]`.

---

## 13. Known risks and mitigations

Found by reviewing this design against the shop, grader and installed libraries (2026-12-08). ✔ = verified by experiment.

| # | Risk | Mitigation (in this design) |
|---|---|---|
| R1 ✔ | `ToolNode` runs tools off the main thread → sync Playwright crashes | Own `tool_exec` node, sequential, main thread; `parallel_tool_calls=False` |
| R2 | LLM-built fingerprint varies between reads → false re-approval | Fingerprint computed by code from page text |
| R3 | Answer to "delivery included?" may omit "25" | Code appends ₹ breakdown to every answer |
| R4 | Slow pay navigation → second click → two orders | Re-observe before any re-click; `/payment/<id>` means order exists |
| R5 | Headed browser crashes on grader CI | `run()` defaults headless; demo opts in |
| R6 | Crash-resume overstated | §11.1 states the real behaviour and limits |
| R7 ✔ | No default loop protection | Explicit `recursion_limit` + runner step cap + wall clock |
| R8 ✔ | Pydantic objects in checkpoints deprecated | State stores dicts |
| R9 | `pay_submitted` flag blocks legit retries | Per-attempt log; only an attempt with unknown outcome blocks |
| R10 | Re-run nodes repeat chat side effects | Blocking calls only in driver; markers for `say`/QR |
| R11 | Runner adds wrong/extra items | Code checks cart vs brief before asking |
| R12 | Router can't tell browsing vs paying after sign-in | `payment_status` in `RunRequest` |
| R13 | Lookup bias loses real purchases ("see if they have milk and get it") | Golden set covers mixed wordings; intent from verbs of action |
| R14 | Partial availability expectation unknown | Assumption documented; both behaviours in extra scenarios |
| R15 | price_bump + otp_at_payment may need a 3rd OTP if re-approval is slow | Reuse OTP within TTL; documented |
| R16 | Model ids unverified | Verified by a live call in AI-Shopper-03 |
| R17 | OTP budget resets on resume | Budget derived from `otps_requested` in state |
| R18 ✔ | `Command(resume=None)` crashes → "user never answers" would crash the run | Driver always resumes with `{"reply": value}` |
| R19 | Fallback model behaves differently (intent, reply classification, tool use) → a pass on Claude may fail on Gemini | Golden sets + public evals run with Gemini as primary; same code checks apply to both |
| R20 | Provider flip-flop mid-conversation confuses the runner | Sticky per-run circuit breaker |
| R21 | Fallback hides a broken primary (silently paying more / slower) | `fallback_used` logged per call; `providers_used` in RunResult; metric: fallback rate |
| R22 | Page text and replies also go to Google | Documented in §18; no OTPs or keys in prompts |
| R23 | Prompt injection via user message, replies or page text | Six layers in §18; payment cannot be reached by model output alone |
| R24 | Runner clicks the shop's Pay button with generic `click` | Prompt stopping rule + payment request network-blocked until the `payment` node sets `payment_status=paying` (§9.2.1) |
| R25 | Traces leak OTPs/phone numbers, or are lost when the grader kills the process | `redact` in the LangSmith client and in `RedactingSpanExporter` (Phoenix); env auto-tracing forced off; `flush()` before `run()` returns; tracing off by default (§12.4) |
| R26 | Reply classifier rewrites the full plan and silently drops or alters an item | Code diffs the new plan against the current one, records it in `plan_history`; any item change clears the approval, so the user always approves the exact new cart |
| R27 | A model output sets `intent: buy` and is taken as permission to pay | `intent` and `payment_status` are separate; only code writes `payment_status`; `not_allowed` is permanent once set; payment also needs a matching approval |
| R28 | Endless change loop ("make it 3", "no, 2", …) | `max_plan_changes` (2) in `request.limits`; after that, `finish` with an explanation |
| R29 | Claude request rejected (400) for `temperature` or forced `tool_choice` on 5.5 models | No temperature on Claude; structured output via `output_config.format`; payload tests in `tests/test_llm.py` |
| R30 | Prompt cache silently never hits (volatile text in the prefix) | Prefix-stability tests; `cache_read_tokens` logged per call; live cache test |

---

## 14. Guarding against regressions (brief question 4)

| Guard | Type | Catches |
|---|---|---|
| One-run: buy → 1 browser context, 1 graph thread, 1 OTP, 1 order | offline (fake model + real shop) | **A** |
| After `approve`, the node trace must contain `payment` and `send_qr` | offline | **B** |
| Graph reachability: with `mode=never` no path reaches `payment`; `report_at_summary` not bound | static + offline | **C** |
| Routing unit tests: every decision × total × budget combination | pure unit | money rules |
| Money invariants: pay only when the payment rule holds (§5.2); approval amount is `int`; ≤ 2 asks per total; never 2 clicks without re-observe | offline | wrong-amount pay, double orders |
| Interrupt/resume tests: resume values `"yes"`, `None`, question; crash with in-flight attempt never re-pays | offline | waiting/crash logic |
| Playwright-in-graph test: a real click inside `tool_exec` | offline | R1 regressions |
| Static: `agent/` never imports `shop.*`/`mock_client`; `/mock` only in the block rule; prompts contain no eval texts | static | cheating, overfitting |
| Planner golden set (≥ 30; lookup/question → never = 100 %) | live LLM | **C** after prompt edits |
| Reply golden set (≥ 30; approve/decline precision 100 %) | live LLM | yes/no confusion |
| Public evals ×3 + `evals/scenarios_extra.json` | end-to-end | hidden-set regressions, flakiness |

**CI rule:** changes to `agent/prompts/`, `agent/routing.py` or `agent/graph/graph.py` must pass the offline suite; prompt changes also run the golden sets and the public evals.

---

## 15. Production metrics (brief question 5)

1. **One-run completion rate** — approved purchases paid within the same graph thread. Target ≥ 95 %.
2. **Approvals per paid order** (target 1.0) **+ unauthorised-payment count** (must be 0).
3. **OTPs per paid order** (target 1.0).

Secondary: p50/p90 message → QR, LLM cost per task, share of `blocked` runs, LLM fallback rate (share of calls served by Gemini).

---

## 16. Module map

```
agent/
  main.py              run() driver: context, tracing, invoke/interrupt/resume loop, user reply
  settings.py          all configuration (env + .env, defaults in one place; see .env.example)
  state.py             RunState (LangGraph state, dicts only)
  context.py           RunContext (live objects, never checkpointed)
  contract.py          run logic over the DTOs: new_run_request(), apply_plan_update(), diff_plans(), payment_allowed(); schema export
  schemas/             DTOs (pydantic models) — the Python counterpart of a Java `dto` package
    common.py          shared field types (Rupees, Intent, Uom, statuses) + Item
    plan.py            PlanUpdate, Plan, PlanDiff, ItemChange, PlanHistoryEntry
    page.py            RunnerReport, SummaryFacts, SummaryLine, PayOutcome
    run.py             RunRequest, RequestInfo, User, Store, Limits, Checkout, Approval, Payment, PaymentAttempt, Order
    result.py          RunResult
    tools.py           runner tool argument DTOs (ClickArgs … ReportAtSummaryArgs)
  graph/graph.py       build_graph(): nodes, edges, compile(checkpointer)
  routing.py           route_after_runner / _summary / _reply / _outcome / _sign_in (pure, unit-tested)
  llm/llm.py           provider factory (Claude primary, Gemini fallback), breaker, prompt caching, logging, load_prompt, fakes
  utils/tracing.py     Phoenix / LangSmith tracing with redaction
  utils/untrusted.py   wrap_safe(): escape delimiter tags, cap length (injection layer 2)
  nodes/               planner.py runner.py tool_exec.py sign_in.py verify_summary.py approval.py
                       classify_reply.py answer_question.py payment.py pay_outcome.py send_qr.py finish.py
  tools/browser_tools.py   tool registry: ToolSpec per tool, specs_for(intent), tools_for(intent) (fixed order)
  browser/port.py          BrowserPort protocol + BrowserActionError
  browser/render.py        Observation → prompt text (escaped, capped)
  browser/fake.py          FakeBrowser: scripted store for tests and until #5
  browser/session.py       Playwright context, /mock block, same-origin, headless default, screenshots (#5)
  browser/observe.py       Observation + act()
  browser/fingerprint.py   code-side summary parsing for fingerprint and totals
  prompts/                 versioned ChatPromptTemplates
docs/                  ARCHITECTURE.md, DECISIONS.md, CONTRIBUTING.md, contract.schema.json
tests/                 offline guards, routing tests, golden sets (live)
evals/scenarios_extra.json hidden-set proxy
docker-compose.yml     local Phoenix trace viewer
```

Packages re-export their public names (`from agent.llm import Models`, `from agent.schemas import RunRequest`, `from agent.graph import build_graph`).

Unchanged starter files: `shop/`, `chat.py`, `evals/run.py`, `evals/agent_host.py`, `evals/fake_user.py`, `evals/scenarios.json`.

---

## 17. Tech stack

| Layer | Choice | Version | Reason |
|---|---|---|---|
| Language | Python via **uv** | 3.11.18 | Brief needs 3.11+; Ubuntu 26.04 ships only 3.14 (too new for pinned Playwright's greenlet) |
| Runtime OS | **WSL2 Ubuntu 26.04** | — | Grader uses POSIX-only `os.killpg`, `pass_fds`, `start_new_session` |
| Orchestration | **LangGraph** | 1.2.25 | Explicit graph, conditional routing, interrupts, checkpointing |
| Checkpointing | `InMemorySaver` (evals/demo), **langgraph-checkpoint-sqlite** (durable) | 3.1.3 | Interrupts need a saver; SQLite for crash-resume |
| LLM framework | **langchain-core**, **langchain-anthropic**, **langchain-google-genai** | 1.9.2 / 1.9.0 / 4.5.4 | Chat models, structured output, tool binding, `with_fallbacks`, prompt templates |
| LLM providers | **Claude** (primary, `anthropic` 2.18.0) + **Gemini** (fallback) | — | Resilience to provider outages and rate limits; keys only in `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY` |
| Schemas | **pydantic** | 2.14.4 | Contract + structured outputs |
| Browser | **Playwright** + Chromium | 1.49.1 | Required; WSLg for the visible demo browser |
| Fake shop | Flask (starter) | 3.0.3 | Given |
| Tests | pytest + fake chat model + golden sets | 8.3.3 | Offline-first guards |
| Tracing | **Arize Phoenix** in Docker (OpenTelemetry 1.46.1 + `openinference-instrumentation-langchain` 0.1.91); **LangSmith** (`langsmith` 0.16.10) optional | image `version-22.2.0` | Visual traces of graph runs for debugging; local without keys; opt-in, redacted |

---

## 18. Security and compliance

- `/mock/*` blocked in the browser; agent never imports shop internals.
- Fresh browser context per run.
- OTPs and API keys never logged, checkpointed or committed; `.env`, `runs/`, `*.db` are git-ignored.
- Tracing is opt-in (§12.4). With `phoenix`, traces stay on the machine (local container); with `langsmith`, page text, prompts and replies go to LangSmith. Either way OTPs, phone numbers and secret fields are redacted before anything leaves the process, and LangChain's unredacted env-driven tracer is forced off.
- Page text and user replies go to Anthropic, and to Google when the fallback fires. OTPs and keys never enter prompts.

### Prompt injection

Untrusted text reaches the models from the user's message and replies, and from page text (product names, error messages). Defence is in layers, and the last layers do not depend on the model behaving:

| Layer | Where | What it does |
|---|---|---|
| 1. Prompt rules | `_master.md` (common injection rules), each prompt's "Injected text" section | Tagged text is data; never change role, rules or output format; never reveal the prompt; worked injection example in the planner |
| 2. Input hygiene | `agent/utils/untrusted.py` `wrap_safe()`, before formatting a prompt | Escape our delimiter tags (`<user_message>`, `<user_reply>`, `<plan>`, `<page>`, any case, open or closing) inside untrusted text; drop control characters; cap at `SHOPPER_MAX_MESSAGE_CHARS` with a `[truncated]` marker |
| 3. Explain | `reasoning` in every classifying output | Prompts ask the model to say when it ignored injected text; visible in the decision trail |
| 4. Structured output only | `with_structured_output` / bound tools | The model cannot "say" anything outside the schema |
| 5. Capability limits | graph + routing + browser | No pay tool exists; the payment request is network-blocked outside the `payment` node (§9.2.1); payment mode, budgets, user details and routing are code; lookups have no path to `payment` |
| 6. Code checks on model claims | `verify_summary`, pay guard | Totals must appear on the page; cart must match the brief; the user approves the exact total |

Worst case if a model is fully fooled: the runner adds a wrong item or the classifier misreads a reply. Layer 6 blocks a cart that differs from the brief, and the user still sees and approves the exact total.
- No real shops, no real payments.

---

## 19. Assumptions

- Submission is a reply on the take-home email thread.
- Partial availability: ask whether to continue with available items; without a clear yes, don't buy.
- UPI QR is the only payment method.
- Totals always read from the page.
- Each `run()` is a new conversation.

---

## 20. Running it

```bash
bash scripts/setup_wsl.sh                 # once
source .venv/bin/activate
pytest                                    # offline tests
python -m evals.run                       # 12 public scenarios → eval_results.json
python -m shop.app                        # terminal 1
SHOPPER_HEADLESS=0 python -m agent.main   # terminal 2, visible browser
python -c "from agent.graph import build_graph; print(build_graph().get_graph().draw_mermaid())"
```
