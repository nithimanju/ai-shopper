# Design note — One approval, one run

**Result:** public set 12/12 on Claude and on Gemini 3.1 Flash-Lite; 17 extra scenarios (combined failures, session expiry, new wordings): 17/17 on both; must-pass passed in every run (table in §9). 190+ offline tests run the agent on the real FreshCart in Chromium with scripted models.
**Stack:** Python 3.11, LangGraph 1.2 (graph, interrupts, checkpoints), LangChain (Claude primary, Gemini fallback), Playwright (sync Chromium), pydantic, Arize Phoenix for local traces.
**Deeper reading:** [ARCHITECTURE.md](ARCHITECTURE.md) (current design) · [DECISIONS.md](DECISIONS.md) (every choice, who made it, what the AI got wrong).

## 1. The problem in one sentence

The old flow treated "ask for approval" as the end of a browser run, so a "yes" started a new run (new sign-in, new OTP, new cart) — and a keyword list decided what counted as a purchase. The fix is structural: **the approval is a pause inside the run that pays**, and **whether a payment may happen is decided by code over a typed record, never by a model or a keyword**.

## 2. Shape of the run (state machine)

```mermaid
flowchart LR
    START((start)) --> planner
    planner -- "nothing to shop for" --> finish
    planner --> runner
    runner -- "one tool call" --> tool_exec
    tool_exec -- "action + what changed" --> runner
    tool_exec -- "request(otp | approval)" --> human
    human -- "interrupt → user answers → result" --> runner
    tool_exec -- "report / step, loop or time limit" --> finish
    human -- "decline · no answer · over budget · OTP limit" --> finish
    finish --> END((end))
```

- **planner** (LLM, structured output): the message → `PlanUpdate`. Code builds the `RunRequest`.
- **runner** (LLM, bound tools): each step gets a *fresh brief* — plan, what the user told us, the store playbook for this page, the last 15 actions (written by code), the live page — and returns **one** tool call.
- **tool_exec** (code): runs it in the graph's thread (sync Playwright), records what changed, enforces the pay guard and limits.
- **human** (code + one LLM call): pauses with LangGraph `interrupt()` for an OTP or the approval; classifies the reply.
- **finish** (code): the one closing message.

One `run()` = one graph thread = one Chromium context, from the first search to the QR code. A "yes" resumes the same graph; there is no second run to start.

**Runner tools (7):** `click`, `fill` (text `{phone}` / `{otp}` is typed by code; the model never sees either), `scroll`, `goto` (same site only), `read_playbook`, `request(otp|approval)` (purchases only), `report(kind, …)` (`done` sends the QR, in code).

## 3. Q1 — Contract

The planner and the browser agent share one typed record. Models only ever *propose*; code applies.

```jsonc
// PlanUpdate — what a model proposes (planner, and the reply classifier: same format)
{ "reasoning": "\"get me\" asks to obtain an item…",       // written first, logged, never branched on
  "intent": "buy",                                          // buy | lookup | question
  "items": [{"name": "milk", "qty": 1, "uom": "L", "per_item_budget_inr": null}],
  "max_budget_inr": null, "questions": [],
  "decision_on_total": null }                               // replies only: approve | decline | undecided

// RunRequest — the run's single source of truth, written only by code
{ "request":  {"run_id", "thread_id", "user": {"name", "phone"}, "store": {"name", "base_url"},
               "limits": {"max_runner_steps": 40, "max_otps": 3, "max_pay_attempts": 4,
                          "max_plan_changes": 2, "wall_clock_s": 480}},          // fixed for the run
  "plan": {"intent", "items", "max_budget_inr", "questions"},  "plan_history": [ {source, diff, reasoning} ],
  "status": "browsing|at_summary|answered|unavailable|blocked|done",
  "payment_status": "not_allowed|ready|awaiting_approval|approved|paying|paid|declined|no_answer|over_budget",
  "checkout": {"lines": [{"name", "qty", "line_total_inr"}], "delivery_inr", "total_inr", "fingerprint"},
  "approval": {"amount_inr", "fingerprint", "reply_text"} | null,
  "asks_for_total": {"93": 1}, "payment": {"attempts": [{"n", "amount"}], "qr_sent": false},
  "otps_requested": 1 }

// What comes back: RunnerReport + the final RunRequest + decision_trail + actions
{ "kind": "done|answered|unavailable|blocked|declined|no_answer|over_budget", "reasoning", "answer", "prices", "unavailable_items" }
```

Full JSON Schema: [contract.schema.json](contract.schema.json).

**How the agent knows whether this task may pay.** `intent` comes from a model; the permission does not.
- `intent ≠ buy` → `payment_status = not_allowed`, permanently (a validator rejects anything else). Lookups are not even offered `request` or `report(done)`.
- A purchase may pay only when **`payment_status == approved` and `approval.amount_inr == live total` and `approval.fingerprint == live fingerprint`** (`payment_allowed()` in `agent/domain/contract.py`).
- The **pay guard** is a browser route rule: the shop's pay request is blocked unless that rule holds for the summary on screen *at the moment of the click*. The runner clicks Pay like any button; code decides if the click goes through.
- `checkout` (lines, delivery, total) and the fingerprint are parsed by **code** from the page; the summary is rejected unless the lines add up to the total.

