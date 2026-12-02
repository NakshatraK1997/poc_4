import uuid

from fastapi import APIRouter, HTTPException

from app.agents.process_mapper import ProcessMapperError, map_process
from app.config import get_settings
from app.db import get_client
from app.models.schemas import AnalysisOut
from app.services.llm import LLMUnavailableError, get_llm_client

router = APIRouter(prefix="/api", tags=["analyses"])


@router.post("/documents/{doc_id}/analyze", response_model=AnalysisOut, status_code=201)
def analyze_document(doc_id: uuid.UUID):
    client = get_client()
    res = client.table("documents").select("id,extracted_text").eq("id", str(doc_id)).execute()
    if not res.data:
        raise HTTPException(404, "Document not found")
    text = res.data[0]["extracted_text"]
    if not text.strip():
        raise HTTPException(422, "Document has no extracted text to analyse")

    try:
        process = map_process(text, get_llm_client(), get_settings().analysis_max_chars)
    except LLMUnavailableError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ProcessMapperError as exc:
        raise HTTPException(502, str(exc)) from exc

    row = {"document_id": str(doc_id), "process": process.model_dump(mode="json")}
    saved = client.table("analyses").insert(row).execute().data[0]
    client.table("documents").update({"status": "analyzed"}).eq("id", str(doc_id)).execute()
    return saved


@router.get("/documents/{doc_id}/analysis", response_model=AnalysisOut)
def get_latest_analysis(doc_id: uuid.UUID):
    res = (
        get_client()
        .table("analyses")
        .select("*")
        .eq("document_id", str(doc_id))
        .not_.is_("process", "null")
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )
    if not res.data:
        raise HTTPException(404, "No analysis for this document")
    return res.data[0]


@router.get("/analyses/{analysis_id}", response_model=AnalysisOut)
def get_analysis(analysis_id: uuid.UUID):
    res = get_client().table("analyses").select("*").eq("id", str(analysis_id)).execute()
    if not res.data or res.data[0].get("process") is None:
        raise HTTPException(404, "Analysis not found")
    return res.data[0]
