# ai-shopper — one approval, one run

A grocery-buying agent for the FreshCart test shop. The user approves the **exact total once**, and **the same run pays**: no second sign-in, no second OTP, no second cart. Lookups never pay.

**Results:** public set 12/12 on Claude ([eval_results.json](eval_results.json)) and 12/12 on Gemini 3.1 Flash-Lite. 17 extra harder scenarios: 17/17 on both. Must-pass scenarios passed in every run. 190+ offline tests run the agent on the real shop in Chromium with scripted models.

## Run it (5 commands)

Python 3.11, macOS or Linux. On Windows, run these inside WSL Ubuntu. `uv` must be installed; the setup script prints how if it's missing.

```bash
bash scripts/setup_wsl.sh                       # Python 3.11 venv (uv), requirements, Chromium
source .venv/bin/activate
export ANTHROPIC_API_KEY=sk-ant-...             # or put it in .env (see .env.example)
python -m evals.run                             # 12 public scenarios -> eval_results.json
python -m shop.app & SHOPPER_HEADLESS=0 python -m agent.main   # demo: you play the user in the terminal
```

- `pytest` runs the offline suite (no API calls, ~2 min, real Chromium). `pytest -m live` adds the real-model tests, including the golden sets.
- In the demo, read the OTP from http://127.0.0.1:5050/mock/sms (the eval's fake user does this for you).
- **Cost of one eval run:** about **$0.48** with Claude Sonnet 5.5 as the runner (default), about **$0.04** with Haiku 5.5 as the runner. Measured from `runs/*/llm.jsonl` at list prices.

## Results

| Run (final code) | Pass | Must-pass | Mean time / scenario | Model calls | Cost (Claude) |
|---|---|---|---|---|---|
| Public 12, Claude, run 1 ([eval_results.json](eval_results.json)) | **12/12** | 4/4 | 33 s | 124 | $0.42 |
| Public 12, Claude, run 2 | 11/12¹ | 4/4 | 33 s | 121 | $0.40 |
| Public 12, Claude, run 3 | 11/12² | 4/4 | 50 s | 122 | $0.41 |
| Public 12, Gemini 3.1 Flash-Lite only | **12/12** | 4/4 | 47 s | 133 | — |
| Public 12, Claude primary while Claude refused every call → Gemini fallback³ | **12/12** | 4/4 | 37 s | 129 (96 fell back) | $0.12 |
| Extra 17 ([evals/scenarios_extra.json](evals/scenarios_extra.json)), Claude ([extra_results.json](extra_results.json)) | **17/17** | 3/3 | 35 s | 205 | $0.73 |
| Extra 17, Gemini 3.1 Flash-Lite only | **17/17** | 3/3 | 45 s | 223 | — |

¹ The account's Anthropic spend limit was reached mid-run (`400 … usage limits`). That exposed a bug, now fixed: the Gemini fallback didn't treat it as an outage.
² A local DNS outage after the payment went through; both providers were unreachable. The order was placed correctly, but the crash message said "nothing was paid". Also fixed: the message now says an order may exist.
³ Proves the fix for ¹ live: with Claude refusing, the run completed on Gemini (the limit was raised mid-run, so the last calls went back to Claude).

The extra set covers combined failures (gateway error + price change, OTP at payment + gateway error, price change + OTP at payment), session expiry after 20 s and 40 s, new wordings (including Hindi-English), budgets met and exceeded, 👍, "use my other card" then accept, a question then yes, and partial availability. Before two prompt fixes (D-44) Claude scored 13/17 on it.

**Queued actions per page** (on by default, `SHOPPER_MAX_ACTIONS_PER_STEP=4`), the same public set with queuing off and on:

| Runner | Pass off / on | Runner calls | Wall time | Cost |
|---|---|---|---|---|
| Claude Sonnet | 12/12 / 12/12 | 131 → 100 (−24 %) | 386 → 328 s (−15 %) | $0.51 → $0.43 (−16 %) |
| Gemini 3.1 Flash-Lite | 12/12 / 12/12 | 132 → 110 (−17 %) | 330 → 372 s (+13 %)* | — |

\* Fewer calls but more wall time: most likely Gemini network latency varying between runs (one run each), not confirmed.

Cost is from `runs/*/llm.jsonl` at list prices; there's no Gemini price table. Details: [docs/DECISIONS.md](docs/DECISIONS.md) D-43, D-44.

## How it works

```
message → planner → runner ⇄ tool_exec ⇄ human → finish → reply
            │          │          │           └ pauses the run: OTP or approval (LangGraph interrupt)
            │          │          └ runs one browser action; the pay guard lets Pay through only for the approved summary
            │          └ one tool call per step, from a fresh brief: plan, user memory, site playbook, recent actions, page
            └ message → plan (buy / lookup / question, items, budgets)
```

