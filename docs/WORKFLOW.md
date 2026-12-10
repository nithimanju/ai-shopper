# How this was built — the workflow

How the work moved from the brief to a tested agent, who did what, and which checks every change passed. The decisions themselves are in [DECISIONS.md](DECISIONS.md), and AI use is summarised in [AI_USAGE.md](AI_USAGE.md).

**Roles.**
- **Owner (human):** product and architecture decisions, review, every commit, PR and merge, and every approval to spend money on real model calls.
- **AI:** Claude Code (Claude Opus 5.5) in the desktop app, acting as architect, implementer, tester and technical writer, inside the rules below.

## 1. The loop for every piece of work

```mermaid
flowchart LR
    brief[Brief + email] --> plan[Plan mode:<br/>AI proposes]
    plan --> review{Owner review:<br/>push back, ask for a<br/>brutal check / research}
    review -- changes --> plan
    review -- approved --> issue[GitHub issue<br/>AI-Shopper-NN<br/>on Project 10]
    issue --> branch[Branch<br/>AI-Shopper-NN-…]
    branch --> build[AI implements:<br/>code + tests + docs<br/>in the same change]
    build --> checks[Offline checks:<br/>pytest on the real shop,<br/>pyflakes, schema, links]
    checks -- fail --> build
    checks --> commit[Owner reviews diff,<br/>commits, opens PR, merges]
    commit --> live{Live check needed?}
    live -- "owner says yes" --> evals[Grader / golden sets<br/>real API, Phoenix traces]
    evals -- finding --> issue
    live -- no --> done[Issue closed]
    evals --> done
```

1. **Plan before code.** Every design change started in plan mode. The AI read the code, proposed a design and wrote it to a plan file. The owner either approved it or pushed back. Typical pushbacks were *"why can't we simplify all these"*, *"be brutal on the plan"*, *"verify against the best in the world approach and research papers"* and *"evaluate the overall plan and give me the report"*. Several designs were rewritten this way (D-31, D-32, D-33, D-43).
2. **One issue per task.** The plan became GitHub issues numbered `AI-Shopper-NN`, each with scope, acceptance criteria, linked docs and risks, tracked on a GitHub Project board (Backlog → Todo → In Progress → Done). When a design changed, the AI rewrote or commented on the affected issues (for example "Changed by D-31").
3. **Branch per task.** Work happened on `AI-Shopper-NN-…` branches. The AI never committed, pushed or merged; the owner did all of that (PRs #22 to #40).
4. **Code, tests and docs together.** Every change updated [ARCHITECTURE.md](ARCHITECTURE.md) (the current design only) and added a [DECISIONS.md](DECISIONS.md) entry quoting who decided what and why. AI mistakes were logged as M1 … M19.
5. **Offline by default.** Tests run the agent on the real FreshCart in Chromium with scripted models: no API calls, no cost, repeatable. After the owner objected early on to real-model test runs, every real API run (graders, Gemini, Haiku, golden sets) was started only on the owner's explicit OK.
6. **Live checks to decide, traces to debug.** Grader runs decided between options (Haiku vs Sonnet, queuing on vs off). Phoenix traces found the causes: Gemini writing tool calls as text (D-38), and the shape of the trace tree.

## 2. Checks every change passed

| Check | What it catches |
|---|---|
| `pytest` (offline, ~190 tests, real Chromium + local FreshCart, scripted models) | Flow and money rules on the real pages: one run pays, approval isn't the end, lookups never pay, pay guard, OTP never in state, resume after a crash, queued actions |
| `tests/test_static_guards.py` | Grader rules: no `/mock` calls, no shop imports, no eval texts in code or prompts, no keyword branching, shop-independent runner prompt |
| `pyflakes` | Unused or undefined names |
| Schema export (`python -m agent.domain.contract --schema`) | `docs/contract.schema.json` in sync with the DTOs |
| Doc link check | Broken links between the docs |
| Grader runs (owner's OK) | 12 public + 17 extra scenarios on Claude and Gemini |

## 3. Guardrails the AI worked under

From [CLAUDE.md](../CLAUDE.md), the repository's instructions file:
- The agent sees the shop only through the browser, and never calls `/mock`.
- No keyword rules for intent or replies, and no eval texts in code or prompts.
- Payment mode, budgets, the fingerprint and routing to payment are plain code, never model output.
- Configuration comes only from `agent/settings.py`.
- Secrets and OTPs are never logged, checkpointed or committed.
- Starter files are never edited.
- No pushing, PRs or merging without the owner's OK.
- Short comments that link the docs instead of repeating them.

## 4. How the design evolved

| Phase | What happened | Decisions |
|---|---|---|
| Plan | Brief → architecture → issue backlog | D-01 … D-06 |
| Foundations | LangGraph + LangChain (owner), contract, LLM factory with Gemini fallback, prompts by role, injection layers, settings, local Phoenix tracing | D-07 … D-27 |
| First agent | Planner → runner ⇄ tool_exec on a fake store, then real Chromium, then sign-in nodes | D-28 … D-30 |
| Simplification (owner-led) | One runner + sectioned site playbook + human tools; seven generic tools; a fresh step brief each step; dead code removed | D-31 … D-33 |
| Assessment alignment | Correctness fixes from live runs; real-shop tests; FakeBrowser removed; grader 12/12 | D-35 … D-37 |
| Providers and resilience | Gemini fix (1/12 → 12/12), crash-after-yes resume, Haiku measured and not adopted | D-38 … D-40 |
| Deliverables | Shop-independent runner prompt, static guards, golden sets, README, SKIPPED, AI usage, design note | D-41, D-42 |
| Speed | Queued actions per page, researched, built, measured, on by default | D-43 |
| Hidden-set proxy | 17 extra scenarios (combined failures, wording, budgets, replies) and repeated public runs | D-44 |

## 5. What a reviewer can verify

- **Issues and PRs:** github.com/nithimanju/ai-shopper. Issues `AI-Shopper-01 … 29` show the plan; PRs #22 to #40 show each merged step.
- **Decisions:** [DECISIONS.md](DECISIONS.md), every entry quoting the owner where they decided.
- **Results:** `eval_results.json` (public set), `extra_results.json` (extra set), and the tables in the [README](../README.md) and [DESIGN.md](DESIGN.md).
- **Traces:** run with `SHOPPER_TRACING=phoenix` to see every model call, tool and pause of a run as one trace.
