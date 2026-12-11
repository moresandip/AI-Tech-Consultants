from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.db import get_conn, init_db
from app.models import (
    EscalationCreateRequest,
    EscalationRecord,
    EscalationResolveRequest,
    HealthResponse,
    IngestionRunRequest,
    IngestionRunResponse,
    IngestionStatusResponse,
    QueryRequest,
    QueryResponse,
)
from app.rag import answer_question, create_escalation, resolve_escalation
from ingestion.crawler import run_live_sitemap_ingestion, run_seed_ingestion
from ingestion.daily_sync import run_daily_sync
from retrieval.store import rollback_article_version


async def _daily_sync_loop(settings: Settings) -> None:
    """Optional daily background check for sitemap changes."""
    while True:
        await asyncio.sleep(24 * 3600)
        try:
            await run_daily_sync(vision=settings.enable_vision_ingestion)
        except Exception:
            pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db(settings.db_path)

    # Auto-seed if DB starts completely empty so first-time UX works immediately
    with get_conn(settings.db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM articles WHERE is_active = 1").fetchone()[0]
    if count == 0 and settings.seed_file.exists():
        await run_seed_ingestion(settings)

    sync_task = None
    if settings.daily_sync_enabled:
        sync_task = asyncio.create_task(_daily_sync_loop(settings))

    try:
        yield
    finally:
        if sync_task:
            sync_task.cancel()


app = FastAPI(
    title="AI Tech Consultant — Task 1: Knowledge Brain API",
    version="0.1.0",
    description="Shared RAG knowledge service for Brilliant Directories documentation, screenshot vision context, and human escalations.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_settings = get_settings()
_settings.images_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static/images", StaticFiles(directory=str(_settings.images_dir)), name="images")


def verify_api_key(
    x_api_key: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = settings.knowledge_brain_api_key
    if expected and x_api_key and x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key header")


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or f"req-{uuid.uuid4().hex[:8]}"
    request.state.request_id = req_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = req_id
    return response


@app.get("/health", response_model=HealthResponse)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    with get_conn(settings.db_path) as conn:
        articles_cnt = conn.execute("SELECT COUNT(*) FROM articles WHERE is_active = 1").fetchone()[0]
        chunks_cnt = conn.execute("SELECT COUNT(*) FROM chunks WHERE is_active = 1").fetchone()[0]
        esc_cnt = conn.execute("SELECT COUNT(*) FROM escalations WHERE status = 'open'").fetchone()[0]

    api_ok = bool(
        settings.anthropic_api_key and settings.anthropic_api_key != "your-anthropic-api-key-here"
    )
    return HealthResponse(
        status="ok",
        active_articles=articles_cnt,
        active_chunks=chunks_cnt,
        open_escalations=esc_cnt,
        anthropic_configured=api_ok,
    )


@app.post("/query", response_model=QueryResponse, dependencies=[Depends(verify_api_key)])
async def query_knowledge(
    body: QueryRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> QueryResponse:
    try:
        return await answer_question(settings, body, request.state.request_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Knowledge query failed: {exc}") from exc


@app.post("/ingestion/run", response_model=IngestionRunResponse, dependencies=[Depends(verify_api_key)])
async def trigger_ingestion(
    body: IngestionRunRequest,
    background_tasks: BackgroundTasks,
    settings: Settings = Depends(get_settings),
) -> IngestionRunResponse:
    job_id = f"job-{uuid.uuid4().hex[:8]}"
    if body.source == "seed":
        background_tasks.add_task(
            run_seed_ingestion,
            settings,
            job_id=job_id,
            force_reprocess=body.force_reprocess,
        )
    else:
        background_tasks.add_task(
            run_live_sitemap_ingestion,
            settings,
            job_id=job_id,
            limit=body.limit,
            resume=body.resume,
            vision_enabled=body.vision_enabled,
            force_reprocess=body.force_reprocess,
        )
    return IngestionRunResponse(
        job_id=job_id,
        status="queued",
        mode=body.source,
        message=f"Ingestion job {job_id} started in background ({body.source}).",
    )


@app.get("/ingestion/status", response_model=IngestionStatusResponse)
def ingestion_status(settings: Settings = Depends(get_settings)) -> IngestionStatusResponse:
    with get_conn(settings.db_path) as conn:
        job_row = conn.execute(
            "SELECT * FROM ingestion_jobs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        manifest_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM ingestion_manifest GROUP BY status"
        ).fetchall()
        active_articles = conn.execute("SELECT COUNT(*) FROM articles WHERE is_active = 1").fetchone()[0]
        active_chunks = conn.execute("SELECT COUNT(*) FROM chunks WHERE is_active = 1").fetchone()[0]
        processed_images = conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]

    return IngestionStatusResponse(
        latest_job=dict(job_row) if job_row else None,
        manifest_counts={r["status"]: r["cnt"] for r in manifest_rows},
        active_articles=active_articles,
        active_chunks=active_chunks,
        processed_images=processed_images,
    )


@app.get("/articles")
def list_articles(limit: int = 50, settings: Settings = Depends(get_settings)) -> list[dict]:
    with get_conn(settings.db_path) as conn:
        rows = conn.execute(
            """
            SELECT article_id, url, title, lastmod, ingested_at, version, is_active
            FROM articles
            ORDER BY ingested_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


@app.post("/articles/{article_id}/rollback", dependencies=[Depends(verify_api_key)])
def rollback_article(article_id: str, settings: Settings = Depends(get_settings)) -> dict:
    ok = rollback_article_version(settings.db_path, article_id)
    if not ok:
        raise HTTPException(status_code=404, detail="No archived revision available for article")
    return {"status": "rolled_back", "article_id": article_id}


@app.get("/escalations", response_model=list[EscalationRecord])
def list_escalations(status: str | None = None, settings: Settings = Depends(get_settings)) -> list[EscalationRecord]:
    with get_conn(settings.db_path) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM escalations WHERE status = ? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM escalations ORDER BY created_at DESC").fetchall()
    return [
        EscalationRecord(
            escalation_id=r["escalation_id"],
            question=r["question"],
            context=r["context"],
            reason=r["reason"],
            status=r["status"],
            created_at=r["created_at"],
            resolved_at=r["resolved_at"],
            expert_name=r["expert_name"],
            expert_answer=r["expert_answer"],
            supporting_url=r["supporting_url"],
            expires_at=r["expires_at"],
            knowledge_record_id=r["knowledge_record_id"],
        )
        for r in rows
    ]


@app.post("/escalations", response_model=EscalationRecord, dependencies=[Depends(verify_api_key)])
def create_escalation_endpoint(
    body: EscalationCreateRequest,
    settings: Settings = Depends(get_settings),
) -> EscalationRecord:
    return create_escalation(settings.db_path, body)


@app.post("/escalations/{escalation_id}/resolve", response_model=EscalationRecord, dependencies=[Depends(verify_api_key)])
def resolve_escalation_endpoint(
    escalation_id: str,
    body: EscalationResolveRequest,
    settings: Settings = Depends(get_settings),
) -> EscalationRecord:
    rec = resolve_escalation(settings, escalation_id, body)
    if not rec:
        raise HTTPException(status_code=404, detail="Escalation not found")
    return rec


@app.get("/audit")
def recent_audit_logs(limit: int = 30, settings: Settings = Depends(get_settings)) -> list[dict]:
    with get_conn(settings.db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=get_settings().task1_port, reload=True)
