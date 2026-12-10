"""Local recruitment workspaces. Imported records are data, never executable instructions."""
import csv
import io
import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .core import DB, aware, canonical_url, commit, profile_data, require, resume_extraction, stable_hash, upsert_jobs
from .integrations import EmailInput, ingest_email
from .models import (
    ImportedReport, Job, LeadOpportunity, LeadSearch, Recruiter, RecruiterInteraction, Resume, WorkspaceDraft, utcnow,
)
from .portals import listing_identity, recruiter_source
from .schemas import JobInput, Payload, RecruiterInput

router = APIRouter(prefix="/api/recruitment", tags=["recruitment"])


@router.get("/summary")
def summary(db: DB):
    waiting = db.scalar(select(func.count()).select_from(WorkspaceDraft).where(
        WorkspaceDraft.recruiter_id.is_not(None), WorkspaceDraft.state == "draft"))
    linked = db.scalar(select(func.count(func.distinct(LeadOpportunity.recruiter_id))))
    last_report = db.scalar(select(ImportedReport).order_by(ImportedReport.id.desc()).limit(1))
    return {"outreach_to_review": waiting, "leads_with_jobs": linked,
            "last_report": last_report.name if last_report else None}


class ReportInput(Payload):
    name: str = Field(min_length=1, max_length=150)
    format: Literal["json", "csv", "tsv"] = "json"
    content: str = Field(min_length=1, max_length=1_000_000)


def report_rows(payload):
    try:
        if payload.format == "json":
            values = json.loads(payload.content)
            rows = values.get("records", [values]) if isinstance(values, dict) else values
        else:
            reader = csv.DictReader(io.StringIO(payload.content.lstrip("\ufeff")), delimiter="," if payload.format == "csv" else "\t", strict=True)
            rows = list(reader)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 500 or any(
            not isinstance(row, dict) or not isinstance(row.get("type"), str) or None in row for row in rows
        ):
            raise ValueError
        return rows
    except (ValueError, csv.Error, RecursionError):
        raise HTTPException(422, "Provide 1–500 records with a type column or JSON field (job, email or lead).") from None


def import_opportunity(db, row):
    fields = {key: row[key] for key in ("title", "company", "location", "description", "url", "posted_at",
                                        "salary_min", "salary_max", "currency", "industry") if row.get(key) not in (None, "")}
    fields["requirements"] = {key: row[key] for key in ("deadline", "start_date", "duration_months",
                                                        "graduation_year", "min_years_experience", "degree") if row.get(key)}
    item = JobInput(**fields)
    portal = listing_identity(item.url, "manual")
    source, url = portal or ("report", item.url)
    existing = db.scalar(select(Job).where(Job.canonical_url.in_({canonical_url(url), canonical_url(item.url)})))
    if existing:
        return existing.id, False
    record = upsert_jobs(db, [{**item.model_dump(), "source": source, "url": url}])[0]
    return record.id, True


def import_lead(db, row):
    values = {key: row[key] for key in RecruiterInput.model_fields if row.get(key) and key != "follow_up_at"}
    values.setdefault("source", "Authorized contact import")
    lead = RecruiterInput(**values)
    recruiter_source(lead.contact, lead.source)
    existing = db.scalar(select(Recruiter).where(func.lower(Recruiter.name) == lead.name.lower(),
                                                func.lower(Recruiter.company) == lead.company.lower()))
    if existing:
        return existing.id, False
    recruiter = Recruiter(**lead.model_dump())
    db.add(recruiter)
    db.flush()
    return recruiter.id, True


def import_record(db, row):
    kind = row["type"].strip().lower()
    if kind == "job":
        identifier, created = import_opportunity(db, row)
    elif kind == "lead":
        identifier, created = import_lead(db, row)
    elif kind == "email":
        mail = EmailInput(**{key: row.get(key) for key in ("sender", "subject", "body")})
        entry, created = ingest_email(db, mail, f"report:{stable_hash(mail.model_dump())}", associate=True)
        identifier = entry.id
    else:
        raise HTTPException(422, "Supported record types are job, email and lead.")
    return {"type": kind, "id": identifier, "created": created}


def report_data(report):
    return {"id": report.id, "name": report.name, "created_at": aware(report.created_at), "records": report.records}


@router.get("/reports")
def reports(db: DB):
    return [report_data(r) for r in db.scalars(select(ImportedReport).order_by(ImportedReport.id.desc()).limit(250))]


