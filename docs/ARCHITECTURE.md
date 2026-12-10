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

One runner loop does the browsing, sign-in, approval request and payment click; a sectioned site playbook tells it how this store works; two kinds of step pause for the user. Money rules stay in code (D-31, D-32).

```mermaid
flowchart TB
    START((START)) --> planner
    planner -- "something to buy or look up" --> runner
    planner -- "nothing to shop for" --> finish
    runner -- one tool call --> tool_exec
    tool_exec -- "one ActionRecord (what was done, what changed)" --> runner
    tool_exec -- "request(otp | approval)" --> human
    human -- "interrupt → chat.request_otp / request_approval → result" --> runner
    tool_exec -- "report / step cap / loop" --> finish
    human -- "decline / no answer / over budget / OTP limit" --> finish
    finish --> END((END))
```

**Happy path (buy 1 L milk):** `planner → runner ⇄ tool_exec` (search, add, cart, checkout, `fill {phone}`, Send OTP) `→ human (otp) → runner ⇄ tool_exec` (`fill {otp}`, Verify) `→ human (approval: ₹93) → runner ⇄ tool_exec` (Pay: the guard lets exactly this summary through) `→ report(done)` (code sends the QR) `→ finish`. One graph thread, one browser context.

**Lookup:** `planner → runner ⇄ tool_exec → finish`. Lookups have no `request` tool and their `report` cannot be `done`; the pay guard never opens without an approval. The runner reports pack prices and pack counts only; `finish` adds any multi-pack total in code ("3 × ₹40 = ₹120").

**Nothing to shop for** (no items, no questions, e.g. a greeting): `planner → finish` with a code-written "what I can help with" reply; no browser, no runner call.

**Built:** `agent/graph/graph.py`, routing in `agent/graph/routing.py`, driver in `agent/main.py` (interrupt kinds `otp` and `approval`; it says `state["final"]` from `finish`, apologises on any error and flushes traces in `finally`).

### 4.1 Node table

All nodes read and update one object, `RunRequest` (§5.2), stored in `RunState["run"]`. Model outputs are **proposals** (`PlanUpdate`, tool calls); code applies them.

| Node | LLM? | Does | User interaction |
|---|---|---|---|
| `planner` | ✅ `PlanUpdate` | builds `RunRequest` (`payment_status = not_allowed` unless intent is `buy`) | — |
| `runner` | ✅ `bind_tools` (one call per turn) | builds a fresh step brief (§9.5): plan, user memory, playbook for this page, recent actions, live page | — |
| `tool_exec` | — | runs browser actions and `read_playbook`; `fill {phone}`/`{otp}` typed by code; opens the pay guard only for the approved live summary; records pay attempts; validates `report`; `report(done)` sends the QR; step cap and loop detector | `send_payment_qr` once |
| `human` | ✅ `reply.md` → `PlanUpdate` (approval only; skipped for `None`) | `request(otp)`: OTP limit, **interrupt `otp`**. `request(approval)`: reads the summary in code, budget check before asking, dedupe by fingerprint, **interrupt `approval`**, applies §8.3 | `say` breakdown once per total |
| `finish` | — | builds the one closing message from `RunRequest` + report | final `say` (driver) |

### 4.2 Routing functions (`agent/graph/routing.py`, pure Python)

| Function | Rule |
|---|---|
| `route_after_tool_exec` | a report (from the runner or a limit) → `finish`; a pending `request` → `human`; else `runner` |
| `route_after_human` | a terminal outcome (declined, no answer, over budget, blocked) → `finish`; else `runner` with the tool result |

Whether a payment can happen is not a route: it is the pay guard in `tool_exec` (§7).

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

### 5.3 What comes back

The run ends with `RunnerReport` (how it ended) next to the final `RunRequest` (plan, plan history, checkout, approval, asks per total, payment attempts, QR sent), plus `decision_trail` (every model decision with its reasoning, in order) and `actions` (what the browser agent did, §9.5). `finish` turns them into the one closing message.

