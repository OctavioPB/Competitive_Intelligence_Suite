"""The only path to Claude (ADR 0005): client, retries, text calls and structured calls.

A response is used only if it finished normally. Truncated, refused and
off-schema responses raise LLMResponseError, never partial data.
"""

import functools
import hashlib
import logging
import os
import re
import time
from collections.abc import Callable, Iterable
from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from utils.untrusted import RULE, contains_outside_text

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable)
T = TypeVar("T", bound=BaseModel)

# Single place to change the model for every module (override with ANTHROPIC_MODEL).
MODEL = os.getenv("ANTHROPIC_MODEL") or "claude-sonnet-4-6"

_MAX_RETRIES = 3
_BASE_DELAY_SECONDS = 1.0
_BACKOFF_FACTOR = 2.0

# Only errors that can succeed on a second attempt. 4xx such as a bad API key or
# an invalid request fail identically every time, so they are raised immediately.
_TRANSIENT_ERRORS = (
    anthropic.RateLimitError,
    anthropic.APIConnectionError,
    anthropic.InternalServerError,
)

# Current models think before answering, and thinking counts as output. Added to
# every call's answer budget; unused room costs nothing.
_THINKING_ROOM = 8000

# Models without the effort setting; it is an error to send it to them.
_NO_EFFORT = ("claude-3", "claude-haiku-4-5", "claude-sonnet-4-5", "claude-sonnet-4-2", "claude-sonnet-4-0",
              "claude-opus-4-1", "claude-opus-4-2", "claude-opus-4-0")
_EFFORT = "high"        # the default of today's model, stated because newer models default to less


class LLMConfigError(RuntimeError):
    """Raised when the Claude API cannot be used because it is not configured."""


class LLMResponseError(RuntimeError):
    """Claude answered, but the answer cannot be used (truncated, refused or off-schema)."""


class _SchemaMismatch(Exception):
    """The answer does not match the schema; asking once more can help."""


def retry_with_backoff(func: F) -> F:
    """Decorator: retry an LLM call with exponential backoff on transient errors.

    Retries rate limits, connection failures and 5xx responses. Gives up after
    _MAX_RETRIES attempts and re-raises the last exception.

    Args:
        func: Callable that makes an Anthropic API call.

    Returns:
        Wrapped callable with retry logic.
    """

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        delay = _BASE_DELAY_SECONDS
        for attempt in range(1, _MAX_RETRIES + 1):
            try:
                return func(*args, **kwargs)
            except _TRANSIENT_ERRORS as exc:
                if attempt == _MAX_RETRIES:
                    logger.error(
                        "LLM call failed after %d attempts: %s", _MAX_RETRIES, exc
                    )
                    raise
                logger.warning(
                    "LLM call attempt %d/%d failed (%s). Retrying in %.1fs ...",
                    attempt,
                    _MAX_RETRIES,
                    type(exc).__name__,
                    delay,
                )
                time.sleep(delay)
                delay *= _BACKOFF_FACTOR

    return wrapper  # type: ignore[return-value]


@functools.lru_cache(maxsize=1)
def get_client() -> anthropic.Anthropic:
    """Return the process-wide Anthropic client (reads ANTHROPIC_API_KEY from env).

    Cached so every call reuses one HTTP connection pool. The SDK's own retry
    layer is disabled because retry_with_backoff already handles retries.

    Returns:
        anthropic.Anthropic instance.
    """
    if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")):
        raise LLMConfigError(
            "ANTHROPIC_API_KEY is not set — add it to .env to use the AI-powered modules."
        )
    return anthropic.Anthropic(max_retries=0)


@retry_with_backoff
def _send(system: str | None, messages: list[dict[str, Any]], max_tokens: int, label: str, *,
          model: str | None = None, **extra: Any) -> Any:
    """One request. Returns a response that finished normally, or stopped to call a tool we offered."""
    model = model or MODEL
    kwargs: dict[str, Any] = {**extra, **({"system": system} if system else {})}
    if not model.startswith(_NO_EFFORT):
        kwargs["output_config"] = {**kwargs.get("output_config", {}), "effort": _EFFORT}
    response = get_client().messages.create(
        model=model, max_tokens=max_tokens + _THINKING_ROOM, messages=messages, **kwargs,
    )
    logger.info(
        "%s token usage: %d in + %d out", label, response.usage.input_tokens, response.usage.output_tokens,
    )
    reason = response.stop_reason
    if reason == "schema_enforcement_failed":
        raise _SchemaMismatch(reason)
    if reason == "refusal":
        raise LLMResponseError(f"{label}: Claude declined to answer this request.")
    if reason not in ("end_turn", "stop_sequence") and not (reason == "tool_use" and "tools" in extra):
        raise LLMResponseError(f"{label}: the answer was cut off ({reason}), so it was discarded.")
    return response


def _text(response: Any, label: str) -> str:
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if not text:
        raise LLMResponseError(f"{label}: Claude returned no text.")
    return text


def _create(system: str | None, user: str, max_tokens: int, label: str, output_config: dict[str, Any],
            model: str | None = None) -> str:
    if contains_outside_text(user):
        system = f"{system}\n\n{RULE}" if system else RULE
    extra = {"output_config": output_config} if output_config else {}
    return _text(_send(system, [{"role": "user", "content": user}], max_tokens, label, model=model, **extra), label)