- **One run:** a single `run()` keeps one Chromium context and one LangGraph thread from the search to the QR code. A "yes" resumes the paused graph; it never starts a new run.
- **Payment is decided in code**, not by a model. Payment is allowed only for intent `buy`, after an approval whose amount and cart fingerprint match the summary on screen at the moment of the click.
- **No keyword rules.** Models classify the message and the reply (structured output); code applies the result.


## Reading guide: where to find each deliverable

Read them in this order. The first four are the submission package from the brief (§5); the rest are for going deeper.

| # | Document | What it answers | Read it for |
|---|---|---|---|
| 1 | **README.md** (this page) | What it is, how to run it in 5 commands, all results | The summary |
| 2 | [docs/DESIGN.md](docs/DESIGN.md) | **Design note** (brief §5): contract schema (Q1), state machine, approval (Q2), failures (Q3), guards (Q4), metrics (Q5), trade-offs | The answers to the five questions |
| 3 | [SKIPPED.md](SKIPPED.md) | **What was skipped and why** (brief §5), with what each would take | Honest limits |
| 4 | [docs/AI_USAGE.md](docs/AI_USAGE.md) | **AI usage report** (brief §5): models and tools, what each did, owner overrides, AI mistakes, key prompts | How AI was used |
| 5 | [docs/WORKFLOW.md](docs/WORKFLOW.md) | How the work was done: plan → issue → branch → tests → owner review and merge, the checks every change passed, and the phases | Transparency of the process |
| 6 | [docs/DECISIONS.md](docs/DECISIONS.md) | Every decision (D-01 … D-44) with who decided and the owner's words, plus every AI mistake (M1 …) | The full record behind 2–5 |
| 7 | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | The current design in detail: graph, state, contract, runner brief, playbook, queued actions, tracing, risks | Reading the code |
| 8 | [docs/contract.schema.json](docs/contract.schema.json) | Generated JSON Schema of the contract | Exact field types |
| — | [eval_results.json](eval_results.json), [extra_results.json](extra_results.json) | Grader output: public set (deliverable) and the 17 extra scenarios | Raw results |
| — | [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md), [CLAUDE.md](CLAUDE.md), [agent/prompts/README.md](agent/prompts/README.md) | Doc rules, the rules the AI worked under, prompt file format | Changing the code |
| — | [docs/STARTER_README.md](docs/STARTER_README.md) | The original starter README (shop, chaos switches, eval runner) | The test shop |

Not in the repo: the screen recording (sent with the submission email).

## Configuration

All settings are environment variables (or `.env`), read only by `agent/settings.py`. Every setting is listed in [.env.example](.env.example).

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Required when Claude is the primary model |
| `GOOGLE_API_KEY` | — | Optional; enables the Gemini fallback, or Gemini as primary |
| `SHOPPER_LLM_PRIMARY` / `SHOPPER_LLM_FALLBACK` | `anthropic` / `google` | Which provider runs first; `none` disables the fallback |
| `SHOPPER_ANTHROPIC_NAVIGATOR_MODEL` | `claude-sonnet-5-5` | The runner (browser steps). `claude-haiku-5-5` is ~10× cheaper per run |
| `SHOPPER_ANTHROPIC_REASONING_MODEL` | `claude-haiku-5-5` | Planner and reply classifier |
| `SHOPPER_GOOGLE_*_MODEL` | Gemini models | Same roles on Gemini |
| `SHOPPER_HEADLESS` | `1` | `0` shows the browser (demo) |
| `SHOPPER_CHECKPOINTER` | `memory` | `sqlite` saves every step; calling `run()` again with the same message resumes after a crash |
| `SHOPPER_TRACING` | `off` | `phoenix` (local: `docker compose up -d phoenix`, UI at http://localhost:6006) or `langsmith` |
| `SHOPPER_MAX_RUNNER_STEPS`, `SHOPPER_MAX_OTPS`, `SHOPPER_MAX_PAY_ATTEMPTS`, `SHOPPER_WALL_CLOCK_S` | 40, 3, 4, 480 | Run limits |
| `SHOPPER_MAX_ACTIONS_PER_STEP` | `4` | Actions the runner may queue for one page in one reply; `1` = one model call per action (ARCHITECTURE §9.6) |

## Layout

```
agent/        main.py (run), settings.py, graph/ (graph, routing, state, resume), nodes/, domain/ (contract, checkout),
              runner/ (brief, playbook), schemas/ (DTOs), tools/, browser/ (Playwright), llm/, utils/, prompts/
tests/        offline suite on the real shop (harness.py), golden sets (live), static guards
docs/         DESIGN.md, ARCHITECTURE.md, DECISIONS.md, AI_USAGE.md, contract.schema.json
shop/, chat.py, evals/   starter files, unchanged
```
