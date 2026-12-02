"""Shared helper: ask the LLM for JSON, validate with Pydantic, retry once with the error fed back."""
import json
import logging
import re
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.services.llm import LLMClient

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class InvalidModelOutputError(Exception):
    """The model did not return valid output after one retry."""


def parse_json_object(raw: str) -> dict:
    text = raw.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("response is not a JSON object")
    return data


MAX_RETRY_INPUT_CHARS = 4000


def retry_prompt(user: str, previous: str, error: Exception) -> str:
    """Retry prompt that stays small (providers cap tokens per request): the previous answer plus the error.
    Falls back to resending the (capped) original input when the previous answer is unusable."""
    prev = previous.strip()
    if 20 < len(prev) <= 20000:
        return "\n".join([
            f"Your previous answer was invalid: {error}",
            "",
            "Previous answer:",
            prev,
            "",
            "Return a corrected JSON object that follows the schema exactly. Fix only what the error describes; "
            "do not add information that was not in your previous answer.",
        ])
    return "\n".join([
        user[: MAX_RETRY_INPUT_CHARS * 3],
        "",
        f"Your previous answer was invalid: {error}",
        "Return a corrected JSON object that follows the schema exactly.",
    ])


def complete_validated(
    llm: LLMClient,
    system: str,
    user: str,
    model: type[T],
    check: Callable[[T], None] | None = None,
) -> T:
    """`check` may raise ValueError for cross-reference problems the schema cannot see (e.g. unknown step ids)."""

    def attempt(prompt: str) -> T:
        # json.JSONDecodeError and pydantic ValidationError are both ValueErrors
        result = model.model_validate(parse_json_object(llm.complete_json(system, prompt)))
        if check:
            check(result)
        return result

    try:
        return attempt(user)
    except (ValueError, ValidationError) as first:
        log.warning("%s output invalid, retrying: %s", model.__name__, first)
        retry = (
            f"{user}\n\nYour previous answer was invalid: {first}\n"
            "Return a corrected JSON object that follows the schema exactly."
        )
        try:
            return attempt(retry)
        except (ValueError, ValidationError) as second:
            raise InvalidModelOutputError(f"AI returned invalid {model.__name__} twice: {second}") from second
