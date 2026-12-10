import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from ..db import SessionLocal
from ..models import Interview, Job, Recruiter, Resume
from . import browser, recruitment
from .models import utcnow


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DiscoveryInputs(Inputs):
    source: Literal["greenhouse", "lever", "ashby"]
    board: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
    minimum_score: int = Field(default=75, ge=0, le=100)
    limit: int = Field(default=10, ge=1, le=50)


class BatchInputs(Inputs):
    limit: int = Field(default=5, ge=1, le=25)


class BackgroundInputs(BatchInputs):
    role: str = Field(default="", max_length=100, title="Job title (blank uses your resume)")
    location: str = Field(default="", max_length=100, title="Location (blank uses your profile)")
    opportunities: Literal["internships", "jobs and internships"] = "internships"
    minimum_score: int = Field(default=65, ge=0, le=100)


class RecruitmentInputs(BackgroundInputs):
    discovery: Literal["stored opportunities", "refresh public boards"] = "refresh public boards"
    mail: Literal["stored messages", "sync authorized Gmail"] = "stored messages"


async def discover_for_resume(_context, inputs, _results):
    from ..core import profile_data
    from ..resume_discovery import DiscoveryOptions, plan_search, run_search

    with SessionLocal() as db:
        resume = db.scalar(select(Resume).where(Resume.verified.is_(True), Resume.source_resume_id.is_(None))
                           .order_by(Resume.updated_at.desc(), Resume.id.desc()).limit(1))
        profile = profile_data(db)
        if not resume or not profile["verified"] or not profile["name"] or not profile["email"]:
            raise HTTPException(422, "Save a verified master resume and profile with name and email")
        resume_id = resume.id
        options = DiscoveryOptions(role=inputs["role"], location=inputs["location"] or None)
        plan = plan_search(db, resume_id, options)
    if not plan["role"]:
        raise HTTPException(422, "Enter a target role in the workflow or profile")
    result = await run_search(plan, new_only=True, internships_only=inputs["opportunities"] == "internships")
    if all(source["status"] == "unavailable" for source in result["sources"]) and not result["jobs"]:
        raise HTTPException(503, "Job sources unavailable")
    return {"resume_id": resume_id, "job_ids": [j["id"] for j in result["jobs"] if j["resume_score"] >= inputs["minimum_score"]],
            "sources": result["sources"]}


async def prepare_discovered(context, inputs, results):
    from ..core import prepare_job

    found = results["discover"]
    prepared = []
    for job_id in found["job_ids"]:
        await context.checkpoint()
        with SessionLocal() as db:
            try:
                draft = prepare_job(job_id, db, only_new=True, resume_id=found["resume_id"])
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise
                continue
        prepared.append(draft["id"])
        if len(prepared) >= inputs["limit"]:
            break
    return {"application_ids": prepared}


class InterviewInputs(BatchInputs):
    interview_id: int | None = Field(default=None, gt=0)


class ApplicationInputs(Inputs):
    application_id: int = Field(gt=0)


Action = Callable[[Any, dict, dict], Awaitable[dict]]


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    action: Action
    depends_on: tuple[str, ...] = ()


@dataclass(frozen=True)
class Template:
    title: str
    description: str
    inputs: type[Inputs]
    steps: tuple[Step, ...]
    schedulable: bool = True

    def fields(self) -> list[dict]:
        schema = self.inputs.model_json_schema()
        fields = []
        for key, details in schema["properties"].items():
            alternatives = details.get("anyOf", [])
            spec = alternatives[0] if alternatives else details
            fields.append({
                "key": key,
                "label": details["title"],
                "type": "number" if spec.get("type") == "integer" else "text",
                "required": key in schema.get("required", []),
                "default": details.get("default"),
                "options": spec.get("enum"),
                "min": spec.get("minimum", spec.get("exclusiveMinimum", 0) + 1) if spec.get("type") == "integer" else None,
                "max": spec.get("maximum"),
            })
        return fields


async def discover(_context, inputs, _results):
    from ..integrations import sync_board

    return await sync_board(inputs["source"], inputs["board"])


