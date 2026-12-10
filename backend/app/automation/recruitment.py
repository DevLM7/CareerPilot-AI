"""Specialist steps in the recruitment workflow share the runner's persisted results."""
from fastapi import HTTPException
from sqlalchemy import func, select

from .. import core
from ..db import SessionLocal
from ..integrations import EmailRecord, classify, sync_gmail
from ..models import Job, LeadOpportunity, Recruiter, Resume, WorkspaceDraft
from ..recruitment import prepare_brand
from ..resume_discovery import REGIONS, DiscoveryOptions, country_for, plan_search, rank_jobs, run_search
from ..schemas import RecruiterDraftInput, TailorInput


async def discover(_context, inputs, _results):
    with SessionLocal() as db:
        resume = db.scalar(select(Resume).where(Resume.verified.is_(True), Resume.source_resume_id.is_(None))
                           .order_by(Resume.updated_at.desc(), Resume.id.desc()).limit(1))
        profile = core.profile_data(db)
        if not resume or not profile["verified"]:
            raise HTTPException(422, "Verify your master resume and candidate profile before starting this workflow.")
        plan = plan_search(db, resume.id, DiscoveryOptions(role=inputs["role"], location=inputs["location"] or None))
        if not inputs["role"]:
            plan["related_roles"] = plan["roles"]
        if not inputs["location"] and profile["preferences"].get("relocate") is True:
            country = country_for(profile["location"]) or country_for(plan["location"])
            if country:
                plan["location"] = REGIONS[country][0].title()
        criteria = {"role": plan["role"], "related_roles": plan.get("related_roles", []), "location": plan["location"]}
        if not plan["role"]:
            raise HTTPException(422, "Choose a target role for matching.")
        resume_id = resume.id
        if inputs["discovery"] == "stored opportunities":
            jobs = rank_jobs(db, plan, [], new_only=True, internships_only=inputs["opportunities"] == "internships")
            return {"resume_id": resume_id, "candidates": [compact(job) for job in jobs], "source": "workspace", **criteria}
    result = await run_search(plan, new_only=True, internships_only=inputs["opportunities"] == "internships")
    if not result["jobs"] and all(s["status"] == "unavailable" for s in result["sources"]):
        raise HTTPException(503, "Public job sources unavailable")
    return {"resume_id": resume_id, "candidates": [compact(job) for job in result["jobs"]], "sources": result["sources"], **criteria}


def compact(job):
    return {"id": job["id"], "score": job["resume_score"], "reasons": job["resume_reasons"]}


async def evaluate(_context, inputs, results):
    candidates = results["source"]["candidates"]
    with SessionLocal() as db:
        profile = core.profile_data(db)
        qualified = []
        for candidate in candidates:
            job = db.get(Job, candidate["id"])
            if job and candidate["score"] >= inputs["minimum_score"] and core.match_job(job, profile)["eligibility"] != "ineligible":
                qualified.append(candidate["id"])
    return {"job_ids": qualified[:inputs["limit"]], "resume_id": results["source"]["resume_id"]}


async def tailor(context, _inputs, results):
    documents = {}
    selection = results["discover"]
    for job_id in selection["job_ids"]:
        await context.checkpoint()
        with SessionLocal() as db:
            documents[str(job_id)] = core.create_tailored_resume(selection["resume_id"], TailorInput(job_id=job_id), db)["id"]
    return {"tailored_resumes": documents}


async def research(_context, _inputs, results):
    with SessionLocal() as db:
        return {"briefs": [{"job_id": j, **core.get_research(j, db)} for j in results["discover"]["job_ids"]]}


async def leads(_context, _inputs, results):
    associations = []
    with SessionLocal.begin() as db:
        for job_id in results["discover"]["job_ids"]:
            job = db.get(Job, job_id)
            if not job:
                continue
            for lead in db.scalars(select(Recruiter).where(func.lower(Recruiter.company) == job.company.lower())):
                if not db.get(LeadOpportunity, (lead.id, job.id)):
                    db.add(LeadOpportunity(recruiter_id=lead.id, job_id=job.id))
                associations.append({"recruiter_id": lead.id, "job_id": job.id})
    return {"links": associations}


async def network(_context, _inputs, results):
    with SessionLocal() as db:
        for link in results["leads"]["links"]:
            lead = db.get(Recruiter, link["recruiter_id"])
            if lead and not lead.interactions:
                draft = core.recruiter_draft(lead.id, db, RecruiterDraftInput(kind="introduction", job_id=link["job_id"]))
                return {"interaction_ids": [draft["id"]]}
    return {"interaction_ids": []}


async def inbox(context, inputs, _results):
    sync = None
    if inputs["mail"] == "sync authorized Gmail":
        try:
            sync = await sync_gmail()
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            context.log("inbox", "Gmail sync skipped. Connect or reconnect Google in Settings. Reviewing stored messages.", "warning")
            sync = {"status": "authorization_required"}
    with SessionLocal() as db:
        events = db.scalars(select(EmailRecord).order_by(EmailRecord.received_at.desc()).limit(inputs["limit"]))
        return {"sync": sync, "messages": [{"id": event.id, "category": classify(event.subject, event.body),
                                            "application_id": event.application_id} for event in events]}


async def branding(_context, _inputs, _results):
    with SessionLocal() as db:
        try:
            return {"headline_draft_id": prepare_brand(db, "headline").id}
        except HTTPException as exc:
            if exc.status_code != 422:
                raise
            return {"needs_information": exc.detail}


async def report(_context, _inputs, results):
    with SessionLocal() as db:
        open_drafts = db.scalars(select(WorkspaceDraft.id).where(WorkspaceDraft.state == "draft")).all()
        return {"application_ids": results["prepare"]["application_ids"], "outreach_and_profile_review_ids": open_drafts,
                "matched": len(results["discover"]["job_ids"]), "contacts_linked": len(results["leads"]["links"]),
                "messages_reviewed": len(results["inbox"]["messages"]), "analytics": core.analytics(db)}
