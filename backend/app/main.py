from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import analyses, documents, stage3, stage4

app = FastAPI(title="Process Reimagine Engine")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents.router)
app.include_router(analyses.router)
app.include_router(stage3.router)
app.include_router(stage4.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}
