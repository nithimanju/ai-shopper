# AI usage report

How AI was used to build this, where I (the human owner) disagreed with it, and what it got wrong. Every decision is logged with the exact words in [DECISIONS.md](DECISIONS.md) (D-01 … D-44, mistakes M1 … M21); how the work was done is in [WORKFLOW.md](WORKFLOW.md); this page is the summary.

## 1. Tools and models

| Tool / model | Used for |
|---|---|
| **Claude Code** (desktop app, Claude Opus 5.5) | Planning the issue backlog, architecture reviews, writing code, tests and docs, running tests and evals, reading Phoenix traces to find bugs, GitHub issues via `gh`. Every change went through me: I reviewed, committed and merged each branch myself. |
| **Claude Haiku 5.5** (in the agent) | Planner (message → plan) and reply classifier (approval reply → decision). Structured output. |
| **Claude Sonnet 5.5** (in the agent) | The runner: one browser tool call per step. Default model. |
| **Gemini 3.1 Flash-Lite** (in the agent) | Fallback provider. Also tested as the only model: 12/12 after a fix (D-38). |
| **Claude Haiku 5.5 as runner** (experiment) | Cost test: 10/12, then 7/12 after a wording fix (failures moved around: variance, not wording). Sonnet stays the default (D-40). |
| **Arize Phoenix** (local Docker) | Traces of every model call, tool and pause, used to debug the Gemini failure and the trace layout. |

Outside the repo the AI only created and updated GitHub issues (via `gh`, at my request) and drafted an email in Gmail; it never committed, pushed or merged: I did every commit and PR.

## 2. How I worked with it

1. **Plan first, then issues.** I asked for a senior-architect plan from the brief and the email, then had it turned into GitHub issues (`AI-Shopper-01 … 29`) on a project board. I implemented them one at a time on branches.
2. **Plan mode for every design change.** The AI proposed; I pushed back and asked for a "brutal" review against current practice and against the assessment rules. Then it built the change.
3. **Offline by default.** After the AI ran real-model evals without asking early on, I told it to stop. From then on, offline tests used scripted models on the real shop; every real API run (evals, Gemini, Haiku) was started only on my explicit OK.
4. **Decisions logged as they happened**, with my words quoted, so this report and the review call can trace every choice.

## 3. Where I overrode the AI (and why)

| # | AI proposed | I decided | Why |
|---|---|---|---|
| D-07 | Plain Python state machine | **LangGraph + LangChain** | Interrupts, checkpoints and tracing come built in; it's the industry-standard way to show a real state machine. |
| D-09 | Ad-hoc waiting for the approval | **LangGraph `interrupt()`** with a driver loop | The pause has to be a real, resumable state, not "the run ends". This is the core fix for failure A. |
| D-10 | A smaller planner schema | **Intent buy / lookup / question, budgets, units** | Lookups must never pay (failure C); budgets like "only if under ₹90" need to be in the schema. |
| D-16 | Claude only | **Gemini as fallback** | Provider outages shouldn't stop a purchase. This later found a real portability bug (D-38). |
| D-17 / D-20 / D-21 | Prompts with a `goal_text` field and an `injection_suspected` flag; role text in several places | **Prompts by role, `reasoning` first, one master prompt, no flag** | `goal_text` had no consumer; a flag adds nothing when code never trusts the model for money anyway. |
| D-22 / D-26 | No tracing | **LangSmith, then Phoenix in local Docker** | I needed to see each step to debug; Phoenix needs no cloud key. |
| D-31 | About ten graph nodes (sign-in, approval, payment …) | **One runner + a sectioned site playbook + human tools** | Simpler, and how current browser agents work. The AI reviewed it against Operator, browser-use and computer-use practice and kept the money gates in code. |
| D-32 | Thirteen specific tools | **Seven generic tools** (`request`, `fill` with `{phone}`/`{otp}`, one `report`) | Generic and simple. The AI evaluated it first and added two conditions: placeholders and a flat schema. |
| D-33 | Trim a growing chat history | **A fresh step brief each step** (user input, page, previous actions, rules, user memory) | Constant prompt size, and the approval outcome is always visible to the runner. |
| D-37 | Keep the fake store for fast tests | **Remove it**, test everything on the real shop | One shop to trust. The tests got stronger; the suite went from 35 s to about 2 min. |