## 4. Q2 — Approval: wait, answer, continue

1. On the payment summary the runner calls `request(approval)`. The `human` node reads the summary in code, checks budgets (over budget → stop, no ask), and calls `interrupt({"kind": "approval", "amount_inr": 93, "summary": "Toned Milk 1 L ×1 ₹68 / Delivery ₹25 / Total ₹93"})`.
2. `run()` sees the interrupt, calls `chat.request_approval(93, summary)` — the exact int total — and resumes the **same** graph with `Command(resume={"reply": text})`. Same thread, same browser, same cart.
3. **Classification without keywords:** the reply goes to the reply classifier (`agent/prompts/reply.md`, structured output) with the current plan and the asked total. It returns the **whole updated plan** plus `decision_on_total`. Code diffs it against the plan and decides, in this order:

| # | Code condition | Outcome |
|---|---|---|
| 1 | reply is `None` | no model call · `no_answer` · stop |
| 2 | `decline`, or intent no longer buy | `declined` · stop |
| 3 | items changed (diff) | plan updated, approval cleared · runner fixes the cart · ask the **new** total |
| 4 | total over a budget (incl. one from the reply: "yes if under ₹90") | `over_budget` · stop |
| 5 | `approve` | `approval = {93, fingerprint, reply}` · runner clicks Pay |
| 6 | new question | code-built answer from the page ("₹68 + delivery ₹25 = ₹93") · ask again |
| 7 | `undecided` (unclear, "use my other card") | ask again |

`request_approval` is called **once per distinct total**; a total is asked at most twice (rows 6–7), then `no_answer`. The outcome is written into the runner's next brief ("Asked to approve ₹93: the user said "ok" → approved"), so the runner always knows to pay — approval is never the end of its job.

## 5. Q3 — Failures

| Failure | What happens (all in the same run) |
|---|---|
| **User never answers** | `request_approval` returns `None` → row 1: no model call, `no_answer`, "Nothing was ordered or paid." Never re-asked. |
| **Total changes after the yes** | The shop answers the pay request with "total changed to ₹103". The runner clicks Review; the summary now has a **new fingerprint**, so the pay guard blocks paying under the old approval; `request(approval)` asks for ₹103. Eval: approvals `[93, 103]`, one order of ₹103. |
| **Run crashes after the yes** | With `SHOPPER_CHECKPOINTER=sqlite` every step is saved. `run()` again with the same message (same `thread_id`) continues the unfinished run in a fresh browser: rebuild the cart, sign in again (+1 OTP), re-open the summary, and pay **without re-asking only if total and fingerprint still match the approval** (the pay guard). If a pay request already went through (an attempt not refused by an error page) and no QR was sent, it **never pays again** and tells the user to check their orders. Tested on the real shop: crash after yes → one order, one ask; crash after the pay request → no second order; gateway error then crash → pays once. Limit: a crash inside the pay click itself is not recorded. |
| **New OTP mid-checkout** | The summary shows "Paying needs a fresh OTP". The playbook says: click Send OTP → `request(otp)` → `fill {otp}` → Pay. The approval is untouched (same total, same fingerprint), so no re-ask. Eval: 2 OTPs, one order. Session expiry is the same path via the login page; `max_otps = 3` covers sign-in + payment + sign-in again. |
| Also handled | Gateway error → Back, Pay again under the same approval (≤ 4 attempts) · item not sold → `report(unavailable)`, no sign-in, no ask · over budget → never asked · step (40), loop (3×) and wall-clock (480 s, the grader kills at 600 s) limits → "I couldn't finish… nothing was paid". |

The OTP never enters state, logs, traces or the model's view: the driver puts it in a non-checkpointed inbox, and code types it (tested).

## 6. Q4 — Guarding against A, B and C

| Failure | Structural guard | Test that fails if it comes back |
|---|---|---|
| **A** new run to pay | One `run()` owns one browser context and one graph thread; approval is an `interrupt`, not a return | Real-shop purchase: 1 SMS, 1 approval, 1 order, QR sent once (`test_buy_milk_signs_in_once_asks_once_pays_once`) |
| **B** agent stops at approval | No tool ends the run at the summary; `request(approval)` returns to the runner with the outcome; the next brief carries it | Same test asserts `report=done` and a paid order after "yes"; scripted runner reads only the brief |
| **C** keyword "is this a purchase?" | Intent from the planner model; `not_allowed` is permanent for lookups; no purchase tools for lookups; pay guard needs an approval | Lookups can't call `request` (tool error recorded); pay before approval is blocked on the real shop; the playbook contains no eval texts (test) |
| Money rules | Code-only: fingerprint, budgets, asks per total | Cart changed after approval → pay blocked; budget from reply → no order; unclear twice → no third ask |
| Prompt edits | Prompts are files with tests: rendering, stable cached system part, valid JSON examples, injection tags escaped | `tests/test_prompts.py`, `tests/test_brief.py` |

