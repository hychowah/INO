# Architecture

INO is a single-user tutor. One Python process serves the web UI and REST API, runs the
background scheduler, and (optionally) the Discord bot. Everything persistent lives in one
SQLite file.

## Runtime

```
main.py ──> uvicorn ──> api/app.py (FastAPI)
                          │  lifespan: init db, embed missing vectors,
                          │            start scheduler, start Discord if configured
              ┌───────────┼──────────────────────┐
         api/routes    bot/ (Discord)      services/scheduler.py
              └──────┬────┘                      │
               services/chat.py ◄────────────────┘ (via a Notifier)
                     │
     ┌───────────────┼──────────────────┐
 services/agent.py  services/quiz.py  services/proposals.py
     │   (tool loop)      │ (generate, grade, skip)
 services/tools.py ───────┘
     │
   db/ (SQLite, embeddings) ── services/llm.py ──> OpenAI-compatible API
```

All conversation surfaces call the same four functions in `services/chat.py`:
`handle_message`, `confirm`, `decline` and `handle_action`. Each returns one payload shape:

```json
{"type": "reply | error | pending_confirm", "message": "...",
 "pending_action": {...}, "actions": [UI blocks], "clear_history": true}
```

The web UI renders `actions` (multiple choice, button groups, proposal reviews) as
buttons; `bot/messages.py` renders the same payload as Discord views. A single
`asyncio.Lock` (`services/state.py`) keeps one turn or background job at a time.

## A chat turn

1. `chat.handle_message` handles slash commands directly (`/review`, `/due`, `/topics`,
   `/persona`, `/preference`, `/reorganize`, `/backup`, `/clear`). Anything else is an
   agent turn.
2. `agent.chat_turn` builds the request: the chat system prompt, the last 12 messages
   from the `conversations` table, and the new message prefixed with a `<state>` block
   (time, root topics, most overdue concepts, the quiz in progress).
3. The model may call any of the 19 tools in `services/tools.py`. Each tool is a Pydantic
   argument model plus a handler; the JSON schema sent to the provider is generated from
   the model. Validation errors and refusals (`ToolError`) go back as the tool result, so
   the model corrects itself within the turn. Writes are recorded in `action_log`.
4. The loop ends when the model answers in text, after 6 steps (the last step asks for a
   plain answer and sets `tool_choice="none"`), or immediately after `start_quiz`, whose
   generated question becomes the reply.
5. `add_concept` and `suggest_topic` only record a pending action; the learner confirms
   it with a button (or a typed "yes" on Discord) and `tools.create_concept` /
   `create_suggested_topic` carry it out.

## Reviews

**Generating a question.** `quiz.start_quiz` sends the question-generator prompt
(`data/skills/quiz_generator.md`, plus persona and preferences) and a context block built
by `prompts.question_generator_context`: the concept's description, score, the tutor's
note, the last five reviews, the previous generated question, and up to five related
concepts (explicit relations first, then nearest neighbours by embedding). The reply is
requested in JSON mode and validated by the `GeneratedQuestion` model, with one retry.
The optional `LEARN_REASONING_LLM_*` model is used here.

**The quiz in progress** is one JSON record in `session_state`: concept ids, question,
difficulty, type, facet, whether the scheduler sent it, and reminder bookkeeping. It ends
when the answer is graded, the question is skipped, another quiz starts, or a scheduled
question runs out of reminders.

**Grading.** The model calls `grade_answer` with a 0-5 quality per concept and an updated
note. `quiz.grade` accepts grades only for concepts in the quiz in progress, then updates
the score:

| Answer | Score change (difficulty d, current score s) |
|---|---|
| correct (quality ≥ 3), d > s | `+ base[q] + 0.15·(d − s)` (base 2/4/7 for q = 3/4/5) |
| correct, d ≤ s | `+ max(1, base[q] / 2)` |
| wrong, d > s | none: the question probed above the learner's level |
| wrong, d ≤ s | `− (penalty[q] + 0.2·(s − d))` (penalty 5/3/1 for q = 0/1/2) |

The next review is `exp(0.075 · score)` days away: 1 day at 0, about 7 at 25, 43 at 50,
and about 280 at 75. "I know this" (offered after two reviews) counts as a confident correct
answer just above the current level.

**Scheduled reviews.** Every 15 minutes, outside quiet hours and when the learner has not
chatted for 15 minutes, `scheduler.check_reviews` either nudges about the unanswered
question (after 2 hours, at most 3 times) or generates a question for the most overdue
concept and sends it through the Discord notifier.

## Knowledge model

- **Topics** form a DAG (`topic_relations`); a topic may have several parents.
- **Concepts** belong to one or more topics and carry the review state (score, interval,
  next review) and the tutor's current note (`remark_summary`; every version is kept in
  `concept_remarks`).
- **Relations** link concept pairs (`builds_on`, `contrasts_with`, `commonly_confused`,
  `applied_together`, `same_phenomenon`), at most five per concept. They come from grading
  and from the `relate_concepts` tool, and feed multi-concept questions.
