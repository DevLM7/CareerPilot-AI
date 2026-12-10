import asyncio
import base64
import json
import re
from datetime import timedelta
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..core import stable_hash
from .browser import FIXTURE_URL
from .models import (
    AutomationControl,
    AutomationLog,
    AutomationRun,
    AutomationSchedule,
    FixtureReceipt,
    timestamp,
    utcnow,
)
from .runner import TERMINAL, WAITING, enqueue
from .templates import TEMPLATES, validated_inputs
from .timing import next_wall_time

router = APIRouter(prefix="/api/automation", tags=["automation"])
DB = Annotated[Session, Depends(get_db)]


class RunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str = Field(max_length=60)
    input: dict = Field(default_factory=dict, max_length=20)
    retry_limit: int = Field(default=2, ge=0, le=5)


class ScheduleInput(RunInput):
    name: str = Field(min_length=1, max_length=100)
    interval_minutes: int = Field(ge=5, le=525600)
    trigger_on: str | None = Field(default=None, max_length=60)
    wall_time: str | None = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timezone: str = Field(default="Asia/Kolkata", max_length=100)


class ScheduleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class ControlInput(BaseModel):
    action: str = Field(pattern=r"^(pause|resume|stop|reset)$")


class CommandInput(BaseModel):
    command: str = Field(min_length=3, max_length=1000)


def run_data(run: AutomationRun) -> dict:
    return {
        "id": run.id, "template_id": run.template_id, "input": run.inputs, "status": run.status,
        "created_at": timestamp(run.created_at), "started_at": timestamp(run.started_at), "finished_at": timestamp(run.finished_at),
        "not_before": timestamp(run.not_before), "attempt": run.attempt, "error": run.error, "result": run.result,
        "cancel_requested": run.cancel_requested,
    }


def log_data(log: AutomationLog) -> dict:
    return {"id": log.id, "step": log.step, "level": log.level, "message": log.message, "created_at": timestamp(log.created_at)}


def schedule_data(schedule: AutomationSchedule) -> dict:
    return {
        "id": schedule.id, "name": schedule.name, "template_id": schedule.template_id, "input": schedule.inputs,
        "enabled": schedule.enabled, "interval_minutes": schedule.interval_minutes, "next_run_at": timestamp(schedule.next_run_at),
        "trigger_on": schedule.trigger_on, "retry_limit": schedule.retry_limit,
        "wall_time": schedule.wall_time, "timezone": schedule.timezone,
    }


def control_data(control: AutomationControl | None) -> dict[str, bool]:
    return {"paused": bool(control and control.paused), "emergency_stopped": bool(control and control.emergency_stopped)}


@router.get("/templates")
def templates() -> list[dict]:
    return [{
        "id": key, "title": template.title, "description": template.description,
        "fields": template.fields(), "schedulable": template.schedulable,
        "steps": [{"id": step.id, "title": step.title, "depends_on": step.depends_on} for step in template.steps],
    } for key, template in TEMPLATES.items()]


@router.post("/command")
def command(payload: CommandInput) -> dict:
    text = payload.command.lower()
    patterns = (
        (r"\b(?:recruitment manager|recruitment workflow)\b", "recruitment_manager"),
        (r"\b(?:background|autopilot|on my behalf)\b", "resume_application_assistant"),
        (r"\b(?:browser lab|test submission)\b", "application_execution"),
        (r"\b(?:weekly|analytics|report|conversion|performance)\b", "weekly_career_analysis"),
        (r"\b(?:interview|mock interview)\b", "interview_preparation"),
        (r"\b(?:follow[- ]?up|recruiter|outreach)\b", "recruiter_follow_up"),
        (r"\b(?:gmail|email|inbox)\b", "email_synchronization"),
        (r"\b(?:prepare|draft|shortlisted)\b", "application_preparation"),
        (r"\b(?:find|search|discover|sync|jobs|internships)\b", "daily_job_discovery"),
    )
    template_id = next((name for pattern, name in patterns if re.search(pattern, text)), None)
    if not template_id:
        raise HTTPException(422, "Choose a workflow or describe a job search, draft, interview, or report")
    inputs = {}
    if template_id == "daily_job_discovery":
        board = re.search(r"\b(greenhouse|ashby|lever)\s*[:/]\s*([a-z0-9][a-z0-9_-]{0,79})\b", text)
        if board:
            inputs.update(source=board[1], board=board[2])
    if template_id == "application_execution":
        application = re.search(r"\bapplication\s*#?\s*(\d{1,10})\b", text)
        if application:
            inputs["application_id"] = int(application[1])
    needs_input = [field["key"] for field in TEMPLATES[template_id].fields() if field["required"] and field["key"] not in inputs]
    return {"template_id": template_id, "input": inputs, "needs_input": needs_input}


