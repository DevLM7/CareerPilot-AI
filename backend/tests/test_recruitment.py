import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import ai_runtime, core, integrations, recruitment
from app.automation import api, runner, templates
from app.automation import recruitment as agents
from app.automation.models import AutomationRun
from app.automation.timing import next_wall_time
from app.db import Base, get_db
from app.models import Application, WorkspaceDraft

JOB = {"type": "job", "title": "Python Developer Intern", "company": "Fixture Labs", "location": "Pune",
       "url": "https://fixture.example/jobs/1", "description": "Paid internship using Python and SQL."}
LEAD = {"type": "lead", "name": "Test Recruiter", "company": "Fixture Labs", "role": "Technical recruiter",
        "location": "Pune", "contact": "contact@example.test"}
EMAIL = {"type": "email", "sender": "Test Recruiter <contact@example.test>", "subject": "Online assessment",
         "body": "Please complete the assessment by 2027-01-20."}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    for module in (integrations, ai_runtime, api, runner, templates, agents):
        monkeypatch.setattr(module, "SessionLocal", factory)
    server = FastAPI()
    for module in (core, integrations, recruitment, api, ai_runtime):
        server.include_router(module.router)

    def isolated():
        with factory() as db:
            yield db

    server.dependency_overrides[get_db] = isolated
    with TestClient(server) as client:
        yield client, factory
    engine.dispose()


def report(client, rows):
    return client.post("/api/recruitment/reports", json={"name": "Morning report", "format": "json", "content": json.dumps(rows)})


def verified_candidate(client):
    assert client.put("/api/profile", json={"name": "Fixture Candidate", "email": "test@example.test", "verified": True,
                      "skills": ["Python", "SQL"], "locations": ["Pune"], "roles": ["Python Developer"],
                      "preferences": {"availability": "2030-09-16", "internship_duration": "4 months"}}).is_success
    assert client.post("/api/resumes/manual", json={"title": "Master", "verified": True,
                        "text": "Fixture Candidate\nPython Developer\nSkills: Python, SQL\nProjects\nSynthetic portfolio"}).is_success


def test_import_reconciliation_and_untrusted_records(workspace):
    client, _ = workspace
    assert report(client, [LEAD, {"type": "job", "title": "Incomplete"}]).status_code == 422
    assert client.get("/api/recruiters").json() == []
    result = report(client, [JOB, LEAD, {**EMAIL, "application_id": 999, "status": "submitted"}])
    assert result.is_success, result.text
    saved = result.json()
    assert [r["created"] for r in saved["records"]] == [True, True, True]
    assert report(client, [{**EMAIL, "application_id": 999, "status": "submitted"}, JOB, LEAD]).json()["replay"]
    csv_report = client.post("/api/recruitment/reports", json={"name": "Contact list", "format": "csv",
        "content": "type,name,company\nlead,Test Recruiter,Fixture Labs"})
    assert csv_report.json()["records"] == [{"type": "lead", "created": False, "id": 1}]
    assert report(client, [{**JOB, "url": JOB["url"] + "?utm_source=copy", "title": "Overwritten"}]).json()["records"][0]["created"] is False
    assert client.get("/api/jobs/1").json()["title"] == JOB["title"]
    email = client.get("/api/email").json()[0]
    assert (email["category"], email["deadline_text"], email["recruiter_id"], email["application_id"]) == ("assessment", "2027-01-20", 1, None)
    assert client.get("/api/applications").json() == []
    assert client.get("/api/automation/schedules").json() == []


def test_provider_usage_and_report_reconciliation_with_authorized_sources(workspace):
    client, factory = workspace
    assert report(client, [EMAIL, LEAD, JOB]).is_success
    with factory.begin() as db:
        data = integrations.EmailInput(sender=EMAIL["sender"], subject=EMAIL["subject"], body=EMAIL["body"])
        record, created = integrations.ingest_email(db, data, "gmail:fixture", thread_id="fixture-thread", associate=True)
        assert not created and record.id == 1
        stored = core.upsert_jobs(db, [{**JOB, "source": "lever", "external_id": "fixture:123"}], public_feed=True)[0]
        assert stored.id == 1 and stored.source == "lever"
    message = client.get("/api/email").json()[0]
    assert message["thread_id"] == "fixture-thread" and message["recruiter_id"] == 1
    flagged = {**EMAIL, "body": "Share your OTP to schedule your interview."}
    assert report(client, [flagged]).is_success
    assert any(m["category"] == "suspicious" and not m["reply"] and not m["suggested_status"]
               for m in client.get("/api/email").json())
    assert integrations.classify("Interview invitation", "Use https://employer.test@other.test") == "suspicious"
    assert client.post("/api/ai/assist", json={"provider": "local", "task": "review", "text": "Check fit"}).is_success
    row = client.get("/api/ai/usage").json()[0]
    assert row["input_chars"] == 9 and row["requests"] == 1 and row["output_chars"] > 0


