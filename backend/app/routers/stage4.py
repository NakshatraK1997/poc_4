import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone

from pydantic import ValidationError
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from app.agents.future_state_planner import plan_structure
from app.agents.simulation_analyst import estimate_impact
from app.config import get_settings
from app.db import get_client
from app.models.schemas import BottleneckReport, OpportunityReport, Process
from app.models.stage4 import (
    AssessmentSummary,
    FutureState,
    SimulationInputs,
    SimulationResult,
    Stage4Out,
    StructuralPlan,
)
from app.services.assessment import build_assessment, render_docx, render_markdown
from app.services.future_state import FutureStateError, build_future_state
from app.services.llm import LLMUnavailableError, get_llm_client
from app.services.structured import InvalidModelOutputError
from app.simulation.simulator import SimulationInputError, accepted, build_result

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/analyses/{analysis_id}", tags=["stage4"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db(fn):
    """Run a Supabase call; turn any database/network failure into a clean 503."""
    try:
        return fn()
    except HTTPException:
        raise
    except Exception as exc:  # supabase/postgrest/httpx raise many types
        log.exception("Supabase call failed")
        raise HTTPException(503, f"Database unavailable: {type(exc).__name__}") from exc


def _load(analysis_id: uuid.UUID) -> dict:
    res = _db(lambda: get_client().table("analyses").select("*").eq("id", str(analysis_id)).execute())
    if not res.data or res.data[0].get("process") is None:
        raise HTTPException(404, "Analysis not found")
    return res.data[0]


def _save(analysis_id: uuid.UUID, fields: dict) -> dict:
    res = _db(lambda: get_client().table("analyses").update({**fields, "updated_at": _now()}).eq("id", str(analysis_id)).execute())
    if not res.data:
        raise HTTPException(500, "Could not save changes")
    return res.data[0]


def _filename(row: dict) -> str:
    res = _db(lambda: get_client().table("documents").select("filename").eq("id", row["document_id"]).execute())
    return res.data[0]["filename"] if res.data else "unknown document"


def _stage3(row: dict) -> tuple[Process, BottleneckReport, list]:
    """Process, bottlenecks and ALL recommendations; 409 if Stage 3 has not produced recommendations."""
    if row.get("bottlenecks") is None or row.get("opportunities") is None:
        raise HTTPException(409, "Run Stage 3 (bottlenecks and recommendations) first")
    process = Process.model_validate(row["process"])
    bottlenecks = BottleneckReport.model_validate(row["bottlenecks"])
    opps = OpportunityReport.model_validate(row["opportunities"]).opportunities
    return process, bottlenecks, opps


def _fingerprint(opps) -> str:
    """Hash of the accepted recommendations, so results can be flagged stale after a review/edit/re-run."""
    acc = sorted((o.model_dump(mode="json") for o in accepted(opps)), key=lambda o: o["id"])
    return hashlib.sha256(json.dumps(acc, sort_keys=True).encode()).hexdigest()[:16]


def _saved(model, data):
    """A saved result from an older schema version can no longer be read: treat it as not generated yet (the user regenerates)."""
    if not data:
        return None
    try:
        return model.model_validate(data)
    except ValidationError:
        return None


def _out(row: dict, opps=None) -> Stage4Out:
    sim = _saved(SimulationResult, row.get("simulation"))
    fut = _saved(FutureState, row.get("future_state"))
    summ = _saved(AssessmentSummary, row.get("summary"))
    stale = False
    if opps is None and row.get("opportunities"):
        opps = OpportunityReport.model_validate(row["opportunities"]).opportunities
    if opps is not None:
        fp = _fingerprint(opps)
        stale = any(r is not None and r.opportunities_fingerprint != fp for r in (sim, fut))
    return Stage4Out(analysis_id=row["id"], simulation=sim, future_state=fut, summary=summ, stale=stale, updated_at=row.get("updated_at"))


def _summary(row: dict, process, bottlenecks, opps, sim, fut) -> dict:
    s = build_assessment(
        _filename(row), process, bottlenecks, OpportunityReport(opportunities=opps), sim, fut
    )
    return s.model_dump(mode="json")