@router.post("/runs", status_code=202)
def create_run(payload: RunInput, db: DB) -> dict:
    inputs = validated_inputs(payload.template_id, payload.input)
    control = db.get(AutomationControl, 1)
    if control and control.emergency_stopped:
        raise HTTPException(409, "Reset the emergency stop before queuing workflows")
    existing_count = db.scalar(select(func.count()).select_from(AutomationRun).where(AutomationRun.status.in_(WAITING)))
    if existing_count >= 100:
        raise HTTPException(429, "The workflow queue is full")
    run = enqueue(db, payload.template_id, inputs, payload.retry_limit)
    db.commit()
    return run_data(run)


@router.get("/runs")
def runs(db: DB, limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0)) -> list[dict]:
    return [run_data(run) for run in db.scalars(select(AutomationRun).order_by(AutomationRun.id.desc()).offset(offset).limit(limit))]


def load_run(db: Session, run_id: int) -> AutomationRun:
    run = db.get(AutomationRun, run_id)
    if not run:
        raise HTTPException(404, "Workflow run not found")
    return run


@router.get("/runs/{run_id}")
def run_detail(run_id: int, db: DB) -> dict:
    run = load_run(db, run_id)
    logs = db.scalars(select(AutomationLog).where(AutomationLog.run_id == run_id).order_by(AutomationLog.id.asc())).all()
    detail = {**run_data(run), "logs": [log_data(log) for log in logs]}
    if run.template_id in {"recruitment_manager", "resume_application_assistant"}:
        from ..models import Application, Job

        result = run.result or {}
        selection = result.get("discover", {})
        ids = selection.get("job_ids", [])
        prepared = result.get("prepare", {}).get("application_ids", [])
        jobs = {j.id: j for j in db.scalars(select(Job).where(Job.id.in_(ids)))}
        apps = {a.job_id: a for a in db.scalars(select(Application).where(Application.id.in_(prepared)))}
        detail["opportunities"] = [{"id": j.id, "title": j.title, "company": j.company, "location": j.location,
                                    "application_id": apps[j.id].id if j.id in apps else None,
                                    "stage": apps[j.id].status if j.id in apps else None}
                                   for job_id in ids if (j := jobs.get(job_id))]
        if run.template_id == "recruitment_manager" and not ids and run.status == "succeeded":
            from ..core import profile_data
            from ..resume_discovery import REGIONS, country_for

            region = country_for(result.get("source", {}).get("location", "") or run.inputs.get("location", ""))
            region = region or country_for(profile_data(db)["location"])
            if region:
                detail["search_country"] = REGIONS[region][0].title()
    return detail


