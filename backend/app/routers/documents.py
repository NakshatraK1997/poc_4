import re
import uuid

from fastapi import APIRouter, File, HTTPException, UploadFile

from app.config import get_settings
from app.db import get_client
from app.models.schemas import DocumentDetail, DocumentSummary
from app.services.extraction import ExtractionError, extract_text

router = APIRouter(prefix="/api/documents", tags=["documents"])

SUMMARY_COLS = "id,filename,mime_type,size_bytes,status,created_at"


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120]


@router.post("", response_model=DocumentDetail, status_code=201)
async def upload_document(file: UploadFile = File(...)):
    settings = get_settings()
    filename = file.filename or "upload"
    data = await file.read()
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, f"File exceeds {settings.max_upload_mb} MB limit")
    try:
        text = extract_text(filename, data)
    except ExtractionError as exc:
        raise HTTPException(422, str(exc)) from exc

    client = get_client()
    doc_id = uuid.uuid4()
    path = f"{doc_id}/{_safe_name(filename)}"
    mime = file.content_type or "application/octet-stream"
    client.storage.from_(settings.supabase_bucket).upload(path, data, {"content-type": mime})
    row = {
        "id": str(doc_id),
        "filename": filename,
        "storage_path": path,
        "mime_type": mime,
        "size_bytes": len(data),
        "extracted_text": text,
        "status": "extracted",
    }
    res = client.table("documents").insert(row).execute()
    return res.data[0]


@router.get("", response_model=list[DocumentSummary])
def list_documents():
    res = get_client().table("documents").select(SUMMARY_COLS).order("created_at", desc=True).execute()
    return res.data


@router.get("/{doc_id}", response_model=DocumentDetail)
def get_document(doc_id: uuid.UUID):
    res = get_client().table("documents").select("*").eq("id", str(doc_id)).execute()
    if not res.data:
        raise HTTPException(404, "Document not found")
    return res.data[0]