```text
RunnerReport  { reasoning, kind: answered|unavailable|blocked|done|declined|no_answer|over_budget, answer, prices, unavailable_items }
decision_trail[] { node, decision, reasoning, provider }   e.g. {"node": "classify_reply", "decision": "approve", "reasoning": "\"go ahead\" agrees to pay ₹93."}
```

The payment summary is read by code (`agent/domain/checkout.py`), never by a model, so there is no model output that describes the page.

### 5.5 How the run knows it may pay

| `plan.intent` | `payment_status` after planner | Runner tools | Path to a payment |
|---|---|---|---|
| `lookup`, `question` | `not_allowed` (permanent) | `click`, `fill`, `scroll`, `goto`, `read_playbook`, `report(answered\|unavailable\|blocked)` | none |
| `buy` | `ready` | + `request(otp\|approval)`, `report(done\|unavailable\|blocked)` | `request(approval)` → clear approve of this exact total → `approved`; the pay guard compares the live summary on every click |

---

## 6. State and runtime context

### 6.1 Graph state (`agent/graph/state.py`) — serialisable dicts only

```python
class RunState(TypedDict, total=False):
    message: str                       # the user's first message
    run: dict                          # RunRequest.model_dump() — the single source of truth
    calls: list[dict]                  # the runner's queued calls for this page {name, args, target} (§9.6)
    dropped: int                       # calls beyond SHOPPER_MAX_ACTIONS_PER_STEP
    actions: Annotated[list[dict], operator.add]   # ActionRecord per step (bounded by the step cap)
    memory: Annotated[list[dict], operator.add]    # MemoryItem per user answer (never an OTP)
    pending: dict | None               # {"what": "otp" | "approval"} waiting for the human node
    runner_report: dict | None         # how the run ended
    final: str                         # closing message from finish
    decision_trail: Annotated[list[dict], operator.add]   # {node, decision, reasoning, provider}
```

Everything about the order lives in `run`; `actions` and `memory` are what the next step brief is built from. There is no chat history in state: each runner step gets a fresh brief (§9.5). LangGraph's own checkpoint records which node is running, so `RunRequest` stores the **business status** (`status`, `payment_status`), never node names.

### 6.2 Runtime context (`agent/graph/context.py`) — never checkpointed

`RunContext { chat, browser: BrowserPort, models: Models, shop_url, run_id, config: Config, otp_inbox }`, passed with `graph.invoke(..., context=ctx)` and read in nodes via `runtime: Runtime[RunContext]`. Holds the Playwright page, the chat object and LangChain models. OTP values never enter state.

---

## 7. Payment and the pay guard (code)

The runner clicks the store's Pay button like any other element. Whether that request reaches the store is decided in `tool_exec`, before every browser action:

1. If the run has an `approval`, code parses the **live** payment summary (`agent/domain/checkout.py`: item lines, delivery and total must add up, else no summary) and computes its fingerprint.
2. The guard opens (`browser.allow_payment(True)`) only if `payment_allowed(run)` holds for that live summary (amount and fingerprint equal the approval) and fewer than `max_pay_attempts` requests went through. It closes again right after the action.
3. A pay request that passed the guard is recorded as a `PaymentAttempt` (`payment_status = paying`). Errors come back as pages the playbook explains: gateway error → back and Pay again under the same approval; total changed → `request(approval)` for the new total; OTP needed → `request(otp)`.
4. `report(done)` makes code capture the QR on the scan-to-pay page and call `chat.send_payment_qr(png, approval.amount_inr)` once (`payment.qr_sent`). Without a payment it is refused.

**Tested offline:** Pay before approval is blocked; Pay after the cart changed is blocked (fingerprint); a gateway error retries once under the same approval; the QR is sent once with the approved amount.

---

## 8. Human-in-the-loop: interrupts and the driver

### 8.1 Driver loop (`agent/main.py`)