def select_matches(inputs, job_ids):
    from ..core import match_job, profile_data

    source = inputs["source"]
    with SessionLocal() as db:
        query = select(Job).where(Job.source == source, Job.expired.is_(False))
        if job_ids is not None:
            query = query.where(Job.id.in_(job_ids))
        else:
            # Public adapters namespace stable external IDs by board.
            query = query.where(Job.external_id.startswith(f"{inputs['board'].lower()}:", autoescape=True))
        jobs = db.scalars(query.order_by(Job.retrieved_at.desc()).limit(1000)).all()
        profile = profile_data(db)
        resumes = db.scalars(select(Resume).where(Resume.verified)).all()
        ranked = []
        for job in jobs:
            match = match_job(job, profile, resumes)
            if match["recommended"] and match["eligibility"] == "eligible" and match["score"] >= inputs["minimum_score"]:
                ranked.append((job, match["score"]))
        ranked.sort(key=lambda pair: (pair[1], pair[0].id), reverse=True)
        shortlisted = []
        for job, _ in ranked[:inputs["limit"]]:
            if not job.shortlisted:
                job.shortlisted = True
                shortlisted.append(job.id)
        db.commit()
        return {"analyzed": len(jobs), "qualified": len(ranked), "new_shortlist_ids": shortlisted}


async def shortlist(_context, inputs, results):
    return await asyncio.to_thread(select_matches, inputs, results["retrieve"].get("job_ids"))


def shortlisted_jobs(limit: int) -> list[int]:
    from ..models import Application

    with SessionLocal() as db:
        return list(db.scalars(select(Job.id).where(
            Job.shortlisted.is_(True), Job.expired.is_(False), Job.source != "fixture",
            ~select(Application.id).where(Application.job_id == Job.id).exists(),
        ).order_by(Job.retrieved_at.desc()).limit(limit)))


def prepare_application(job_id: int) -> int:
    from ..core import prepare_job

    with SessionLocal() as db:
        return prepare_job(job_id, db)["id"]


async def prepare_batch(context, inputs, _results):
    ids = await asyncio.to_thread(shortlisted_jobs, inputs["limit"])
    prepared, skipped = [], []
    for job_id in ids:
        await context.checkpoint()
        try:
            prepared.append(await asyncio.to_thread(prepare_application, job_id))
        except HTTPException as exc:
            if exc.status_code not in {409, 422}:
                raise
            skipped.append({"job_id": job_id, "reason": str(exc.detail)[:200]})
    return {"prepared": prepared, "skipped": skipped}


async def verify_approval(_context, inputs, _results):
    await asyncio.to_thread(browser.approved_snapshot, inputs["application_id"])
    return {"approval_verified": True, "fixture": True}


async def run_browser(context, inputs, _results):
    return await browser.execute(context, inputs["application_id"])


async def sync_email(_context, _inputs, _results):
    from ..integrations import sync_gmail

    return await sync_gmail()


def upcoming_interviews(limit: int) -> list[int]:
    with SessionLocal() as db:
        return list(db.scalars(select(Interview.id).where(Interview.scheduled_at >= utcnow()).order_by(
            Interview.scheduled_at.asc(), Interview.id.asc(),
        ).limit(limit)))


def update_interview(interview_id: int) -> None:
    from ..core import interview_prepare

    with SessionLocal() as db:
        interview = db.get(Interview, interview_id)
        if not interview:
            raise HTTPException(404, "Interview not found")
        if not interview.preparation:
            interview_prepare(interview_id, db)


async def prepare_interviews(context, inputs, _results):
    ids = [inputs["interview_id"]] if inputs.get("interview_id") else await asyncio.to_thread(upcoming_interviews, inputs["limit"])
    for interview_id in ids:
        await context.checkpoint()
        await asyncio.to_thread(update_interview, interview_id)
    return {"interview_ids": ids}


def due_recruiters(limit: int) -> list[int]:
    with SessionLocal() as db:
        return list(db.scalars(select(Recruiter.id).where(Recruiter.follow_up_at <= utcnow()).order_by(
            Recruiter.follow_up_at.asc(), Recruiter.id.asc(),
        ).limit(limit)))


def draft_follow_up(recruiter_id: int):
    from ..core import recruiter_draft
    from ..schemas import RecruiterDraftInput

    with SessionLocal() as db:
        recruiter_draft(recruiter_id, db, RecruiterDraftInput(kind="follow_up"))


async def follow_up(context, inputs, _results):
    ids = await asyncio.to_thread(due_recruiters, inputs["limit"])
    for recruiter_id in ids:
        await context.checkpoint()
        await asyncio.to_thread(draft_follow_up, recruiter_id)
    return {"recruiter_ids": ids}


def collect_analytics():
    from ..core import analytics

    with SessionLocal() as db:
        return analytics(db)


async def collect_stats(_context, _inputs, _results):
    return await asyncio.to_thread(collect_analytics)


