"""Process Mapper agent: turns SOP text into a validated Process."""
import json
import logging
import re

from pydantic import ValidationError

from app.models.schemas import Process
from app.services.llm import LLMClient
from app.services.structured import retry_prompt

log = logging.getLogger(__name__)


class ProcessMapperError(Exception):
    """The model did not return a valid process after one retry."""


SYSTEM_PROMPT = """You are a business process analyst. Convert the SOP text into a structured current-state process.

Return ONLY one JSON object with exactly these keys:
{
  "title": string,
  "summary": string|null,
  "steps": [{"id": "S1", "name": string, "type": "start"|"process"|"decision"|"end",
             "description": string|null, "role": string|null, "inputs": [string], "outputs": [string],
             "duration": string|null}],
  "decisions": [{"step_id": string, "question": string, "outcomes": [string]}],
  "connections": [{"source": step id, "target": step id, "label": string|null}],
  "start_step_id": step id,
  "end_step_ids": [step id],
  "assumptions": [string],
  "missing_information": [string]
}

Rules:
- Use only information in the SOP. Never invent steps, roles, durations, inputs or outputs.
- If something is not stated, use null (or [] for lists) and, where it matters, list it under "missing_information".
- Anything you had to infer (e.g. step order that is implied, not written) goes under "assumptions".
- Step ids are unique ("S1", "S2", ...). Exactly one step has type "start"; every end of the process has type "end".
- Each decision step has type "decision", an entry in "decisions", and one outgoing connection per outcome, labelled with the outcome.
- "connections" express dependencies/flow: source happens before target.
- "duration" is copied as written in the SOP (e.g. "2 business days"), else null."""


def _parse_json(raw: str) -> dict:
    text = raw.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("response is not a JSON object")
    return data


def _validate(raw: str) -> Process:
    # json.JSONDecodeError and pydantic ValidationError are both ValueErrors
    return Process.model_validate(_parse_json(raw))


def map_process(text: str, llm: LLMClient, max_chars: int = 12000) -> Process:
    """Analyse SOP text. Retries once, feeding back the validation error, if the first answer is invalid.

    Raises LLMUnavailableError (from the llm client) or ProcessMapperError.
    """
    truncated = len(text) > max_chars
    user = f"SOP text:\n\n{text[:max_chars]}"

    raw = llm.complete_json(SYSTEM_PROMPT, user)
    try:
        process = _validate(raw)
    except (ValueError, ValidationError) as first_err:
        log.warning("Process mapper output invalid, retrying: %s", first_err)
        retry_user = retry_prompt(user, raw, first_err)
        raw = llm.complete_json(SYSTEM_PROMPT, retry_user)
        try:
            process = _validate(raw)
        except (ValueError, ValidationError) as second_err:
            raise ProcessMapperError(f"AI returned an invalid process twice: {second_err}") from second_err

    if truncated:
        process.assumptions.append(f"Document was longer than {max_chars} characters; only the beginning was analysed.")
    return process
