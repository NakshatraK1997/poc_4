import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.agents.bottleneck_analyst import analyze_bottlenecks
from app.agents.opportunity_finder import find_opportunities
from app.config import get_settings
from app.db import get_client
from app.models.schemas import OpportunityPatch, OpportunityReport, Process, Stage3Out
from app.services.llm import LLMUnavailableError, get_llm_client
from app.services.structured import InvalidModelOutputError

router = APIRouter(prefix="/api/analyses/{analysis_id}", tags=["stage3"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load(analysis_id: uuid.UUID) -> dict:
    res = get_client().table("analyses").select("*").eq("id", str(analysis_id)).execute()
    if not res.data or res.data[0].get("process") is None:
        raise HTTPException(404, "Analysis not found")
    return res.data[0]


def _save(analysis_id: uuid.UUID, fields: dict) -> dict:
    res = get_client().table("analyses").update({**fields, "updated_at": _now()}).eq("id", str(analysis_id)).execute()
    if not res.data:
        raise HTTPException(500, "Could not save changes")
    return res.data[0]


def _out(row: dict) -> Stage3Out:
    return Stage3Out(
        analysis_id=row["id"],
        bottlenecks=row.get("bottlenecks"),
        opportunities=row.get("opportunities"),
        updated_at=row.get("updated_at"),
    )


@router.post("/stage3", response_model=Stage3Out, status_code=201)
def run_stage3(analysis_id: uuid.UUID):
    """Run the Bottleneck Analyst, then the Opportunity Finder.

    Findings are saved before the second agent runs so they survive if it fails.
    Re-running replaces earlier findings and recommendations, including user reviews.
    """
    row = _load(analysis_id)
    process = Process.model_validate(row["process"])
    doc = get_client().table("documents").select("extracted_text").eq("id", row["document_id"]).execute()
    text = doc.data[0]["extracted_text"] if doc.data else ""
    # Two sequential calls can exceed free-tier tokens-per-minute limits, so allow one bounded wait per call.
    llm = get_llm_client(rate_limit_retries=2)

    try:
        findings = analyze_bottlenecks(process, text, llm, get_settings().analysis_max_chars)
        row = _save(analysis_id, {"bottlenecks": findings.model_dump(mode="json"), "opportunities": None})
        opps = find_opportunities(process, findings, llm)
        row = _save(analysis_id, {"opportunities": opps.model_dump(mode="json")})
    except LLMUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc
    except InvalidModelOutputError as exc:
        raise HTTPException(502, str(exc)) from exc
    return _out(row)


@router.get("/stage3", response_model=Stage3Out)
def get_stage3(analysis_id: uuid.UUID):
    row = _load(analysis_id)
    if row.get("bottlenecks") is None:
        raise HTTPException(404, "Stage 3 analysis has not been run for this analysis")
    return _out(row)


@router.patch("/opportunities/{opportunity_id}", response_model=Stage3Out)
def review_opportunity(analysis_id: uuid.UUID, opportunity_id: str, patch: OpportunityPatch):
    """Accept, reject or edit one recommendation."""
    row = _load(analysis_id)
    if row.get("opportunities") is None:
        raise HTTPException(404, "No recommendations for this analysis")
    report = OpportunityReport.model_validate(row["opportunities"])
    target = next((o for o in report.opportunities if o.id == opportunity_id), None)
    if target is None:
        raise HTTPException(404, "Recommendation not found")

    changes = patch.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        raise HTTPException(422, "No changes provided")
    if any(k != "status" for k in changes):
        target.edited = True
    for k, v in changes.items():
        setattr(target, k, v)

    return _out(_save(analysis_id, {"opportunities": report.model_dump(mode="json")}))