def recent_application_activity():
    from ..models import Application, ApplicationEvent

    with SessionLocal() as db:
        rows = db.execute(select(ApplicationEvent.status, ApplicationEvent.application_id).join(Application).join(Job).where(
            Job.source != "fixture", ApplicationEvent.created_at >= utcnow() - timedelta(days=7),
        )).all()
    activity: dict[str, set[int]] = {}
    for status, application_id in rows:
        activity.setdefault(status, set()).add(application_id)
    return {"applications_by_stage": {status: len(ids) for status, ids in activity.items()}, "period_days": 7}


async def weekly_activity(_context, _inputs, _results):
    return await asyncio.to_thread(recent_application_activity)


TEMPLATES = {
    "recruitment_manager": Template("Recruitment manager",
        "Match internships, prepare applications, link contacts and review your inbox before preparing profile material.",
        RecruitmentInputs, (
            Step("source", "Discover opportunities", recruitment.discover),
            Step("discover", "Evaluate eligibility and rank matches", recruitment.evaluate, ("source",)),
            Step("resume", "Tailor resume versions", recruitment.tailor, ("discover",)),
            Step("prepare", "Prepare application packages", prepare_discovered, ("resume",)),
            Step("research", "Compile sourced company briefs", recruitment.research, ("discover",)),
            Step("leads", "Link relevant recruiters", recruitment.leads, ("research",)),
            Step("network", "Prepare a personalized introduction", recruitment.network, ("leads",)),
            Step("inbox", "Review recruitment messages", recruitment.inbox, ("prepare",)),
            Step("follow_up", "Identify due follow-ups", follow_up, ("inbox", "network")),
            Step("interviews", "Prepare interview materials", prepare_interviews, ("inbox",)),
            Step("branding", "Prepare a LinkedIn headline", recruitment.branding, ("interviews", "follow_up")),
            Step("report", "Summarize recruitment activity", recruitment.report, ("branding",)),
        )),
    "resume_application_assistant": Template(
        "Background application assistant",
        "Find new matches using your verified resume and prepare applications while CareerPilot is running.",
        BackgroundInputs, (Step("discover", "Find new resume matches", discover_for_resume),
                           Step("prepare", "Fill application drafts", prepare_discovered, ("discover",))),
    ),
    "daily_job_discovery": Template("Daily job discovery", "Sync a public board and shortlist eligible jobs above your match threshold.", DiscoveryInputs, (
        Step("retrieve", "Sync the job board", discover),
        Step("analyze", "Rank and shortlist eligible jobs", shortlist, ("retrieve",)),
    )),
    "application_preparation": Template("Application preparation", "Prepare drafts for shortlisted roles using verified materials.", BatchInputs, (
        Step("prepare", "Prepare application drafts", prepare_batch),
    )),
    "application_execution": Template("Browser lab submission", "Run Playwright on a controlled local fixture and verify its receipt.", ApplicationInputs, (
        Step("verify_approval", "Verify the approved content", verify_approval),
        Step("browser", "Fill the form and verify its receipt", run_browser, ("verify_approval",)),
    ), schedulable=False),
    "email_synchronization": Template("Email synchronization", "Sync recruitment email through the authorized Gmail connection.", Inputs, (
        Step("gmail_sync", "Sync and classify recruitment email", sync_email),
    )),
    "interview_preparation": Template("Interview preparation", "Prepare materials for an interview or an upcoming batch.", InterviewInputs, (
        Step("interviews", "Prepare interview materials", prepare_interviews),
    )),
    "recruiter_follow_up": Template("Recruiter follow-up", "Draft reminders for due recruiter contacts and leave each draft for review.", BatchInputs, (
        Step("draft", "Draft due follow-ups", follow_up),
    )),
    "weekly_career_analysis": Template("Weekly career analysis", "Summarize conversion metrics and application activity from the past week.", Inputs, (
        Step("metrics", "Measure career performance", collect_stats),
        Step("activity", "Count weekly application stages", weekly_activity),
    )),
}


def validated_inputs(template_id: str, inputs: dict) -> dict:
    template = TEMPLATES.get(template_id)
    if not template:
        raise HTTPException(404, "Workflow template not found")
    try:
        return template.inputs.model_validate(inputs).model_dump()
    except ValidationError as exc:
        details = [f"{' '.join(map(str, error['loc']))}: {error['msg']}" for error in exc.errors()]
        raise HTTPException(422, "; ".join(details)) from None