- **Embeddings** (`concept_vectors`, `topic_vectors`) are computed locally with fastembed
  and a multilingual MiniLM model, stored as float32 blobs, and searched with a numpy dot
  product. Search combines semantic matches with substring matches; when the model is
  unavailable, substring search still works.

## Taxonomy job

Weekly, and on `/reorganize`, `agent.run_taxonomy` runs the same tool loop with a
restricted tool set and the whole topic tree (with each topic's concept titles) in the
prompt. `add_topic`, `link_topics` and `link_concept` run immediately; renames, unlinking
and deletions are collected as proposals (`pending_proposals`, 24-hour expiry) that the
learner approves or rejects item by item. Rejected renames are fed back into later runs.

## Prompts and caching

| Mode | Prompt files | Notes |
|---|---|---|
| chat | `core.md`, `quiz.md`, `knowledge.md` + persona + preferences | ~2.5k tokens, plus ~2k for tool schemas |
| question generator | `quiz_generator.md` + persona + preferences | JSON output |
| taxonomy | `taxonomy.md` | no persona |
| preference edit | `preferences.md` | JSON output |

System prompts only change when a prompt file does, and per-turn state is appended to the
newest message, so providers with automatic prefix caching (DeepSeek, OpenAI) serve most
prompt tokens from cache. `services/llm.py` logs cached tokens for every call.

## Data and operations

- **Schema:** `db/schema.sql`, created on first start (`PRAGMA user_version = 1`).
  Foreign keys cascade, so deleting a concept removes its reviews, notes, links and vector.
  Timestamps are local time.
- **Backups:** a daily SQLite online backup to `backups/ino-<timestamp>.db`, kept 14 days;
  `/backup` takes one on demand.
- **Upgrade:** `scripts/upgrade_db.py` copies a pre-November-2026 install (two files,
  multi-user columns) into the new schema and reports row counts.
- **Security:** the web server has no login and binds to 127.0.0.1 by default. The
  Discord bot ignores everyone except `LEARN_AUTHORIZED_USER_ID`.

## Design decisions

- **Native tool calling instead of a text protocol.** The first version asked the model to
  reply with `REPLY:` prefixes or JSON embedded in text, which needed a parser, schema
  checks, hidden retries and a repair sub-agent, and still mis-fired (a reply starting
  with "Let me" and a code block was mistaken for leaked reasoning). Typed tools remove
  that whole layer and let the model fix its own argument errors.
- **One record for the quiz in progress.** Grades used to land on the wrong concept when
  lookups during the turn changed the "active" concept, which led to a chain of anchors,
  staleness timers and fallbacks. Now the quiz record is the only authority and grading
  rejects anything outside it.
- **The generator writes every question.** Chat, `/review`, buttons and scheduled reviews
  all use the same prompt, so question quality and variety do not depend on the entry point.
- **Risky changes need approval.** Adding knowledge or restructuring topics changes what
  the learner is tested on, so the LLM proposes and the learner decides.
- **One process, one file.** The bot and API used to be separate processes coordinating
  through SQLite leases and a scheduler lock. A single event loop with one lock is simpler
  and removed a class of bugs (the second process could not open the vector store).
- **No vector database.** A few hundred concepts fit in memory; numpy over SQLite blobs is
  instant and keeps backups to one file. fastembed avoids a PyTorch install.

## Code map

| Path | Role |
|---|---|
| `main.py` | Entry point: validates config, runs uvicorn |
| `config.py` | Environment settings and fixed constants |
| `api/app.py`, `api/routes/` | FastAPI app, lifespan, read-only data endpoints, chat endpoints, SPA serving |
| `services/chat.py` | Commands, confirmations, buttons; the payload format |
| `services/agent.py` | Tool loop for chat turns and the taxonomy job |
| `services/tools.py` | The tools and the confirmed-proposal executors |
| `services/quiz.py` | Question generation, quiz state, scoring, skip |
| `services/prompts.py` | System prompts and context blocks |
| `services/proposals.py` | Taxonomy proposals: storage, UI block, approve / reject |
| `services/scheduler.py` | Review, taxonomy and backup jobs |
| `services/llm.py` | OpenAI-compatible client, usage logging |
| `db/` | SQLite access, schema, embeddings |
| `bot/` | Discord commands, events, views and the scheduler notifier |
| `data/skills/`, `data/personas/` | Prompts and tone presets |
| `frontend/` | React SPA (dashboard, chat, knowledge explorer and graph, progress, activity) |

## REST API

Chat: `POST /api/chat`, `/api/chat/confirm`, `/api/chat/decline`, `/api/chat/action`;
`GET /api/chat/bootstrap`. Data (read-only unless noted): `/api/stats`, `/api/due`,
`/api/topic-map`, `/api/topics/flat`, `/api/topics/{id}`, `/api/concepts` (search, filter,
sort, paginate), `/api/concepts/{id}` (also `DELETE`), `/api/concepts/{id}/relations`,
`/api/graph`, `/api/reviews`, `/api/forecast`, `/api/forecast/concepts`, `/api/actions`,
`/api/actions/filters`, `/api/action-summary`, `/api/health`. FastAPI also serves the
built SPA for any other path.
