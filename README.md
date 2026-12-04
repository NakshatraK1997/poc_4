# Process Reimagine Engine (POC 4)

Upload an SOP -> extract text -> (next stages) map, analyse, recommend, simulate, compare.

**Status:** Stages 1-4 done (upload/extraction; AI Process Mapper; Bottleneck Analyst + Opportunity Finder; Simulation, Future-State workflow, comparison and assessment summary).

## Setup
1. Supabase: run `supabase/schema.sql` in the SQL editor (creates tables and private `sops` bucket).
2. Backend:
   ```
   cd backend
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   copy ..\.env.example .env      # fill in keys (backend section)
   .venv\Scripts\uvicorn app.main:app --reload
   .venv\Scripts\python -m pytest
   ```
3. Frontend:
   ```
   cd frontend
   npm install
   copy ..\.env.example .env      # keep only VITE_API_URL
   npm run dev
   ```
Open http://localhost:5173.

## API (stage 1)
- `POST /api/documents` (multipart `file`: PDF, DOCX, TXT, MD, CSV, JSON, HTML, max `MAX_UPLOAD_MB`)
- `GET /api/documents`, `GET /api/documents/{id}`
- `GET /api/health`

## Stage 2: Process Mapper
Select an uploaded document -> **Analyse process** -> AI extracts steps, roles, inputs/outputs, durations, decisions and
flow -> output is validated with Pydantic (one retry on invalid output) -> saved in `analyses.process` -> rendered with
React Flow (click a node for details; assumptions and missing information are listed separately).

### Configuration (backend/.env)
| Variable | Purpose |
|---|---|
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq credentials and model name (both required to use Groq) |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini credentials and model name (both required to use Gemini) |
| `LLM_PRIMARY_PROVIDER` | `groq` (default), `gemini`, or the name of a custom provider (see below) |
| `LLM_FALLBACK_PROVIDER` | Tried if the primary is rate-limited, times out, errors or is unconfigured; empty = none |
| `LLM_TIMEOUT_SECONDS` | Per-request timeout (default 60) |
| `ANALYSIS_MAX_CHARS` | SOP text beyond this is not sent; noted under assumptions (default 12000; keeps requests under free-tier per-request token caps) |

Model names have no defaults - set them to free-tier models available on your account. Keys stay in the backend only.

### Custom LLM providers (Claude, OpenAI, OpenRouter, Ollama, ...)
Pick any name (e.g. `smart`) and define it with `LLM_<NAME>_*` variables, then use that name in
`LLM_PRIMARY_PROVIDER` / `LLM_FALLBACK_PROVIDER`:

| Variable | Purpose |
|---|---|
| `LLM_<NAME>_TYPE` | `openai_compatible` (any OpenAI-style endpoint), `anthropic` (Claude), `gemini` or `groq` |
| `LLM_<NAME>_API_KEY` | API key (optional for local servers such as Ollama) |
| `LLM_<NAME>_MODEL` | Model name (required) |
| `LLM_<NAME>_WORKSPACE_ID` | `anthropic` only, optional; needed only if the API key is not scoped to a workspace (Anthropic returns HTTP 400 otherwise) |
| `LLM_<NAME>_BASE_URL` | `openai_compatible` only, e.g. `https://api.openai.com/v1` (required) |
| `LLM_<NAME>_JSON_MODE` | `openai_compatible` only; set `off` if the endpoint rejects `response_format` (default on) |
| `LLM_<NAME>_EXTRA_BODY` | `openai_compatible` only; a JSON object merged into the request, e.g. `{"chat_template_kwargs":{"enable_thinking":false}}` to switch off reasoning on NVIDIA models |

Example (Claude primary, Groq fallback):
```
LLM_SMART_TYPE=anthropic
LLM_SMART_API_KEY=...
LLM_SMART_MODEL=<claude model id>
LLM_PRIMARY_PROVIDER=smart
LLM_FALLBACK_PROVIDER=groq
```
The `GROQ_*` and `GEMINI_*` variables keep working unchanged. Custom providers use plain HTTP (`httpx`), so no extra
packages are needed. They have only been tested against mocked responses, not live endpoints.

### API
- `POST /api/documents/{id}/analyze` - run the Process Mapper, save and return the analysis (201). Each run saves a new row.
  Errors: 404 unknown document, 422 no extracted text, 502 AI returned invalid output twice, 503 no AI provider available.