All of these run in the default `pytest` (offline, real Chromium, real local shop, scripted models). A prompt edit that re-introduces A, B or C fails the 12 public scenarios too.

## 7. Q5 — Three production numbers

1. **Approved-and-paid rate:** of runs where the user said yes, the share that end with exactly one order at the approved amount, in the same run. Catches A and B directly. Target ≈ 100% minus shop-side failures.
2. **Unwanted-payment rate:** orders on runs whose intent was not `buy`, or paid at an amount the user did not approve. Must be 0; any non-zero is a page.
3. **Asks per paid order** (with OTPs per paid order next to it): approval asks per successful order. Rising above ~1.1 means the flow is re-asking (B-like loops, flaky totals); OTPs above 1 mean lost sessions (A-like).

Also logged per run (Phoenix trace + `runs/<run_id>/llm.jsonl`): model calls, tokens, cache hits, fallback use, steps, wall time.

## 8. Trade-offs and what I rejected

- **One runner + playbook, not a node per page.** Earlier designs had separate sign-in, approval and payment nodes (~10). A single perception→action loop with a per-site playbook (`agent/prompts/steps.md`, sections picked by code per page and intent) is simpler and is how current browser agents work; the money gates stayed in code. (D-31)
- **Fresh step brief, not a growing chat.** Constant prompt size and an always-visible approval outcome, at the cost of lower prompt-cache reuse on short runs (~15 model calls per purchase today). (D-33)
- **No Browser Use / Stagehand.** They would own the loop; here code must own payment. (D-03)
- **Queued actions per page, on by default** (`SHOPPER_MAX_ACTIONS_PER_STEP=4`, D-43): each queued action is re-checked against the live page and the queue stops at page changes, pauses and payments. Measured on the 12 scenarios: Sonnet −24 % runner calls, −15 % time, −16 % cost, still 12/12; Gemini −17 % calls, still 12/12. The stronger next step is Stagehand-style recorded macros (sign-in, add N packs) replayed in code with a fallback to the model.
- **Deferred:** repeated eval runs and extra hidden-set-style scenarios (#15, #16). See SKIPPED.md.
- **Known limits:** the playbook and summary parser are written for FreshCart (another shop needs its own `steps.md`); summary parsing is text-based and fails closed (no parse → no ask, no pay); the runner needs reliable function calling: `gemini-3.1-flash-lite` first wrote tool calls as text (1/12); after forcing function calls on Gemini and removing text-JSON examples from the prompt it also passes **12/12** (`eval_results_gemini.json`, D-38).

## 9. Results

| Run (final code) | Pass | Must-pass | Mean time / scenario | Model calls | Cost (Claude) |
|---|---|---|---|---|---|
| Public 12, Claude, run 1 ([eval_results.json](../eval_results.json)) | **12/12** | 4/4 | 33 s | 124 | $0.42 |
| Public 12, Claude, run 2 | 11/12¹ | 4/4 | 33 s | 121 | $0.40 |
| Public 12, Claude, run 3 | 11/12² | 4/4 | 50 s | 122 | $0.41 |
| Public 12, Gemini 3.1 Flash-Lite only | **12/12** | 4/4 | 47 s | 133 | — |
| Public 12, Claude primary while Claude refused every call → Gemini fallback³ | **12/12** | 4/4 | 37 s | 129 (96 fell back) | $0.12 |
| Extra 17 ([evals/scenarios_extra.json](../evals/scenarios_extra.json)), Claude ([extra_results.json](../extra_results.json)) | **17/17** | 3/3 | 35 s | 205 | $0.73 |
| Extra 17, Gemini 3.1 Flash-Lite only | **17/17** | 3/3 | 45 s | 223 | — |

¹ The account's Anthropic spend limit was reached mid-run (`400 … usage limits`). That exposed a bug, now fixed: the Gemini fallback didn't treat it as an outage.
² A local DNS outage after the payment went through; both providers were unreachable. The order was placed correctly, but the crash message said "nothing was paid". Also fixed: the message now says an order may exist.
³ Proves the fix for ¹ live: with Claude refusing, the run completed on Gemini (the limit was raised mid-run, so the last calls went back to Claude).

The extra set covers combined failures (gateway error + price change, OTP at payment + gateway error, price change + OTP at payment), session expiry after 20 s and 40 s, new wordings (including Hindi-English), budgets met and exceeded, 👍, "use my other card" then accept, a question then yes, and partial availability. Before two prompt fixes (D-44) Claude scored 13/17 on it.

**Fallback rate in normal operation: 0 %** (no fallback calls in the Claude runs that weren't hit by an outage). Run 3 had 1 fallback call during the DNS outage.
