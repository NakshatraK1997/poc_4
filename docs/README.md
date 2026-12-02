# Process Reimagine Engine (POC 4) - Documentation

Upload an SOP, extract its text, map the current process, find bottlenecks and opportunities, then simulate and compare a future state.

| Stage | Document | One-line summary |
|---|---|---|
| 1 | [stage-1-upload-extraction.md](stage-1-upload-extraction.md) | Upload PDF/DOCX/TXT, extract text, store in Supabase |
| 2 | [stage-2-process-mapper.md](stage-2-process-mapper.md) | AI turns SOP text into a validated process graph, rendered with React Flow |
| 3 | [stage-3-bottlenecks-opportunities.md](stage-3-bottlenecks-opportunities.md) | Two AI agents: bottleneck findings and improvement recommendations, with human review |
| 4 | [stage-4-simulation-future-state.md](stage-4-simulation-future-state.md) | Simulation, future-state workflow, current-vs-future comparison, assessment summary |
| 5 | [stage-5-integration-demo.md](stage-5-integration-demo.md) | Integration testing, bug fixes, demo SOPs and walkthrough |

## Architecture

```
React + Vite + Tailwind + React Flow (frontend, :5173)
        |  HTTP  (VITE_API_URL)
FastAPI (backend, :8000)
   routers/   documents, analyses, stage3, stage4
   agents/    process_mapper, bottleneck_analyst, opportunity_finder,
              simulation_analyst, future_state_planner
   services/  extraction, llm, structured, future_state, assessment
   simulation/simulator.py  (pure Python maths)
        |                         |
Supabase (Postgres + private       Groq / Gemini
 storage bucket `sops`)            (primary + fallback)
```

## Design principles used across all stages
- **AI proposes, Python validates.** Every AI answer is parsed into Pydantic models; invalid output is retried once with the error fed back, then rejected (HTTP 502).
- **No invented facts.** Durations, costs, volumes and totals come only from the SOP or user input. The AI never produces totals or savings.
- **Provider-agnostic LLM wrapper** with a configurable primary and fallback (Groq / Gemini). API keys stay in the backend.
- **Human in the loop.** Recommendations must be accepted by a user before they are simulated or applied.
- **Incremental persistence.** Each stage writes to its own JSONB column on the `analyses` table, so later stages never need a schema change.

## Data model (`supabase/schema.sql`)
- `documents`: `id, filename, storage_path, mime_type, size_bytes, extracted_text, status, created_at`
- `analyses`: `id, document_id (FK, cascade delete), process, bottlenecks, opportunities, simulation, future_state, summary` (all JSONB), `created_at, updated_at`
- Private storage bucket `sops`; RLS enabled on both tables (the backend uses the service-role key, which bypasses RLS).

## Setup and tests
See the root [README.md](../README.md). Tests: `cd backend && .venv\Scripts\python -m pytest`.