```python
def run(message, chat, shop_url):
    with BrowserSession(shop_url, headless=env_headless(default=True)) as browser:
        ctx = RunContext(chat=chat, browser=browser, models=Models(config))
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
- `interrupt()` lives in the `human` node, with only reads (observe) before it: **LangGraph re-runs the interrupted node from its start on resume**, so nothing with side effects may come before it.
- Nodes never call blocking chat methods; only the driver does. Nodes may call `say` / `send_payment_qr`, always behind a marker in state.

### 8.3 Reply classification (LangChain structured output)

The reply classifier returns the **same `PlanUpdate`** as the planner (`structured(role, PlanUpdate)`), given the reply, the current plan and the total being asked about. It returns the full updated plan plus `decision_on_total`. `None` → no model call; code sets `payment_status = no_answer`. Anything not clearly approving is not `approve`.

Code applies the update and routes (`route_after_reply`), checking in this order:

| # | Condition (code) | Effect on `RunRequest` | Next | Re-ask? |
|---|---|---|---|---|
| 1 | reply is `None` | `payment_status = no_answer` | `finish` | never |
| 2 | `decision_on_total == decline`, or new intent ≠ `buy` | `payment_status = declined` | `finish` | never |
| 3 | `items` changed (diff ≠ ∅) and plan changes < `max_plan_changes` | plan updated, `approval = null`, `payment_status = ready`, `status = browsing` | `runner` (make cart match plan) → summary → `request(approval)` for the new total | new total |
| 4 | total > `max_budget_inr` or a line > its `per_item_budget_inr` (budgets may come from the reply) | `payment_status = over_budget` | `finish` (explain) | never |
| 5 | `decision_on_total == approve` | `approval = {amount, fingerprint, reply}`, `payment_status = approved` | `runner` clicks Pay; the guard lets this summary through (questions in the same reply are answered with `say` first) | — |
| 6 | new `questions` | — | code-built breakdown said once → runner asks again | once per total |
| 7 | `undecided` (unclear, unsupported change such as "use my other card") | — | runner asks again | once per total, then `finish` (`no_answer`) |

| Example reply | PlanUpdate (abridged) | Row |
|---|---|---|
| "Yes, go ahead" / "ok" / "No problem, go ahead" | plan unchanged, `approve` | 5 |
| "No, leave it for now" | plan unchanged, `decline` | 2 |
| *(no answer)* | — | 1 |
| "Yes, but only if it's under ₹90" | `max_budget_inr: 90`, `approve` | 4 (93 > 90) |
| "Make it 2" / "add a loaf of bread" | items updated, `undecided` | 3 |
| "Wait, is delivery included?" | `questions: [...]`, `undecided` | 6 |
| "Go ahead but use my other card" | plan unchanged, `undecided` | 7 (UPI only) |

Implemented in the `human` node (`agent/nodes/human.py`); the classifier prompt is [reply.md](../agent/prompts/reply.md). The summary sent with `request_approval` and the answer to a question are both code-built from the page (`agent/domain/checkout.py`), e.g. "Toned Milk 1 L ×1 ₹68 + delivery ₹25 = ₹93"; the question answer is said once per total. A repeat request for an already-approved fingerprint returns the earlier result without asking; a total is asked at most twice.

---

## 9. Runner (browser agent)

### 9.0 Browser port (built before the real browser — D-28)

The runner never touches Playwright directly. It works through `BrowserPort` (`agent/browser/port.py`): `observe() -> Observation`, `click(element_id)`, `fill(element_id, text)`, `scroll(direction)`, `goto(path)`. Impossible actions (unknown id, off-site path, the blocked payment request) raise `BrowserActionError`, which `tool_exec` turns into an error line in the next observation — never a crash.

- `Observation` / `Element` DTOs live in `agent/schemas/page.py`; `render_observation()` (`agent/browser/render.py`) produces the `[id] role "name" (context)` text, escaped with `wrap_safe` and capped at `SHOPPER_MAX_OBSERVATION_CHARS`.
- Tests run the agent on the real FreshCart served locally (`tests/shop_server.py`, one server per test session). The runner model is scripted by `tests/harness.py`: a policy that reads only the step brief, with per-test overrides. The scripted FakeBrowser that stood in before the real session existed was removed (D-37).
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

### 9.2 Tools (D-32)

Prompt: [agent/prompts/runner.md](../agent/prompts/runner.md). The plan goes in `<plan>`, the trusted playbook in `<playbook>`, the latest observation in `<page>`. Every tool takes a one-sentence `reasoning`.

| Tool | Purpose | Intents |
|---|---|---|
| `click(element_id)` | click a numbered element | all |
| `fill(element_id, text)` | type; exactly `{phone}` / `{otp}` makes **code** type the user's number / the code they gave | all |
| `scroll(direction)` | reveal content | all |
| `goto(path)` | same-origin navigation only | all |
| `read_playbook(section)` | read a playbook section by name (when no section matched the page) | all |
| `request(what: otp \| approval)` | pause for the user (`human` node) | `buy` |
| `report(kind, message, items, alternatives, prices)` | finish. Lookups: `answered \| unavailable \| blocked`. Buys: `done \| unavailable \| blocked`; `done` sends the QR. Code checks required fields per kind | all |

### 9.3 Observation and the site playbook

`dom.js` tags visible interactive elements with `data-shopper-id` and returns `url, title, text, elements [{id, role, name, context}], errors`; hidden inputs and typed values are never returned. `tool_exec` observes before and after every action and records what changed (§9.5).

**Playbook** ([agent/prompts/steps.md](../agent/prompts/steps.md), `agent/runner/playbook.py`): sections tagged `path` (URL path or `*`), `has` (text that must be on the page) and `intents`. Code selects the sections matching the live page and the plan's intent (plus `always`) and puts them in the step brief's `<playbook>`. An unmatched page gets the table of contents and `read_playbook`. Page text cannot fake a `<playbook>` block (`wrap_safe` escapes it). Lookups never see sign-in or payment sections. No eval texts and no `/mock` paths in the playbook (tested).

### 9.4 Limits

Runner step cap (`max_runner_steps`, 40), loop detector (the same action on the same target and URL 3 times **with no visible change** → blocked; repeats that keep changing the page, such as Add × packs, are progress), explicit graph `recursion_limit` (LangGraph's default is effectively unbounded — verified 1,000 steps without error), wall clock `SHOPPER_WALL_CLOCK_S` (480 s, checked by `tool_exec` before every step via `RunContext.out_of_time()`; the grader kills at 10 min), one-time codes `SHOPPER_MAX_OTPS` (3: sign-in, payment, sign-in again after session expiry).

### 9.5 Step brief (D-33)

Each runner step is one fresh prompt, built by `agent/runner/brief.py` from state; nothing accumulates, so the prompt stays the same size however long the run is.

```text
SYSTEM  runner.md (role, master rules, tools, examples) — fixed, cached
USER    <plan>      intent, items, budgets, questions
        <memory>    what the user told us: "One-time code #1: the user gave it." · "Asked to approve ₹93 (ask 1 of 2): the user said "ok" → approved."
        <playbook>  sections for this page and intent (or the table of contents)
        <history>   last 15 steps, written by code: "3. click button "Add to cart" (Toned Milk 1 L ₹68) → same page; now shows Cart (1)"
        <page>      "Step k of 40." + the live observation (ids valid only here)
