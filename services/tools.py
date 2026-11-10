"""The tools the tutor can call, as typed functions over the database.

Each tool is a Pydantic argument model plus a handler. The model's JSON schema is what
the LLM sees; arguments that fail validation go back to the LLM as an error message,
so it can correct itself in the same turn.

Adding a concept or a topic changes what the learner will be quizzed on, so those two
tools only record a proposal; the learner confirms it with a button.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field, ValidationError

import db
from services import quiz

logger = logging.getLogger(__name__)


@dataclass
class Turn:
    """What tool handlers know about the conversation turn calling them."""

    user_text: str = ""
    source: str = "chat"
    pending: dict | None = None  # an action waiting for the learner's confirmation
    proposals: list[dict] = field(default_factory=list)  # taxonomy changes needing approval
    started_quiz: dict | None = None
    graded: list[dict] | None = None


class ToolError(Exception):
    """A tool call that cannot be carried out; the message goes back to the model."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    handler: Callable[[Any, Turn], Any]
    logged: bool = True  # write to the action log (reads are not logged)

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": _inline_refs(self.args.model_json_schema()),
            },
        }


def _inline_refs(schema: dict) -> dict:
    """Inline $defs and drop titles: smaller, and accepted by every provider."""
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {k: resolve(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


# --- Argument models ---------------------------------------------------------


class SearchArgs(BaseModel):
    query: str = Field(description="Words or a phrase; matching is by meaning, any language.")


class ConceptRef(BaseModel):
    concept_id: int


class TopicRef(BaseModel):
    topic_id: int


class ListDueArgs(BaseModel):
    limit: int = Field(10, ge=1, le=50)


class AddTopicArgs(BaseModel):
    title: str
    description: str | None = None
    parent_ids: list[int] = Field(
        default_factory=list, description="Existing topics this one belongs under."
    )


class UpdateTopicArgs(BaseModel):
    topic_id: int
    title: str | None = None
    description: str | None = None


class TopicEdgeArgs(BaseModel):
    parent_id: int
    child_id: int


class AddConceptArgs(BaseModel):
    title: str = Field(description="Specific and unique, e.g. 'Bootloader startup sequence'.")
    description: str = Field(description="One or two sentences the learner will be quizzed on.")
    topic_ids: list[int] = Field(default_factory=list, description="Existing topics.")
    topic_titles: list[str] = Field(
        default_factory=list, description="Topics to reuse by exact name, or create."
    )
    remark: str | None = Field(None, description="First note about the learner and this concept.")


class ConceptIdea(BaseModel):
    title: str
    description: str


class SuggestTopicArgs(BaseModel):
    title: str
    description: str | None = None
    parent_ids: list[int] = Field(default_factory=list)
    concepts: list[ConceptIdea] = Field(default_factory=list, description="Initial concepts.")


class UpdateConceptArgs(BaseModel):
    concept_id: int
    title: str | None = None
    description: str | None = None


class LinkConceptArgs(BaseModel):
    concept_id: int
    topic_ids: list[int] = Field(min_length=1)


class UnlinkConceptArgs(BaseModel):
    concept_id: int
    topic_id: int


class RemarkArgs(BaseModel):
    concept_id: int
    content: str = Field(
        description="Replaces the current note: what the learner knows, struggles with, "
        "and what to ask next time."
    )


RelationType = Literal[
    "builds_on", "contrasts_with", "commonly_confused", "applied_together", "same_phenomenon"
]


class RelateArgs(BaseModel):
    concept_id_a: int
    concept_id_b: int
    relation_type: RelationType
    note: str | None = None


class Grade(BaseModel):
    concept_id: int
    quality: int = Field(ge=0, le=5, description="0 blank/wrong ... 5 complete and confident.")
    remark: str | None = Field(
        None, description="Updated note for this concept: gaps seen, what to ask next."
    )


class GradeArgs(BaseModel):
    grades: list[Grade] = Field(min_length=1, description="One per concept in the quiz.")
    assessment: str = Field(description="Short verdict on the answer, kept in the review log.")
    related_concept_ids: list[int] = Field(
        default_factory=list,
        description="Other concepts the answer showed a real connection to.",
    )


# --- Helpers -----------------------------------------------------------------

_STOP_WORDS = frozenset(
    "a an the in of for and or vs to on with by is are was were be been being".split()
)


def _stem(word: str) -> str:
    for suffix in ("ings", "ing", "tion", "sion", "ers", "er", "eds", "ed", "ies", "es", "s"):
        if len(word) > 3 and word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def title_similarity(a: str, b: str) -> float:
    """Word overlap of two titles, 0-1 (max of Jaccard and containment)."""
    words_a = {_stem(w) for w in re.findall(r"[a-z0-9]+", a.lower())} - _STOP_WORDS
    words_b = {_stem(w) for w in re.findall(r"[a-z0-9]+", b.lower())} - _STOP_WORDS
    if not words_a or not words_b:
        return 0.0
    shared = len(words_a & words_b)
    return max(shared / len(words_a | words_b), shared / min(len(words_a), len(words_b)))


def _require_concept(concept_id: int) -> dict:
    concept = db.get_concept(concept_id)
    if not concept:
        raise ToolError(f"Concept #{concept_id} does not exist.")
    return concept


def _require_topic(topic_id: int) -> dict:
    topic = db.get_topic(topic_id)
    if not topic:
        raise ToolError(f"Topic #{topic_id} does not exist.")
    return topic


def _concept_summary(c: dict) -> dict:
    return {
        "id": c["id"],
        "title": c["title"],
        "description": c.get("description"),
        "score": c["mastery_level"],
        "next_review_at": c.get("next_review_at"),
    }


def candidate_parents(title: str) -> list[int]:
    """Existing topics that look like a broader home for a new topic."""
    parents = []
    for topic in db.search_similar_topics(title, limit=3, min_score=0.5):
        other = topic["title"].lower()
        if other == title.lower():
            continue
        if other in title.lower() or (topic["score"] >= 0.65 and len(other) < len(title)):
            parents.append(topic["id"])
    return parents


def _resolve_topics(topic_ids: list[int], topic_titles: list[str]) -> list[int]:
    """Topic ids for a new concept; unknown titles become new topics under a likely parent."""
    ids = [tid for tid in topic_ids if db.get_topic(tid)]
    for title in topic_titles:
        existing = db.find_topic_by_title(title)
        ids.append(
            existing["id"] if existing else db.add_topic(title, parent_ids=candidate_parents(title))
        )
    return list(dict.fromkeys(ids))


# --- Handlers ----------------------------------------------------------------


def _search(args: SearchArgs, turn: Turn) -> dict:
    return {
        "concepts": [_concept_summary(c) for c in db.search_concepts(args.query, limit=10)],
        "topics": [{"id": t["id"], "title": t["title"]} for t in db.search_topics(args.query, 5)],
    }


def _get_concept(args: ConceptRef, turn: Turn) -> dict:
    detail = db.get_concept_detail(args.concept_id)
    if not detail:
        raise ToolError(f"Concept #{args.concept_id} does not exist.")
    keep = (
        "id title description mastery_level interval_days review_count next_review_at "
        "remark_summary topics recent_reviews"
    ).split()
    result = {key: detail[key] for key in keep}
    result["relations"] = db.get_relations(args.concept_id)
    return result


def _get_topic(args: TopicRef, turn: Turn) -> dict:
    topic = _require_topic(args.topic_id)
    return {
        **topic,
        "concepts": [_concept_summary(c) for c in db.get_concepts_for_topic(args.topic_id)],
        "subtopics": [
            {"id": t["id"], "title": t["title"]} for t in db.get_topic_children(args.topic_id)
        ],
        "parents": [
            {"id": t["id"], "title": t["title"]} for t in db.get_topic_parents(args.topic_id)
        ],
    }


def _list_due(args: ListDueArgs, turn: Turn) -> list[dict]:
    return [_concept_summary(c) for c in db.get_due_concepts(limit=args.limit)]


def _add_topic(args: AddTopicArgs, turn: Turn) -> str:
    topic_id = db.add_topic(args.title, args.description, args.parent_ids)
    return f"Created topic #{topic_id} {args.title!r}."


def _update_topic(args: UpdateTopicArgs, turn: Turn) -> str:
    _require_topic(args.topic_id)
    db.update_topic(args.topic_id, title=args.title, description=args.description)
    return f"Updated topic #{args.topic_id}."


def _delete_topic(args: TopicRef, turn: Turn) -> str:
    topic = _require_topic(args.topic_id)
    if db.get_concepts_for_topic(args.topic_id) or db.get_topic_children(args.topic_id):
        raise ToolError(
            f"Topic {topic['title']!r} still has concepts or subtopics; move them first."
        )
    db.delete_topic(args.topic_id)
    return f"Deleted topic {topic['title']!r}."


def _link_topics(args: TopicEdgeArgs, turn: Turn) -> str:
    _require_topic(args.parent_id)
    _require_topic(args.child_id)
    if not db.link_topics(args.parent_id, args.child_id):
        raise ToolError("That link would put a topic under itself.")
    return f"Topic #{args.child_id} is now under #{args.parent_id}."


def _unlink_topics(args: TopicEdgeArgs, turn: Turn) -> str:
    if not db.unlink_topics(args.parent_id, args.child_id):
        raise ToolError(f"Topic #{args.child_id} is not under #{args.parent_id}.")
    return f"Topic #{args.child_id} is no longer under #{args.parent_id}."


def _propose_concept(args: AddConceptArgs, turn: Turn) -> str:
    existing = db.find_concept_by_title(args.title)
    if existing:
        raise ToolError(
            f"Concept #{existing['id']} {existing['title']!r} already exists; "
            "update or link it instead."
        )
    turn.pending = {"action": "add_concept", "params": args.model_dump()}
    return "Proposal recorded. The learner will see Add / Skip buttons under your reply."


def _propose_topic(args: SuggestTopicArgs, turn: Turn) -> str:
    turn.pending = {"action": "suggest_topic", "params": args.model_dump()}
    return "Suggestion recorded. The learner will see Add / Skip buttons under your reply."


def _update_concept(args: UpdateConceptArgs, turn: Turn) -> str:
    _require_concept(args.concept_id)
    db.update_concept(args.concept_id, title=args.title, description=args.description)
    return f"Updated concept #{args.concept_id}."


def _delete_concept(args: ConceptRef, turn: Turn) -> str:
    concept = _require_concept(args.concept_id)
    db.delete_concept(args.concept_id)
    return f"Deleted concept {concept['title']!r} and its review history."


def _link_concept(args: LinkConceptArgs, turn: Turn) -> str:
    _require_concept(args.concept_id)
    added = db.link_concept(args.concept_id, args.topic_ids)
    return f"Linked concept #{args.concept_id} to {added} more topic(s)."


def _unlink_concept(args: UnlinkConceptArgs, turn: Turn) -> str:
    if not db.unlink_concept(args.concept_id, args.topic_id):
        raise ToolError(f"Concept #{args.concept_id} is not in topic #{args.topic_id}.")
    return f"Removed concept #{args.concept_id} from topic #{args.topic_id}."


def _add_remark(args: RemarkArgs, turn: Turn) -> str:
    _require_concept(args.concept_id)
    db.add_remark(args.concept_id, args.content)
    return "Note saved."


def _relate(args: RelateArgs, turn: Turn) -> str:
    if db.add_relation(args.concept_id_a, args.concept_id_b, args.relation_type, args.note) is None:
        raise ToolError("Relation not added: unknown ids, already related, or a concept has 5.")
    return "Relation added."


async def _start_quiz(args: ConceptRef, turn: Turn) -> str:
    _require_concept(args.concept_id)
    turn.started_quiz = await quiz.start_quiz(args.concept_id)
    return turn.started_quiz["question"]


def _grade(args: GradeArgs, turn: Turn) -> list[dict]:
    try:
        results = quiz.grade(
            [g.model_dump() for g in args.grades],
            answer=turn.user_text,
            assessment=args.assessment,
            source=turn.source,
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    for result in results:
        db.add_relations_from_assess(result["concept_id"], args.related_concept_ids)
    turn.graded = results
    return results


TOOLS: dict[str, Tool] = {
    tool.name: tool
    for tool in [
        Tool("search", "Find concepts and topics related to a query.", SearchArgs, _search, False),
        Tool(
            "get_concept",
            "A concept's description, score, notes, recent reviews and relations.",
            ConceptRef,
            _get_concept,
            False,
        ),
        Tool(
            "get_topic",
            "A topic with its concepts, subtopics and parents.",
            TopicRef,
            _get_topic,
            False,
        ),
        Tool(
            "list_due",
            "Concepts due for review, most overdue first.",
            ListDueArgs,
            _list_due,
            False,
        ),
        Tool("add_topic", "Create a topic.", AddTopicArgs, _add_topic),
        Tool("update_topic", "Rename or redescribe a topic.", UpdateTopicArgs, _update_topic),
        Tool("delete_topic", "Delete an empty topic.", TopicRef, _delete_topic),
        Tool("link_topics", "Put a topic under a parent topic.", TopicEdgeArgs, _link_topics),
        Tool(
            "unlink_topics", "Take a topic out from under a parent.", TopicEdgeArgs, _unlink_topics
        ),
        Tool(
            "add_concept",
            "Propose tracking a new concept. The learner confirms it.",
            AddConceptArgs,
            _propose_concept,
            False,
        ),
        Tool(
            "suggest_topic",
            "Propose tracking a new area as a topic with initial concepts. The learner confirms.",
            SuggestTopicArgs,
            _propose_topic,
            False,
        ),
        Tool(
            "update_concept", "Rename or redescribe a concept.", UpdateConceptArgs, _update_concept
        ),
        Tool("delete_concept", "Delete a concept and its history.", ConceptRef, _delete_concept),
        Tool("link_concept", "Add a concept to more topics.", LinkConceptArgs, _link_concept),
        Tool(
            "unlink_concept", "Remove a concept from one topic.", UnlinkConceptArgs, _unlink_concept
        ),
        Tool("add_remark", "Replace your note about a concept.", RemarkArgs, _add_remark),
        Tool("relate_concepts", "Record how two concepts relate.", RelateArgs, _relate),
        Tool(
            "start_quiz",
            "Ask the learner a review question about a concept. The question is generated "
            "for their level and shown to them directly; end your turn after calling this.",
            ConceptRef,
            _start_quiz,
        ),
        Tool(
            "grade_answer",
            "Grade the learner's answer to the quiz in progress. Then reply with feedback.",
            GradeArgs,
            _grade,
            False,
        ),
    ]
}

CHAT_TOOLS = list(TOOLS)
TAXONOMY_TOOLS = [
    "get_topic",
    "search",
    "add_topic",
    "link_topics",
    "update_topic",
    "unlink_topics",
    "delete_topic",
    "link_concept",
    "unlink_concept",
]
# Taxonomy changes that are hard to undo wait for the learner's approval.
TAXONOMY_NEEDS_APPROVAL = {"update_topic", "unlink_topics", "delete_topic", "unlink_concept"}


def schemas(names: list[str]) -> list[dict]:
    return [TOOLS[name].schema() for name in names]


async def run(name: str, raw_args: str | dict, turn: Turn) -> str:
    """Validate and run one tool call. Always returns text for the model."""
    tool = TOOLS.get(name)
    if tool is None:
        return f"Error: unknown tool {name!r}."
    try:
        data = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        args = tool.args.model_validate(data or {})
        result = tool.handler(args, turn)
        if hasattr(result, "__await__"):
            result = await result
    except (ValidationError, json.JSONDecodeError) as exc:
        return f"Error: invalid arguments for {name}: {exc}"
    except ToolError as exc:
        return f"Error: {exc}"
    if tool.logged:
        db.log_action(name, args.model_dump(), "success", str(result), source=turn.source)
    return (
        result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    )


# --- Confirmed proposals -----------------------------------------------------


def create_concept(params: dict, source: str) -> str:
    """Carry out a confirmed add_concept."""
    args = AddConceptArgs.model_validate(params)
    topic_ids = _resolve_topics(args.topic_ids, args.topic_titles)
    concept_id = db.add_concept(args.title, args.description, topic_ids)
    if args.remark:
        db.add_remark(concept_id, args.remark)
    db.log_action("add_concept", params, "success", f"#{concept_id}", source=source)
    note = ""
    for other in db.search_concepts(args.title, limit=5):
        if other["id"] != concept_id and title_similarity(args.title, other["title"]) >= 0.85:
            note = f" A similar concept already exists: {other['title']!r} (#{other['id']})."
            break
    return f"Added {args.title!r}; first review tomorrow.{note}"


def create_suggested_topic(params: dict, source: str) -> str:
    """Carry out a confirmed suggest_topic: the topic and its initial concepts."""
    args = SuggestTopicArgs.model_validate(params)
    topic_id = db.add_topic(args.title, args.description, args.parent_ids)
    for idea in args.concepts:
        if not db.find_concept_by_title(idea.title):
            db.add_concept(idea.title, idea.description, [topic_id])
    db.log_action("suggest_topic", params, "success", f"#{topic_id}", source=source)
    return f"Added topic {args.title!r} with {len(args.concepts)} concept(s)."
