from datetime import timedelta
from pathlib import Path

import pytest
from app.automation import api, browser, runner, templates
from app.automation.models import (
    AutomationLog,
    AutomationRun,
    AutomationSchedule,
    FixtureReceipt,
    utcnow,
)
from app.db import Base
from app.models import Application
from fastapi import HTTPException
from playwright.async_api import async_playwright
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'automation.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    for module in (api, browser, runner, templates):
        monkeypatch.setattr(module, "SessionLocal", factory)
    runner.initialize_control()
    yield factory
    engine.dispose()


def test_saved_schedule_enqueues_once_and_survives_restart(sessions):
    with sessions() as db:
        schedule = api.create_schedule(api.ScheduleInput(
            name="Weekly stats", template_id="weekly_career_analysis", interval_minutes=10080,
        ), db)
        saved = db.get(AutomationSchedule, schedule["id"])
        saved.next_run_at = utcnow() - timedelta(minutes=40)
        db.commit()
    runner.tick_schedules()
    runner.tick_schedules()
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(AutomationRun)) == 1
        assert db.get(AutomationSchedule, schedule["id"]).next_run_at > utcnow()
        queued = db.scalar(select(AutomationRun))
    first = runner.claim()
    assert first is not None and first[0] == queued.id
    with sessions() as db:
        run = db.get(AutomationRun, queued.id)
        run.lease_expires = utcnow() - timedelta(seconds=1)
        db.commit()
    runner.recover()
    second = runner.claim()
    assert second and first != second
    with sessions() as db:
        assert db.get(AutomationRun, queued.id).attempt == 2


def test_active_duplicate_and_emergency_stop(sessions):
    payload = api.RunInput(template_id="weekly_career_analysis")
    with sessions() as db:
        first = api.create_run(payload, db)
        assert api.create_run(payload, db)["id"] == first["id"]
        assert api.set_control(api.ControlInput(action="stop"), db)["emergency_stopped"]
        assert api.run_detail(first["id"], db)["status"] == "cancelled"
        with pytest.raises(HTTPException) as error:
            api.create_run(payload, db)
        assert error.value.status_code == 409
        assert api.set_control(api.ControlInput(action="reset"), db) == {"paused": True, "emergency_stopped": False}
        assert api.create_run(payload, db)["id"] != first["id"]
        assert runner.claim() is None
        api.set_control(api.ControlInput(action="resume"), db)
        assert runner.claim() is not None


@pytest.mark.asyncio
async def test_workflow_graph_persists_parallel_step_results_and_logs(sessions):
    with sessions() as db:
        run = api.create_run(api.RunInput(template_id="weekly_career_analysis"), db)
    claimed = runner.claim()
    assert claimed is not None
    await runner.run_workflow(*claimed)
    with sessions() as db:
        result = api.run_detail(run["id"], db)
        assert result["status"] == "succeeded", result
        assert result["result"]["activity"]["period_days"] == 7
        assert set(result["result"]) == {"activity", "metrics"}
        assert {log["step"] for log in result["logs"]} == {"workflow", "activity", "metrics"}


@pytest.mark.asyncio
async def test_retry_resumes_at_failed_step(sessions, monkeypatch):
    attempts = {"collect": 0, "sync": 0}

    async def collect(_context, _inputs, _results):
        attempts["collect"] += 1
        return {"jobs": [1]}

    async def sync(_context, _inputs, _results):
        attempts["sync"] += 1
        if attempts["sync"] == 1:
            raise HTTPException(503)
        return {"synced": True}

    monkeypatch.setitem(templates.TEMPLATES, "weekly_career_analysis", templates.Template(
        "Retry fixture", "Steps retain verified outcomes", templates.Inputs,
        (templates.Step("collect", "Collect IDs", collect), templates.Step("sync", "Sync results", sync, ("collect",))),
    ))
    with sessions() as db:
        run_id = api.create_run(api.RunInput(template_id="weekly_career_analysis"), db)["id"]
    claimed = runner.claim()
    assert claimed is not None
    await runner.run_workflow(*claimed)
    with sessions() as db:
        run = db.get(AutomationRun, run_id)
        assert run.status == "retry_scheduled"
        assert run.result == {"collect": {"jobs": [1]}}
        run.not_before = utcnow()
        db.commit()
    claimed = runner.claim()
    assert claimed is not None
    await runner.run_workflow(*claimed)
    with sessions() as db:
        assert db.get(AutomationRun, run_id).status == "succeeded"
    assert attempts == {"collect": 1, "sync": 2}


def test_conditional_schedule_fires_after_success_without_duplicates(sessions):
    with sessions() as db:
        api.create_schedule(api.ScheduleInput(
            name="Reports after preparation", template_id="weekly_career_analysis", interval_minutes=5,
            trigger_on="interview_preparation",
        ), db)
        trigger = AutomationRun(template_id="interview_preparation", status="succeeded", inputs={})
        db.add(trigger)
        db.commit()
        with pytest.raises(HTTPException):
            api.create_schedule(api.ScheduleInput(name="Cycle", template_id="interview_preparation", interval_minutes=5,
                                                  trigger_on="weekly_career_analysis"), db)
    runner.tick_schedules()
    runner.tick_schedules()
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(AutomationRun)) == 2


@pytest.mark.asyncio
async def test_fixture_browser_reviews_both_uploads_and_records_idempotent_receipt(sessions):
    from app.core import approve_one, prepare_job
    from app.schemas import ApproveInput

    async with async_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).is_file():
            pytest.skip("Install Chromium with python -m playwright install chromium")

    with sessions() as db:
        fixture = api.setup_fixture(db)
        prepared = prepare_job(fixture["job_id"], db)
        application_id = prepared["id"]
        assert prepared["status"] == "awaiting_approval"
        with pytest.raises(HTTPException) as error:
            browser.approved_snapshot(application_id)
        assert error.value.status_code == 409
        application = db.get(Application, application_id)
        approve_one(db, application, ApproveInput(content_hash=application.content_hash))
        db.commit()
        payload = api.RunInput(template_id="application_execution", input={"application_id": application_id})
        first = api.create_run(payload, db)

    claimed = runner.claim()
    assert claimed is not None
    await runner.run_workflow(*claimed)

    with sessions() as db:
        report = api.run_detail(first["id"], db)
        assert report["status"] == "succeeded", report
        result = report["result"]["browser"]
        assert result["reference"].startswith("LAB-") and result["screenshot"]
        assert api.fixture_screenshot(application_id, db).body.startswith(b"\x89PNG")
        stored = db.get(Application, application_id)
        assert stored.status == "submitted"
        assert stored.reference == result["reference"]
        second = api.create_run(payload, db)

    claimed = runner.claim()
    assert claimed is not None
    await runner.run_workflow(*claimed)
    with sessions() as db:
        assert api.run_detail(second["id"], db)["result"]["browser"]["reference"] == stored.reference
        assert db.scalar(select(func.count()).select_from(FixtureReceipt)) == 1
        assert db.scalar(select(func.count()).select_from(AutomationLog).where(AutomationLog.run_id == first["id"])) >= 5