def call_with_tools(
    system: str,
    context: str,
    user: str,
    tools: list[dict[str, Any]],
    run_tool: Callable[[str, Any], tuple[str, bool]],
    *,
    max_rounds: int = 3,
    max_calls: int = 6,
    max_tokens: int = 2048,
    label: str = "LLM",
) -> str:
    """Ask Claude for text, letting it call our tools first.

    Tools must be read-only: the prompt may hold text written by strangers.

    Args:
        context: Long text that stays the same between questions; cached by the API.
        user: The question.
        run_tool: (name, arguments) -> (result text, is_error). Must not raise for bad arguments.
        max_rounds: Requests in which tools may be called. One more is sent to get the answer.
        max_calls: Tool calls over the whole answer; further ones are refused.

    Raises:
        LLMResponseError: If the answer is truncated, refused or empty.
    """
    messages: list[dict[str, Any]] = [{"role": "user", "content": [
        {"type": "text", "text": context, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": user},
    ]}]
    calls = 0
    for round_number in range(max_rounds + 1):
        last = round_number == max_rounds
        response = _send(f"{system}\n\n{RULE}", messages, max_tokens, label, tools=tools,
                         tool_choice={"type": "none" if last else "auto"})
        if response.stop_reason != "tool_use":
            return _text(response, label)
        results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            calls += 1
            if calls > max_calls:
                text, is_error = "No more queries for this question. Answer with what you have.", True
            else:
                text, is_error = run_tool(block.name, block.input)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": text, "is_error": is_error})
        messages += [{"role": "assistant", "content": response.content}, {"role": "user", "content": results}]
    raise LLMResponseError(f"{label}: Claude kept asking for data instead of answering.")


def call_claude(system: str | None, user: str, *, max_tokens: int = 2048, label: str = "LLM") -> str:
    """Ask Claude for text.

    Args:
        system: System prompt, or None to send no system prompt.
        user: User message content. Wrap outside text with utils.untrusted.outside();
            the rule that goes with it is added here.
        max_tokens: Room for the answer. Room for thinking is added to it.
        label: Short name used in logs and error messages.

    Raises:
        LLMResponseError: If the answer is truncated, refused or empty.
    """
    return _create(system, user, max_tokens, label, {})


def call_structured(system: str | None, user: str, schema: type[T], *, max_tokens: int = 2048, label: str = "LLM",
                    model: str | None = None) -> T:
    """Ask Claude for data matching a pydantic model, enforced by the API and checked again here.

    The schema guarantees shape, not truth: quotes still need verify_quote and
    figures still come from code. ``model`` overrides MODEL, to compare models.

    Raises:
        LLMResponseError: If the answer is truncated, refused, or off-schema twice.
        LLMConfigError: If the configured model does not support schemas.
    """
    output_format = {"type": "json_schema", "schema": anthropic.transform_schema(schema)}
    for attempt in (1, 2):
        try:
            return schema.model_validate_json(_create(system, user, max_tokens, label, {"format": output_format}, model))
        except (_SchemaMismatch, ValidationError):
            logger.warning("%s: answer %d of 2 did not match the schema.", label, attempt)
        except anthropic.BadRequestError as exc:
            if re.search(r"output_config|output format|structured output|json_schema", str(exc), re.IGNORECASE):
                raise LLMConfigError(
                    f"The model '{model or MODEL}' does not accept this request. Set ANTHROPIC_MODEL to a model "
                    f"with structured outputs, or leave it empty for the default. ({exc})"
                ) from exc
            raise
    raise LLMResponseError(f"{label}: Claude's answer did not match the expected format twice.")


def provenance(*prompts: str, model: str | None = None) -> dict[str, str]:
    """Model and prompt version to store with a result. The version changes with the prompt text."""
    digest = hashlib.sha256("\0".join(prompts).encode("utf-8")).hexdigest()
    return {"model": model or MODEL, "prompt_version": digest[:10]}


# "73%", "12 percent", "45 enterprise customers" — claims about the data, unlike
# "24/7 support" or "$20 a seat".
_PERCENT_RE = re.compile(r"(\d[\d.,]*)\s?(?:%|percent\b)", re.IGNORECASE)
_COUNT_RE = re.compile(
    r"(\d[\d.,]*)\s+(?:[\w-]+\s+){0,2}?(?:reviews?|reviewers?|customers?|users?|mentions?|complaints?)\b",
    re.IGNORECASE,
)


def _statistics(text: str) -> set[tuple[str, str]]:
    return {
        (kind, number.rstrip(".,").replace(",", ""))
        for kind, pattern in (("percent", _PERCENT_RE), ("count", _COUNT_RE))
        for number in pattern.findall(text)
    }


def _plain(number: str) -> str:
    try:
        return f"{float(number):g}"
    except ValueError:
        return number


def drop_unsupported_statistics(text: object, prompt: str, computed: Iterable[float] = ()) -> str:
    """Remove sentences that state a percentage or count the prompt never contained.

    The model writes prose around numbers computed in code; a figure that was
    not in its input is invented, whatever it says about it. ``computed`` holds
    further figures from code; they may be quoted rounded.
    """
    allowed = _statistics(prompt)
    sentences = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    rounded = {f"{round(n, digits):g}" for n in computed for digits in (0, 1, 2)}
    kept = [
        s for s in sentences
        if all((kind, n) in allowed or _plain(n) in rounded for kind, n in _statistics(s))
    ]
    if len(kept) < len(sentences):
        logger.warning("Removed %d sentence(s) with figures not in the data.", len(sentences) - len(kept))
    return " ".join(kept)
