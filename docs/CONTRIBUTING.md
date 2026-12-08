# Contributing

## Which document to update

| Change | Update | Format |
|---|---|---|
| Nodes, edges, state, contract, tools, stack versions | `ARCHITECTURE.md` | Current design only, no history. Keep Mermaid diagrams in sync with `agent/graph/graph.py`. Add or close rows in the risk table |
| Any design choice; any time the human overrides or changes an AI proposal | `DECISIONS.md` | New entry (template below). Never delete entries; mark `Superseded by D-NN`. Add AI mistakes to "AI mistakes caught" |
| Setup or run commands | `README.md` | ≤ 5 commands from clone to evals |
| Something cut or deferred | `SKIPPED.md` | What, why, what it would take |
| Each working session | `docs/AI_USAGE.md` | Tools and models used, key prompts, what the AI got wrong, where the human disagreed (link D-entries) |
| Prompt files | `agent/prompts/` | See `agent/prompts/README.md` |

Docs change in the same commit as the code or design change.

## DECISIONS.md entry template

```markdown
## D-NN · Title — **outcome**

- **AI proposed:** …
- **Human decided:** … (quote the human's words when they gave a design)
- **Decision:** …
- **AI conditions / why:** …
- **Trade-offs accepted:** …
```

Outcome is one of: Accepted, Overridden, Merged, AI-found. Add a row to the summary table at the top.

## Git

- Branch: `AI-Shopper-NN-short-name`.
- Commit subject starts with `AI-Shopper-NN:`.
- PR body: what changed, how it was verified, `Closes #NN`.
