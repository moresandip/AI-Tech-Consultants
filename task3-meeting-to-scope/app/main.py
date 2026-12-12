from __future__ import annotations

import json
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from agents.estimation_agent import estimate_deliverables
from agents.feasibility_agent import check_feasibility
from agents.proposal_agent import build_proposal
from agents.scope_agent import build_scope_of_work
from agents.transcript_analyst import analyze_transcript
from app.config import Settings, get_settings
from app.db import get_conn, init_db, utc_now
from app.knowledge_client import KnowledgeBrainClient
from app.models import EstimationSummary, TranscriptAnalysis
from scope_diff.comparator import compare_against_baseline


class CreateProjectRequest(BaseModel):
    project_code: str = Field(..., min_length=2, max_length=40)
    client_name: str = Field(..., min_length=2, max_length=120)
    title: str = Field(..., min_length=3, max_length=200)
    meeting_label: str = "Meeting 1"
    meeting_date: str = "2026-12-06"
    transcript_text: str = Field(..., min_length=20)


class AnalyzeRequest(BaseModel):
    transcript_id: str | None = None
    transcript_text: str | None = None
    meeting_label: str = "Follow-Up Meeting"
    meeting_date: str = "2026-12-06"
    hourly_rate: float | None = None
    currency: str | None = None
    tax_rate: float | None = None
    model: str | None = None


class ApproveRequest(BaseModel):
    reviewer_name: str = Field(..., min_length=2, max_length=120)
    notes: str | None = None


class SendProposalRequest(BaseModel):
    recipient_email: str = Field(..., min_length=3, max_length=200)