@router.post("/reports")
def import_report(payload: ReportInput, db: DB):
    rows = report_rows(payload)
    fingerprint = stable_hash(sorted(stable_hash(row) for row in rows))
    existing = db.scalar(select(ImportedReport).where(ImportedReport.fingerprint == fingerprint))
    if existing:
        return {**report_data(existing), "replay": True}
    try:
        # Claim the fingerprint before creating any CRM rows in the same transaction.
        report = ImportedReport(name=payload.name, fingerprint=fingerprint, records=[])
        db.add(report)
        db.flush()
        # Load contacts before messages, while preserving the source row order in the receipt.
        records = [None] * len(rows)
        ordered = sorted(enumerate(rows, 1), key=lambda entry: entry[1]["type"].strip().lower() != "lead")
        for number, row in ordered:
            try:
                records[number - 1] = import_record(db, row)
            except ValidationError as exc:
                error = exc.errors()[0]
                field = ".".join(map(str, error["loc"]))
                raise HTTPException(422, f"Row {number}, {field}: {error['msg']}") from None
            except HTTPException as exc:
                raise HTTPException(exc.status_code, f"Row {number}: {exc.detail}") from None
        report.records = records
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(select(ImportedReport).where(ImportedReport.fingerprint == fingerprint))
        if existing:
            return {**report_data(existing), "replay": True}
        raise HTTPException(409, "A record changed during import. Retry this report.") from None
    return {**report_data(report), "replay": False}


class LeadFilters(Payload):
    name: str = Field(min_length=1, max_length=150)
    role: str = Field(default="", max_length=180)
    company: str = Field(default="", max_length=160)
    location: str = Field(default="", max_length=180)
    alumni: str = Field(default="", max_length=180)


@router.post("/searches")
def save_search(payload: LeadFilters, db: DB):
    filters = payload.model_dump(exclude={"name"}, exclude_defaults=True)
    if not filters:
        raise HTTPException(422, "Enter at least one lead filter.")
    search = db.scalar(select(LeadSearch).where(LeadSearch.name == payload.name))
    if search is None:
        search = LeadSearch(name=payload.name)
        db.add(search)
    search.filters = filters
    commit(db)
    return {"id": search.id, "name": search.name, "filters": filters}


@router.get("/leads")
def lead_workspace(db: DB):
    companies = select(func.lower(Recruiter.company)).distinct()
    jobs = db.execute(select(Job.id, Job.title, Job.company).where(Job.source != "fixture", Job.expired.is_(False),
                      func.lower(Job.company).in_(companies))
                      .order_by(Job.company, Job.title)).mappings()
    links = db.execute(select(LeadOpportunity.recruiter_id, LeadOpportunity.job_id)).mappings()
    return {"opportunities": [dict(j) for j in jobs], "links": [dict(link) for link in links],
            "searches": [{"id": s.id, "name": s.name, "filters": s.filters}
                         for s in db.scalars(select(LeadSearch).order_by(LeadSearch.name))]}


@router.put("/leads/{recruiter_id}/jobs/{job_id}")
def link_lead(recruiter_id: int, job_id: int, db: DB):
    lead = require(db, Recruiter, recruiter_id)
    job = require(db, Job, job_id)
    if job.source == "fixture" or job.expired or lead.company.casefold() != job.company.casefold():
        raise HTTPException(422, "Select an open opportunity from this lead’s company.")
    if not db.get(LeadOpportunity, (lead.id, job.id)):
        db.add(LeadOpportunity(recruiter_id=lead.id, job_id=job.id))
        commit(db)
    return {"recruiter_id": lead.id, "job_id": job.id}


BrandKind = Literal["headline", "about", "education", "experience", "certifications", "skills", "projects", "project_post"]


class BrandInput(Payload):
    kind: BrandKind
    project: str = Field(default="", max_length=180)


def fact_lines(values):
    return [line for value in values if (line := (" · ".join(str(v) for v in value.values() if isinstance(v, (str, int)))
                                                  if isinstance(value, dict) else str(value)).strip())]