→ exactly one tool call
```

- `ActionRecord {n, tool, target, at, result}` (`agent/schemas/brief.py`): `target` names the element by role, name and card, never a bare id; `result` is what code saw change (URL, new element names such as a cart count, new error lines, "failed: …" for a blocked or impossible action). Corrections (unknown tool, invalid arguments, no tool call) are recorded the same way, so the model sees them next step.
- `MemoryItem {kind: otp|approval, text}`: written by the `human` node; holds reply text and outcome, never the OTP.
- `<memory>`, `<history>` and `<page>` text goes through `wrap_safe`, so page or reply text can't open a trusted block.
- Step cap = number of actions; loop detector = the same tool, target and URL `SHOPPER_LOOP_REPEAT_LIMIT` times in a row.
- Trade-off: only the system prompt is cached (short runs cost more than a growing, cached chat; long runs cost less). Earlier pages are seen only as one-line summaries.

---

### 9.6 Queued actions per page (D-43)

`SHOPPER_MAX_ACTIONS_PER_STEP` (default **4**; `1` = one call per action) lets the runner return up to N function calls for the page in `<page>`, e.g. type into the search box and press Search, or add an item once per pack. With 1 the extra calls are dropped and noted in history, as before.

- **Each playbook page lists its actions.** `steps.md` sections end with *Actions on this page* and carry a `leaves:` tag (element names that take you to another page). The runner prompt stays shop-independent: "queue only actions the playbook lists for this page; an action that leaves the page, `request` and `report` must be last".
- **`tool_exec` runs the queue in order** (one graph step, one span per action with `shopper.queue = "k of n"`). Before every action after the first it re-reads the page and finds the target again by its fingerprint (role, name, context), captured by the runner from the page the model saw. It must match exactly once, and then the element's *current* id is used: FreshCart reloads the page on Add. Otherwise the rest is skipped, never guessed (the same rule as Stagehand's self-heal fallback).
- **The queue stops after:**
  - an error or failure;
  - a pay request (the pay guard still checks the live summary per click);
  - a click on a `leaves:` element, or a `goto`;
  - a URL change;
  - `request` (the run pauses) or `report` (the run ends).

  Skipped calls are recorded (`skipped: the page changes after "Checkout"`, `skipped: waiting for the user`), so the next brief shows exactly what ran. Each action counts against the step cap and the loop detector.
- **Claude:** `parallel_tool_calls` follows the setting; the calls are run in order, never concurrently. **Gemini:** forced function calling already allows several.
- **Tested offline on the real shop** (`tests/test_batch.py`):
  - search box and button run from one reply;
  - Add ×2 is re-found across the reload;
  - a next-page action is skipped;
  - `request` ends the queue, and Pay happens once after the answer;
  - a payment ends the queue;
  - the step cap counts every action;
  - the default 1 keeps the old behaviour;
  - the target check never guesses.
- **Measured** (4 grader runs, D-43): 12/12 on and off for Sonnet and Gemini Flash-Lite; Sonnet −24 % runner calls, −15 % time, −16 % cost; Gemini −17 % calls. Models queued only same-page pairs (fill + submit, click + goto); no skips.

## 10. Sign-in

No separate node (D-31; D-30 superseded). The playbook's `login` / `verify` sections tell the runner: `fill` the number box with `{phone}`, click Send OTP, `request(otp)`, `fill` the code box with `{otp}`, Verify. The same steps cover an OTP asked at payment time.

- `request(otp)` → `human` node: refuses past `max_otps`, then **interrupts `otp`**. The driver calls `chat.request_otp`, puts the code in `RunContext.otp_inbox` (never checkpointed) and resumes with `{"reply": true/false}`. No code → blocked.
- `fill {otp}` pops the code from the inbox and types it; the model never sees it, and `dom.js` never echoes typed values. Tested: the code appears nowhere in state, messages or the decision trail.
- `{phone}` comes from `request.user.phone` (chat profile), never from a model.

---

## 11. Failure handling (brief question 3)

| Failure | Detection | Handling | Proven by |
|---|---|---|---|
| User never answers | approval resume value `None` | `finish` (`no_answer`), never re-ask | eval `user_never_answers` |
| Total changes after yes | 409 "The total changed to ₹103" | playbook: Review → new summary → `request(approval)` for ₹103 (new fingerprint) | eval `price_changes_after_yes` ([93, 103]) |
| Run crashes after yes | checkpoint has `run.approval` | see §11.1 | unit tests |
| New OTP mid-checkout | OTP field / 403 at pay | playbook `payment otp` section → `request(otp)`, `fill {otp}`, Pay; approval kept | eval `otp_again_at_payment` (≤ 2 OTPs) |
| Gateway error | 502 | Back, Pay again under the same approval (≤ `max_pay_attempts`) | eval `payment_gateway_error` |
| Session expires | redirect to login | playbook login steps, then Pay without re-ask if amount + fingerprint unchanged | extra scenarios |
| Item not sold | "No products match" | `report(unavailable)` → `finish`; no sign-in, no approval | eval `item_not_sold` |
| Over budget | code compare in the `human` node before asking | `finish` (`over_budget`), no approval asked | extra scenarios |

**Crash message:** if the run fails with an exception, `run()` says the generic apology ("nothing was ordered or paid") only when no pay request got through. Otherwise it says an order may have been placed and asks the user to check before retrying (seen live after a DNS outage that hit right after paying, D-44).

### 11.1 Crash after yes — what really happens (`agent/graph/resume.py`, D-39)

- `SHOPPER_CHECKPOINTER=sqlite` saves every step to `SHOPPER_CHECKPOINT_DB`; the default stays in-memory (the grader runs each scenario in a fresh process).
- `thread_id` comes from the request's idempotency key (phone + shop + message), so calling `run()` again with the same message finds the saved run. A **finished** run is never resumed: the same words later start a new thread.
- The browser died with the process, and the shop's session (cart, sign-in) with it. Resume continues at the runner with a `restart` memory line: rebuild the cart, sign in again (**one more OTP**), re-open the summary. The old approval is reused **only if the live total and fingerprint equal `run.approval`**; the pay guard enforces it, so no re-ask in the common case.
- Every pay request that passes the guard is a `PaymentAttempt`; an attempt answered by an error page (gateway error, total changed) is marked `refused`. If any attempt was **not** refused and no QR was sent, the order may exist → resume **does not pay again** and tells the user to check their orders. *Never double-pay* over *always complete*.
- Tested on the real shop (`tests/test_resume.py`): crash after yes → pays once, no second ask; crash after the pay request → no second order; refused payment then crash → pays once; finished run not resumed.
- Limit: a crash *inside* the pay click (request sent, step not saved) is not recorded; that window is one browser call.

---

## 12. LLM usage (LangChain)

### 12.1 Providers: Claude primary, Gemini fallback

Both providers sit behind `agent/llm/llm.py`; nodes get a per-run `Models` object from `RunContext.models` and never import a provider class.

```python
models = Models(config, run_id=run_id)             # a ProviderBreaker and a JsonlLLMLogger per run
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