@router.post("/simulation", response_model=Stage4Out, status_code=201)
def run_simulation(analysis_id: uuid.UUID, inputs: SimulationInputs | None = None):
    """AI-driven simulation of the accepted recommendations. The body is optional (volume, time/effort per case, labour cost).

    The AI gives qualitative impact, reasoning, assumptions and confidence. Python validates it and does all arithmetic.
    Saves the result and refreshes the assessment summary.
    """
    row = _load(analysis_id)
    process, bottlenecks, opps = _stage3(row)
    acc = accepted(opps)
    if not acc:
        raise HTTPException(422, "No accepted recommendations. Accept at least one recommendation first.")
    doc = _db(lambda: get_client().table("documents").select("extracted_text").eq("id", row["document_id"]).execute())
    text = doc.data[0]["extracted_text"] if doc.data else ""

    try:
        estimate = estimate_impact(
            process, bottlenecks, acc, text, get_llm_client(rate_limit_retries=2), get_settings().analysis_max_chars
        )
        result = build_result(process, acc, estimate, inputs)
    except LLMUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc
    except InvalidModelOutputError as exc:
        raise HTTPException(502, str(exc)) from exc
    except SimulationInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    result.opportunities_fingerprint = _fingerprint(opps)
    result.created_at = datetime.now(timezone.utc)

    fut = _saved(FutureState, row.get("future_state"))
    saved = _save(
        analysis_id,
        {"simulation": result.model_dump(mode="json"), "summary": _summary(row, process, bottlenecks, opps, result, fut)},
    )
    return _out(saved, opps)


@router.post("/future-state", response_model=Stage4Out, status_code=201)
def run_future_state(analysis_id: uuid.UUID):
    """Build the future-state process from accepted recommendations.

    Only accepted redesign recommendations use the AI (to propose remove/combine edits, which Python then validates).
    If the AI is unavailable or invalid, the process is still built with those steps marked Redesigned, plus a warning.
    """
    row = _load(analysis_id)
    process, bottlenecks, opps = _stage3(row)
    acc = accepted(opps)
    if not acc:
        raise HTTPException(422, "No accepted recommendations. Accept at least one recommendation first.")

    plan, ai_warning = StructuralPlan(), None
    if any(o.type == "redesign" for o in acc):
        try:
            plan = plan_structure(process, acc, get_llm_client(rate_limit_retries=2))
        except LLMUnavailableError as exc:
            ai_warning = f"AI unavailable, so no steps were removed or combined: {exc}"
        except InvalidModelOutputError as exc:
            ai_warning = f"AI returned an invalid structural plan, so no steps were removed or combined: {exc}"
    try:
        fut = build_future_state(process, acc, plan)
    except FutureStateError as exc:
        raise HTTPException(422, str(exc)) from exc
    if ai_warning:
        fut.warnings.append(ai_warning)
    fut.opportunities_fingerprint = _fingerprint(opps)
    fut.created_at = datetime.now(timezone.utc)

    sim = _saved(SimulationResult, row.get("simulation"))
    saved = _save(
        analysis_id,
        {"future_state": fut.model_dump(mode="json"), "summary": _summary(row, process, bottlenecks, opps, sim, fut)},
    )
    return _out(saved, opps)


@router.get("/stage4", response_model=Stage4Out)
def get_stage4(analysis_id: uuid.UUID):
    row = _load(analysis_id)
    if not row.get("simulation") and not row.get("future_state"):
        raise HTTPException(404, "Stage 4 has not been run for this analysis")
    return _out(row)


@router.get("/stage4/export")
def export_stage4(analysis_id: uuid.UUID, format: str = Query("md", pattern="^(md|json|docx)$")):
    """Download the assessment summary as Markdown, JSON or Word (.docx)."""
    row = _load(analysis_id)
    if not row.get("summary"):
        raise HTTPException(404, "No assessment summary yet. Run the simulation or generate the future state first.")
    summary = AssessmentSummary.model_validate(row["summary"])
    if format == "json":
        body, media = json.dumps(_out(row).model_dump(mode="json"), indent=2), "application/json"
    elif format == "docx":
        body, media = render_docx(summary), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        body, media = render_markdown(summary), "text/markdown; charset=utf-8"
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="assessment.{format}"'})
