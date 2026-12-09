# ai-shopper — one approval, one run

A grocery-buying agent for the FreshCart test shop. The user approves the **exact total once**, and **the same run pays**: no second sign-in, no second OTP, no second cart. Lookups never pay.

**Results:** 12/12 public scenarios with Claude ([eval_results.json](eval_results.json)), and 12/12 with Gemini 3.1 Flash-Lite as the only model. 180+ offline tests run the agent on the real shop in Chromium with scripted models.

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

Read more: [docs/DESIGN.md](docs/DESIGN.md) (design note: schema, state machine, Q1–Q5), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (current design), [docs/DECISIONS.md](docs/DECISIONS.md) (every choice and who made it), [docs/AI_USAGE.md](docs/AI_USAGE.md), [SKIPPED.md](SKIPPED.md). The original starter README is in [docs/STARTER_README.md](docs/STARTER_README.md).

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

## Layout

```
agent/        main.py (run), settings.py, graph/ (graph, routing, state, resume), nodes/, domain/ (contract, checkout),
              runner/ (brief, playbook), schemas/ (DTOs), tools/, browser/ (Playwright), llm/, utils/, prompts/
tests/        offline suite on the real shop (harness.py), golden sets (live), static guards
docs/         DESIGN.md, ARCHITECTURE.md, DECISIONS.md, AI_USAGE.md, contract.schema.json
shop/, chat.py, evals/   starter files, unchanged
```