def _seed_sample_projects(settings: Settings) -> None:
    with get_conn(settings.db_path) as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        if cnt > 0:
            return

        now = utc_now()
        t_a = settings.transcripts_dir / "meeting_a_website.txt"
        t_b = settings.transcripts_dir / "meeting_b_ecommerce.txt"
        if t_a.exists():
            conn.execute(
                """
                INSERT INTO projects (project_id, project_code, client_name, title, latest_version, created_at, updated_at)
                VALUES ('prj-artfair', 'PRJ-ARTFAIR', 'ArtFairList (Miriam Gold)', 'Website Search & Mobile UX Improvements', 0, ?, ?)
                """,
                (now, now),
            )
            conn.execute(
                """
                INSERT INTO transcripts (transcript_id, project_id, meeting_label, meeting_date, raw_text, is_followup, created_at)
                VALUES ('tr-meeting-a', 'prj-artfair', 'Meeting A — Website Improvements', '2026-12-02', ?, 0, ?)
                """,
                (t_a.read_text(encoding="utf-8"), now),
            )

        if t_b.exists():
            conn.execute(
                """
                INSERT INTO projects (project_id, project_code, client_name, title, latest_version, created_at, updated_at)
                VALUES ('prj-equiprental', 'PRJ-EQUIPRENTAL', 'EquipRentalPro (Greg Wallace)', 'E-Commerce Checkout & Order Notifications', 0, ?, ?)
                """,
                (now, now),
            )
            conn.execute(
                """
                INSERT INTO transcripts (transcript_id, project_id, meeting_label, meeting_date, raw_text, is_followup, created_at)
                VALUES ('tr-meeting-b', 'prj-equiprental', 'Meeting B — E-Commerce Workflow', '2026-12-03', ?, 0, ?)
                """,
                (t_b.read_text(encoding="utf-8"), now),
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    init_db(settings.db_path)
    _seed_sample_projects(settings)
    yield


app = FastAPI(
    title="AI Tech Consultant — Task 3: Meeting to Scope API",
    version="0.1.0",
    description="Multi-agent pipeline converting meeting transcripts into feasibility checks, SOWs, estimates, proposals, baseline diffs, and human approvals.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or f"scope-{uuid.uuid4().hex[:8]}"
    request.state.request_id = req_id
    resp = await call_next(request)
    resp.headers["X-Request-ID"] = req_id
    return resp


@app.get("/health")
async def health(settings: Settings = Depends(get_settings)) -> dict:
    kb = KnowledgeBrainClient(settings.knowledge_brain_url, settings.knowledge_brain_api_key, timeout=settings.knowledge_brain_timeout)
    kb_ok = await kb.health()
    with get_conn(settings.db_path) as conn:
        proj_cnt = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    return {
        "status": "ok",
        "service": "task3-meeting-to-scope",
        "knowledge_brain_reachable": kb_ok,
        "project_count": proj_cnt,
        "anthropic_configured": bool(
            settings.anthropic_api_key and settings.anthropic_api_key != "your-anthropic-api-key-here"
        ),
    }


@app.get("/sample-transcripts")
def list_sample_transcripts(settings: Settings = Depends(get_settings)) -> list[dict]:
    items = []
    if settings.transcripts_dir.exists():
        for p in sorted(settings.transcripts_dir.glob("*.txt")):
            items.append({"filename": p.name, "content": p.read_text(encoding="utf-8")})
    return items


@app.get("/projects")
def list_projects(settings: Settings = Depends(get_settings)) -> list[dict]:
    with get_conn(settings.db_path) as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
    return [dict(r) for r in rows]


@app.post("/projects")
def create_project(body: CreateProjectRequest, settings: Settings = Depends(get_settings)) -> dict:
    project_id = f"prj-{uuid.uuid4().hex[:8]}"
    transcript_id = f"tr-{uuid.uuid4().hex[:8]}"
    now = utc_now()
    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO projects (project_id, project_code, client_name, title, latest_version, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, ?, ?)
            """,
            (project_id, body.project_code, body.client_name, body.title, now, now),
        )
        conn.execute(
            """
            INSERT INTO transcripts (transcript_id, project_id, meeting_label, meeting_date, raw_text, is_followup, created_at)
            VALUES (?, ?, ?, ?, ?, 0, ?)
            """,
            (transcript_id, project_id, body.meeting_label, body.meeting_date, body.transcript_text, now),
        )
    return {"project_id": project_id, "transcript_id": transcript_id}


@app.get("/projects/{project_id}")
def get_project_detail(project_id: str, settings: Settings = Depends(get_settings)) -> dict:
    with get_conn(settings.db_path) as conn:
        proj = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        transcripts = conn.execute(
            "SELECT * FROM transcripts WHERE project_id = ? ORDER BY created_at ASC", (project_id,)
        ).fetchall()
        revisions = conn.execute(
            "SELECT * FROM scope_revisions WHERE project_id = ? ORDER BY version DESC", (project_id,)
        ).fetchall()

    parsed_revs = []
    for r in revisions:
        parsed_revs.append(
            {
                "revision_id": r["revision_id"],
                "version": r["version"],
                "transcript_id": r["transcript_id"],
                "status": r["status"],
                "approved_by": r["approved_by"],
                "approved_at": r["approved_at"],
                "approval_notes": r["approval_notes"],
                "sent_at": r["sent_at"],
                "sent_to": r["sent_to"],
                "model_used": r["model_used"],
                "latency_ms": r["latency_ms"],
                "cost_usd": r["cost_usd"],
                "created_at": r["created_at"],
                "analysis": json.loads(r["analysis_json"]),
                "feasibility": json.loads(r["feasibility_json"]),
                "sow": json.loads(r["sow_json"]),
                "estimate": json.loads(r["estimate_json"]),
                "proposal": json.loads(r["proposal_json"]),
                "diff": json.loads(r["diff_json"]) if r["diff_json"] else None,
            }
        )

    return {
        "project": dict(proj),
        "transcripts": [dict(t) for t in transcripts],
        "revisions": parsed_revs,
    }


async def _run_pipeline(
    *,
    project_id: str,
    transcript_id: str,
    raw_text: str,
    is_followup: bool,
    body: AnalyzeRequest,
    request_id: str,
    settings: Settings,
) -> dict:
    t0 = time.perf_counter()
    with get_conn(settings.db_path) as conn:
        proj = conn.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")

        baseline_row = None
        if is_followup:
            if proj["approved_version"] is not None:
                baseline_row = conn.execute(
                    "SELECT * FROM scope_revisions WHERE project_id = ? AND version = ?",
                    (project_id, proj["approved_version"]),
                ).fetchone()
            else:
                raise HTTPException(
                    status_code=409,
                    detail="Approve a baseline scope revision before processing a follow-up meeting.",
                )

    analysis, model_used, cost_usd = await analyze_transcript(
        raw_text, settings, model=body.model
    )

    kb_client = KnowledgeBrainClient(settings.knowledge_brain_url, settings.knowledge_brain_api_key, timeout=settings.knowledge_brain_timeout)
    feasibility = await check_feasibility(analysis.requirements, kb_client, request_id=request_id)
    sow = build_scope_of_work(analysis, feasibility)
    estimate = estimate_deliverables(
        analysis.requirements,
        feasibility,
        sow,
        settings,
        hourly_rate=body.hourly_rate,
        currency=body.currency,
        tax_rate=body.tax_rate,
    )

    next_version = int(proj["latest_version"]) + 1
    diff_report = None
    if baseline_row is not None:
        base_analysis = TranscriptAnalysis.model_validate_json(baseline_row["analysis_json"])
        base_estimate = EstimationSummary.model_validate_json(baseline_row["estimate_json"])
        diff_report = compare_against_baseline(
            baseline_version=int(baseline_row["version"]),
            revised_version=next_version,
            baseline_analysis=base_analysis,
            baseline_estimate=base_estimate,
            revised_analysis=analysis,
            revised_estimate=estimate,
        )

    proposal = build_proposal(
        project_code=proj["project_code"],
        client_name=proj["client_name"],
        analysis=analysis,
        feasibility=feasibility,
        sow=sow,
        estimate=estimate,
        diff_report=diff_report,
    )

    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    revision_id = f"rev-{uuid.uuid4().hex[:8]}"
    now = utc_now()

    with get_conn(settings.db_path) as conn:
        conn.execute(
            """
            INSERT INTO scope_revisions
            (revision_id, project_id, version, transcript_id, analysis_json, feasibility_json,
             sow_json, estimate_json, proposal_json, diff_json, status, model_used, latency_ms, cost_usd, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_approval', ?, ?, ?, ?)
            """,
            (
                revision_id,
                project_id,
                next_version,
                transcript_id,
                analysis.model_dump_json(),
                json.dumps([f.model_dump() for f in feasibility]),
                sow.model_dump_json(),
                estimate.model_dump_json(),
                proposal.model_dump_json(),
                diff_report.model_dump_json() if diff_report else None,
                model_used,
                latency_ms,
                cost_usd,
                now,
            ),
        )
        conn.execute(
            "UPDATE projects SET latest_version = ?, updated_at = ? WHERE project_id = ?",
            (next_version, now, project_id),
        )

    return {
        "revision_id": revision_id,
        "version": next_version,
        "status": "pending_approval",
        "model_used": model_used,
        "latency_ms": latency_ms,
        "cost_usd": cost_usd,
        "analysis": analysis.model_dump(),
        "feasibility": [f.model_dump() for f in feasibility],
        "sow": sow.model_dump(),
        "estimate": estimate.model_dump(),
        "proposal": proposal.model_dump(),
        "diff": diff_report.model_dump() if diff_report else None,
    }


@app.post("/projects/{project_id}/analyze")
async def analyze_initial(
    project_id: str,
    body: AnalyzeRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict:
    with get_conn(settings.db_path) as conn:
        if body.transcript_id:
            tr = conn.execute(
                "SELECT * FROM transcripts WHERE transcript_id = ? AND project_id = ?",
                (body.transcript_id, project_id),
            ).fetchone()
        else:
            tr = conn.execute(
                "SELECT * FROM transcripts WHERE project_id = ? ORDER BY created_at ASC LIMIT 1",
                (project_id,),
            ).fetchone()
        if not tr and not body.transcript_text:
            raise HTTPException(status_code=404, detail="Transcript not found")

        if body.transcript_text:
            tr_id = f"tr-{uuid.uuid4().hex[:8]}"
            conn.execute(
                """
                INSERT INTO transcripts (transcript_id, project_id, meeting_label, meeting_date, raw_text, is_followup, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (tr_id, project_id, body.meeting_label, body.meeting_date, body.transcript_text, utc_now()),
            )
            raw_text = body.transcript_text
        else:
            tr_id = tr["transcript_id"]
            raw_text = tr["raw_text"]

    return await _run_pipeline(
        project_id=project_id,
        transcript_id=tr_id,
        raw_text=raw_text,
        is_followup=False,
        body=body,
        request_id=request.state.request_id,
        settings=settings,
    )


@app.post("/projects/{project_id}/follow-up")
async def process_followup(
    project_id: str,
    body: AnalyzeRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> dict:
    raw_text = body.transcript_text
    if not raw_text:
        # Allow quick demo using bundled meeting_c_followup.txt when omitted for prj-artfair
        cand = settings.transcripts_dir / "meeting_c_followup.txt"
        if project_id == "prj-artfair" and cand.exists():
            raw_text = cand.read_text(encoding="utf-8")
        else:
            raise HTTPException(status_code=400, detail="transcript_text is required for follow-up meeting")

    tr_id = f"tr-{uuid.uuid4().hex[:8]}"
    with get_conn(settings.db_path) as conn:
        proj = conn.execute("SELECT project_id FROM projects WHERE project_id = ?", (project_id,)).fetchone()
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        conn.execute(
            """
            INSERT INTO transcripts (transcript_id, project_id, meeting_label, meeting_date, raw_text, is_followup, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (tr_id, project_id, body.meeting_label, body.meeting_date, raw_text, utc_now()),
        )

    return await _run_pipeline(
        project_id=project_id,
        transcript_id=tr_id,
        raw_text=raw_text,
        is_followup=True,
        body=body,
        request_id=request.state.request_id,
        settings=settings,
    )


@app.post("/projects/{project_id}/revisions/{version}/approve")
def approve_revision(
    project_id: str,
    version: int,
    body: ApproveRequest,
    settings: Settings = Depends(get_settings),
) -> dict:
    now = utc_now()
    with get_conn(settings.db_path) as conn:
        rev = conn.execute(
            "SELECT * FROM scope_revisions WHERE project_id = ? AND version = ?",
            (project_id, version),
        ).fetchone()
        if not rev:
            raise HTTPException(status_code=404, detail="Scope revision not found")

        conn.execute(
            """
            UPDATE scope_revisions
            SET status = 'approved', approved_by = ?, approved_at = ?, approval_notes = ?
            WHERE revision_id = ?
            """,
            (body.reviewer_name, now, body.notes, rev["revision_id"]),
        )
        conn.execute(
            "UPDATE projects SET approved_version = ?, updated_at = ? WHERE project_id = ?",
            (version, now, project_id),
        )
    return {
        "project_id": project_id,
        "approved_version": version,
        "approved_by": body.reviewer_name,
        "approved_at": now,
        "status": "approved",
    }


@app.post("/projects/{project_id}/revisions/{version}/send")
def send_revision(
    project_id: str,
    version: int,
    body: SendProposalRequest,
    settings: Settings = Depends(get_settings),
) -> dict:
    """Enforce mandatory human approval before any proposal can be sent to a client."""
    now = utc_now()
    with get_conn(settings.db_path) as conn:
        rev = conn.execute(
            "SELECT * FROM scope_revisions WHERE project_id = ? AND version = ?",
            (project_id, version),
        ).fetchone()
        if not rev:
            raise HTTPException(status_code=404, detail="Scope revision not found")
        if rev["status"] != "approved":
            raise HTTPException(
                status_code=409,
                detail=f"Cannot send unapproved revision v{version} (status={rev['status']}). Human approval is required first.",
            )
        conn.execute(
            "UPDATE scope_revisions SET status = 'sent', sent_at = ?, sent_to = ? WHERE revision_id = ?",
            (now, body.recipient_email, rev["revision_id"]),
        )
        conn.execute(
            "UPDATE projects SET sent_version = ?, updated_at = ? WHERE project_id = ?",
            (version, now, project_id),
        )
    return {
        "project_id": project_id,
        "sent_version": version,
        "sent_to": body.recipient_email,
        "sent_at": now,
        "mode": "simulated_client_delivery",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=get_settings().task3_port, reload=True)
