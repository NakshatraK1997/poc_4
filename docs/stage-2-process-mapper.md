# Stage 2 - AI Process Mapper

## Goal
Convert the extracted SOP text into a structured, validated current-state process and show it as an interactive flow diagram.

## What was built

### LLM wrapper (`app/services/llm.py`)
- Provider-agnostic `LLMClient` with `GroqProvider` and `GeminiProvider`; both return JSON text (`complete_json(system, user)`).
- Configurable primary and fallback provider. The fallback is tried when the primary is rate-limited, times out, errors, or is not configured.
- Typed errors: `ProviderError` (kind: `not_configured`, `rate_limit`, `timeout`, `unavailable`, `error`, with optional `retry_after`) and `LLMUnavailableError` when every provider fails.
- Optional rate-limit waiting (used from Stage 3 onwards): if all providers are rate-limited and a retry-after hint is within the limit, wait and retry.
- No default model names; they must be set in `.env` to free-tier models on the user's account.

### Process Mapper agent (`app/agents/process_mapper.py`)
- System prompt demands one JSON object: `title, summary, steps, decisions, connections, start_step_id, end_step_ids, assumptions, missing_information`.
- Rules in the prompt: use only SOP information, never invent steps/roles/durations; use null for unknowns and list them under `missing_information`; inferred ordering goes under `assumptions`; durations are copied as written.
- Strips Markdown code fences, parses JSON, validates with Pydantic (`Process` in `app/models/schemas.py`).
- On invalid output, retries once with the validation error fed back; a second failure raises `ProcessMapperError` (HTTP 502).
- SOP text longer than `ANALYSIS_MAX_CHARS` (default 12000) is truncated, and a note is added to `assumptions`. This keeps requests under free-tier per-request token caps.

### Endpoints (`app/routers/analyses.py`)
- `POST /api/documents/{id}/analyze` - run, save into `analyses.process`, return 201. Each run saves a new row.
- `GET /api/documents/{id}/analysis` - latest analysis for a document (404 if none).
- `GET /api/analyses/{analysis_id}` - a specific analysis.
- Errors: 404 unknown document, 422 no extracted text, 502 invalid AI output twice, 503 no AI provider available.

### Frontend
- `components/process/ProcessMap.tsx` - React Flow (`@xyflow/react`) rendering; click a node for step details.
- `lib/layout.ts` - automatic node layout.
- `pages/DocumentView.tsx` - "Analyse process" button, map, and separate lists for assumptions and missing information.

### Schema notes
Response shape: `{id, document_id, created_at, process}`, where `step.type` is `start | process | decision | end` (unknown values become `null`).

## Decisions
- Validation by Pydantic is the trust boundary; the UI never renders unvalidated AI output.
- Assumptions and missing information are surfaced to the user rather than hidden.
- Keys stay in the backend only.

## Tests
`tests/test_process_mapper.py` covers parsing, validation, retry and API behaviour.

## Limitations
- Only the first `ANALYSIS_MAX_CHARS` characters of long SOPs are analysed.
- Re-running creates a new analysis row rather than updating the old one.
