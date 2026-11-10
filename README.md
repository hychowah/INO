# INO

A personal AI tutor that remembers what you have learned, asks you review questions
when you are about to forget, and adapts each question to how well you know the topic.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

![The INO chat: a review question with quiz buttons](docs/images/chat.png)

## What it does

- **Answers questions and keeps what matters.** Ask anything; the tutor answers, and
  offers to track the subject as a concept or topic. You confirm before anything is added.
- **Writes a fresh question every review.** Questions are generated for your current
  level and rotate between recall, mechanism, comparison, application and synthesis, often
  connecting a concept to related ones you have already studied.
- **Grades free-text answers.** Your answer is scored 0-5. A wrong answer to a question
  above your level costs nothing, so the tutor can safely probe. Your score sets when you
  see the concept next.
- **Keeps notes on you.** For every concept the tutor maintains a note: what you confuse,
  how you explain it, what to ask next time. The next question reads it.
- **Organises itself.** Concepts live in a topic hierarchy. A weekly job tidies the tree;
  renames and deletions wait for your approval.
- **Finds related ideas across languages.** Semantic search runs on a small local
  multilingual model, so a Chinese query finds an English concept.
- **Reaches you on Discord.** Optional: due reviews arrive as DMs with buttons, and you
  can chat from your phone. The web UI shows a dashboard, a knowledge explorer with a
  graph view, review history and a forecast.

![The INO dashboard](docs/images/dashboard.png)

## How it works

```mermaid
flowchart LR
    web[Web UI] --> api
    discord[Discord bot] --> chat
    subgraph app [One Python process]
        api[FastAPI] --> chat[chat]
        sched[scheduler] --> quiz
        chat --> agent[agent: tool-calling loop]
        agent --> tools[19 typed tools]
        tools --> quiz[quiz: generate, grade, skip]
    end
    agent <--> llm[(Any OpenAI-compatible LLM)]
    quiz <--> llm
    tools --> sqlite[(SQLite + embeddings)]
```

Each message goes to an LLM with a set of typed tools (search, read a concept, propose a
concept, start a quiz, grade an answer, ...). The model calls tools until it can answer;
the tools are the only way it can change anything. Review questions come from a separate
generator prompt that sees the concept's history, your notes and related concepts, and
returns validated JSON. Everything is stored in one SQLite file. See
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design.

**Stack:** Python 3.11+, FastAPI, discord.py, OpenAI SDK (any compatible provider;
developed against DeepSeek), Pydantic, SQLite, fastembed (ONNX), React + TypeScript +
Vite + Tailwind.

## Quick start

```bash
git clone https://github.com/hychowah/INO.git && cd INO
python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # then set the three LLM settings
cd frontend && npm ci && npm run build && cd ..       # build the web UI (Node 20+)
python main.py                                        # http://127.0.0.1:8080
```

The first start downloads the embedding model (about 220 MB) into `data/models/`.

### Discord (optional)

1. Create an application at the [Discord Developer Portal](https://discord.com/developers/applications),
   add a bot, and enable **Message Content Intent**.
2. Invite it with the `bot` and `applications.commands` scopes.
3. Set `LEARN_BOT_TOKEN` and `LEARN_AUTHORIZED_USER_ID` (your user id; enable Developer
   Mode, then right-click your name and choose Copy User ID).

The bot starts with `main.py` whenever a token is set. Only the authorized user can use it.

## Configuration

All settings are environment variables (or `.env`); see [.env.example](.env.example).

| Variable | Purpose |
|---|---|
| `LEARN_LLM_BASE_URL`, `LEARN_LLM_API_KEY`, `LEARN_LLM_MODEL` | Required. Any OpenAI-compatible chat endpoint with tool calling |
| `LEARN_LLM_THINKING` | `enabled` / `disabled` for models with a thinking mode. With DeepSeek, keep the chat model on `disabled` |
| `LEARN_REASONING_LLM_*` | Optional separate model for writing review questions |
| `LEARN_BOT_TOKEN`, `LEARN_AUTHORIZED_USER_ID` | Optional Discord bot |
| `LEARN_API_HOST`, `LEARN_API_PORT` | Web server, default `127.0.0.1:8080`. There is no login, so only bind wider behind something that controls access, such as Tailscale |
| `LEARN_DB_PATH`, `LEARN_BACKUP_DIR` | Storage locations (default `data/ino.db`, `backups/`) |
| `LEARN_EMBEDDING_MODEL` | Any fastembed text model |

Review timing, quiet hours (23:00-07:00) and backup retention are constants in
[config.py](config.py).

### Upgrading an older install

Versions before November 2026 stored data in `knowledge.db` and `chat_history.db`. Copy
them into the new single file once (the old files are only read):

```bash
python scripts/upgrade_db.py --knowledge path/to/knowledge.db --chat path/to/chat_history.db
```

## Development

```bash
pip install -r requirements-dev.txt
make test        # pytest, no network or API key needed
make lint        # ruff
make test-ui     # vitest (frontend)
make dev-ui      # Vite dev server on :5173, proxying /api to main.py on :8080
```

The tutor's behaviour lives in Markdown prompts under [data/skills/](data/skills/) and the
tone presets under [data/personas/](data/personas/).

## License

[MIT](LICENSE)
