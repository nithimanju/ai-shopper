# Prompts

One file per LLM call. Loaded by `load_prompt(name)` in `agent/llm/llm.py` into a LangChain `ChatPromptTemplate` (f-string format).

## File format

- `## system` and `## user` headings split the file into the two messages. Nothing above the first heading is sent.
- The role is defined in one place only: the prompt's own `# Role` section. `_master.md` (the master prompt) holds the context and every rule common to all steps, with no identity statement; each prompt places it with `{master_prompt}` right after `# Role`, and the loader fills it with `.partial(master_prompt=...)`. Role prompts contain only role-specific rules.
- `{name}` is a template variable. Literal braces (JSON examples) are doubled: `{{` `}}`.
- Prompts are provider-neutral: the same text goes to Claude and Gemini.
- Each prompt is organised by role: `# Role`, `# Task`, `# Decision rules`, `# Output format`, `# Examples`.
- The output schema is enforced by `with_structured_output(...)`, and the prompt also shows the exact output object (field order, types, `null`/`[]` for empty) with full JSON examples, so both providers produce the same shape.
- Every classification output has a `reasoning` field, written first, quoting the words that decided it. It is logged and stored in the run's decision trail; code never branches on it.
- Before a user message or page text is inserted, code strips or escapes our delimiter tags (`<user_message>`, `<user_reply>`, `<plan>`, `<page>`, `<playbook>` and their closing forms) and caps the length, so input cannot close the tag early.

## Rules

- No eval texts from `evals/scenarios.json` and no product names from the shop's catalogue in examples.
- User messages and page text are wrapped in tags and treated as data.
- After any change: `pytest`, `pytest -m live`, then the public evals. Note notable changes in `docs/AI_USAGE.md`.

| File | Call | Output schema |
|---|---|---|
| `CLAUDE.md` | instructions for AI sessions editing prompts (not sent to models) | — |
| `_master.md` | master prompt: common context and rules, inserted at `{master_prompt}` | — |
| `planner.md` | `planner` node | `PlanUpdate` (`decision_on_total` always null) |
| `reply.md` | approval reply classifier (`human` node, after `request_approval`) | `PlanUpdate` — same format, given the reply + current plan + total |
| `runner.md` | `runner` node (browser worker): shop-independent rules only | one tool call per turn (bound tools) |
| `steps.md` | site playbook (not a call): sections picked per page by `agent/runner/playbook.py`, sent in `<playbook>` | — |
