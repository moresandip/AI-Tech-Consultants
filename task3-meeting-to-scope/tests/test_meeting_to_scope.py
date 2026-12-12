from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from agents.transcript_analyst import split_transcript_turns
from app.main import app


def test_long_transcript_chunking_preserves_turns():
    sample = Path(__file__).resolve().parents[1] / "transcripts" / "meeting_a_website.txt"
    text = sample.read_text(encoding="utf-8")
    chunks = split_transcript_turns(text, max_chars=900, overlap_turns=2)
    assert len(chunks) >= 2
    assert "[00:00:15]" in chunks[0]


def test_meeting_a_approve_then_followup_c_diff_and_send_gate(tmp_path: Path):
    from app.config import Settings, get_settings
    import app.main as main_mod

    test_settings = Settings(
        anthropic_api_key="",
        db_path=tmp_path / "test_scope.db",
        transcripts_dir=Path(__file__).resolve().parents[1] / "transcripts",
        knowledge_brain_url="http://127.0.0.1:59999",
        knowledge_brain_timeout=0.3,
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    orig_get_settings = main_mod.get_settings
    main_mod.get_settings = lambda: test_settings
    try:
        with TestClient(app) as client:
            r_health = client.get("/health")
            assert r_health.status_code == 200

            # 1. Analyze Meeting A
            r_a = client.post("/projects/prj-artfair/analyze", json={})
            assert r_a.status_code == 200
            rev1 = r_a.json()
            assert rev1["version"] == 1
            assert rev1["status"] == "pending_approval"
            assert len(rev1["analysis"]["requirements"]) >= 3
            assert len(rev1["estimate"]["tasks"]) >= 3

            # 2. Sending unapproved revision v1 MUST be blocked (409)
            r_send_blocked = client.post(
                "/projects/prj-artfair/revisions/1/send",
                json={"recipient_email": "miriam@artfairlist.com"},
            )
            assert r_send_blocked.status_code == 409

            # 3. Follow-up BEFORE approving baseline MUST also be blocked (409)
            r_fu_blocked = client.post("/projects/prj-artfair/follow-up", json={})
            assert r_fu_blocked.status_code == 409

            # 4. Approve Meeting A as baseline v1
            r_app = client.post(
                "/projects/prj-artfair/revisions/1/approve",
                json={"reviewer_name": "Alex Chen", "notes": "Baseline approved with client"},
            )
            assert r_app.status_code == 200

            # 5. Process Meeting C follow-up against approved baseline v1
            r_c = client.post("/projects/prj-artfair/follow-up", json={})
            assert r_c.status_code == 200
            rev2 = r_c.json()
            assert rev2["version"] == 2
            assert rev2["diff"] is not None
            change_types = {c["change_type"] for c in rev2["diff"]["changes"]}
            assert "removed" in change_types  # AI search removed
            assert "out_of_scope" in change_types  # Save Search & Export flagged out of scope
            assert "timeline_change" in change_types  # March 15 -> February 20

            # 6. Sending unapproved v2 is still blocked until human approves v2
            r_send2_blocked = client.post(
                "/projects/prj-artfair/revisions/2/send",
                json={"recipient_email": "miriam@artfairlist.com"},
            )
            assert r_send2_blocked.status_code == 409

            # 7. Approve v2 and send
            assert (
                client.post(
                    "/projects/prj-artfair/revisions/2/approve",
                    json={"reviewer_name": "Alex Chen"},
                ).status_code
                == 200
            )
            r_send_ok = client.post(
                "/projects/prj-artfair/revisions/2/send",
                json={"recipient_email": "miriam@artfairlist.com"},
            )
            assert r_send_ok.status_code == 200
            assert r_send_ok.json()["sent_version"] == 2
    finally:
        app.dependency_overrides.clear()
        main_mod.get_settings = orig_get_settings