- `GET /api/documents/{id}/analysis` - latest saved analysis for a document (404 if none)
- `GET /api/analyses/{analysis_id}` - a specific analysis

Response: `{id, document_id, created_at, process}` where `process` = `{title, summary, steps[{id,name,type,description,role,inputs,outputs,duration}],
decisions[{step_id,question,outcomes}], connections[{source,target,label}], start_step_id, end_step_ids, assumptions, missing_information}`.
`type` is `start | process | decision | end`; unknown values are `null`.

## Stage 3: Bottlenecks & Opportunities
On the document page, after the process map exists, **Find bottlenecks & opportunities** runs two separate agents
(`app/agents/bottleneck_analyst.py`, `app/agents/opportunity_finder.py`) through the same LLM wrapper and a shared
validate-and-retry helper (`app/services/structured.py`, one retry with the validation error fed back).
- **Bottleneck Analyst**: findings linked to step ids, with category, reasoning, impact, severity, confidence and
  `evidence_type` = `document_supported` (must quote the SOP) or `ai_inferred`. Saved in `analyses.bottlenecks`.
- **Opportunity Finder**: AI-assisted / automation / redesign recommendations linked to steps and findings, with qualitative
  expected benefit (no invented numbers), risks and human-review notes. Saved in `analyses.opportunities`.
  Users can accept, reject, reset or edit each one; edited items are flagged. No schema change (columns already existed).
- Map: steps are ringed by highest bottleneck severity; clicking a finding/recommendation dims all other steps.
- Findings are saved before the second agent runs, so they survive if it fails. Re-running replaces everything, including reviews.
- Rate limits: if every provider is rate-limited and a provider gives a retry-after of <= 30s (Groq does), Stage 3 waits and
  retries (up to 2 times per LLM call). Stage 2 behaviour is unchanged.

API (`{id}` = analysis id from stage 2):
- `POST /api/analyses/{id}/stage3` - run both agents, save, return `{analysis_id, bottlenecks, opportunities, updated_at}` (201).
  Errors: 404 unknown analysis, 502 invalid AI output twice, 503 providers unavailable.
- `GET /api/analyses/{id}/stage3` - saved results (404 if not run)
- `PATCH /api/analyses/{id}/opportunities/{opp_id}` - `{status?: pending|accepted|rejected, title?, description?, expected_benefit?, risks?, human_review_notes?}`

## Stage 4: Simulation & Future State
Needs Stage 3 results with at least one **accepted** recommendation. Rejected and pending recommendations are never simulated or applied.
No schema change: results are stored in the existing `analyses.simulation`, `analyses.future_state` and `analyses.summary` columns.

Workflow (document page, section "Simulation & future state"; the sticky bar navigates map -> bottlenecks -> recommendations -> simulation -> future state -> comparison -> assessment):
1. **AI simulation** tab: click **Generate AI Simulation**. Nothing is required. Progress is shown while the AI estimates impact, then the
   future-state workflow is built. Results are saved and shown again on reload. The tab shows:
   - A one-line **result** (expected % less time and effort per case) with the AI's short summary.
   - Three **scenario cards** (Conservative / Expected / Optimistic): % less time, % less effort, confidence, and a "Why this estimate?" section
     with reasoning and assumptions.
   - A **bar chart** "Today vs after the changes" for time and effort per case (Today = 100%; shorter is better).
   - Collapsed **More detail**: impact of each accepted recommendation (time, effort, automation, bottlenecks relieved) and what could not be calculated.
   - **Optional inputs** (collapsed): cases per month, total time per case (min), total effort per case (person-min), labour cost per hour. With them
     the cards show saved minutes, hours and cost per case and per month, and the chart shows minutes instead of percentages. Without them the
     figures that need them are not shown, never guessed.
   - **Reading the scenarios:** the percentages are the *size of the improvement* (e.g. 35% less time), not probabilities. Conservative is the
     cautious floor, Expected the most likely outcome (use it for planning), Optimistic the best case and usually the least certain. The
     confidence label (low/medium/high) is how sure the AI is. The figures combine all **accepted** recommendations together; changing which
     are accepted marks the results stale until you regenerate.