@router.get("/runs/{run_id}/stream")
def stream(run_id: int, request: Request, db: DB) -> StreamingResponse:
    load_run(db, run_id)
    db.close()
    previous = request.headers.get("Last-Event-ID", "")

    async def events():
        last_id = int(previous) if previous.isdecimal() and len(previous) <= 10 else 0
        last_status = None
        for iteration in range(240):
            if await request.is_disconnected():
                return
            with SessionLocal() as session:
                run = load_run(session, run_id)
                status = run.status
                rows = session.scalars(select(AutomationLog).where(
                    AutomationLog.run_id == run_id, AutomationLog.id > last_id,
                ).order_by(AutomationLog.id.asc())).all()
                messages = [log_data(log) for log in rows]
            for log in messages:
                last_id = log["id"]
                yield f"id: {last_id}\nevent: log\ndata: {json.dumps(log)}\n\n"
            if status != last_status:
                last_status = status
                yield f"event: status\ndata: {json.dumps({'status': status})}\n\n"
            if status in TERMINAL:
                return
            if iteration % 15 == 0:
                yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: int, db: DB) -> dict:
    run = load_run(db, run_id)
    run_filter = AutomationRun.id == run_id
    db.execute(update(AutomationRun).where(run_filter, AutomationRun.status.in_(WAITING)).values(
        status="cancelled", cancel_requested=True, finished_at=utcnow(), active_key=None,
    ))
    db.execute(update(AutomationRun).where(run_filter, AutomationRun.status == "running").values(cancel_requested=True))
    db.commit()
    db.refresh(run)
    return run_data(run)


@router.get("/schedules")
def schedules(db: DB) -> list[dict]:
    return [schedule_data(schedule) for schedule in db.scalars(select(AutomationSchedule).order_by(AutomationSchedule.id.desc()))]


def validate_trigger(db: Session, template_id: str, trigger_on: str | None) -> None:
    if not trigger_on:
        return
    if trigger_on not in TEMPLATES or not TEMPLATES[trigger_on].schedulable:
        raise HTTPException(422, "Select a schedulable trigger template")
    dependencies: dict[str, set[str]] = {}
    for source, target in db.execute(select(AutomationSchedule.trigger_on, AutomationSchedule.template_id).where(AutomationSchedule.trigger_on.is_not(None))):
        dependencies.setdefault(source, set()).add(target)
    pending = [template_id]
    visited = set()
    while pending:
        current = pending.pop()
        if current == trigger_on:
            raise HTTPException(422, "A workflow trigger cannot create a cycle")
        if current not in visited:
            visited.add(current)
            pending.extend(dependencies.get(current, ()))


@router.post("/schedules", status_code=201)
def create_schedule(payload: ScheduleInput, db: DB) -> dict:
    inputs = validated_inputs(payload.template_id, payload.input)
    if not TEMPLATES[payload.template_id].schedulable:
        raise HTTPException(422, "Browser lab submission requires a manual run")
    validate_trigger(db, payload.template_id, payload.trigger_on)
    count = db.scalar(select(func.count()).select_from(AutomationSchedule))
    if count >= 100:
        raise HTTPException(429, "The schedule limit has been reached")
    now = utcnow()
    if payload.wall_time:
        if payload.trigger_on or payload.interval_minutes not in {1440, 10080}:
            raise HTTPException(422, "A local start time requires a daily or weekly schedule without a workflow trigger.")
        try:
            ZoneInfo(payload.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise HTTPException(422, "Choose a valid IANA time zone.") from None
    zone = payload.timezone if payload.wall_time else None
    signature = stable_hash([payload.template_id, inputs, payload.interval_minutes, payload.trigger_on, payload.wall_time, zone])
    for existing in db.scalars(select(AutomationSchedule).where(AutomationSchedule.template_id == payload.template_id)):
        if (existing.inputs, existing.interval_minutes, existing.trigger_on, existing.wall_time, existing.timezone) == (
                inputs, payload.interval_minutes, payload.trigger_on, payload.wall_time, zone):
            raise HTTPException(409, "This workflow schedule already exists.")
    due = now if payload.trigger_on else now + timedelta(minutes=payload.interval_minutes)
    if payload.wall_time:
        due = next_wall_time(now, payload.wall_time, zone, payload.interval_minutes)
    schedule = AutomationSchedule(name=payload.name.strip() or TEMPLATES[payload.template_id].title,
                                  template_id=payload.template_id, inputs=inputs, interval_minutes=payload.interval_minutes,
                                  retry_limit=payload.retry_limit, trigger_on=payload.trigger_on,
                                  last_trigger_id=db.scalar(select(func.max(AutomationRun.id))) if payload.trigger_on else None,
                                  next_run_at=due, timezone=zone, wall_time=payload.wall_time, signature=signature)
    db.add(schedule)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This workflow schedule already exists.") from None
    return schedule_data(schedule)


def load_schedule(db: Session, schedule_id: int) -> AutomationSchedule:
    schedule = db.get(AutomationSchedule, schedule_id)
    if not schedule:
        raise HTTPException(404, "Schedule not found")
    return schedule


@router.patch("/schedules/{schedule_id}")
def update_schedule(schedule_id: int, payload: ScheduleUpdate, db: DB) -> dict:
    schedule = load_schedule(db, schedule_id)
    schedule.enabled = payload.enabled
    db.commit()
    return schedule_data(schedule)


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: int, db: DB) -> Response:
    db.delete(load_schedule(db, schedule_id))
    db.commit()
    return Response(status_code=204)


