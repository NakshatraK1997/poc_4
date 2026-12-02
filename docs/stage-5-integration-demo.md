# Stage 5: Integration testing, bug fixing and demo

No new features. This stage validated the Stage 1-4 implementation against the real stack (Groq, Supabase, browser) and fixed what broke.

## Results (all executed on 2026-12-02)
| Area | Result |
|---|---|
| Backend tests | 93 passed (`cd backend && ..\venv\Scripts\python -m pytest`) |
| Frontend | `tsc --noEmit` clean; `npm run build` succeeds |
| API end to end (real Groq, real Supabase) | Upload (TXT, DOCX, PDF) -> map -> bottlenecks -> recommendations -> accept/reject -> simulation -> future state -> exports (DOCX/MD/JSON) |
| Browser end to end (Selenium, headless Chrome) | Upload form, analyse, Stage 3, accept/reject, simulation, all four tabs, section nav, three downloads, refresh persistence, stale banner |
| Accepted-only rule | Simulation and future state cover exactly the accepted ids; none accepted -> 422; changing acceptance -> `stale: true` |
| Invalid input | Unsupported type, empty, blank, corrupt PDF/DOCX, scanned/blank PDF -> 422; >10 MB -> 413; unknown ids -> 404; invalid key -> 503 with message; no Stage 3 -> 409 |
| Not mocked | No mock/fixture code in `backend/app` or `frontend/src`; two SOPs gave different, SOP-specific maps, findings and estimates |

## Bugs fixed
1. **Groq `openai/gpt-oss-120b` returned truncated or invalid JSON** (HTTP 400 `json_validate_failed`, `finish_reason: length`), so Stage 2 failed intermittently with "AI providers unavailable". Cause: reasoning model spends its completion budget on reasoning. Fix in `backend/app/services/llm.py`: `reasoning_effort="low"` for gpt-oss models, plus one retry on `json_validate_failed`. Verified: 4/4 valid responses vs 2/4 failures before. Test added.
2. **Comparison view minimap covered about a third of each half-width map.** Minimap shrunk in `ProcessMap.tsx`.

## Known limitations
- Groq free tier is capped at 8,000 tokens/minute; back-to-back runs can hit 429 (Stage 3/4 wait and retry; Stage 2 falls back to Gemini).
- Bottleneck "document_supported" evidence is required to be present but is not checked against the SOP text. Quotes were faithful in testing, but the AI sometimes joins sentences or swaps hyphens for non-breaking hyphens.
- Maps with many steps are small in the side-by-side comparison; use the zoom controls.
- Gemini returned HTTP 503 during testing (provider-side), so the fallback could not be exercised live.

## Demo
Sample SOPs: `docs/demo-sops/` (`SOP_Invoice_Processing.txt/.pdf`, `SOP_Employee_Onboarding.docx`).

Setup: backend on :8000, frontend on :5173 (see root README). Allow about 5 minutes for AI steps.
1. **Dashboard** -> **Upload** -> choose `SOP_Invoice_Processing.txt` -> *Upload and extract*.
2. **Analyse process**: current-state map; click a node for details; point out assumptions and missing information.
3. **Find bottlenecks & opportunities**: rings on the map show severity; click a finding to focus its steps; note the document-supported vs AI-inferred label.
4. **Recommendations**: Accept two, Reject one, leave one pending. Say that only accepted ones are used.
5. **Generate AI Simulation** (optionally add volume, time, effort, hourly cost): scenario cards, chart, "Why this estimate?".
6. **Future-state workflow** tab, then **Current vs future** tab: per-step changes cite the accepted recommendation.
7. **Assessment summary**: download Word.
8. Reject an accepted recommendation to show the stale warning; refresh the page to show everything persisted.
