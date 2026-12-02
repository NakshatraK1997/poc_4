# Stage 4 - Simulation, Future State, Comparison and Assessment

## Goal
Estimate the impact of the **accepted** recommendations, build a future-state workflow, compare it with the current state, and produce a downloadable assessment.

Prerequisite: Stage 3 results with at least one accepted recommendation. Rejected and pending recommendations are never simulated or applied.

## What was built

### Storage
Existing columns, no schema change: `analyses.simulation`, `analyses.future_state`, `analyses.summary`. Results record a fingerprint of the accepted recommendations; if they change afterwards, the UI shows a "stale" warning.

### Simulation
- **`app/agents/simulation_analyst.py`** - the AI reads the process, bottlenecks, accepted recommendations and SOP text, and returns qualitative impact (none/low/medium/high), reasoning, assumptions and confidence. It may give an assumed % time reduction only for steps whose SOP duration is plain minutes or hours. Python tells it which steps qualify and rejects anything else (one retry on invalid output).
- **`app/simulation/simulator.py`** - pure Python, no AI:
  - Current time per step is parsed from the SOP only ("2 days", ranges and prose are not converted).
  - `future = current x (1 - assumed %)`, summed over steps; `saved = current - future`, per scenario (Conservative / Expected / Optimistic).
  - Totals cover only steps with a parsed duration; coverage is reported.
  - Effort, cost and volume come only from optional user inputs (cases per month, time per case, effort per case, labour cost per hour); otherwise they are listed as not provided. With no usable durations the simulation is qualitative only.
- Models in `app/models/stage4.py`.

### Future-state workflow
- **`app/services/future_state.py`** and **`app/agents/future_state_planner.py`**.
- Unaffected steps are copied unchanged. AI-assisted and automation recommendations only change a step's mode: Human, AI-Assisted, Automated, Redesigned, or Approval Required. Automation on a decision step, an approval-like step, or one needing human review becomes Approval Required.
- Only accepted **redesign** recommendations may remove or combine steps. The AI proposes a small plan; Python validates every operation:
  - the cited recommendation must be accepted and list those steps;
  - decision, start/end and approval-like steps are protected;
  - combined steps must be strictly sequential;
  - start must still reach end.
- Python then builds the graph with valid ids, connections and decision branches.
- If the AI is unavailable or returns invalid output, the process is still built, redesign steps are kept and marked Redesigned, and a warning is shown.

### Assessment (`app/services/assessment.py`)
Assembled from saved results only, with no AI and no new numbers. Exportable as Markdown or JSON.

### API (`app/routers/stage4.py`)
- `POST /api/analyses/{id}/simulation` - optional body `{monthly_volume, time_minutes_per_case, effort_minutes_per_case, labour_cost_per_hour}` (all > 0). Returns `Stage4Out` (201). Errors: 404 unknown analysis, 409 Stage 3 not run, 422 no accepted recommendations, 502 invalid AI output twice, 503 AI or database unavailable.
- `POST /api/analyses/{id}/future-state` - build and save (201). AI problems become warnings, not failures.
- `GET /api/analyses/{id}/stage4` - `{analysis_id, simulation, future_state, summary, stale, updated_at}` (404 if neither ran).
- `GET /api/analyses/{id}/stage4/export?format=md|json` - download the assessment.

### Frontend (`components/stage4/`)
A sticky bar navigates map, bottlenecks, recommendations, simulation, future state, comparison, assessment.
| Tab | Component | Content |
|---|---|---|
| AI simulation | `SimulationPanel.tsx`, `DashboardPanel.tsx` | Optional inputs, "Generate AI Simulation" with progress, scenario cards, per-recommendation impact, current-vs-future time bar |
| Future-state workflow | `FutureStatePanel.tsx` | React Flow map coloured by mode, with reasoning per change |
| Current vs future | `ComparisonPanel.tsx` | Side-by-side maps, per-step change table with the accepted recommendation behind each change |
| Assessment summary | `AssessmentPanel.tsx` | Consolidated report, download as Markdown or JSON |

`Stage4Section.tsx` orchestrates the tabs; `shared.tsx` holds common pieces.

## Decisions
- **The AI never produces a total or a saving**; only Python calculates them.
- Missing inputs are shown as unavailable instead of being estimated.
- Python validates every structural change to the process, so the AI cannot produce a broken graph.

## Tests
`tests/test_stage4.py` (about 580 lines): simulation maths, future-state rules, planner agent, API, persistence, validation.

## Limitations
- Only simple minute/hour durations are converted; days, ranges and prose are not.
- Percentage reductions are AI assumptions, shown with their reasoning and confidence.
