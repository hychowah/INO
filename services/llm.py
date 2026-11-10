"""Thin client for any OpenAI-compatible chat-completions endpoint."""

import logging
from dataclasses import dataclass
from typing import Any

# AsyncOpenAI.chat lazily imports ~20 modules on first access. Doing that inside the
# running event loop stalls it long enough to drop the Discord gateway heartbeat, so
# import the chain up front.
import openai.resources.chat  # noqa: F401
from openai import AsyncOpenAI, OpenAIError

import config

logger = logging.getLogger(__name__)


class LLMError(Exception):
    """The model could not be reached or returned something unusable."""


@dataclass(frozen=True)
class _Endpoint:
    base_url: str | None
    api_key: str | None
    model: str | None
    thinking: str | None


def _endpoint(reasoning: bool) -> _Endpoint:
    if reasoning and config.REASONING_LLM_MODEL:
        return _Endpoint(
            config.REASONING_LLM_BASE_URL or config.LLM_API_BASE_URL,
            config.REASONING_LLM_API_KEY or config.LLM_API_KEY,
            config.REASONING_LLM_MODEL,
            config.REASONING_LLM_THINKING,
        )
    return _Endpoint(
        config.LLM_API_BASE_URL, config.LLM_API_KEY, config.LLM_MODEL, config.LLM_THINKING
    )


_clients: dict[tuple, AsyncOpenAI] = {}


def _client(endpoint: _Endpoint) -> AsyncOpenAI:
    key = (endpoint.base_url, endpoint.api_key)
    if key not in _clients:
        _clients[key] = AsyncOpenAI(
            base_url=endpoint.base_url, api_key=endpoint.api_key, timeout=config.COMMAND_TIMEOUT
        )
    return _clients[key]


def _log_usage(model: str, usage: Any) -> None:
    if usage is None:
        return
    # DeepSeek reports prompt_cache_hit_tokens; OpenAI reports prompt_tokens_details.cached_tokens.
    cached = getattr(usage, "prompt_cache_hit_tokens", None)
    if cached is None and getattr(usage, "prompt_tokens_details", None):
        cached = usage.prompt_tokens_details.cached_tokens
    logger.info(
        "llm model=%s prompt=%s cached=%s completion=%s",
        model,
        usage.prompt_tokens,
        cached or 0,
        usage.completion_tokens,
    )


async def chat(
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    tool_choice: str | None = None,
    json_mode: bool = False,
    reasoning: bool = False,
) -> Any:
    """One chat-completion call. Returns the assistant message (content, tool_calls, ...).

    `reasoning=True` uses the optional separate question-generation model.
    """
    endpoint = _endpoint(reasoning)
    kwargs: dict[str, Any] = {
        "model": endpoint.model,
        "messages": messages,
        "max_tokens": config.LLM_MAX_TOKENS,
    }
    if tools:
        kwargs["tools"] = tools
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if config.LLM_TEMPERATURE is not None:
        kwargs["temperature"] = config.LLM_TEMPERATURE
    if endpoint.thinking:
        kwargs["extra_body"] = {"thinking": {"type": endpoint.thinking}}

    try:
        response = await _client(endpoint).chat.completions.create(**kwargs)
    except OpenAIError as exc:
        raise LLMError(f"{type(exc).__name__}: {exc}") from exc
    _log_usage(endpoint.model, response.usage)
    if not response.choices:
        raise LLMError("The model returned no choices")
    return response.choices[0].message