def prepare_brand(db, kind, project=""):
    profile = profile_data(db)
    resume = db.scalar(select(Resume).where(Resume.source_resume_id.is_(None), Resume.verified.is_(True))
                       .order_by(Resume.updated_at.desc(), Resume.id.desc()).limit(1))
    if not resume:
        raise HTTPException(422, "Verify a master resume in Resume Studio first.")
    facts = resume_extraction(resume.text)
    aliases = {"experience": ("experience", "internship"), "projects": ("project",), "project_post": ("project",),
               "about": ("summary",), "certifications": ("certification",)}
    needles = aliases.get(kind, (kind,))
    sections = [line for section, lines in facts["sections"].items() if any(k in section for k in needles) for line in lines]
    skills = facts["skills"] or (profile["skills"] if profile["verified"] else [])
    if kind in {"skills", "headline"}:
        body = (" · " if kind == "headline" else ", ").join(skills[:3] if kind == "headline" else skills)
    else:
        key = {"about": "summary", "project_post": "projects"}.get(kind, kind)
        fallback = profile.get(key) if profile["verified"] else None
        lines = sections or (fact_lines(fallback) if isinstance(fallback, list) else [fallback] if fallback else [])
        if project and kind in {"project_post", "projects"}:
            lines = [line for line in lines if project.casefold() in line.casefold()]
        body = "\n".join(lines)
        if kind == "project_post" and body:
            body = "From my project portfolio:\n\n" + body
    if not body:
        raise HTTPException(422, "Add verified information for this section to your resume or profile.")
    body = body[:12000]
    source_key = "profile:" + stable_hash([kind, resume.id, resume.version, body])
    row = db.scalar(select(WorkspaceDraft).where(WorkspaceDraft.source_key == source_key))
    if row is None:
        row = WorkspaceDraft(kind=kind, body=body, resume_id=resume.id, source_key=source_key)
        db.add(row)
        commit(db)
    return row


@router.post("/branding")
def create_brand(payload: BrandInput, db: DB):
    return draft_data(prepare_brand(db, payload.kind, payload.project))


def draft_data(row):
    digest = stable_hash([row.id, row.kind, row.body, row.recruiter_id, row.job_id, row.resume_id])
    return {"id": row.id, "kind": row.kind, "body": row.body, "state": row.state, "hash": digest,
            "revision": row.revision, "recruiter_id": row.recruiter_id, "job_id": row.job_id, "resume_id": row.resume_id,
            "history": row.history, "updated_at": aware(row.updated_at)}


@router.get("/drafts")
def drafts(db: DB, workspace: Literal["outreach", "branding"] = "outreach"):
    query = select(WorkspaceDraft).where(WorkspaceDraft.recruiter_id.is_not(None) if workspace == "outreach"
                                         else WorkspaceDraft.recruiter_id.is_(None))
    return [draft_data(row) for row in db.scalars(query.order_by(WorkspaceDraft.updated_at.desc()))]


class ReviewInput(Payload):
    action: Literal["save", "approve", "record_manual", "archive"]
    hash: str = Field(pattern="^[a-f0-9]{64}$")
    revision: int = Field(ge=1)
    body: str | None = Field(default=None, min_length=1, max_length=12000)


@router.post("/drafts/{draft_id}")
def review(draft_id: int, payload: ReviewInput, db: DB):
    row = require(db, WorkspaceDraft, draft_id)
    if row.revision != payload.revision or draft_data(row)["hash"] != payload.hash:
        raise HTTPException(409, "The draft has changed. Refresh and review the current text.")
    if row.state in {"recorded", "archived"}:
        raise HTTPException(409, "This draft is closed.")
    if payload.action == "record_manual":
        if row.state != "approved" or not row.history or row.history[-1]["hash"] != payload.hash:
            raise HTTPException(409, "Approve this exact version before recording your manual action.")
        row.state = "recorded"
        if row.recruiter_id:
            recruiter = require(db, Recruiter, row.recruiter_id)
            if recruiter.follow_up_at and aware(recruiter.follow_up_at) <= utcnow():
                recruiter.follow_up_at = None
            db.add(RecruiterInteraction(recruiter_id=row.recruiter_id, kind="manually_sent", message=row.body,
                                        content_hash=stable_hash(["manually_sent", row.body])))
    elif payload.action == "save":
        if not payload.body:
            raise HTTPException(422, "Enter the edited text.")
        row.body, row.state = payload.body, "draft"
    else:
        row.state = "approved" if payload.action == "approve" else "archived"
    row.history = [*row.history, {"action": payload.action, "at": utcnow().isoformat(), "hash": draft_data(row)["hash"],
                                  "body": row.body}]
    commit(db)
    return draft_data(row)
