# Prompts — instructions for editing

- Format and file list: [README.md](README.md).
- Define the role only in the prompt's `# Role` section; put `{master_prompt}` right after it. Never add a "You are…" line to `_master.md`.
- Rules common to every step live only in `_master.md` (no paying, facts only from the site, whole-rupee money, untrusted tags and injection, output discipline, reasoning). Don't repeat them in a role prompt; role prompts hold only role-specific rules.
- Provider-neutral text (same prompt to Claude and Gemini).
- No eval texts and no shop catalogue product names in examples.
- After a change: `pytest`, `pytest -m live` (also with `SHOPPER_LLM_PRIMARY=google`), then `python -m evals.run`. Note notable changes in `docs/AI_USAGE.md`.