@router.get("/control")
def get_control(db: DB) -> dict:
    return control_data(db.get(AutomationControl, 1))


@router.post("/control")
def set_control(payload: ControlInput, db: DB) -> dict:
    control = db.get(AutomationControl, 1)
    if not control:
        control = AutomationControl(id=1)
        db.add(control)
    if control.emergency_stopped and payload.action not in {"reset", "stop"}:
        raise HTTPException(409, "Reset the emergency stop before changing workflow state")
    if payload.action == "stop":
        control.paused = True
        control.emergency_stopped = True
        db.execute(update(AutomationRun).where(AutomationRun.status.in_(WAITING)).values(
            status="cancelled", cancel_requested=True, finished_at=utcnow(), active_key=None,
        ))
        db.execute(update(AutomationRun).where(AutomationRun.status == "running").values(cancel_requested=True))
    elif payload.action == "reset":
        control.emergency_stopped = False
        control.paused = True
    else:
        control.paused = payload.action == "pause"
    db.commit()
    return control_data(control)


@router.post("/fixture")
def setup_fixture(db: DB) -> dict:
    from ..core import prepare_job, upsert_jobs
    from ..models import Job

    title = "Browser lab application (test only)"
    description = "Controlled local test role for verifying the approval, attachment, browser submission, and receipt workflow."
    try:
        jobs = upsert_jobs(db, [{
            "source": "fixture", "external_id": "careerpilot-browser-lab", "title": title,
            "company": "CareerPilot Browser Lab", "url": FIXTURE_URL, "location": "Local test environment",
            "description": description,
        }])
        if jobs[0].source != "fixture":
            raise HTTPException(409, "The browser lab address is already associated with another job")
        db.commit()
        job_id = jobs[0].id
    except IntegrityError:
        db.rollback()
        job_id = db.scalar(select(Job.id).where(Job.source == "fixture", Job.external_id == "careerpilot-browser-lab"))
        if not job_id:
            raise HTTPException(409, "The browser lab address is already associated with another job") from None
    application = prepare_job(job_id, db)
    return {"job_id": job_id, "application_id": application["id"], "status": application["status"],
            "title": title, "description": description}


@router.get("/fixture/{application_id}/screenshot", response_class=Response)
def fixture_screenshot(application_id: int, db: DB) -> Response:
    receipt = db.scalar(select(FixtureReceipt).where(FixtureReceipt.application_id == application_id))
    if not receipt or not receipt.screenshot:
        raise HTTPException(404, "Browser lab screenshot not found")
    return Response(base64.b64decode(receipt.screenshot), media_type="image/png", headers={"Cache-Control": "no-store"})