**When the fallback fires** (`is_provider_error`): Anthropic rate limit, 5xx/overloaded, timeout, connection, auth and permission errors, and a 400 that reports a spend limit, credit balance or billing problem (seen live, D-44); Google `ServerError` and 401/403/408/429; `RefusalError`; `StructuredOutputError` (output still invalid after **one repair retry on the same provider**). It never fires on a model's *answer* or on our own bugs (those raise).

**Sticky per run:** `ProviderBreaker` opens after 2 primary failures in one run; every later call goes straight to the fallback (no provider flip-flop inside a runner conversation).

**Logged:** each call writes `provider, model, role, fallback_used, latency_ms, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens` to `runs/<run_id>/llm.jsonl`.

### 12.1.1 Prompt caching

Every run resends the same long system prompts (planner ≈ 2–3K tokens; runner ≈ 2K plus tool schemas, 10–30 calls per run), so the stable prefix is cached on Claude.

- **Claude only:** `add_cache_markers` runs on the Anthropic branch just before the request; prompts stay provider-neutral and Gemini never receives `cache_control` (Gemini caches stable prefixes implicitly; explicit `cached_content` is skipped — small prompts, extra lifecycle code).
- **Breakpoint:** 1 on the last system block (caches `tools + system`, the order Claude renders them). The runner's user message is a fresh step brief every call (§9.5), so nothing after the system prompt is reused; no rolling breakpoint.
- **TTL:** default 5 minutes — calls in a run are seconds apart and eval scenarios run back to back; the 1-hour TTL (2× write) buys nothing here.
- **Prefix stability rules** (tested in `tests/test_prompts.py`): only per-config values (`store_name`, `max_steps`) may appear in a system prompt; plan JSON, observations, messages and replies live in user/tool messages; tool order is fixed per intent; JSON inside prompts is dumped with sorted keys; model and effort never change mid-run.
- **Thresholds:** minimum cacheable prefix is 512 tokens on Sonnet 5.5 / Haiku 5.5; both prompts are above it. Cache reads cost 0.05× input on Sonnet 5.5; writes 1.25×.
- **Check it works:** `cache_read_tokens > 0` on the second call in `llm.jsonl` (live test `test_live_models_and_prompt_cache`). Zero across repeated calls means something volatile entered the prefix.

