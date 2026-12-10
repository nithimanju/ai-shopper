# What I skipped, and why

Each item says what's missing, why I left it out, and what it would take. Design details: [docs/DESIGN.md](docs/DESIGN.md).

| Skipped | Why | What it would take |
|---|---|---|
| **Real shops, CAPTCHAs, bot checks** | The brief allows only the test shop. CAPTCHAs are handed back to the user, never solved (a hard rule). | A playbook (`agent/prompts/steps.md`) and a summary parser per site, plus a "hand over to the user" step for CAPTCHAs. |
| **More than one store** | One store per run keeps the approval and fingerprint simple. | A `store` choice in the plan, one playbook per store, and an approval per store's total. |
| **Production driver** (resume from a queue when the user replies hours later) | The demo and the grader wait in-process. LangGraph interrupts already pause the run correctly. | Store the run with the SQLite/Postgres checkpointer (built: `SHOPPER_CHECKPOINTER=sqlite`), and resume the thread from a webhook or queue worker when the reply arrives. |
| **Closing the crash-during-the-Pay-click window** | If the process dies after the pay request leaves but before the step is saved, the attempt isn't recorded, so a resumed run could pay again. FreshCart has no order history to check. | Write the attempt to the checkpoint *before* the click (a two-phase "about to pay" record), or check the shop's order history on resume. |
| **"The usual store" / memory across runs** | Each run is a new conversation by the brief's rules, and cross-run memory could leak state between eval scenarios. | A per-user profile store (preferred store, usual items) read by the planner, kept out of the run state. |
| **Cart edits other than adding and removing** | FreshCart has no quantity box; the runner rebuilds the cart from search instead. | Covered by the playbook for sites that have one. |
| **Recorded macros (replay without a model)** | Queued actions per page are on (D-43) and cut runner calls by 17–24 %; replaying recorded multi-step flows in code (Stagehand-style, falling back to the model when a target is gone) would save more but adds site-specific code. | Playbook-declared macros (sign-in, add N packs) executed by code with a self-heal fallback to the runner. |
| **More repeated runs** | Done: 17 extra scenarios (combined failures, session expiry, new wordings) pass 17/17 on Claude and Gemini, and the public set ran 3× on Claude (12, 11, 11: both misses were outages, not decisions). Five or more runs per model would put a number on flakiness. | Re-run `python -m evals.run` and `--scenarios evals/scenarios_extra.json` 5× per model and report pass rate per scenario. |
| **Cheapest runner as the default** | Haiku 5.5 as the runner passed 10/12, then 7/12 (failing in different places each run); Sonnet 5.5 passed 12/12. Cost doesn't change the grade (D-40). | Keep Sonnet as the default; switch with `SHOPPER_ANTHROPIC_NAVIGATOR_MODEL=claude-haiku-5-5` once Haiku is stable on repeated runs. |
| **LangSmith in the demo** | Phoenix runs locally in Docker without an account; LangSmith needs a cloud key. Both are wired and redacted. | `SHOPPER_TRACING=langsmith` and `LANGSMITH_API_KEY`. |
