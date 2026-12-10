# Decision log

Every significant design decision, recording **what the AI proposed**, **what the human decided**, and **why**. This is the record for the review call question *"which LLM decisions did you override, and why?"* and feeds the AI usage report (issue #19).

- **AI** = Claude Code (Opus 5.5) acting as architect / planner in this repo.
- **Human** = Nithin (owner).
- **Outcome:** `Accepted` (AI proposal kept), `Overridden` (human replaced it), `Merged` (human design + AI corrections), `AI-found` (issue the AI discovered and fixed after verification).

New entries go at the bottom; superseded entries are never deleted — mark them `Superseded by D-xx`.

---

## Summary

| ID | Date | Decision | Outcome |
|---|---|---|---|
| D-01 | 2026-12-04 | LLM provider: Anthropic API | Accepted |
| D-02 | 2026-12-04 | Build in `ai-shopper`, starter as first commit | Accepted |
| D-03 | 2026-12-04 | Own browser loop, code-owned payment (no Browser Use) | Accepted |
| D-04 | 2026-12-08 | Re-plan for deadline day | Overridden (human chose a task backlog instead) |
| D-05 | 2026-12-08 | Task tracking: GitHub Project, `AI-Shopper-NN` series, Backlog status | Overridden / extended by human |
| D-06 | 2026-12-08 | Python 3.11 via uv inside WSL Ubuntu | AI-found |
| D-07 | 2026-12-08 | Orchestration: LangGraph + LangChain instead of plain Python | **Overridden** |
| D-08 | 2026-12-08 | Graph shape: planner → runner (tools) → payment with human interrupt | **Merged** |
| D-09 | 2026-12-08 | Approval wait: LangGraph `interrupt()` + driver loop | **Overridden** |
| D-10 | 2026-12-08 | Planner schema: intent buy/lookup/question, budgets, uom | **Overridden** (extended) |
| D-11 | 2026-12-08 | Runner tools and automatic observation | **Merged** |
| D-12 | 2026-12-08 | Own `tool_exec` node instead of `ToolNode` | AI-found (verified) |
| D-13 | 2026-12-08 | Crash recovery via checkpointer, honest limits | AI-found (supersedes custom journal) |
| D-14 | 2026-12-08 | Code-computed cart fingerprint; budgets and routing in code | AI-found |
| D-15 | 2026-12-08 | Documentation set: ARCHITECTURE.md, DECISIONS.md, CLAUDE.md | Human |
| D-16 | 2026-12-08 | Gemini as fallback LLM provider next to Claude | **Overridden** (extends D-01) |
| D-17 | 2026-12-08 | Prompts by role, `reasoning` in every classification, strict output examples, `goal_text` removed | **Overridden** (human requirements) |
| D-18 | 2026-12-08 | Prompt-injection handling in prompts and code | Human request, AI-designed layers |
| D-19 | 2026-12-08 | Worker (runner) prompt + network block on the shop's pay request | Human request, AI-found risk |
| D-20 | 2026-12-08 | No `injection_suspected` output field | **Overridden** |
| D-21 | 2026-12-08 | Master prompt: one place for common rules, role only in role prompts | **Overridden** (human design) |
| D-22 | 2026-12-08 | LangSmith tracing for debugging (opt-in, redacted) | **Overridden** |
| D-23 | 2026-12-08 | One `RunRequest` holds the run; planner and reply share `PlanUpdate`; `intent` ≠ `payment_status` | **Merged** (human design, AI conditions) |
| D-24 | 2026-12-08 | Prompt caching on the Claude branch; LLM factory corrections for 5.5 models | Human request, AI-found corrections |
| D-25 | 2026-12-08 | `agent/settings.py` from `.env`; no hardcoded config; tests isolated from `.env` | Human |
| D-26 | 2026-12-08 | Local tracing with Arize Phoenix in Docker (LangSmith kept as optional cloud backend) | Human choice after AI research |
| D-27 | 2026-12-08 | Code layout: DTOs in `agent/schemas/`, `llm/`, `utils/`, `graph/` packages; docs in `docs/` | Human |
| D-28 | 2026-12-08 | Runner node + tools before the browser session, behind a `BrowserPort` with a `FakeBrowser` | Merged (human order, AI condition) |
| D-29 | 2026-12-09 | Browser session (#5) and DOM observation (#6) built together, real FreshCart behind `BrowserPort` | Accepted (human choice) |
| D-30 | 2026-12-09 | Sign-in as two nodes; the OTP travels through the run context, not state | AI-found (refines issue #8) — **Superseded by D-31** |
| D-31 | 2026-12-10 | One runner + sectioned site playbook + human-in-the-loop tools, instead of separate sign-in / approval / payment nodes | **Overridden** (human design, AI review and conditions) |
| D-32 | 2026-12-10 | Seven generic runner tools: `request(otp\|approval)`, `fill` with `{phone}`/`{otp}`, one flat `report` (done sends the QR) | **Overridden** (human design, AI evaluated first) |
| D-33 | 2026-12-10 | Runner gets a fresh step brief each step (plan, user memory, playbook, recent actions, live page) instead of a growing chat; unused state and schemas removed | **Overridden** (human design, AI review and conditions) |
| D-34 | 2026-12-10 | Batch up to 4 runner actions per page — deferred to the end (issue #34) | Deferred (human decision, AI-designed conditions) |
| D-35 | 2026-12-10 | Correctness fixes before the grader: nothing-to-shop-for skips the browser, code computes multi-pack totals, OTP limit 3, wall clock enforced (issue #36) | AI-found (from live runs and the assessment review) |
| D-36 | 2026-12-10 | Real-FreshCart purchase tests (#37); package layout `graph/`, `domain/`, `runner/`; test-only wrappers removed | Human request, AI-designed layout |
| D-37 | 2026-12-10 | Remove FakeBrowser; every flow test runs on the real local FreshCart (supersedes the fake-store part of D-28) | Human decision after AI trade-off |
| D-38 | 2026-12-10 | Gemini runner: force function calling, inline tool schemas, no text-JSON tool examples in the prompt | AI-found (from the human's Gemini eval run) |
| D-39 | 2026-12-10 | Durable SQLite checkpointer + crash-after-yes resume (issue #13) | Human request, AI design |
| D-40 | 2026-12-10 | Runner stays on Sonnet 5.5: Haiku 5.5 as runner was 10/12, then 7/12 | AI-measured, human-requested runs |
| D-41 | 2026-12-10 | `runner.md` made shop-independent; FreshCart knowledge only in `steps.md` (guarded by a test) | Human request |
| D-42 | 2026-12-10 | Static guards (#14), golden sets (#15), README + SKIPPED.md (#18), AI usage report (#19) | Human request |
| D-43 | 2026-12-10 | Queued actions per page (`SHOPPER_MAX_ACTIONS_PER_STEP`), now default 4 for all providers after measurement; page actions declared in the playbook (supersedes the D-34 deferral) | Human decision after AI research, evaluation and measurement |
| D-44 | 2026-12-10 | Extra scenarios + stability runs (#16); fixes for bare item lists, accepting the supported option, spend-limit fallback, honest crash message | Human request; AI-found fixes from the runs |
| D-45 | 2026-12-10 | Loop detector counts only repeats that changed nothing (5 × Add for 5 L is progress) | AI-found from the owner's demo run |

---

## D-01 · LLM provider

- **AI proposed:** Anthropic API (recommended), alternatives Bedrock, OpenAI.
- **Human decided:** Anthropic API.
- **Why:** strongest tool use for browser agents; simplest SDK; no AWS setup.
- **Consequence:** `ANTHROPIC_API_KEY` in the WSL shell only; models configurable by env.

## D-02 · Repository layout

- **AI proposed:** copy the starter into `C:\dev\ai-shopper`; first commit = untouched starter.
- **Human decided:** accepted; created `nithimanju/ai-shopper` on GitHub.
- **Why:** reviewers see only our diff on top of the starter.

## D-03 · Browser agent approach

- **AI proposed:** own LLM loop with code-owned payment; rejected Browser Use / Stagehand.
- **Human decided:** accepted.
- **Why:** autonomous agent libraries decide when to click "pay"; that conflicts with the core requirement (payment only after a bound approval). Fewer dependencies to defend.
- **Note:** the loop is now implemented as LangGraph nodes (D-07), but the principle stands.

## D-04 · Deadline re-plan

- **AI proposed:** on 8 Dec (deadline day) a compressed one-day plan plus asking the recruiter for an extension.
- **Human decided:** rejected the plan exit; asked for a modular task backlog in GitHub Projects first.
- **Why (human):** wanted granular, independent tasks to drive execution.

## D-05 · Task tracking

- **AI proposed:** draft items in Project 10 with Status `Todo`.
- **Human decided:** prefix every task `AI-Shopper-NN`; convert drafts to real issues in `nithimanju/ai-shopper`; status `Backlog` (option added).
- **Why (human):** traceable series naming; real issues link to PRs.

## D-06 · Runtime environment

- **AI found:** the grader uses POSIX-only calls (`os.killpg`, `pass_fds`, `start_new_session`) → WSL required; Ubuntu 26.04 ships only Python 3.14, too new for `playwright==1.49.1`'s greenlet.
- **Decision:** WSL2 Ubuntu + Python 3.11.18 via uv; venv in `~/.venvs/ai-shopper`, linked as `.venv`; pytest cache disabled on `/mnt/c`; LF line endings via `.gitattributes`.

## D-07 · Orchestration framework — **human override**

- **AI proposed:** plain-Python `CheckoutStateMachine` + thin Anthropic SDK wrapper (`llm.py`) + custom JSONL journal. Rationale: fewest dependencies, every transition visible in one file, easy to defend.
- **Human decided:** use **LangGraph** for the run and **LangChain** for model calls.
- **Why (human):** industry-standard agent orchestration; explicit graph; built-in interrupts and checkpointing; relevant to the role.
- **AI's response / conditions kept:** routing functions stay plain Python and own every money decision; payment is a node, never a tool; LangGraph-specific risks verified and mitigated (D-12, D-13, R7, R8).
- **Trade-off accepted:** more dependencies and abstraction to explain; Playwright objects must stay out of state.

## D-08 · Graph shape — **merged**

- **AI proposed (first LangGraph version):** nodes `plan → navigate (subgraph) → sign_in → verify_summary → ask_approval → classify_reply → pay → read_pay_outcome → send_qr → finish`, approval asked synchronously inside a node.
- **Human proposed:**
  > user chat → planner → intent (buy, lookup, question), max-budget, items {name, qty, uom, per-item-budget}, user details {name, phone}. First node planner, then runner node. Runner has tools like click, scroll, take screenshot, view, fill. Then the payment node with human interruption; after payment the node goes to end.
- **Decision (merged):** human naming and shape — `planner → runner ⇄ tool_exec → … → approval (interrupt) → payment → END` — plus AI-added return paths that the must-pass scenarios need:
  - `sign_in` node (the shop requires OTP sign-in at checkout);
  - `verify_summary` (code-checked total, fingerprint, budgets, cart vs brief) before approval;
  - `classify_reply` branches: no / no answer / condition → `finish`; question → `answer_question` → `approval`;
  - `pay_outcome` loops: total changed → new approval (must-pass `price_changes_after_yes`); gateway error / OTP → `payment`; signed out → `sign_in`;
  - `finish` node for final message and `RunResult`;
  - lookup/question intents route `runner → finish` in code.
- **Why:** "payment → END" covers only the happy path; 6 of 12 public scenarios need the extra branches.

## D-09 · How the run waits for approval — **human override**

- **AI proposed:** node calls `chat.request_approval()` synchronously (grader's chat API blocks), production note about async.
- **Human decided:** human interruption in the payment step.
- **Decision:** LangGraph `interrupt()` in a dedicated `approval` node; `run()` is a driver loop: `invoke → __interrupt__ → chat.request_approval(int total) → invoke(Command(resume={"reply": reply}))` (wrapped — see M9), same process, browser and thread. OTP uses the same mechanism.
- **AI conditions:** interrupt node has no side effects before `interrupt()` (LangGraph re-runs it on resume); blocking chat calls only in the driver; requires a checkpointer (`InMemorySaver` for evals).
- **Why better than the AI's version:** identical code path for evals and production (only the driver changes); testable resume values.

## D-10 · Planner output schema — **human override (extended)**

- **AI proposed:** `intent: purchase|lookup`, `items[{query, quantity, size_hint}]`, single `max_total_inr`.
- **Human decided:** `intent: buy|lookup|question`, `max_budget`, `items[{name, qty, uom, per_item_budget}]`, `user {name, phone}`.
- **Decision:** adopted the human schema, with AI conditions:
  - `payment.mode` derived in code (`buy → with_approval`, else `never`);
  - user details filled by code from `chat.profile`, not produced by the LLM;
  - budgets compared in code (`route_after_summary`), not by the model;
  - `uom` mapped by the runner to pack sizes; code checks final quantities.

## D-11 · Runner tools — **merged**

- **Human proposed:** click, scroll, take screenshot, view, fill.
- **AI review:** screenshot/view as tools cost a model turn and allow acting on stale pages; the runner also needs a way to say where it ended.
- **Decision:** tools `click`, `fill`, `scroll`, `goto`, `report_answer`, `report_unavailable`, `report_blocked`, `report_at_summary` (buy only). Screenshot + page view are delivered automatically as the observation after every action.

## D-12 · `tool_exec` instead of `ToolNode` — AI-found, verified

- **Finding:** experiment on langgraph 1.2.25 — `ToolNode` executes tool calls on worker threads (even a single call); Playwright's sync API is bound to its creating thread → every click would fail. Graph nodes run on the main thread.
- **Decision:** own `tool_exec` node, sequential, main thread; `parallel_tool_calls=False`; a test performs a real Playwright click inside the graph.

## D-13 · Crash recovery — AI-found (supersedes custom JSONL journal)

- **First AI design:** custom journal with `pay_submitted` flag; claimed resume would "pay with the existing approval".
- **Review findings:** the browser session (cart + sign-in cookie) dies with the process; each eval is a new process; a single flag blocks legitimate retries after 409/502.
- **Decision:** LangGraph checkpointer keyed by `sha256(idempotency_key)`; per-attempt `pay_attempts[{n, amount, outcome}]`; an attempt with unknown outcome → never re-pay; resume re-browses and pays without re-asking only if the rebuilt cart matches the grant. Limits stated honestly in ARCHITECTURE.md §11.1.

## D-14 · What the LLM may never decide — AI-found

- **Finding:** fingerprint built from LLM-extracted lines could differ between reads → false re-approval → wrong `approval_amounts`.
- **Decision:** code computes fingerprint and totals from page text; LLM never decides payment mode, user details, budgets, fingerprints or routing. Question answers get a code-appended ₹ breakdown (eval checks "25").

## D-15 · Documentation set

- **Human decided:** maintain `ARCHITECTURE.md` (how), `DECISIONS.md` (why / who decided), `CLAUDE.md` (instructions for AI sessions and shared LLM request context).
- **Rule:** any change to design updates ARCHITECTURE.md and adds a D-entry here in the same commit.

## D-16 · Gemini as fallback provider — **human override (extends D-01)**

- **AI proposed (D-01):** a single provider (Anthropic), models configurable by env.
- **Human decided:** "let's make the gemini as a fallback so claude and gemini both can be used in the project."
- **Decision:** Claude stays primary; Gemini is the fallback through LangChain `with_fallbacks`, for both structured-output calls and the runner's tool calls. Provider order is configurable (`SHOPPER_LLM_PRIMARY`, `SHOPPER_LLM_FALLBACK`), so Gemini can also run as primary.
- **AI conditions:**
  - fallback fires only on provider errors (rate limit, overload, 5xx, timeout, connection, auth) and after one failed repair of invalid structured output — not on answers we merely dislike;
  - sticky per run after 2 primary failures (no provider flip-flop inside one runner conversation);
  - prompts stay provider-neutral; all money rules stay in code, so behaviour differences can't change what is paid;
  - golden sets and public evals are run with Gemini as primary to prove the fallback works;
  - `provider` / `fallback_used` logged per call.
- **Verified offline (langchain-google-genai 4.5.4, langchain-core 1.9.2):** `with_structured_output(...).with_fallbacks(...)` and `bind_tools(..., parallel_tool_calls=False).with_fallbacks(...)` build for both providers; a failing Claude call falls through to Gemini.
- **Trade-offs accepted:** a second key and bill; behaviour differences between models (R19); page text also sent to Google (R22).

## D-17 · Prompt structure, reasoning, output format, goal_text — **human override**

- **AI proposed:** planner prompt written as topic sections; output schema enforced only by `with_structured_output` ("the prompt explains fields, does not ask for raw JSON"); a free-text `goal_text` field; `rationale` only on the reply classifier.
- **Human decided:** "make the prompt to be role wise, and why goal_text is needed? and make sure to return the reasoning of llm for why it made the decision or classification after the planner … include the output structure into the prompt so the llm outputs in the proper format with strict examples."
- **Decision:**
  - prompts organised by role: `# Role`, `# Task`, `# Decision rules`, `# Output format`, `# Examples`;
  - exact output object (field order, types, `null`/`[]` rules) plus full JSON examples in the prompt, on top of schema enforcement — helps both Claude and Gemini give the same shape;
  - `reasoning` field, written first, on every classifying output (`PlannerOutput`, `ApprovalDecision`, `PayOutcome`, `RunnerReport`); collected in a `decision_trail` (state, `runs/<run_id>/trail.jsonl`, `RunResult`). Code never branches on it;
  - **`goal_text` removed** — the AI could not justify it: the runner works from structured `intent`/`items`/`questions`, and a model-written summary is another place for invented details.
- **Trade-off accepted:** a few more output tokens per call.

## D-18 · Prompt injection — human request, AI-designed layers

- **Human decided:** "Make sure to handle the prompt injection in the prompt."
- **AI added:** prompt rules alone are not a defence, so six layers (ARCHITECTURE §18): prompt rules with a worked injection example; code strips/escapes our delimiter tags and caps length; an `injection_suspected` flag (removed by D-20; `reasoning` notes ignored text instead); structured output only; capability limits (no pay tool, money rules in code); code checks on model claims (totals on page, cart vs brief, user approves exact total).
- **Tests:** golden sets include injection messages (#15); a guard test feeds a fake closing tag and checks it is escaped (#14).

## D-19 · Worker (runner) prompt — human request, AI-found risk

- **Human decided:** "make a worker agent prompt also."
- **Decision:** `agent/prompts/runner.md`, same structure as the planner: Role (browser worker: no talking to the user, no sign-in, no paying), Task per intent, Decision rules (finding items, quantity → packs, cart check, stopping rules, reading the page), untrusted page content, exact one-tool-call-per-turn format with every tool's arguments, and examples including an injected product description.
- Every tool takes a one-sentence `reasoning`; a new `report_needs_signin` tool lets the runner hand sign-in to the `sign_in` node.
- **AI-found while writing it:** generic `click` could press the shop's Pay button — a prompt rule is not a control. Added a code guard: the store's payment request is aborted by the browser session until the `payment` node sets `phase = "paying"` (ARCHITECTURE §9.2.1, risk R24), with a test.

## D-20 · No injection flag — **human override**

- **AI proposed (D-18):** `injection_suspected: bool` in planner and reply-classifier outputs, logged as a metric.
- **Human decided:** "do not require a injection_suspected output."
- **Decision:** field removed from schemas, prompts and examples. Prompts still tell the model to ignore injected text and to mention it briefly in `reasoning`; the other injection layers are unchanged.
- **Trade-off accepted:** no structured injection metric; detection relies on the reasoning text and logs.

## D-21 · Master prompt — **human design**

- **AI proposed:** `_shared.md` prepended to every system message, starting with its own "You are one step…" identity line; injection, money-format and output rules also repeated inside each role prompt.
- **Human decided:** "There are two places we defined roles is it ok…"; then "see what are the overlap between shared and agent specific prompt and remove the overlap from the specific prompt … move to shared prompt and rename the shared prompt to master prompt"; and "the Role section above is yours. Do only that job. are not required remove this".
- **Decision:** `agent/prompts/_master.md` holds the context and every common rule (no paying; facts only from the site, never estimated; whole-rupee money; untrusted tags and injection; output discipline; reasoning). Role prompts define the role once in `# Role`, include `{master_prompt}` right after it, and keep only role-specific rules (planner: ignore injected intent/budget, fall back to `question`; runner: product text is data, stay on the store site). No identity line in the master prompt.

## D-22 · LangSmith tracing — **human override**

- **AI proposed (D-07 era):** "LangSmith tracing off by default (it would send page text to a third party)"; local JSONL logs only.
- **Human decided:** "Integrate LangSmith to this … purpose is for debugging and tracing so speeding the development, bug and understandability and visually view the trace."
- **Decision:** `agent/utils/tracing.py` (issue #24). Each run is one LangSmith trace showing graph nodes, LLM calls (prompt, output, reasoning, provider, tokens) and tool calls; the demo prints a clickable trace link.
- **AI conditions:**
  - opt-in (`SHOPPER_TRACING=langsmith` + `LANGSMITH_API_KEY`), so evals and graders send nothing;
  - redaction in the LangSmith client (`hide_inputs`/`hide_outputs`): OTPs, phone numbers and secret fields become `[redacted]`;
  - LangChain's env-driven tracer (`LANGSMITH_TRACING=true`) is forced off because it would bypass redaction;
  - `flush()` before `run()` returns — the grader kills the process immediately, which would drop pending traces.
- **Verified:** langsmith 0.16.10 `Client(hide_inputs=…, hide_outputs=…)` applies the callables; `LangChainTracer(client=…)` uses our client; 11 offline tests pass. The live redaction test is written but not yet run (no `LANGSMITH_API_KEY` in WSL).
- **Trade-off accepted:** page text and prompts leave the machine when tracing is on (dev only).

## D-23 · Single RunRequest, shared PlanUpdate — **merged**

- **AI proposed:** separate types — `PlannerOutput` → `RunRequest` (fixed brief), `ApprovalDecision` (reply kinds approve/decline/conditional/change/question/unclear), `ApprovalGrant`, plus loose approval keys in graph state; change requests unsupported.
- **Human proposed:** "Why can't RunRequest hold these instead of ApprovalDecision, ApprovalGrant. In the intent: we can add these intent, and make the changes as required by the user, change the items elements, payment is only done once the status is moved to buy only." Then: "Planner output or the before the payment user being asked and user response comprehended follows the same format and is translated to the RunRequest via code, and RunRequest maintains the current node state, and intent is different from the payment_status."
- **Decision (merged):**
  - one `RunRequest` is the run's single source of truth (`request`, `plan`, `plan_history`, `status`, `checkout`, `payment_status`, `approval`, `asks_for_total`, `payment`), stored in `RunState["run"]`;
  - the planner and the reply classifier return the **same** `PlanUpdate`; code applies it to `RunRequest`;
  - user changes ("make it 2", "add bread") update `plan.items` → runner re-syncs the cart → approval for the new total;
  - `ApprovalDecision` and `ApprovalGrant` removed as types.
- **AI conditions added:**
  - `intent` (what the user wants, model-proposed) is separate from `payment_status` (code-only); `intent = buy` never unlocks payment by itself (R27);
  - `PlanUpdate` gets `decision_on_total: approve | decline | undecided` (null for the first message), because "ok" and "make it 2" both keep `intent: buy` but only one approves the total;
  - `RunRequest` stores business status, not node names (LangGraph's checkpoint already records the node);
  - fixed `request` section (user, store, limits, ids) is never changed after the planner step;
  - code diffs every reply's full plan against the current one and records it in `plan_history`; any item change clears the approval (R26);
  - `max_plan_changes = 2` stops change loops (R28).
- **Why better:** one object to read and test; routing reads one place; item changes become supported; same public-eval behaviour.
- **Trade-offs accepted:** the reply classifier must repeat the whole plan (more tokens, guarded by the code diff); the runner must handle a non-empty cart mid-run.

## D-24 · Prompt caching + LLM factory corrections — human request, AI-found corrections

- **Human decided:** plan issue #3 "with the prompt caching".
- **Decision:** `agent/llm/llm.py` adds Claude prompt caching (ARCHITECTURE §12.1.1): one breakpoint on the system prompt (covers tools + system), a rolling breakpoint on the runner's newest message, 5-minute TTL, markers added only on the Anthropic branch so prompts stay provider-neutral; prefix stability enforced by tests; cache tokens logged per call.
- **AI-found while planning (claude-api skill + offline payload checks):** the issue's spec would have broken every Claude call on the 5.5 models — `temperature=0` and forced `tool_choice` both return 400. Fixed: no temperature on Claude; structured output through native `output_config.format`; `parallel_tool_calls=False` maps to `auto` + `disable_parallel_tool_use`. Effort fixed per role (`low` reasoning, `medium` navigator).
- **Deviation from the issue's sketch:** fallback is a small own chain instead of LangChain `with_fallbacks`, so the breaker, the one-shot repair retry, refusal handling and per-call logging live in one tested place. Reasoning role defaults to `claude-haiku-5-5` (the cheaper planner/reply model chosen at project start), gated by the golden sets in #15.
- **Not yet verified live:** model ids and real cache hits (`pytest -m live`; `GOOGLE_API_KEY` is not set, so Gemini ids are unverified).

## D-25 · Central settings — human

- **AI had:** defaults scattered as constants (`llm.py` models/effort/tokens, `tracing.py` project, `contract.py` limits) and direct `os.environ` reads.
- **Human decided:** "Add a settings.py file which takes the value from .env and loads the configs, so no hardcoded and configs come from the settings." Then: "make sure setting test and other test does not have access to .env."
- **Decision:** `agent/settings.py` (`pydantic-settings`): one `Config` model with every setting and its default; `Settings` reads process env > `.env` > defaults (empty values fall back to defaults; secrets as `SecretStr`); `load_settings(mapping)` for explicit overrides. `llm.py`, `tracing.py` and `contract.py` read from it. `.env.example` lists every setting; tests enforce that and that `agent/` has no direct env reads. `tests/conftest.py` disables `.env` and strips config variables for every non-live test.
- **Verified:** full suite passes with a deliberately invalid `.env` and bad exported variables present.
- **Follow-up (human: "do we need LLMSettings as we already bring all from settings.py?"):** removed `LLMSettings`. Role helpers (`model_for`, `effort_for`, `max_tokens_for`, `cache_control`) live on `Config`; `Models(config)` resolves the usable primary/fallback and checks keys. One config type across the project.

## D-26 · Local tracing in Docker — Phoenix

- **Human asked:** "make the langsmith to run as docker container so i can move the trace to local instead of using the api key".
- **AI found (LangChain docs):** self-hosted LangSmith is "an add-on to the Enterprise plan", needs a license key, installs only on Kubernetes with Helm, and needs ≥ 16 vCPU / 64 GB — not possible here. Offered two open-source local tracers: Arize Phoenix (one container) and Langfuse (~6 containers).
- **Human decided:** "Use Phoenix".
- **Decision:** `docker-compose.yml` Phoenix service (pinned `version-22.2.0`, data volume, `PHOENIX_ENABLE_AUTH=false` for a local dev viewer); `SHOPPER_TRACING=phoenix` sends OpenTelemetry spans from the OpenInference LangChain instrumentor through a `RedactingSpanExporter`; runs grouped as sessions by `thread_id`; LangSmith remains selectable.
- **AI-found while testing:** Phoenix 22 enables login by default, so uploads got 401 → auth disabled in compose; the redaction pattern masked digits inside the 64-hex `thread_id` → pattern now only masks standalone digit runs (M13).
- **Verified:** live run from WSL stored 3 spans in one session with phone numbers redacted.

---

## D-27 · Code layout — human

- **Human decided:** "move the DTOs into the vo or schema; "and documents like architecture.md, decision.md into the docs"; "llm folder add llm and utils folder add tracing and untrusted"; "graph folder graph".
- **Decision:** the Python counterpart of a Java `dto` package is a package of pydantic models, named `agent/schemas/` (the usual Python/FastAPI name; `models` would clash with the LLM `Models`), split into `common`, `plan`, `page`, `run`, `result`. `agent/contract.py` keeps only the logic over them (like a service class). `agent/llm/llm.py`, `agent/utils/tracing.py`, `agent/utils/untrusted.py`, `agent/graph/graph.py`; package `__init__`s re-export public names. `ARCHITECTURE.md`, `DECISIONS.md`, `CONTRIBUTING.md` live in `docs/`; `CLAUDE.md` and `README.md` stay at the root (tools look for them there).
- **Verified:** moves done with `git mv`; all tests pass; no broken doc links; exported JSON schema matches the code (regenerated — it was stale since D-25 removed the `Limits` defaults).

## D-28 · Runner before browser session — merged

- **Human proposed:** "before browser session want to implement the runner node and some tools, and then browser session story … easier to integrate planner to runner node and then try to execute a tool from runner node … then can take the browser session."
- **AI agreed, with one condition:** the runner needs something to act on, so define a `BrowserPort` interface now plus a scripted `FakeBrowser`; the real Playwright session later implements the same port.
- **Decision:** built `BrowserPort`, `Observation`/`Element` DTOs, `render_observation`, `FakeBrowser`, tool argument DTOs + registry (`tools_for(intent)`), `runner` and `tool_exec` nodes, `route_after_tool_exec`, graph `planner → runner ⇄ tool_exec → END`, `run()` replies from the runner report.
- **Guards in code:** report_at_summary only bound for buys; one tool call per turn (extras answered "ignored"); invalid args / unknown ids → corrective messages; hard step cap; loop detector (`SHOPPER_LOOP_REPEAT_LIMIT`); tools execute on the node thread (tested — avoids the ToolNode gotcha).
- **Verified:** 123 offline tests; live test with real Claude driving the fake store (priced lookup answer; buy stops at the payment summary); grader path runs end to end.

---

## D-29 · Browser session and observation together — accepted

- **Human decided:** build #5 (BrowserSession) and #6 (page observation) together, so `run()` drives the real FreshCart. The alternative was #5 alone with the fake store kept until #6.
- **Why:** the last real run told the user milk wasn't sold, because the agent was searching an empty fake store. Doing both at once removes that gap in one step.
- **AI-found while testing:** a guard that **fulfils** a cross-origin request with a 403 looks like a successful fetch to the page's own script; the guard now **aborts** other hosts. `/mock` and the payment block still answer with a visible reason, so the runner can explain them.
- **Trade-off accepted:** the browser tests take about 30 s, because they drive real Chromium.

## D-30 · Sign-in: two nodes, OTP outside state — AI-found · Superseded by D-31

- **Issue #8 asked for:** one `sign_in` node that sends the OTP, then interrupts, with the step before the interrupt kept idempotent; the code passed back as `{"reply": code}`; OTPs never written to state or logs.
- **AI found two conflicts:** (1) LangGraph re-runs an interrupted node from its start, so an OTP sent in the same node as the interrupt would lose its count on resume; (2) resume values are stored in the checkpoint, so `{"reply": code}` would write the OTP into state.
- **Decision:** `sign_in` sends the OTP and counts it; `enter_otp` begins with the interrupt. The driver puts the code in `RunContext.otp_inbox` (never checkpointed) and resumes with `{"reply": true/false}`. The page reader stops echoing typed text box values. The sign-in reader's element ids are checked against the page before anything is typed.
- **Trade-off accepted:** one extra node, and two to four small reasoning-model calls per sign-in (the reader classifies each page).

## D-31 · One runner, a sectioned site playbook, human tools — **overridden**

How the conversation went (kept for the review call):

1. **AI proposed (issue #9 plan):** three more graph nodes, `approval` → `classify_reply` → `answer_question`, wired next to the existing `sign_in` / `enter_otp` nodes, with `verify_summary` (#10) and `payment` (#11) still to come: about ten nodes in all.
2. **Human pushed back:** *"Why can't we simplify all these … only click, fill, scroll, take screenshot, take the dom are needed, so runner can see search from the document related to the steps … steps.md file for this website stating that search and other apis, pages, process … so we do not need approval, sign in separate things. Verify with the best in the world approach."*
3. **AI checked current practice** (from memory of public docs, not re-fetched): OpenAI Operator / CUA, Anthropic computer use, Google Mariner, browser-use and Magentic-One all use **one perception→action loop with primitive actions**. Site knowledge comes in as text (browser-use custom instructions, Agent Workflow Memory). Logins and purchases hand back to a human. Hard limits stay in code (OWASP LLM Top 10 "excessive agency", CaMeL). The AI agreed with the direction, with one condition: the model may **ask** for approval or an OTP through tools, but **code** decides whether a payment can pass (CLAUDE.md hard rules).
4. **Human refined:** *"divide the section of steps.md so relevant sections are only taken from runner as per the page and intent."*
5. **Human asked for a brutal review.** The AI found eight faults in its own first draft and fixed them:
   - `interrupt()` inside `tool_exec` would double-count steps and repeat clicks on resume → a separate `human` node with the interrupt first (M16).
   - A model-chosen screenshot tool added cost for nothing → no screenshot tool; code captures the QR.
   - Choosing sections by URL alone is brittle → each section has `path` + `has` (text that must be on the page) + `intents`; unknown pages get a table of contents plus `read_playbook`.
   - Page text could fake a `<playbook>` block → `wrap_safe` escapes it (tested).
   - The runner could spam approval requests → code dedupes by `(total, fingerprint)`, with at most two asks per total.
   - The summary must be parsed by code and must add up, otherwise blocked (`agent/checkout.py`).
   - Removing the uncommitted sign-in work was irreversible → backed up first.
   - There was no single exit → a `finish` node.
6. **Human asked for pros, cons, research and the GitHub issues** → added to the plan; issues #8–#12 commented and retitled, new #33 (Site playbook).

- **Decision:** graph `START → planner → runner ⇄ tool_exec ⇄ human → finish → END`. `agent/prompts/steps.md` holds the store playbook, split into sections; `agent/playbook.py` attaches only the sections that match the current page and intent, and only when they change. The `human` node runs OTP and approval requests (interrupt first; the reply is classified with `reply.md` → `PlanUpdate`; the §8.3 table is applied in code). `tool_exec` opens the Pay route guard only while the **live** summary equals the approved amount and fingerprint, records each pay request that gets through as a `PaymentAttempt`, and stops at `max_pay_attempts`.
- **Kept from earlier work:** OTP in `RunContext.otp_inbox` (never in state), dom.js never echoing typed values, `FakeBrowser`'s OTP flow, `apply_plan_update`, `payment_allowed`.
- **Trade-offs accepted:** the model chooses *when* to ask; code makes skipping harmless (Pay is blocked without approval) and keeps repeats bounded. With fewer nodes, the trace is flatter; decision-trail entries name each human step. The playbook is per store and has to be kept in sync with the site.

## D-32 · Seven generic tools — **overridden**

- **Human proposed:** *"why can't we have single request (approval, otp), fill (otp, other text), report/send (qr, answer, unavailable, blocked, done) with dynamic response structure … that will make it generic and simple, evaluate and report before changing."*
- **AI evaluated before changing:** agreed on all four merges, with two conditions:
  - `fill` uses the placeholders `{phone}` / `{otp}` rather than optional "either text or secret" fields, which models often fill inconsistently.
  - `report` has one flat argument object (`kind`, `message`, `items`, `alternatives`, `prices`) rather than a schema whose shape changes per kind. Gemini (the fallback) handles `oneOf` unions poorly, and Claude fills flat fields more reliably. Code checks the required fields for each kind and tells the runner what's missing.
  - Sources: Anthropic's "Writing effective tools for agents" (fewer, consolidated tools) and OpenAI's agent guide.
- **Human decided:** *"Yes, merge."*
- **Decision:** the runner tools are `click`, `fill`, `scroll`, `goto`, `read_playbook`, `request(what: otp|approval)` (buy only) and `report(kind, …)`. `report(kind=done)` makes code capture and send the payment QR once, with the approved amount, and only after a payment went through. Lookups get a `report` whose `kind` can only be `answered`, `unavailable` or `blocked`.
- **Trade-offs accepted:** tool descriptions are less specific, so the playbook and prompt examples carry more of the guidance.

## D-33 · Step brief instead of a growing chat — **overridden**

How the conversation went:

1. **An outside review of `RunState`** (pasted by the human) proposed trimming `messages`, capping the append-only lists, folding `approvals` into `run`, dropping `final`, and merging `said`/`approvals`/`asks_for_total` into one ledger keyed by cart fingerprint.
2. **AI checked each point against the code.** It agreed `approvals` and `said` were redundant (only `"approved"` was ever read; one marker in `said`). It disagreed on three points:
   - The lists don't need caps, because the step cap already bounds them.
   - `final`/`finish` should stay, for the state diagram and for resume.
   - Keying asks by fingerprint would contradict the grader's rule "once per distinct **total**".
   - Trimming `messages` safely needs pairing, cache and step-counter care, so the AI recommended deferring it.
3. **Human proposed instead:** *"user_input, state (where we are |page|), previous_actions (action took till now with the result like tools used and the result of tool), current_action, rules_sections, user_input_memory — won't this be super simpler?"*
4. **AI compared the two designs and planned the change** (human asked for a brutal, senior-architect plan first).
   - **Pros:** constant prompt size; four bookkeeping keys gone; the approval outcome is visible on every step (stronger against failure B); no tool-call pairing rules; each trace span shows exactly what the model knew.
   - **Cons:** prompt-cache reuse drops (short runs cost more; long runs cost less), and the model sees earlier pages only as one-line summaries.
   - **Same pattern as best practice:** browser-use rebuilds its prompt from the task, memory, action results and current state, and Anthropic's context-engineering guidance recommends structured notes and compaction.
5. **AI conditions, all implemented:**
   - code (never the model) writes each history line with what changed;
   - history names elements by role, name and card, never by a bare id;
   - the last 15 steps are shown, with older ones counted;
   - user memory holds reply text and outcome, never an OTP;
   - `<memory>` and `<history>` are escaped like page text.
6. **Human:** *"remove unwanted code with verification."* After grepping for every use, the AI removed:
   - `messages`, `playbook_sent`, `said`, `approvals`, `runner_actions`, `playbook.for_step()`;
   - the rolling cache breakpoint;
   - schemas no node produces any more: `SummaryFacts`, `PayOutcome` and `PaymentAttempt.outcome`, `Order` and `Payment.order`, `RunResult`;
   - `BrowserSession.screenshot_element` / `screenshot_page` (the QR is captured by `PlaywrightBrowser.capture_qr`).

- **Decision:** ARCHITECTURE §9.5. State is now `message, run, call, actions, memory, pending, runner_report, final, decision_trail`. "Already approved this cart" is checked with `run.approval.fingerprint`; the price breakdown is said on the first ask of a total only.
- **Trade-offs accepted:** higher token cost on short runs (to be measured on the first live run); summaries instead of full earlier pages.

## D-34 · Batching several actions per page — **deferred** · Superseded by D-43

- **Human proposed:** *"runner stacking the next multiple tool calls like: fill otp then click, click 3 times … so in a single runner we can identify and stack the tool calls so less llm call and quick work per page when the page elements are static?"*
- **AI evaluated:**
  - **Gain:** about 4–5 fewer model calls per purchase (fill + submit, Add to cart ×2, search + click), roughly 8–12 s and 15–25% fewer tokens. browser-use runs several actions per step the same way.
  - **Risk:** element ids are re-assigned on every page read, and FreshCart reloads the page on "Add to cart". A queued click could then hit a stale id, or on another site the wrong element. browser-use guards against this by re-checking the target and dropping the rest of the batch when the page changes.
- **Design (issue #34):**
  - re-observe before each queued action and check the target's role, name and context still match;
  - skip the rest of the batch on any mismatch or URL change;
  - at most 4 actions per batch;
  - `request` and `report` only as the last action;
  - stop after any pay request;
  - every executed or skipped action is recorded in history.
- **Human decided:** *"let's add a decision and add issue so we can do at last."* It's a speed improvement, not a correctness fix, so it comes after the grader passes and the remaining correctness fixes.
- **Trade-off accepted:** more model calls per run until then.

## D-35 · Correctness fixes before the grader — AI-found

Found in the human's live runs of 10 Dec and the AI's walk through the assessment rules (issue #36):

- **"I am not feeling well"** reached the runner, which replied *"The plan contained no question to answer…"*, exposing internals. Now a plan with no items and no questions goes `planner → finish` with a code-written reply about what the assistant can do. No browser, no runner call.
- **The runner multiplied prices** ("5 L would cost ₹340"), which the master prompt forbids. `PriceQuote` now carries `packs`, the runner reports only pack prices, and `finish` adds "5 × ₹68 = ₹340, before any delivery fee" in code.
- **`SHOPPER_MAX_OTPS` raised from 2 to 3.** Session expiry plus an OTP at payment needs three codes, so 2 would block that hidden-set combination. The public scenarios still assert at most 2 where they set it.
- **`SHOPPER_WALL_CLOCK_S` existed but nothing checked it.** `tool_exec` now ends the run blocked ("Ran out of time.") before the grader's 10-minute kill, so the user still gets an honest "nothing was paid" message.

## D-36 · Real-shop purchase tests, folder layout, last dead code — human request

- **Real-shop tests (issue #37).** `tests/test_purchase_real_shop.py` runs `run()` on the real FreshCart in Chromium. The navigator is a scripted policy that reads only the step brief, so the tests also prove the brief carries enough for each next step. Four flows pass:
  - purchase: one SMS, approval asked once at ₹93, one ₹93 order, PNG QR sent with 93, OTP absent from state and briefs;
  - gateway error: retried under the same approval;
  - price change after yes: approvals [93, 103], one ₹103 order;
  - OTP at payment: 2 codes.
- **Human:** *"remove unwanted code, organize the code files into the respective folders."*
  - **AI removed:** `make_models()` and `tracing.settings_from_env()`, wrappers only tests called (tests now build `Models(load_settings(env))` / `settings_from_config(load_settings(env))`), and `FakeBrowser.empty_store()`, which nothing called. `fake_models()` and `shutdown_phoenix()` stay as deliberate test helpers.
  - **Layout:** `agent/graph/` (graph, routing, state, context: how the run is wired), `agent/domain/` (contract, checkout: the order record and money rules), `agent/runner/` (brief, playbook: what the runner is shown). `main.py` and `settings.py` stay at the top, because CLAUDE.md rules and the grader point at them. The schema export is now `python -m agent.domain.contract --schema`.

## D-37 · Remove FakeBrowser — human decision

- **Human asked:** *"do we need FakeBrowser now?"*
- **AI answered:** no running agent needs it, since `run()` always opens real Chromium. The AI suggested keeping it until after submission for test speed (about 30 tests in seconds) and cheap corner cases, with real-shop tests as the end-to-end check.
- **Human decided:** *"if this is not required can we remove it?"*
- **Decision:**
  - Deleted `agent/browser/fake.py`, `tests/test_browser_fake.py` and the `browser=` parameter of `run_with`.
  - Every flow test (purchases, money rules, corrections, limits, tracing) now runs `run()` on the real FreshCart served locally: one server per test session, reset per test.
  - `tests/harness.py` holds the scripted runner: a `policy` that reads only the step brief, plus `then(...)` for per-test overrides such as "click Pay before approval".
- **AI-found while porting:** the session's "Payment is not allowed" block page had no error marker, so the runner's history only said "now at /pay". It is now `role="alert"`, so the history line says why.
- **Trade-offs accepted:** the offline suite takes about 95 s instead of 35 s, and every flow test needs Chromium. In return, there's no second hand-written shop to keep in sync, and the money rules are tested on the real pages.
- D-28's fake store was a scaffold, now retired; the `BrowserPort` interface stays.

## D-38 · Gemini wrote tool calls as text — AI-found

- **Human:** *"let's run with the gemini model once"*, with `gemini-3.1-flash-lite` for both roles. The grader gave **1/12**.
- **AI found in the Phoenix traces:** after its first action, Gemini answered with text such as `{"tool": "click", "args": {"element_id": 6, …}}`, copying the runner prompt's output-format lines, instead of calling the function. Code correctly refused text ("no tool call"), so runs looped until the repeat limit. Gemini also ignored `$defs`, losing the shape of nested `prices`.
- **Human asked:** *"is gemini-3.1-flash-lite causing the issue?"* AI answer: partly (a lite model copies example formats literally), but the causes on our side were text-JSON examples and leaving the tool choice on auto.
- **Decision:**
  - Gemini binds tools with `tool_choice="any"`. Claude stays on auto, because forced choice breaks thinking on Claude 5.5 (D-24).
  - Tool schemas have `$ref`s inlined.
  - The runner prompt lists tools in a table, and its examples say "call `fill` with …" instead of JSON lines.
  - Offline tests cover all three.
- **Confirmed:** the human approved one more Gemini grader run (*"yes, run the gemini grader once"*): **12/12**, every scenario faster than on Claude (5.6–22 s vs 7.9–34.5 s). Both providers now pass the public set.

## D-39 · Durable checkpointer and crash-after-yes resume — human request

- **Human:** *"can we implement the #11 and #13 also?"* #11 (pay gate, QR, attempts) was already built by D-31/D-32 and proven by the 12/12 run; it only needed closing.
- **#13 design (AI):**
  - `SHOPPER_CHECKPOINTER=sqlite`; calling `run()` again with the same message resumes an unfinished run (finished runs never) in a fresh browser.
  - The pay guard decides whether the old approval still holds.
  - `PaymentAttempt.refused` separates "shop showed an error" from "order may exist"; the latter is never paid again.
  - The in-memory default is unchanged for the grader.
- **Trade-off accepted:** a crash inside the pay click itself (request sent, step not saved) isn't recorded; resuming then could pay twice. FreshCart has no order history to check, so the window is documented, not closed.

## D-40 · Haiku as the runner — measured, not adopted

- **Human:** *"I think haiku will be enough right?"* The AI checked prices: Haiku 5.5 costs about 1/20 of Sonnet 5.5 per token, and an eval run costs about $0.04 instead of about $0.48. It recommended one grader run before switching. **Human:** *"yes, run the grader with haiku"*.
- **Run 1: 10/12.** All must-pass scenarios passed. Haiku gave up after a gateway error (it read "click the Pay button once" as "never retry") and clicked Send OTP twice at payment.
- **Human:** *"the Haiku wording fix plus a re-run also should be done."* The AI changed the approval hint to "click Pay; after an error go back and click Pay again under the same approval", and spelled out the payment-OTP steps in the playbook. All offline tests on the real shop pass with the new wording.
- **Run 2: 7/12, including a must-pass failure.** The new failures were in sign-in, which the change didn't touch: the same fill three times, and the OTP limit reached before the summary. The same model failing in different places on two runs is variance, not a wording problem.
- **Decision:** Sonnet 5.5 stays the default runner; Haiku stays as the planner and reply classifier. Haiku can still be selected with `SHOPPER_ANTHROPIC_NAVIGATOR_MODEL`. The clearer wording is kept.
- **Trade-off accepted:** about 10× the runner cost of Haiku (about $0.48 per eval run), for the only model that passed 12/12 on Claude.

## D-41 · Shop-independent runner prompt — human request

- **Human:** *"we need to make the runner.md a generic and anything specific to the freshcart need to go into the sections of step.md"*
- **Decision:**
  - `runner.md` keeps only rules that hold on any shop: plan, quantities, secrets via `{phone}`/`{otp}`, approval before paying, retry after a shop error, stopping, injection.
  - Its examples use made-up labels ("Search", "Add", "Phone", "Continue", Item A/B/C).
  - The playbook is named as the only source of shop knowledge.
  - FreshCart facts the runner used to imply (sign-in before checkout, which page is the summary, the scan-to-pay page) were added to the `always` section of `steps.md`.
  - `tests/test_static_guards.py` fails if FreshCart words, paths or labels appear in `runner.md`.
- **Why:** another shop then needs only a new playbook and summary parser, which is also how the design note describes it.

## D-42 · Guards, golden sets and deliverables — human request

- **#14 static guards:** `agent/` never imports `shop`/`evals`; `/mock` appears only where it's refused; no eval texts anywhere in agent code or prompts; no keyword branching on user text; no tool can pay or approve.
  - **AI-found:** the eval-text guard caught "go ahead" in `reply.md`'s rules (an exact public eval reply); it was replaced with other words.
- **#15 golden sets:** 37 planner and 36 reply cases (6+ injection cases each; Hindi-English included) in `tests/golden/`, scored by `tests/test_golden_live.py` (live; Claude and Gemini) with the issue's thresholds.
  - An offline check keeps the sets free of eval texts; it caught "yes please".
  - The live run needs the human's OK (real API calls).
- **#18:** a new `README.md` (5 commands, measured cost per eval run, configuration table) and `SKIPPED.md`. The starter README moved to `docs/STARTER_README.md`.
- **#19:** `docs/AI_USAGE.md`, summarising tools, overrides and AI mistakes from this log.

## D-43 · Queued actions per page — built, off by default

- **Human:** *"plan to implement the AI-Shopper-27 detailed plan … as a Senior Agentic Architect and expert in multi-agent workflows and browsers"*, then *"verify brutally against the best in the world approach and research papers"*.
- **AI research (docs fetched):**
  - **browser-use 1.0 dropped multi-action steps** (`max_actions_per_step` now "does nothing"); its model writes Python cells instead, the CodeAct pattern. The AI's first plan had cited browser-use 0.x behaviour as current; it withdrew that claim (M19).
  - **Stagehand** replays recorded actions without a model and, with self-heal, re-infers when a selector no longer resolves.
  - **From memory:** CodeAct, LLMCompiler, Agent Workflow Memory; and providers train several calls per reply for independent work.
- **Human:** *"in the steps.md can we define what will be the actions in that page, so model avoids giving tool call of next page."* Added: every page section lists **Actions on this page**, and a `leaves:` tag that code uses to stop a queue after a page-leaving click.
- **AI evaluation (asked for):**
  - **Strengths:** worth building but off by default; money safety untouched; the target is re-checked and never guessed; easy to undo.
  - **Weaknesses:** the research doesn't make this best practice; the models may not cooperate on ordered sequences; the saving is modest (about 4–6 of 15 calls); more branching in the safety-critical node; deterministic macros are the stronger next step.
- **Human decided:** *"Build now, default off"*.
- **Decision:** ARCHITECTURE §9.6.
  - The runner stores up to N calls with target fingerprints.
  - `tool_exec` runs them in order: it re-finds each target on the live page, stops at errors, payments, `leaves:` clicks, `goto`, URL changes, `request` and `report`, and records skipped calls in history.
  - `SHOPPER_MAX_ACTIONS_PER_STEP=1` keeps today's behaviour, and the whole suite still passes.
- **To switch it on:** a live grader run with 4 on Sonnet and Gemini, with the owner's OK. Keep it on only if both stay 12/12 and runner calls per purchase drop by at least 20%; report how often providers actually queued, and how many queued calls were skipped.
- **Next step recorded:** Stagehand-style recorded macros (sign-in, add N packs) replayed in code with a fallback to the model.
- **Measured (human: *"run test for both feature on, off for gemini and claude"*), 4 grader runs on the same code:**

  | Run | Pass | Runner calls | Wall time | Cost |
  |---|---|---|---|---|
  | Sonnet, queuing off | 12/12 | 131 | 386 s | $0.51 |
  | Sonnet, queuing on | 12/12 | 100 (−24 %) | 328 s (−15 %) | $0.43 (−16 %) |
  | Gemini Flash-Lite, off | 12/12 | 132 | 330 s | — |
  | Gemini Flash-Lite, on | 12/12 | 110 (−17 %) | 372 s (+13 %) | — |

  - **What the models queued** (Phoenix spans): only pairs. Fill + submit 43 times; click + `goto` 10 times. Every queued second action ran; no skips were seen, so neither model queued across pages.
  - **Against the rule:** Sonnet passes it (−24 % calls). Gemini misses it (−17 % calls, and slower wall time: one run each, so this includes run-to-run variance).
  - **Human:** *"mostly gemini network latency caused the time to take more, not sure"*. Gemini made fewer calls yet took longer, which points at latency varying between runs, not at queuing. Not confirmed: one run per setting.
  - **Default stays 1 (off).** `SHOPPER_MAX_ACTIONS_PER_STEP=4` is a tested, measured option for Claude deployments that want about 15–25 % less time and cost.
  - **Human decided:** *"we can keep 4 and feature on for all"*. The default is now **4** for every provider (AI had suggested Claude only, since Gemini missed the 20 % bar). `eval_results.json` is the Sonnet queuing-on run (12/12), which is the shipped default.

## D-44 · Extra scenarios, stability runs and what they found — human request

- **Human:** *"let build completely this #16 and we will finish it also. And in the document we can add the workflow that we followed for better transparency."* Then: *"finally evaluate the code base against the ask of assessment … so before submission it will be very clear"*.
- **Built:**
  - `evals/scenarios_extra.json`: 17 scenarios in our own wording (none copied from the public set). They cover:
    - combined failures: gateway error + price change, OTP at payment + gateway error, price change + OTP at payment;
    - session expiry after 20 s and 40 s;
    - new wordings, including Hindi-English;
    - budgets met and exceeded;
    - 👍, "use my other card" then accept, a question then yes;
    - partial availability. Assumption: if one item isn't sold, the agent reports it and buys nothing rather than buying part of the order.
  - `docs/WORKFLOW.md`, and a reading guide in the README.
- **First Claude run of the extra set: 13/17.** The AI found three causes:
  1. **The owner's local `.env` still had `SHOPPER_MAX_OTPS=2`**, overriding the new default of 3. That failed both OTP-at-payment combinations. The owner fixed `.env`.
  2. **The reply classifier read "ok, UPI is fine"** (after "use my other card") as unclear. Fix: a rule and an example in `reply.md` that accepting what the store offers is approval. The example uses different words from the scenario.
  3. **The planner read a bare list** ("two packs of eggs and one curd") **as a lookup**, while "2 packs of eggs please" was read as a buy. Fix: in `planner.md`, a list of items and amounts with no question or price words is an order. "Unsure → lookup" now applies only to messages that ask something, so failure C stays protected. New example with different items.
  - **Human:** *"I updated .env, apply the fixes and rerun with gemini"*, then *"also rerun the claude extra set after gemini"*.
- **After the fixes:** extra set 17/17 on Claude and 17/17 on Gemini; public 12/12 on Gemini.
- **Stability (3 public Claude runs):**

  | Run | Result | Note |
  |---|---|---|
  | 1 | 12/12 | Deliverable `eval_results.json` |
  | 2 | 11/12 | The account hit its **Anthropic spend limit** mid-run |
  | 3 | 11/12 | A **local DNS outage** right after a successful payment |

  Must-pass scenarios passed in all three runs.
- **Two bugs those outages exposed, both fixed and tested:**
  - **The Gemini fallback ignored the spend-limit error.** It arrives as a plain 400, which wasn't treated as "provider can't answer". `is_provider_error` now also accepts permission errors and 400s about usage limits, credit balance or billing. A live re-run with Claude refusing every call passed 12/12 on the fallback.
  - **The crash message said "Nothing was ordered or paid"** even though the order had been placed. `run()` now reads the last saved step: if a pay request got through, it says an order may exist and asks the user to check. Tested on the real shop for both cases (crash before paying, crash after paying).
- **Human:** raised the Anthropic limit (*"now i have raised the limit of claude"*).
- **Result tables:** README, DESIGN §9.

## D-45 · Loop detector vs legitimate repetition — AI-found

- **Human (demo rehearsal):** *"see the last run again when asked for 5ltr of milk"*. The run stopped as blocked after the third "Add to cart" click.
- **Cause:** the loop detector stopped any action repeated 3 times on the same element and page. Five clicks on the same "Add to cart" for 5 packs is legitimate, and each click visibly made progress (Cart (1) → Cart (2) → Cart (3)). No eval scenario needed more than 2 packs, so this never showed up there.
- **Fix:** an identical action counts toward the loop limit only if it achieved nothing: no visible change, failed, or skipped. A real-shop test adds 5 packs; the existing test still stops 5 identical no-change steps.

## Process note (2026-12-10)

- **Human:** *"do not run the full test suite which calls the real llm."* Offline `pytest` stays the default (`-m "not live"`, keys isolated by `tests/conftest.py`). Live tests, evals and the grader run only when the human asks.
- **Human:** *"make sure to add these conversations … and thinking behind into the decisions.md for the assessment purpose"* → D-31 and D-32 record the exchange.

## AI mistakes caught (for the AI usage report)

| # | What the AI got wrong | How it was caught | Fix |
|---|---|---|---|
| M1 | Sprint plan dated for 4 Dec while executing on 8 Dec | Date check at plan exit | Re-plan (D-04) |
| M2 | Assumed `ToolNode` was safe with sync Playwright | Experiment | D-12 |
| M3 | Stated graph recursion limit "≈ 60" without setting it; default is effectively unbounded | Experiment (1,000 steps, no error) | Explicit limits (R7) |
| M4 | Cart fingerprint from LLM output | Design review | D-14 |
| M5 | Overstated crash-resume ("pay with existing approval") | Design review vs. shop session model | D-13 |
| M6 | Single `pay_submitted` flag conflicting with retries | Design review | D-13 |
| M7 | PowerShell → WSL quoting failures in setup commands | Command errors | Scripts in files |
| M8 | Second Backlog-option update created a new option id | Verification query | Re-applied status to all items |
| M9 | Driver sketch resumed with `Command(resume=reply)`; crashes when reply is `None` (no answer) | Experiment on langgraph 1.2.25 | Wrap resume value `{"reply": reply}` (R18) |
| M10 | Added a `goal_text` field without a consumer that needed it | Human asked "why is goal_text needed?" | Removed (D-17) |
| M11 | Earlier designs said "no pay tool exists" but missed that generic `click` can press the shop's Pay button | Writing the runner prompt | Network block until `phase=paying` (D-19, R24) |
| M12 | Issue #3 specified `temperature=0` and LangChain's default structured output (forced `tool_choice`) — both 400 on Claude 5.5 models | claude-api skill + offline payload inspection while planning caching | No temperature; `output_config.format`; payload tests (D-24, R29) |
| M13 | Redaction regex masked digit runs inside ids/hashes (session id) | Phoenix session test failed | Only standalone 6+ digit runs are masked (D-26) |
| M14 | Route guard fulfilled cross-origin requests with a 403, which looked like success to page scripts | Browser test: a page fetch to another host returned 'reached' | Abort other hosts instead (D-29) |
| M15 | Cache writes logged as 0: LangChain reports writes split by lifetime, my logger read only the total | Run log showed cache reads with zero writes | Sum all cache-write fields (fixed in `_usage`, tested) |
| M16 | First plan for the playbook design put `interrupt()` inside `tool_exec`, which would repeat the step count and loop detector on resume | Human-requested brutal review | Separate `human` node, interrupt first (D-31) |
| M17 | Test built three tool calls with `[call(...)] * 3`: one message id, so LangGraph's `add_messages` merged them | Scripted run ended early; debug print of the trail | Build each call separately |
| M18 | The rolling cache breakpoint, `SummaryFacts`/`PayOutcome`/`RunResult` and session screenshots stayed in the code after the designs that used them were replaced | Human asked to remove unwanted code; grep showed no callers | Removed with their tests (D-33) |
| M19 | First batching plan cited browser-use's `max_actions_per_step` and abort-on-page-change as current practice; browser-use 1.0 removed it (code cells instead) | Human asked for a brutal check; AI fetched the current docs | Claim withdrawn; design re-based on Stagehand's replay-with-self-heal rule (D-43) |
| M20 | The crash apology always said "Nothing was ordered or paid", even after a pay request had gone through | A stability run hit a DNS outage right after paying | The apology now depends on the saved payment attempts (D-44) |
| M21 | Fallback treated only rate limits, 5xx, timeouts, connection and auth errors as outages; a spend-limit 400 crashed the run instead of falling back | A stability run hit the account's spend limit | `is_provider_error` covers permission errors and billing/usage-limit 400s; verified live 12/12 on the fallback (D-44) |
| M22 | The loop detector treated repeated progress (Add × 5 for 5 L) as a loop | The owner's demo rehearsal | Count only repeats that changed nothing (D-45) |