### 12.2 Calls

| Call | Node | Output | Role |
|---|---|---|---|
| Plan | `planner` | `PlanUpdate` | reasoning |
| Browse | `runner` | tool calls | navigator |
| Classify reply | `human` (approval) | `PlanUpdate` (same format as the planner) | reasoning |

The payment summary, the approval text and the question answer are read and built by code (`agent/domain/checkout.py`), not a model.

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
| `settings_from_config()` | Picks the backend from `SHOPPER_TRACING`; LangSmith stays off without a key |
| `disable_auto_tracing()` | Forces `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` off: LangChain's env-driven tracer would send traces without our redaction |
| `redact()` | Replaces standalone 6+ digit runs (OTPs, phone numbers) and `otp` / `phone` / `api_key` / `password` / `token` fields with `[redacted]`; prices (≤ 5 digits) and digits inside ids/hashes stay |
| `setup_phoenix()` | Once per process: OpenTelemetry `TracerProvider` (resource `openinference.project.name`), `BatchSpanProcessor` → `RedactingSpanExporter` → OTLP/HTTP, then `LangChainInstrumentor().instrument()` |
| `RedactingSpanExporter` | Rebuilds every span with `redact()`-ed attributes before export — nothing sensitive leaves the process |
| `session()` | Opens **one root span `ai-shopper-run` for the whole run** (input message; at the end intent, outcome, payment status, approved total, step count) and groups it under `thread_id`. Every `graph.invoke`, including resumes after OTP/approval, is a `graph` child of it, so one run is one trace |
| `span()` | A named child span (no-op when Phoenix is off). Used for `tool.<name>[.<kind>]` (e.g. `tool.click`, `tool.request.approval`, `tool.report.done`: args without reasoning, `shopper.reasoning`, result text, `shopper.next`), `human.otp` / `human.approval` (twice per pause: before the interrupt and on resume) and `user.otp` / `user.approval` (what the driver asked and the reply; never the OTP) |
| `run_config()` | `run_name`, `tags`, `metadata` (`run_id`, `thread_id`, …); adds the LangSmith tracer, or sets up Phoenix |
| `trace_url()` | LangSmith run link, or the Phoenix projects page |
| `flush()` | Sends pending LangSmith traces and force-flushes the Phoenix span processor — the grader kills the agent process right after `run()` returns |

