# Notes for coding agents

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first; it describes the runtime, the
chat turn, the review lifecycle and the design decisions.

## Commands

```bash
python main.py               # run everything (needs LEARN_LLM_* in .env)
python -m pytest             # backend tests; offline, no API key needed
ruff check . && ruff format --check .
cd frontend && npm run test  # vitest; `npx tsc -b` to typecheck
```

## Conventions

- **Behaviour vs. code.** How the tutor talks, grades and writes questions lives in the
  prompts in `data/skills/`. What it is able to do is the tool list in
  `services/tools.py`. Change prompts for judgement, tools for capabilities.
- **New tool:** add a Pydantic argument model and a handler, register it in `TOOLS`, and
  add it to `CHAT_TOOLS` and/or `TAXONOMY_TOOLS`. Raise `ToolError` for refusals the model
  should see. Do not add a tool that changes what the learner is quizzed on without a
  confirmation step.
- **Database:** edit `db/schema.sql` and, for existing installs, add the change to
  `scripts/upgrade_db.py` or a migration in `db/core.init_db` keyed on `PRAGMA user_version`.
  Access goes through `db/` functions re-exported from `db/__init__.py`.
- **One payload shape** for every surface (see `services/chat.payload`). The web UI and
  Discord both render it; keep them in step when adding a UI block type.
- **Tests:** `tests/conftest.py` sandboxes all paths and provides `test_db` and
  `fake_llm` (scripted replies via `text_reply`, `tool_reply`, `generated_question`).
  Test behaviour through public functions; no network in tests.
- Python 3.11+, ruff with line length 100. Keep modules small and avoid wrappers that
  only forward calls.