**Where the AI pushed back on me** and I agreed: it kept money rules in code when I simplified the graph (D-31); it rejected keying approval asks by cart instead of by total, because the grader's rule is "once per distinct total" (D-33); and it advised deferring multi-action steps until after the grader (D-34).

## 4. What the AI got wrong

| # | Mistake | How it was caught | Fix |
|---|---|---|---|
| M2 | Assumed LangGraph's `ToolNode` was safe with sync Playwright (it runs tools on other threads) | Experiment | Own `tool_exec` node (D-12) |
| M3 | Claimed the graph recursion limit was about 60; the default is effectively unbounded | Experiment: 1,000 steps ran | Explicit `recursion_limit` |
| M4 | Planned to take the cart fingerprint from model output | Design review | Fingerprint computed by code from the page (D-14) |
| M9 | Resumed the graph with `Command(resume=None)` for "no answer", which crashes | Experiment on langgraph 1.2.25 | Always resume with `{"reply": …}` |
| M11 | Said "no pay tool exists" but missed that a generic `click` can press Pay | Writing the runner prompt | Network-level pay guard (D-19) |
| M12 | Issue specified `temperature=0` and forced tool choice, both rejected by Claude 5.5 | Checked with the Claude API skill | Native structured output, no temperature (D-24) |
| M13 | Redaction masked digits inside ids | Phoenix test failed | Only standalone 6+ digit runs are masked |
| M14 | Route guard answered blocked hosts with a 403, which page scripts saw as success | Browser test | Abort other hosts instead |
| M15 | Logged cache writes as 0 | Run log | Sum all cache-write fields |
| M16 | First playbook design put `interrupt()` inside `tool_exec`, which would repeat steps on resume | My "brutal review" request | Separate `human` node |
| M18 | Left dead code from replaced designs | My "remove unwanted code" request | Removed, with grep evidence |
| D-38 | Runner prompt showed tool calls as JSON text; Gemini Flash-Lite copied it and scored 1/12 | My request to run Gemini; AI read the traces | Forced function calls on Gemini, removed text-JSON examples → 12/12 |
| — | Ran real-model evals without asking | I objected | Offline by default; real runs only on my OK |
| M19 | Cited browser-use's old multi-action steps as current practice | My "brutal check" request; AI fetched the docs | Design re-based on Stagehand's replay-with-self-heal (D-43) |
| M20 | The crash message said "nothing was paid" even after a payment went through | Stability run hit a DNS outage right after paying | Message now depends on recorded payment attempts (D-44) |
| M21 | Fallback didn't treat a spend-limit 400 as an outage | Stability run hit the Anthropic spend limit | Billing/usage-limit errors now fall back to Gemini; verified live 12/12 (D-44) |

Full list with dates: DECISIONS.md → "AI mistakes caught".

## 5. Key prompts behind the main decisions (my words)

- *"You are a senior architect … create a detailed execution plan"* → the backlog and the first architecture.
- *"Why can't we simplify all these … only click, fill, scroll, take screenshot, take the dom … steps.md file for this website … verify with the best in the world approach"* → D-31.
- *"Be brutal on the plan and report back and correct the plan"* → the review that caught M16 and seven other faults.
- *"Why can't we have single request (approval, otp), fill (otp, other text), report/send …? Evaluate and report before changing"* → D-32.
- *"user_input, state (where we are |page|), previous_actions …, rules_sections, user_input_memory — won't this be super simpler?"* → D-33.
- *"Do not run the full test suite which calls the real llm"* → the offline-by-default rule.
- *"Is gemini-3.1-flash-lite causing the issue?"* → D-38.

The full Claude Code session is the primary record; the decisions above quote it.