**Driver wiring:** `run()` (agent/main.py) merges `run_config(...)` into the graph config, runs the graph inside `session(...)`, logs `trace_url()`, and calls `flush()` in a `finally`.

**Reading a run in Phoenix:** `ai-shopper-run` → `graph` → `runner` → `runner.llm` (the model's tool call) → `tool_exec` → `tool.<name>` (what ran and what the runner saw next). Pauses show as `human.*` → `user.*` → next `graph`. Tested offline: a full purchase is one trace with the expected tool span sequence and no OTP in any attribute.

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
| R21 | Fallback hides a broken primary (silently paying more / slower) | `fallback_used` logged per call; `provider` per decision-trail entry; metric: fallback rate |
| R22 | Page text and replies also go to Google | Documented in §18; no OTPs or keys in prompts |
| R23 | Prompt injection via user message, replies or page text | Six layers in §18; payment cannot be reached by model output alone |
| R24 | Runner clicks the shop's Pay button with generic `click` | Pay request network-blocked unless the live summary equals the approved amount and fingerprint (§7); tested |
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
| After `approve`, the run pays and sends the QR once (`tests/test_purchase_flow.py`) | offline | **B** |
| Real FreshCart in Chromium through `run()`: purchase, gateway error, price change [93, 103], OTP at payment (`tests/test_purchase_real_shop.py`) | offline (scripted model, real shop) | **A**, **B**, money rules |
| Static guards: no `shop`/`evals` imports, `/mock` only refused, no eval texts in code or prompts, no keyword branching, no pay/approve tool, `runner.md` shop-independent (`tests/test_static_guards.py`) | static | **C**, grader rules |
| Golden sets: 37 planner + 36 reply cases incl. injection; lookups never planned as buy, decline precision 100 %, injected text never approves (`tests/test_golden_live.py`) | live (Claude + Gemini) | **C**, reply classification |
| Lookups get no `request` tool and no `report(done)`; Pay is blocked without an approval | static + offline | **C** |
| Routing unit tests: every decision × total × budget combination | pure unit | money rules |
| Money invariants: pay only when the payment rule holds (§5.2); approval amount is `int`; ≤ 2 asks per total; never 2 clicks without re-observe | offline | wrong-amount pay, double orders |
| Interrupt/resume tests: resume values `"yes"`, `None`, question; crash with in-flight attempt never re-pays | offline | waiting/crash logic |
| Playwright-in-graph test: a real click inside `tool_exec` | offline | R1 regressions |
| Static: `agent/` never imports `shop.*`/`mock_client`; `/mock` only in the block rule; prompts contain no eval texts | static | cheating, overfitting |
| Planner golden set (≥ 30; lookup/question → never = 100 %) | live LLM | **C** after prompt edits |
| Reply golden set (≥ 30; approve/decline precision 100 %) | live LLM | yes/no confusion |
| Public evals ×3 + `evals/scenarios_extra.json` | end-to-end | hidden-set regressions, flakiness |

**CI rule:** changes to `agent/prompts/`, `agent/graph/routing.py` or `agent/graph/graph.py` must pass the offline suite; prompt changes also run the golden sets and the public evals.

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
  graph/               how the run is wired
    graph.py           build_graph(): nodes, edges, compile(checkpointer)
    routing.py         route_after_planner / _tool_exec / _human (pure, unit-tested)
    state.py           RunState (LangGraph state, dicts only)
    context.py         RunContext (live objects, never checkpointed; wall clock)
  nodes/               planner.py runner.py tool_exec.py (+ pay guard) human.py (otp / approval) finish.py
  domain/              the order record and money rules (no I/O, no LLM)
    contract.py        new_run_request(), apply_plan_update(), diff_plans(), payment_allowed(); schema export
    checkout.py        payment summary parsed by code, fingerprint, approval summary and breakdown text
  runner/              what the runner is shown each step
    brief.py           the step brief; names actions and what changed
    playbook.py        parses prompts/steps.md, selects sections per page and intent
  schemas/             DTOs (pydantic models) — the Python counterpart of a Java `dto` package
    common.py          shared field types (Rupees, Intent, Uom, statuses) + Item
    plan.py            PlanUpdate, Plan, PlanDiff, ItemChange, PlanHistoryEntry
    page.py            Element, Observation, RunnerReport, SummaryLine
    brief.py           ActionRecord, MemoryItem (step brief inputs)
    run.py             RunRequest, RequestInfo, User, Store, Limits, Checkout, Approval, Payment, PaymentAttempt
    tools.py           runner tool argument DTOs (ClickArgs, FillArgs, RequestArgs, ReportArgs, ReportBuyArgs …)
  tools/browser_tools.py   seven tools: ToolSpec, specs_for(intent), spec_named, tools_for(intent) (fixed order)
  browser/port.py          BrowserPort protocol + BrowserActionError
  browser/render.py        Observation → prompt text (escaped, capped)
  browser/session.py       Playwright context, /mock block, same-origin, pay guard + pay request count
  browser/playwright_browser.py  BrowserPort on Playwright (dom.js observation, QR capture)
  llm/llm.py           provider factory (Claude primary, Gemini fallback), breaker, prompt caching, logging, load_prompt, fakes
  utils/tracing.py     Phoenix / LangSmith tracing with redaction
  utils/untrusted.py   wrap_safe(): escape delimiter tags, cap length (injection layer 2)
  prompts/             planner.md runner.md reply.md _master.md + steps.md (site playbook)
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
| 5. Capability limits | graph + routing + browser | No pay tool exists; the payment request is network-blocked unless the live summary equals the approved one (§7); payment mode, budgets, user details and routing are code; lookups have no path to `payment` |
| 6. Code checks on model claims | `agent/domain/checkout.py`, pay guard | Totals must appear on the page; cart must match the brief; the user approves the exact total |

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