def test_draft_review_and_branding(workspace):
    client, factory = workspace
    report(client, [JOB, LEAD])
    assert client.post("/api/recruitment/branding", json={"kind": "projects"}).status_code == 422
    verified_candidate(client)
    brand = client.post("/api/recruitment/branding", json={"kind": "projects"}).json()
    assert brand["body"] == "Synthetic portfolio"
    assert client.post("/api/recruitment/branding", json={"kind": "projects"}).json()["id"] == brand["id"]
    assert client.put("/api/recruitment/leads/1/jobs/1").is_success
    assert client.put("/api/recruitment/leads/1/jobs/1").is_success
    assert len(client.get("/api/recruitment/leads").json()["links"]) == 1
    for kind in ("connection", "inmail", "internship_inquiry", "referral", "introduction", "follow_up"):
        for _ in range(2):
            assert client.post("/api/recruiters/1/draft", json={"kind": kind, "job_id": 1}).is_success
    queue = client.get("/api/recruitment/drafts").json()
    assert len(queue) == 6
    row = queue[0]

    def update(row, action, **fields):
        return client.post(f"/api/recruitment/drafts/{row['id']}", json={"action": action, "revision": row["revision"],
                                                                         "hash": row["hash"], **fields})

    assert update(row, "record_manual").status_code == 409
    approved = update(row, "approve").json()
    edited = update(approved, "save", body="Manually edited note").json()
    assert edited["state"] == "draft" and edited["hash"] != approved["hash"]
    assert update(approved, "record_manual").status_code == 409
    current = update(edited, "approve").json()
    assert update(current, "record_manual").json()["state"] == "recorded"
    assert update(current, "record_manual").status_code == 409
    with factory() as db:
        assert len(db.get(WorkspaceDraft, row["id"]).history) == 4
    interactions = client.get("/api/recruiters").json()[0]["interactions"]
    assert [i["message"] for i in interactions if i["kind"] == "manually_sent"] == ["Manually edited note"]


@pytest.mark.parametrize("mail", ["stored messages", "sync authorized Gmail"])
def test_full_recruitment_graph_and_schedule(workspace, monkeypatch, mail):
    client, factory = workspace
    monkeypatch.setattr(integrations, "google_state", lambda: {})
    verified_candidate(client)
    rows = [JOB, LEAD, EMAIL]
    for i, changes in enumerate([{"deadline": "2001-01-01"}, {"title": "Senior Python Developer Intern"},
                                 {"description": "Pay a registration fee."}], 2):
        rows.append({**JOB, **changes, "url": JOB["url"] + str(i)})
    assert report(client, rows).is_success
    payload = {"template_id": "recruitment_manager", "input": {"role": "Python Developer", "minimum_score": 50,
                                                               "mail": mail, "discovery": "stored opportunities"}}
    first = client.post("/api/automation/runs", json=payload).json()
    assert client.post("/api/automation/runs", json=payload).json()["id"] == first["id"]
    asyncio.run(runner.run_workflow(*runner.claim()))
    with factory() as db:
        run = db.get(AutomationRun, first["id"])
        assert run.status == "succeeded", run.error
        assert len(run.result) == 12
        assert run.result["discover"]["job_ids"] == [1]
        assert len(run.result["resume"]["tailored_resumes"]) == 1
        assert len(run.result["network"]["interaction_ids"]) == 1
        assert run.result["report"]["messages_reviewed"] == 1
        if mail == "sync authorized Gmail":
            assert run.result["inbox"]["sync"] == {"status": "authorization_required"}
        assert db.scalars(select(Application)).one().status in {"awaiting_approval", "requires_information"}
    result_rows = client.get(f"/api/automation/runs/{first['id']}").json()["opportunities"]
    assert [(row["id"], row["title"], row["application_id"]) for row in result_rows] == [(1, JOB["title"], 1)]
    schedule = {**payload, "name": "Local reconciliation", "interval_minutes": 1440, "wall_time": "08:00", "timezone": "Asia/Kolkata"}
    result = client.post("/api/automation/schedules", json=schedule)
    assert result.status_code == 201, result.text
    assert datetime.fromisoformat(result.json()["next_run_at"]).hour == 2
    assert client.post("/api/automation/schedules", json=schedule).status_code == 409
    assert client.patch("/api/automation/schedules/1", json={"enabled": False}).json()["enabled"] is False
    assert next_wall_time(datetime(2027, 3, 14, 1), "08:00", "America/New_York", 1440,
                          datetime(2027, 3, 13, 13)) == datetime(2027, 3, 14, 12)


def test_upgrade_preserves_legacy_crm_and_checks_drift(tmp_path):
    root = Path(__file__).resolve().parents[2]
    database = tmp_path / "migration.db"
    env = {**os.environ, "CAREERPILOT_DATABASE_URL": f"sqlite:///{database.as_posix()}",
           "CAREERPILOT_DATA_DIR": str(tmp_path), "PYTHONPATH": str(root / "backend")}

    def migrate(*args):
        subprocess.run([sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", *args],
                       cwd=root, env=env, capture_output=True, text=True, check=True)

    migrate("upgrade", "0002")
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO recruiters(id,name,company,role,contact,source,notes,created_at,updated_at) "
                   "VALUES(1,'Synthetic','Fixture','','','','',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)")
        db.execute("INSERT INTO recruiter_interactions(recruiter_id,kind,message,content_hash,created_at) "
                   "VALUES (1,'connection','Old draft','abc',CURRENT_TIMESTAMP)")
    migrate("upgrade", "head")
    migrate("check")
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT recruiter_id,body,state FROM workspace_drafts").fetchall() == [(1, "Old draft", "draft")]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    migrate("downgrade", "0002")
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT message FROM recruiter_interactions").fetchone() == ("Old draft",)