2. **Future-state workflow** tab: React Flow map; every step is Human (retained), AI-Assisted, Automated, Redesigned (simplified/restructured) or
   Approval Required; steps can also be combined or removed. Each change has its reasoning.
3. **Current vs future** tab: both maps side by side, per-step change table with the accepted recommendation behind each change, and the estimated change.
4. **Assessment summary** tab: consolidated report, downloadable as Word (.docx), Markdown or JSON.

How it works
- `app/agents/simulation_analyst.py`: the AI reads the process, bottlenecks, accepted recommendations and SOP text and returns, for each of the
  three scenarios, qualitative impact (none/low/medium/high), an assumed overall **% reduction in time and effort per case**, reasoning,
  assumptions and confidence; plus the same per accepted recommendation. It may also give an assumed % reduction for steps whose SOP duration is
  plain minutes/hours. Python validates the output (ordering conservative <= expected <= optimistic, allowed steps, exact recommendation
  coverage) with one retry on invalid output.
- `app/simulation/simulator.py`: pure Python, no AI. Absolute savings = your optional inputs x the AI's percentages: time/effort saved per case,
  cost saved = effort saved x hourly rate, monthly figures = per case x volume. A missing input leaves only the figures that need it empty.
  Separately, durations stated in the SOP as plain minutes/hours ("2 days", ranges and prose are not converted) give a per-step current-vs-future
  total with coverage reported. The AI never produces a total or a saving.
- `app/services/future_state.py` + `app/agents/future_state_planner.py`: unaffected steps are copied unchanged. AI-assisted/automation
  recommendations only change a step's mode (automation on a decision step, an approval-like step, or one needing human review becomes
  *Approval Required*). Only accepted **redesign** recommendations may remove/combine steps: the AI proposes a small plan, Python validates every
  operation (cited recommendation must be accepted and list those steps; decision, start/end and approval-like steps are protected; combined
  steps must be strictly sequential; start must still reach end), then builds the graph with valid ids, connections and decision branches.
  If the AI is unavailable or invalid, the process is still built, redesign steps are kept and marked Redesigned, and a warning is shown.
- `app/services/assessment.py`: assessment assembled from saved results (no AI, no new numbers).
- Results record a fingerprint of the accepted recommendations; if they change afterwards the UI shows a "stale" warning.

API (`{id}` = analysis id):
- `POST /api/analyses/{id}/simulation` - optional body `{monthly_volume, time_minutes_per_case, effort_minutes_per_case, labour_cost_per_hour}` (all > 0, all optional). Runs the AI simulation on the accepted recommendations, validates, calculates, saves, returns
  `Stage4Out` (201). Errors: 404 unknown analysis, 409 Stage 3 not run, 422 no accepted recommendations, 502 AI returned invalid output twice,
  503 AI providers or database unavailable.
- `POST /api/analyses/{id}/future-state` - build and save the future state (201). Same errors; AI problems become warnings, not failures.
- `GET  /api/analyses/{id}/stage4` - `{analysis_id, simulation, future_state, summary, stale, updated_at}` (404 if neither has run). A saved result
  from an older format is treated as not generated yet (regenerate it) instead of failing.
- `GET  /api/analyses/{id}/stage4/export?format=docx|md|json` - download the assessment summary (default `md`)

Recent changes to Stage 4
- Simulation is fully AI-driven; optional numeric inputs add absolute savings (minutes, hours, cost) computed in Python.
- Simplified simulation tab (result line, scenario cards, bar chart, collapsed details).
- Old-format saved results are treated as not generated instead of causing a 500.
- Assessment export now also available as Word (`format=docx`, built with python-docx).
- Uploads also accept MD, CSV, JSON, LOG, RST and HTML (see `app/services/extraction.py`); XLSX/PPTX/DOC/images are not supported.
- Not done: improved duration parsing (days, weeks, ranges) and automatic baseline extraction from the SOP.

Tests: `cd backend && .venv\Scripts\python -m pytest` (simulation maths, future-state rules, planner agent, API, persistence, validation, extraction, Word export).

## Notes
- UI primitives in `frontend/src/components/ui` are hand-written shadcn-style components (Tailwind + `cn`); the shadcn CLI was not run.
- Backend uses the Supabase service-role key; never expose it to the frontend.
