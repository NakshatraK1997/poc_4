# Stage 3 - Bottleneck Analyst and Opportunity Finder

## Goal
From the Stage 2 process map, identify where the process is slow or risky, then recommend AI-assisted, automation or redesign improvements. Users review each recommendation.

## What was built

### Shared helper (`app/services/structured.py`)
`complete_validated(llm, system, user, model, check)` asks for JSON, validates it with Pydantic, runs an optional cross-reference `check` (for example unknown step ids), and retries once with the error fed back. A second failure raises `InvalidModelOutputError` (HTTP 502).

### Agents
| File | Output |
|---|---|
| `app/agents/bottleneck_analyst.py` | Findings linked to step ids with category, reasoning, impact, severity, confidence, and `evidence_type` = `document_supported` (must quote the SOP) or `ai_inferred` |
| `app/agents/opportunity_finder.py` | AI-assisted / automation / redesign recommendations linked to steps and findings, with qualitative expected benefit (no invented numbers), risks and human-review notes |

The two agents run separately through the same LLM wrapper. Findings are saved **before** the second agent runs, so they survive if it fails.

### Storage
Results go in the existing `analyses.bottlenecks` and `analyses.opportunities` columns (no schema change). Re-running replaces everything, including user reviews.

### Rate limits
If every provider is rate-limited and one gives a retry-after of 30 seconds or less (Groq does), Stage 3 waits and retries, up to 2 times per LLM call. Stage 2 behaviour is unchanged.

### API (`app/routers/stage3.py`)
- `POST /api/analyses/{id}/stage3` - run both agents, save, return `{analysis_id, bottlenecks, opportunities, updated_at}` (201). Errors: 404, 502, 503.
- `GET /api/analyses/{id}/stage3` - saved results (404 if not run).
- `PATCH /api/analyses/{id}/opportunities/{opp_id}` - set `status` (`pending | accepted | rejected`) and edit `title`, `description`, `expected_benefit`, `risks`, `human_review_notes`.

### Frontend (`components/process/Stage3Section.tsx`, `ProcessMap.tsx`)
- "Find bottlenecks & opportunities" button on the document page.
- Findings and recommendations lists; each recommendation can be accepted, rejected, reset or edited (edited items are flagged).
- Map overlay: steps are ringed by their highest bottleneck severity; clicking a finding or recommendation dims all unrelated steps.

## Decisions
- Evidence is classified so users can tell SOP-backed findings from AI inference.
- Benefits are qualitative only; numbers are not invented at this stage.
- Human review is a hard gate: only accepted recommendations move to Stage 4.

## Tests
`tests/test_stage3.py`.

## Limitations
- Re-running Stage 3 discards earlier accept/reject decisions and edits.
