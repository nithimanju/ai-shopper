# CLAUDE.md

Grocery-buying agent (Tipstat take-home): the user approves the exact total once, and the same run pays. Spec: `PROBLEM_STATEMENT.md`. Design: [ARCHITECTURE.md](docs/ARCHITECTURE.md). Decisions: [DECISIONS.md](docs/DECISIONS.md).

## Hard rules

- `agent/` never calls `/mock/*` or imports `shop.*`; it sees the shop only through the browser.
- No keyword rules for intent or replies; no eval texts from `evals/scenarios.json` in code or prompts.
- Reach the user only via `say`, `ask`, `request_otp`, `request_approval`, `send_payment_qr`. `request_approval(int_total, summary)` once per distinct total; re-ask only if the total changed or the reply was unclear.
- Keep `run(message, chat, shop_url)`; fresh browser context per run.
- Payment mode, budgets, cart fingerprint and routing to payment are plain Python, never LLM output or tools.
- Don't edit starter files (`shop/`, `chat.py`, `evals/run.py`, `evals/agent_host.py`, `evals/fake_user.py`, `evals/scenarios.json`).
- Models come only from `agent/llm/llm.py` (Claude primary, Gemini fallback).
- Configuration comes only from `agent/settings.py` (env + `.env`); no hardcoded values or `os.environ` reads elsewhere. A new setting goes in `Config` and `.env.example` together (a test enforces it).
- Offline tests never read `.env` or exported keys (`tests/conftest.py`); only `live` tests do.
- Secrets only in env vars; never log, checkpoint or commit OTPs or keys.

## Code comments

Keep comments and docstrings short. Don't restate what a markdown file (`docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, `docs/CONTRIBUTING.md`, prompt READMEs) already explains; link the section instead (e.g. `# see ARCHITECTURE §5.2`). Comment only what the code can't say: a non-obvious reason, a verified library quirk, or a constraint from the grader.

## Documentation

Update `docs/ARCHITECTURE.md` and add a `docs/DECISIONS.md` entry in the same commit as any design change or human override. Formats: [CONTRIBUTING.md](docs/CONTRIBUTING.md).

## Workflow

Branch per task, `AI-Shopper-NN:` commit prefix. Don't push, open PRs or merge without the owner's OK.

## Commands (WSL Ubuntu, repo root)

```bash
source .venv/bin/activate    # rebuild: bash scripts/setup_wsl.sh
pytest
pytest -m live               # needs ANTHROPIC_API_KEY, GOOGLE_API_KEY, LANGSMITH_API_KEY
python -m evals.run
python -m shop.app
SHOPPER_HEADLESS=0 python -m agent.main
```

From PowerShell, run WSL commands from a script file (`wsl -d Ubuntu -- bash script.sh`); inline quoting breaks.

## Verified library gotchas (langgraph 1.2.25, langchain-anthropic 1.9.0)

- `ToolNode` runs tools off the main thread; sync Playwright breaks. Use our `tool_exec` node.
- Default recursion limit is effectively unbounded; always pass `recursion_limit`.
- `Command(resume=None)` crashes; resume with `{"reply": value}`.
- An interrupted node re-runs from its start on resume; nothing with side effects before `interrupt()`.
- Store dicts, not pydantic objects, in graph state.
- Playwright (sync): every call on the thread that created the session. Route guards must `abort` other hosts; a `fulfill` with 403 looks like success to page scripts. Use `wait_for_load_state` after a click, not `wait_for_url` with a glob (the navigation may already be done).
- Tracing: `SHOPPER_TRACING=phoenix` (local: `docker compose up -d phoenix`, UI http://localhost:6006) or `langsmith`; never `LANGSMITH_TRACING=true` (bypasses redaction). Phoenix 22 needs `PHOENIX_ENABLE_AUTH=false` or uploads get 401. Call `agent.tracing.flush()` before `run()` returns; the grader kills the process right after.
