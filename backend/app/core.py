import base64
import hashlib
import json
import re
import unicodedata
from datetime import UTC, date, datetime, timedelta
from html import escape
from html.parser import HTMLParser
from io import BytesIO
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zipfile import BadZipFile, ZipFile

import pymupdf as fitz
from docx import Document
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy.orm.exc import StaleDataError

from .db import get_db
from .portals import listing_identity, recruiter_source
from .resume_ocr import read_scanned_page
from .models import (
    Application,
    ApplicationEvent,
    Approval,
    Candidate,
    CompanyResearch,
    Interview,
    Job,
    Recruiter,
    RecruiterInteraction,
    Resume,
    ResumeVersion,
    SavedSearch,
    VerifiedAnswer,
    WorkspaceDraft,
    utcnow,
)
from .schemas import (
    DEFAULT_WEIGHTS,
    SUGGESTED_SKILLS,
    AnswerInput,
    ApplicationEdit,
    ApproveInput,
    BatchApproveInput,
    InterviewInput,
    JobInput,
    JobRequirements,
    ProfileData,
    ProgressInput,
    RecruiterDraftInput,
    RecruiterInput,
    ResearchInput,
    ResumeInput,
    SavedSearchInput,
    ShortlistInput,
    TailorInput,
    TransitionInput,
)

router = APIRouter(prefix="/api")
DB = Annotated[Session, Depends(get_db)]
TRACKING_KEYS = {"ref", "source", "gh_src", "fbclid", "gclid", "mc_cid"}
TOKEN_PATTERN = re.compile(r"[\w+#.]+", re.UNICODE)
SENSITIVE_PATTERN = re.compile(
    r"salary|compensation|sponsorship|\bvisa\b|work authori[sz]ation|demograph|disabilit|ethnic|"
    r"gender|criminal|\blegal\b|background check|\bage\b|citizen|declara|consent|\brace\b|identification",
    re.IGNORECASE,
)
RISK_PATTERNS = {
    "The listing mentions a payment or fee. Verify the request using the employer's official careers channel.":
        r"\b(?:application|recruitment|processing|registration) fee\b|\bpay(?:ment)? (?:a fee|up ?front|via crypto)\b",
    "The listing mentions a messaging app. Independently verify the recruiter and employer identity.":
        r"\b(?:telegram|whatsapp|signal)\b",
    "The listing mentions sensitive identity or financial information. Confirm why it is needed before sharing it.":
        r"\b(?:bank account|social security number|aadhaar|passport number|pan card)\b",
}
SUBMITTED_STATES = {"submitted", "confirmation_received", "under_review", "assessment", "interview", "offer", "rejected", "withdrawn"}
APPROVAL_STATES = {"awaiting_approval", "approved", "form_preparation", "ready_for_submission", "requires_information", "requires_authentication", "manual_action_required", "failed", "retry_scheduled", "blocked"}
TRANSITIONS = {
    "approved": {"form_preparation", "ready_for_submission", "manual_action_required", "blocked", "withdrawn"},
    "form_preparation": {"ready_for_submission", "requires_information", "requires_authentication", "manual_action_required", "failed", "blocked", "withdrawn"},
    "ready_for_submission": {"submitted", "manual_action_required", "requires_authentication", "failed", "blocked", "withdrawn"},
    "submitted": {"confirmation_received", "under_review", "assessment", "interview", "offer", "rejected", "withdrawn"},
    "confirmation_received": {"under_review", "assessment", "interview", "offer", "rejected", "withdrawn"},
    "under_review": {"assessment", "interview", "offer", "rejected", "withdrawn"},
    "assessment": {"interview", "offer", "rejected", "withdrawn"},
    "interview": {"offer", "rejected", "withdrawn"},
    "offer": {"withdrawn"},
    "requires_information": {"awaiting_approval", "withdrawn"},
    "requires_authentication": {"form_preparation", "manual_action_required", "withdrawn"},
    "manual_action_required": {"ready_for_submission", "submitted", "withdrawn"},
    "failed": {"retry_scheduled", "withdrawn"},
    "retry_scheduled": {"form_preparation", "manual_action_required", "failed", "withdrawn"},
    "blocked": {"awaiting_approval", "withdrawn"},
    "awaiting_approval": {"requires_information", "withdrawn"},
    "approval_rejected": {"withdrawn"},
}


def aware(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


def stable_hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode()).hexdigest()


def require(db: Session, model, identifier: int):
    item = db.get(model, identifier)
    if item is None:
        raise HTTPException(404, f"{model.__name__} not found")
    return item


def commit(db: Session) -> None:
    try:
        db.commit()
    except (IntegrityError, StaleDataError) as exc:
        db.rollback()
        raise HTTPException(409, "A conflicting record already exists. Refresh and retry.") from exc


def profile_data(db: Session) -> dict:
    candidate = db.get(Candidate, 1)
    return ProfileData.model_validate(candidate.data if candidate else {}).model_dump()


@router.get("/profile")
def get_profile(db: DB):
    return profile_data(db)


@router.get("/profile/suggestions")
def profile_suggestions():
    return {"skills": SUGGESTED_SKILLS, "education": ["BTech in Artificial Intelligence and Data Science", "BS in Data Science, IIT Madras"]}


def invalidate_drafts(db: Session, condition, note: str, *, answer_question: str | None = None) -> None:
    drafts = db.scalars(select(Application).where(Application.status.in_(APPROVAL_STATES), condition,
                                                 Application.job.has(Job.source != "fixture"))).all()
    for draft in drafts:
        if answer_question is not None and answer_question not in draft.content.get("answers", {}):
            continue
        draft.approved_hash = ""
        draft.content = {**draft.content, "stale": True}
        draft.content_hash = stable_hash(draft.content)
        record_transition(db, draft, "requires_information", note)


@router.put("/profile")
def set_profile(payload: ProfileData, db: DB):
    updated = payload.model_dump(mode="json")
    old = profile_data(db)
    ignored = {"weights", "companies", "industries", "roles", "locations"}
    if any(old[key] != value for key, value in updated.items() if key not in ignored):
        invalidate_drafts(db, Application.id > 0, "Candidate information changed. Prepare the application again before approving it.")
    candidate = db.get(Candidate, 1)
    if candidate:
        candidate.data = updated
    else:
        db.add(Candidate(id=1, data=updated))
    commit(db)
    return updated


def contains_term(text: str, term: str) -> bool:
    return bool(term.strip()) and re.search(rf"(?<![\w+#]){re.escape(term.strip())}(?![\w+#])", text, re.IGNORECASE) is not None


def tokens(text: str) -> set[str]:
    return set(TOKEN_PATTERN.findall(text.casefold())) - {"and", "for", "the", "a", "in", "of", "at", "with", "or"}


def canonical_url(value: str) -> str:
    parts = urlsplit(value)
    parameters = sorted((key, val) for key, val in parse_qsl(parts.query, keep_blank_values=True)
                        if not key.casefold().startswith("utm_") and key.casefold() not in TRACKING_KEYS)
    host = parts.netloc.lower()
    host = host.removeprefix("www.")
    return urlunsplit(("https", host, parts.path.rstrip("/") or "/", urlencode(parameters), ""))


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.hidden += 1
        if tag in {"p", "li", "br", "h2", "h3", "div"} and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain_text(value: str) -> str:
    if not re.search(r"</?[a-z][a-z0-9]+(?:\s[^>]*|/)?>", value, flags=re.IGNORECASE):
        return value.strip()
    parser = TextExtractor()
    parser.feed(value)
    return "".join(parser.parts).strip()


def upsert_jobs(db: Session, jobs: list[dict], *, created: list[Job] | None = None, public_feed=False) -> list[Job]:
    results = []
    for entry in jobs:
        parsed = JobInput.model_validate(entry)
        data = parsed.model_dump()
        data["requirements"] = parsed.requirements.model_dump(mode="json")
        for field in ("deadline", "start_date", "duration_months"):
            if data["requirements"][field] is None:
                del data["requirements"][field]
        data["source"] = data["source"].casefold()
        canonical = canonical_url(data["url"])
        if data["source"] == "fixture":
            canonical = f"fixture:{canonical}"
        data["external_id"] = data["external_id"] or stable_hash(canonical)
        data["description"] = plain_text(data["description"])
        existing = db.scalar(select(Job).where(Job.source == data["source"], Job.external_id == data["external_id"]))
        existing = existing or db.scalar(select(Job).where(Job.canonical_url == canonical))
        if existing is None:
            existing = Job(**data, canonical_url=canonical)
            db.add(existing)
            if created is not None:
                created.append(existing)
        elif existing.source == data["source"] or (public_feed and existing.source == "report"):
            material = {"title", "company", "location", "description", "canonical_url", "requirements"}
            if not data["requirements"]["reviewed"] and existing.requirements.get("reviewed"):
                data["requirements"] = existing.requirements
            changed = (existing.canonical_url != canonical or any(key in material and getattr(existing, key) != val for key, val in data.items()))
            if changed:
                invalidate_drafts(db, Application.job_id == existing.id, "The listing changed. Review and prepare the application again.")
            for key, value in data.items():
                setattr(existing, key, value)
            existing.canonical_url = canonical
            existing.retrieved_at = utcnow()
            existing.expired = False
        db.flush()
        results.append(existing)
    return results


def job_risks(job: Job) -> list[str]:
    return [note for note, pattern in RISK_PATTERNS.items() if re.search(pattern, job.description, re.IGNORECASE)]


SENIOR_ROLE = re.compile(r"\b(?:senior|sr\.?|staff|principal|director|head of|tech lead|lead engineer)\b", re.I)


def profiles_years(profile: dict) -> float | None:
    raw = profile["preferences"].get("years_experience")
    if not isinstance(raw, bool):
        try:
            value = float(raw)
            if 0 <= value <= 100:
                return value
        except (ValueError, TypeError):
            pass
    return None


def education_years(profile: dict) -> set[str]:
    years = {str(profile["preferences"].get("graduation_year", ""))}
    for item in profile["education"]:
        if isinstance(item, dict):
            years.add(str(item.get("graduation_year") or item.get("year") or ""))
        else:
            years.update(re.findall(r"\b20\d{2}\b", item))
    return years - {""}


def suggest_requirements(description: str) -> dict:
    years = {int(value) for value in re.findall(
        r"(?:\bclass of\s+|\bgraduat(?:e|ing)\s+in\s+|\bgraduation year\s*:\s*)(20\d{2})\b(?!\s*(?:[-–—/]|or\b|to\b))",
        description, re.IGNORECASE,
    )}
    experience = [float(value) for value in re.findall(
        r"\b(?:at least|minimum(?: of)?)\s+(\d{1,2}(?:\.\d+)?)\+?\s+years?\s+(?:of\s+)?(?:relevant\s+)?experience\b",
        description, re.IGNORECASE,
    )]
    suggestions = {}
    if len(years) == 1:
        suggestions["graduation_year"] = next(iter(years))
    if experience:
        suggestions["min_years_experience"] = max(experience)
    return suggestions


def match_job(job: Job, profile: dict, resumes=()) -> dict:
    req = JobRequirements.model_validate(job.requirements or {})
    text = f"{job.title} {job.description}"
    candidate_skills = {skill.casefold(): skill for skill in profile["skills"] if skill.strip()}
    vocab = {skill.casefold(): skill for skill in [*SUGGESTED_SKILLS, *profile["skills"], *req.skills] if skill.strip()}
    listing_skills = {key for key, skill in vocab.items() if contains_term(text, skill)} | {skill.casefold() for skill in req.skills}
    matching = sorted(candidate_skills[key] for key in listing_skills & candidate_skills.keys())
    missing = sorted(vocab[key] for key in listing_skills - candidate_skills.keys())
    verified = bool(profile["verified"])
    checks: dict[str, bool | None] = {}
    if req.deadline:
        checks["application deadline"] = req.deadline >= utcnow().date()
    if req.start_date:
        try:
            earliest = date.fromisoformat(str(profile["preferences"].get("availability")))
            checks["start date"] = req.start_date >= earliest if verified else None
        except ValueError:
            checks["start date"] = None
    if req.duration_months:
        months = re.fullmatch(r"(\d{1,2})(?:\s*months?)?", str(profile["preferences"].get("internship_duration", "")).strip(), re.I)
        checks["duration"] = req.duration_months <= int(months[1]) if months and verified else None
    if req.graduation_year:
        years = education_years(profile)
        checks["graduation year"] = str(req.graduation_year) in years if years and verified else None
    if req.degree:
        education = " ".join(str(item) for item in profile["education"])
        checks["degree"] = contains_term(education, req.degree) if education and verified else None
    if req.min_years_experience is not None:
        years = profiles_years(profile)
        checks["experience"] = years >= req.min_years_experience if years is not None and verified else None
    if req.location:
        location = profile["location"]
        relocations = profile["preferences"].get("relocate")
        checks["required location"] = True if verified and contains_term(location, req.location) else (
            False if verified and location and relocations is False else None
        )
    if req.work_authorization:
        authorization = profile["preferences"].get("work_authorization")
        checks["work authorization"] = str(authorization).casefold() == req.work_authorization.casefold() if authorization and verified else None
    if req.skills:
        checks["mandatory skills"] = {skill.casefold() for skill in req.skills}.issubset(candidate_skills) if verified else None
    eligibility = "ineligible" if job.expired or checks.get("application deadline") is False or (req.reviewed and False in checks.values()) else (
        "eligible" if req.reviewed and verified and None not in checks.values() else "uncertain"
    )
    title_tokens = tokens(job.title)
    role = max((len(title_tokens & terms) / len(terms) for value in profile["roles"] if (terms := tokens(value))), default=0.0)
    location_match = any(contains_term(job.location, location) for location in profile["locations"])
    company_match = any(contains_term(job.company, company) for company in profile["companies"])
    industry_match = any(contains_term(job.industry, industry) for industry in profile["industries"])
    posted_at = aware(job.posted_at)
    freshness = max(0.0, 1 - max(0, (utcnow() - posted_at).days) / 30) if posted_at else 0.0
    education_checks = [checks[key] for key in ("graduation year", "degree") if key in checks]
    education_compatibility = "unassessed" if not education_checks or None in education_checks else ("compatible" if all(education_checks) else "incompatible")
    experience_check = checks.get("experience")
    experience_compatibility = "unassessed" if experience_check is None else ("compatible" if experience_check else "incompatible")
    components = {
        "skills": len(matching) / len(listing_skills) if listing_skills else 0.0,
        "role": role,
        "education": 1.0 if education_compatibility == "compatible" else 0.0,
        "experience": 1.0 if experience_check else 0.0,
        "location": float(location_match),
        "company": float(company_match or industry_match),
        "freshness": freshness,
    }
    relevant_projects = [item for item in profile["projects"] if any(contains_term(str(item), skill) for skill in matching)][:8]
    recommended = best_resume(job, resumes)
    reasons = [f"{len(matching)} listing skills match the profile"] if matching else []
    if location_match:
        reasons.append("Listing location matches your preferences")
    if not req.reviewed:
        reasons.append("Mandatory requirements have not been reviewed")
        if suggestions := suggest_requirements(job.description):
            if "graduation_year" in suggestions:
                reasons.append(f"Listing mentions graduation year {suggestions['graduation_year']}. Confirm this requirement.")
            if "min_years_experience" in suggestions:
                reasons.append(f"Listing mentions at least {suggestions['min_years_experience']:g} years of experience. Confirm this requirement.")
    reasons.extend(f"{label.capitalize()}: {'confirmed' if result else 'incompatible' if result is False else 'unconfirmed'}" for label, result in checks.items())
    if job.expired:
        reasons.append("The listing is closed")
    weights = profile.get("weights", DEFAULT_WEIGHTS)
    risks = job_risks(job)
    senior_mismatch = SENIOR_ROLE.search(job.title) and not any(SENIOR_ROLE.search(role) for role in profile["roles"])
    return {
        "score": round(sum(value * weights[key] for key, value in components.items())), "eligibility": eligibility,
        "matching_skills": matching, "missing_skills": missing, "reasons": reasons, "risks": risks,
        "recommended": eligibility != "ineligible" and not senior_mismatch and not risks,
        "components": {key: round(value * 100) for key, value in components.items()},
        "confidence": "high" if verified and req.reviewed and None not in checks.values() else "medium" if verified else "low",
        "relevant_projects": relevant_projects, "experience_compatibility": experience_compatibility,
        "education_compatibility": education_compatibility,
        "recommended_resume": {"id": recommended.id, "title": recommended.title} if recommended else None,
        "strategy": {"eligible": "Prepare an application", "ineligible": "Review incompatible requirements or find another role", "uncertain": "Review mandatory requirements before approval"}[eligibility],
    }


def best_resume(job: Job, resumes):
    terms = tokens(job.title) | {skill.casefold() for skill in SUGGESTED_SKILLS if contains_term(job.description, skill)}
    return max((item for item in resumes if item.verified and item.source_resume_id is None),
               key=lambda item: (sum(contains_term(item.text, term) for term in terms), aware(item.updated_at) or utcnow()), default=None)


def job_data(job: Job, db: Session | None = None, *, profile: dict | None = None, resumes=()) -> dict:
    keys = ("id", "source", "external_id", "url", "title", "company", "location", "description", "posted_at",
            "retrieved_at", "shortlisted", "expired", "requirements", "industry", "salary_min", "salary_max", "currency")
    data = {key: aware(value) if isinstance(value := getattr(job, key), datetime) else value for key in keys}
    data["fixture"] = job.source == "fixture"
    data["suggested_requirements"] = suggest_requirements(job.description)
    if db is not None:
        profile = profile_data(db)
        resumes = db.scalars(select(Resume).where(Resume.verified)).all()
    if profile is not None:
        data["match"] = match_job(job, profile, resumes)
    return data


@router.get("/jobs")
def list_jobs(db: DB, q: str = "", source: str = "", location: str = "", shortlisted: bool | None = None,
              eligibility: str = "", graduation_year: int | None = None, min_salary: int | None = None,
              sort: str = "match", limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
              include_fixture: bool = False):
    statement = select(Job)
    if not include_fixture and source != "fixture":
        statement = statement.where(Job.source != "fixture")
    if q.strip():
        search = q.strip()[:400]
        statement = statement.where(or_(Job.title.icontains(search, autoescape=True), Job.company.icontains(search, autoescape=True),
                                        Job.description.icontains(search, autoescape=True)))
    if source:
        statement = statement.where(Job.source == source)
    if location:
        statement = statement.where(Job.location.icontains(location[:200], autoescape=True))
    if shortlisted is not None:
        statement = statement.where(Job.shortlisted == shortlisted)
    if graduation_year is not None:
        statement = statement.where(Job.requirements["graduation_year"].as_integer() == graduation_year)
    if min_salary is not None:
        statement = statement.where(Job.salary_min >= min_salary)
    profile = profile_data(db)
    resumes = db.scalars(select(Resume).where(Resume.verified)).all()
    if sort == "recent" and not eligibility:
        recent = statement.order_by(func.coalesce(Job.posted_at, Job.retrieved_at).desc(), Job.id.desc())
        return [job_data(item, profile=profile, resumes=resumes)
                for item in db.scalars(recent.offset(offset).limit(limit))]
    items = [job_data(item, profile=profile, resumes=resumes) for item in db.scalars(statement.order_by(Job.retrieved_at.desc(), Job.id.desc())).all()]
    if eligibility:
        items = [item for item in items if item["match"]["eligibility"] == eligibility]
    if sort == "match":
        items.sort(key=lambda item: (item["match"]["eligibility"] != "ineligible", item["match"]["score"]), reverse=True)
    if sort == "recent":
        items.sort(key=lambda item: item["posted_at"] or item["retrieved_at"], reverse=True)
    return items[offset:offset + limit]


@router.get("/job-sources")
def list_job_sources(db: DB):
    return sorted(db.scalars(select(Job.source).where(Job.source != "fixture").distinct()).all())


@router.post("/jobs")
def import_job(payload: JobInput, db: DB):
    source = payload.source.casefold()
    if source == "fixture":
        raise HTTPException(422, "Use the dedicated fixture workflow for test listings")
    portal = listing_identity(payload.url, source)
    if portal:
        source, url = portal
        prior_canonical = canonical_url(payload.url)
        canonical = canonical_url(url)
        prior = db.scalar(select(Job).where(Job.canonical_url == canonical))
        if prior is None and prior_canonical != canonical:
            prior = db.scalar(select(Job).where(Job.canonical_url == prior_canonical, Job.source == "manual"))
        if prior and prior.source == "manual":
            prior.source = source
            prior.external_id = stable_hash(canonical)
        payload = payload.model_copy(update={"source": source, "url": url, "external_id": stable_hash(canonical)})
    try:
        item = upsert_jobs(db, [payload.model_dump()])[0]
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This listing changed during import. Refresh and retry.") from exc
    commit(db)
    return job_data(item, db)


@router.get("/jobs/{job_id}")
def get_job(job_id: int, db: DB):
    return job_data(require(db, Job, job_id), db)


@router.post("/jobs/{job_id}/shortlist")
def shortlist_job(job_id: int, payload: ShortlistInput, db: DB):
    item = require(db, Job, job_id)
    item.shortlisted = payload.shortlisted
    commit(db)
    return job_data(item, db)


@router.put("/jobs/{job_id}/requirements")
def update_requirements(job_id: int, payload: JobRequirements, db: DB):
    item = require(db, Job, job_id)
    updated = payload.model_dump()
    if item.requirements != updated:
        item.requirements = updated
        invalidate_drafts(db, Application.job_id == job_id, "Mandatory requirements changed. Prepare the application again.")
    commit(db)
    return job_data(item, db)


@router.get("/jobs/{job_id}/research")
def get_research(job_id: int, db: DB):
    job = require(db, Job, job_id)
    item = db.scalar(select(CompanyResearch).where(CompanyResearch.job_id == job_id))
    research = {key: getattr(item, key) for key in ResearchInput.model_fields} if item else ResearchInput().model_dump()
    return {**research, "company": job.company, "listing_url": job.url, "source": job.source, "risks": job_risks(job),
            "observed_facts": [f"Listed employer: {job.company}", f"Listed role: {job.title}", *([f"Listed location: {job.location}"] if job.location else [])]}


@router.put("/jobs/{job_id}/research")
def set_research(job_id: int, payload: ResearchInput, db: DB):
    require(db, Job, job_id)
    item = db.scalar(select(CompanyResearch).where(CompanyResearch.job_id == job_id))
    if not item:
        item = CompanyResearch(job_id=job_id)
        db.add(item)
    for key, value in payload.model_dump().items():
        setattr(item, key, value)
    commit(db)
    return get_research(job_id, db)


def resume_data(resume: Resume) -> dict:
    return {"id": resume.id, "title": resume.title, "text": resume.text, "verified": resume.verified,
            "version": resume.version, "source_resume_id": resume.source_resume_id, "created_at": aware(resume.created_at),
            "updated_at": aware(resume.updated_at)}


def save_resume(db: Session, payload: ResumeInput, resume: Resume | None = None, source_resume_id: int | None = None) -> Resume:
    if resume is None:
        resume = Resume(**payload.model_dump(), source_resume_id=source_resume_id, version=1)
        db.add(resume)
        db.flush()
    elif all(getattr(resume, key) == value for key, value in payload.model_dump().items()):
        return resume
    else:
        for key, value in payload.model_dump().items():
            setattr(resume, key, value)
        resume.version += 1
        for app in db.scalars(select(Application).where(Application.status.in_(APPROVAL_STATES))).all():
            if app.content.get("resume_id") != resume.id:
                continue
            app.approved_hash = ""
            app.content = {**app.content, "stale": True}
            app.content_hash = stable_hash(app.content)
            record_transition(db, app, "requires_information", "Resume changed. Prepare the application again.")
    resume.versions.append(ResumeVersion(version=resume.version, **payload.model_dump()))
    commit(db)
    return resume


def parse_resume(filename: str, data: bytes) -> str:
    name = filename.casefold()
    text = ""
    if name.endswith(".pdf") and data.startswith(b"%PDF-"):
        with fitz.open(stream=data, filetype="pdf") as document:
            if document.needs_pass or document.page_count > 30:
                raise ValueError("Use an unencrypted PDF with at most 30 pages")
            pages = []
            scanned = 0
            for page in document:
                page_text = page.get_text(sort=True)
                if sum(character.isalnum() for character in page_text) < 18 and page.get_image_info():
                    scanned += 1
                    if scanned > 8:
                        raise ValueError("A resume can include up to eight scanned pages. Trim it before importing.")
                    page_text = read_scanned_page(page) or page_text
                pages.append(page_text)
            text = "\n".join(pages)
    elif name.endswith(".docx") and data.startswith(b"PK\x03\x04"):
        with ZipFile(BytesIO(data)) as archive:
            members = archive.infolist()
            if len(members) > 300 or sum(member.file_size for member in members) > 24_000_000:
                raise ValueError("DOCX expands beyond the extraction limit")
            if any(member.flag_bits & 1 for member in members):
                raise ValueError("Encrypted DOCX is unsupported")
        document = Document(BytesIO(data))
        text = "\n".join([*(paragraph.text for paragraph in document.paragraphs),
                           *(" | ".join(cell.text for cell in row.cells) for table in document.tables for row in table.rows)])
    elif name.endswith(".txt"):
        text = data.decode("utf-8-sig")
    else:
        raise ValueError("Upload a valid PDF, DOCX, or UTF-8 TXT resume")
    text = "".join(ch for ch in text if ch in "\n\t" or not unicodedata.category(ch).startswith("C")).strip()
    if not text:
        raise ValueError("No readable text was found. Try a clearer scan, a PDF with selectable text, or a DOCX or TXT copy.")
    if len(text) > 100_000:
        raise ValueError("Resume text exceeds 100,000 characters")
    return text


def resume_extraction(text: str) -> dict:
    emails = list(dict.fromkeys(re.findall(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text)))
    phones = []
    for match in re.finditer(r"(?<![\w\d])(?:\+?\d{1,3}[ .-])?(?:\(\d{2,5}\)[ .-]?)?\d(?:[ .-]?\d){9,14}(?![\w\d])", text):
        value = match.group()
        if 10 <= sum(char.isdecimal() for char in value) <= 15 and value not in phones:
            phones.append(value)
    links = list(dict.fromkeys(value.rstrip(".,;)") for value in re.findall(
        r"(?i)(?:https?://|(?:www\.)?(?:linkedin\.com/in/|github\.com/))[^\s<>|]+", text
    )))
    name_candidate = ""
    for line in text.splitlines()[:5]:
        words = line.strip().split()
        normalized = [word.strip(".-'’") for word in words]
        if (2 <= len(words) <= 5 and all(word.replace("-", "").replace("'", "").replace("’", "").isalpha() for word in normalized)
                and not set(word.casefold() for word in normalized) & {"resume", "curriculum", "vitae", "engineer", "developer", "education", "summary", "experience"}):
            name_candidate = line.strip()[:160]
            break
    sections: dict[str, list[str]] = {}
    current = None
    section_pattern = re.compile(r"^(education|(?:personal |academic )?projects|(?:work |professional |relevant )?experience|internships?|certifications?|(?:technical |core )?skills|(?:professional )?summary|awards|publications)(?:\s*:\s*(.*))?$", re.IGNORECASE)
    for line in text.splitlines():
        clean = line.strip().strip("•").strip()
        match = section_pattern.fullmatch(clean)
        if match:
            current = match.group(1).casefold()
            sections.setdefault(current, [])
            if match.group(2):
                sections[current].append(match.group(2))
        elif current and clean and len(sections[current]) < 50:
            sections[current].append(clean[:500])
    return {"name_candidate": name_candidate, "emails": emails[:10], "phones": phones[:10], "links": links[:15],
            "skills": [skill for skill in SUGGESTED_SKILLS if contains_term(text, skill)], "sections": sections, "verification_required": True}


@router.get("/resumes")
def list_resumes(db: DB):
    return [resume_data(item) for item in db.scalars(select(Resume).order_by(Resume.updated_at.desc())).all()]


def extract_resume_file(file: UploadFile, title: str) -> dict:
    data = file.file.read(8_000_001)
    if len(data) > 8_000_000:
        raise HTTPException(413, "Resume size exceeds 8 MB")
    filename = file.filename or "resume"
    try:
        text = parse_resume(filename, data)
    except (ValueError, UnicodeError, RuntimeError, BadZipFile, KeyError, OSError) as exc:
        raise HTTPException(422, str(exc) if type(exc) is ValueError else "Could not read this resume file") from exc
    fallback_title = filename.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0][:150] or "Resume"
    return {"title": title.strip() or fallback_title, "text": text, "extraction": resume_extraction(text)}


@router.post("/resumes/extract")
def preview_resume(file: Annotated[UploadFile, File()], title: Annotated[str, Form(max_length=150)] = ""):
    return extract_resume_file(file, title)


@router.post("/resumes/manual")
def create_resume(payload: ResumeInput, db: DB):
    return resume_data(save_resume(db, payload))


@router.post("/resumes")
def upload_resume(db: DB, file: Annotated[UploadFile, File()], title: Annotated[str, Form(max_length=150)] = ""):
    extracted = extract_resume_file(file, title)
    resume = save_resume(db, ResumeInput(title=extracted["title"], text=extracted["text"]))
    return {**resume_data(resume), "extraction": extracted["extraction"]}


@router.get("/resumes/{resume_id}")
def get_resume(resume_id: int, db: DB):
    resume = require(db, Resume, resume_id)
    return {**resume_data(resume), "extraction": resume_extraction(resume.text)}


@router.post("/resumes/{resume_id}/profile-draft")
def draft_profile_from_resume(resume_id: int, db: DB):
    resume = require(db, Resume, resume_id)
    if not resume.verified:
        raise HTTPException(409, "Review and verify the resume before copying details to your profile.")
    extracted = resume_extraction(resume.text)
    original = profile_data(db)
    updated = {**original}
    for field, candidates in (
        ("name", [extracted["name_candidate"]]), ("email", extracted["emails"]), ("phone", extracted["phones"]),
    ):
        if not original[field] and len(candidates) == 1 and candidates[0]:
            updated[field] = candidates[0]
    existing_skills = {skill.casefold() for skill in original["skills"]}
    updated["skills"] = (original["skills"] + [
        skill for skill in extracted["skills"] if skill.casefold() not in existing_skills
    ])[:180]
    if updated == original:
        return {"changed": False}
    set_profile(ProfileData.model_validate({**updated, "verified": False}), db)
    return {"changed": True}


@router.put("/resumes/{resume_id}")
def update_resume(resume_id: int, payload: ResumeInput, db: DB):
    return resume_data(save_resume(db, payload, require(db, Resume, resume_id)))


@router.get("/resumes/{resume_id}/versions")
def resume_versions(resume_id: int, db: DB):
    resume = require(db, Resume, resume_id)
    return [{"version": item.version, "title": item.title, "text": item.text, "verified": item.verified,
             "created_at": aware(item.created_at)} for item in resume.versions]


def tailor_resume(text: str, job: Job) -> str:
    terms = f"{job.title} {job.description} {' '.join((job.requirements or {}).get('skills', []))}"
    lines = text.splitlines()
    for index, line in enumerate(lines):
        skill_line = re.match(r"^(\s*(?:technical )?skills\s*:\s*)(.+)$", line, re.IGNORECASE)
        if skill_line:
            skills = [item.strip() for item in skill_line.group(2).split(",")]
            if len(skills) > 1 and all(skills):
                skills.sort(key=lambda skill: contains_term(terms, skill), reverse=True)
                lines[index] = skill_line.group(1) + ", ".join(skills)
    return "\n".join(lines)


@router.post("/resumes/{resume_id}/tailor")
def create_tailored_resume(resume_id: int, payload: TailorInput, db: DB):
    resume = require(db, Resume, resume_id)
    job = require(db, Job, payload.job_id)
    if not resume.verified:
        raise HTTPException(409, "Verify the master resume before tailoring it")
    text = tailor_resume(resume.text, job)
    title = f"{job.title} · {job.company}"[:150]
    existing = db.scalar(select(Resume).where(Resume.source_resume_id == resume_id, Resume.title == title, Resume.text == text))
    if existing:
        return resume_data(existing)
    return resume_data(save_resume(db, ResumeInput(title=title, text=text, verified=True), source_resume_id=resume_id))


def document_bytes(text: str, format: str, title: str = "Resume") -> bytes:
    target = BytesIO()
    text = "".join(ch for ch in text if ch in "\n\t" or not unicodedata.category(ch).startswith("C"))
    if format == "docx":
        document = Document()
        document.core_properties.title = title
        style = document.styles["Normal"]
        style.font.name = "Calibri"
        for line in text.splitlines():
            if line.strip():
                document.add_paragraph(line)
        document.save(target)
    elif format == "pdf":
        blocks = "".join(f"<p>{escape(line)}</p>" for line in text.splitlines() if line.strip())
        story = fitz.Story(html=blocks, user_css="body { font-family: sans-serif; font-size: 10pt; } p { margin: 0 0 5pt; overflow-wrap: anywhere; }")
        a4 = fitz.paper_rect("a4")
        margin = a4 + (42, 42, -42, -42)
        writer = fitz.DocumentWriter(target)
        for _ in range(60):
            device = writer.begin_page(a4)
            more, filled = story.place(margin)
            story.draw(device)
            writer.end_page()
            if not more:
                break
            if filled.is_empty:
                writer.close()
                raise ValueError("Document includes a line too large to render")
        else:
            writer.close()
            raise ValueError("Document exceeds the 60-page export limit")
        writer.close()
    else:
        raise HTTPException(404, "Choose PDF or DOCX")
    return target.getvalue()


def file_response(text: str, format: str, title: str):
    if not text:
        raise HTTPException(409, "This document has no content")
    media_type = "application/pdf" if format == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "-", title).strip("-")[:70] or "document"
    try:
        binary = document_bytes(text, format, title)
    except ValueError as exc:
        raise HTTPException(422, "This document could not be rendered within the export limits") from exc
    return Response(binary, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{safe_title}.{format}"', "Cache-Control": "no-store"})


@router.get("/resumes/{resume_id}/{format}")
def export_resume(resume_id: int, format: str, db: DB):
    resume = require(db, Resume, resume_id)
    return file_response(resume.text, format, resume.title)


@router.get("/answers")
def list_answers(db: DB):
    return [answer_data(item) for item in db.scalars(select(VerifiedAnswer).order_by(VerifiedAnswer.updated_at.desc())).all()]


def answer_data(item: VerifiedAnswer):
    return {"id": item.id, "question": item.question, "answer": item.answer, "sensitive": item.sensitive,
            "updated_at": aware(item.updated_at)}


@router.post("/answers")
def save_answer(payload: AnswerInput, db: DB):
    answer = db.scalar(select(VerifiedAnswer).where(func.lower(VerifiedAnswer.question) == payload.question.casefold()))
    values = {**payload.model_dump(), "sensitive": payload.sensitive or bool(SENSITIVE_PATTERN.search(payload.question))}
    if answer is None:
        answer = VerifiedAnswer(**values)
        db.add(answer)
    elif any(getattr(answer, key) != value for key, value in values.items()):
        previous_question = answer.question
        for key, value in values.items():
            setattr(answer, key, value)
        invalidate_drafts(db, Application.id > 0, "A verified answer changed. Prepare the application again.",
                          answer_question=previous_question)
    commit(db)
    return answer_data(answer)


@router.delete("/answers/{answer_id}")
def delete_answer(answer_id: int, db: DB):
    answer = require(db, VerifiedAnswer, answer_id)
    db.delete(answer)
    invalidate_drafts(db, Application.id > 0, "A verified answer was removed. Prepare the application again.",
                      answer_question=answer.question)
    commit(db)
    return Response(status_code=204)


def record_transition(db: Session, application: Application, status: str, note: str = "", reference: str = "", evidence: str = ""):
    if reference:
        application.reference = reference
    application.status = status
    application.updated_at = utcnow()
    application.events.append(ApplicationEvent(status=status, note=note, reference=reference, evidence=evidence))
    db.add(application)


def application_data(application: Application) -> dict:
    timeline = [{"id": event.id, "status": event.status, "note": event.note, "reference": event.reference,
                 "evidence": event.evidence, "created_at": aware(event.created_at)} for event in application.events]
    approvals = [{"id": approval.id, "decision": approval.decision, "content_hash": approval.content_hash,
                  "created_at": aware(approval.created_at)} for approval in application.approvals]
    return {"id": application.id, "job_id": application.job_id, "job": job_data(application.job),
            "status": application.status, "content": application.content, "content_hash": application.content_hash,
            "approved_hash": application.approved_hash, "timeline": timeline, "approval_history": approvals,
            "available_transitions": sorted(TRANSITIONS.get(application.status, set())),
            "reference": application.reference, "created_at": aware(application.created_at), "updated_at": aware(application.updated_at)}


def build_application_content(job: Job, profile: dict, resume: Resume | None) -> dict:
    content_needs = []
    if not profile["verified"]:
        content_needs.append("Verify the candidate profile.")
    candidate = {key: profile[key] for key in ("name", "email", "phone", "location")} if profile["verified"] else {}
    if not candidate.get("name") or not candidate.get("email"):
        content_needs.append("Confirm the candidate's name and email.")
    if resume is None:
        content_needs.append("Upload and verify a master resume.")
    match = match_job(job, profile, [resume] if resume else [])
    relevant_facts = [item for item in match["matching_skills"] if resume and contains_term(resume.text, item)]
    first = f"Dear {job.company} hiring team,\n\nI would like to be considered for the {job.title} role."
    middle = f" My relevant skills include {', '.join(relevant_facts[:5])}." if relevant_facts else ""
    last = " I welcome the opportunity to discuss the role and share examples of my work.\n\nThank you for your consideration."
    signature = f"\n\n{candidate['name']}" if candidate.get("name") else ""
    introduction = profile["summary"] if profile["verified"] else ""
    reusable = {"Professional introduction": introduction} if introduction else {}
    if profile["verified"]:
        preferences = profile["preferences"]
        for key, question in (("availability", "Earliest start date"), ("internship_duration", "Internship duration")):
            if preferences.get(key):
                reusable[question] = str(preferences[key])
        if isinstance(preferences.get("relocate"), bool):
            reusable["Open to relocation"] = "Yes" if preferences["relocate"] else "No"
    return {
        "candidate": candidate, "resume_text": tailor_resume(resume.text, job) if resume else "",
        "cover_letter": first + middle + last + signature, "answers": reusable,
        "requires_information": content_needs, "resume_id": resume.id if resume else None,
        "resume_version": resume.version if resume else None, "job_url": job.url,
        "risks": match["risks"], "eligibility": match["eligibility"],
    }


def fixture_content(job: Job) -> dict:
    return {
        "candidate": {"name": "CareerPilot Test Candidate", "email": "fixture@example.invalid", "phone": "+1 202 555 0100", "location": "Test City"},
        "resume_text": "CareerPilot Test Candidate\nSynthetic resume for local browser testing\nSkills: Python, SQL",
        "cover_letter": "Synthetic cover letter for the CareerPilot local browser fixture.",
        "answers": {"Professional introduction": "I am a synthetic candidate used for local application testing."},
        "requires_information": [], "resume_id": None, "resume_version": None, "job_url": job.url,
        "risks": [], "eligibility": "eligible", "test_fixture": True,
    }


def prepare_job(job_id: int, db: Session, *, only_new=False, resume_id: int | None = None) -> dict:
    job = require(db, Job, job_id)
    application = db.scalar(select(Application).where(Application.job_id == job_id))
    if application and (only_new or application.status in SUBMITTED_STATES):
        return application_data(application)
    if job.source == "fixture":
        content = fixture_content(job)
        unchanged = application and application.content == content
    else:
        profile = profile_data(db)
        if match_job(job, profile)["eligibility"] == "ineligible":
            raise HTTPException(409, "This listing is closed or has an incompatible mandatory requirement")
        resumes = db.scalars(select(Resume).where(Resume.verified)).all()
        resume = next((r for r in resumes if r.id == resume_id and r.source_resume_id is None), None) if resume_id else best_resume(job, resumes)
        if resume_id and not resume:
            raise HTTPException(409, "The selected master resume needs verification")
        # Attach screening answers individually during review to avoid sharing unrelated candidate information.
        content = build_application_content(job, profile, resume)
        routine_questions = ("Earliest start date", "Internship duration", "Open to relocation")
        for answer in db.scalars(select(VerifiedAnswer).where(VerifiedAnswer.question.in_(routine_questions),
                                                              VerifiedAnswer.sensitive.is_(False))):
            content["answers"][answer.question] = answer.answer
        content["generation_hash"] = stable_hash(content)
        unchanged = application and not application.content.get("stale") and application.content.get("generation_hash") == content["generation_hash"]
    digest = stable_hash(content)
    if unchanged and application.status != "approval_rejected":
        return application_data(application)
    if application is None:
        application = Application(job=job, status="discovered", content=content, content_hash=digest, approved_hash="")
        record_transition(db, application, "discovered", "Job imported")
        record_transition(db, application, "analyzed", "Matching and eligibility assessed")
        if job.shortlisted:
            record_transition(db, application, "shortlisted", "Opportunity shortlisted")
    else:
        application.content = content
        application.content_hash = digest
        application.approved_hash = ""
    record_transition(db, application, "documents_prepared", "Application draft generated from candidate records")
    record_transition(db, application, "requires_information" if content["requires_information"] else "awaiting_approval",
                      "Application ready for user review" if not content["requires_information"] else "Additional verified information is required")
    commit(db)
    return application_data(application)


@router.post("/jobs/{job_id}/prepare")
def prepare_job_route(job_id: int, db: DB):
    return prepare_job(job_id, db)


@router.get("/applications")
def list_applications(db: DB, status: str = "", limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
                      include_fixture: bool = True):
    statement = select(Application).options(joinedload(Application.job), selectinload(Application.events), selectinload(Application.approvals))
    if status:
        statement = statement.where(Application.status == status)
    if not include_fixture:
        statement = statement.where(Application.job.has(Job.source != "fixture"))
    return [application_data(item) for item in db.scalars(statement.order_by(Application.updated_at.desc()).offset(offset).limit(limit)).all()]


@router.get("/applications/{application_id}")
def get_application(application_id: int, db: DB):
    return application_data(require(db, Application, application_id))


@router.patch("/applications/{application_id}")
def edit_application(application_id: int, payload: ApplicationEdit, db: DB):
    application = require(db, Application, application_id)
    if application.job.source == "fixture":
        raise HTTPException(409, "The local browser fixture uses fixed synthetic data")
    if application.content_hash != payload.content_hash:
        raise HTTPException(409, "Application content changed. Refresh before editing.")
    if application.status not in APPROVAL_STATES or application.content.get("stale"):
        raise HTTPException(409, "Prepare a current draft before editing this application")
    edited = payload.model_dump(exclude_none=True, exclude={"content_hash"})
    if len(json.dumps(edited)) > 65_000:
        raise HTTPException(422, "Application answers exceed the content limit")
    application.content = {**application.content, **edited}
    digest = stable_hash(application.content)
    if digest != application.content_hash:
        application.content_hash = digest
        application.approved_hash = ""
        record_transition(db, application, "awaiting_approval", "Application documents or answers edited. Approval is required again.")
        commit(db)
    return application_data(application)


@router.post("/applications/{application_id}/answers/{answer_id}")
def attach_answer(application_id: int, answer_id: int, payload: ApproveInput, db: DB):
    application = require(db, Application, application_id)
    answer = require(db, VerifiedAnswer, answer_id)
    if application.content_hash != payload.content_hash or application.status not in APPROVAL_STATES or application.content.get("stale"):
        raise HTTPException(409, "Review the current application before adding a verified answer")
    if application.job.source == "fixture":
        raise HTTPException(409, "The local browser fixture uses fixed synthetic data")
    attached = {**application.content.get("answers", {}), answer.question: answer.answer}
    sensitive = set(application.content.get("sensitive_questions", []))
    if answer.sensitive:
        sensitive.add(answer.question)
    updated = {**application.content, "answers": attached, "sensitive_questions": sorted(sensitive)}
    digest = stable_hash(updated)
    if digest != application.content_hash:
        application.content = updated
        application.content_hash = digest
        application.approved_hash = ""
        record_transition(db, application, "awaiting_approval", "A verified answer was added. Approval is required again.")
        commit(db)
    return application_data(application)


def enforce_current_content(db: Session, application: Application) -> None:
    content = application.content
    if application.job.source == "fixture":
        if content != fixture_content(application.job) or stable_hash(content) != application.content_hash:
            raise HTTPException(409, "The test application must use the original synthetic content")
        return
    profile = profile_data(db)
    resume = db.get(Resume, content.get("resume_id")) if content.get("resume_id") else None
    candidate = content.get("candidate", {})
    if content.get("stale") or not profile["verified"] or not resume or not resume.verified or resume.version != content.get("resume_version"):
        raise HTTPException(409, "Re-prepare using a verified candidate profile and verified master resume")
    if not candidate.get("name") or not candidate.get("email") or content.get("requires_information"):
        raise HTTPException(409, "Resolve missing candidate information before approval")
    if match_job(application.job, profile)["eligibility"] == "ineligible":
        raise HTTPException(409, "This listing is no longer eligible for application")
    if stable_hash(content) != application.content_hash:
        raise HTTPException(409, "Stored application content has changed and requires review")


def approve_one(db: Session, application: Application, payload: ApproveInput):
    if application.content_hash != payload.content_hash:
        raise HTTPException(409, "Application content changed. Review the new version before approval.")
    if application.status == "approved" and application.approved_hash == payload.content_hash:
        return
    if application.status != "awaiting_approval":
        raise HTTPException(409, "This application is not awaiting approval")
    enforce_current_content(db, application)
    sensitive_questions = set(application.content.get("sensitive_questions", []))
    if not payload.confirm_sensitive and any(question in sensitive_questions or SENSITIVE_PATTERN.search(question)
                                             for question in application.content.get("answers", {})):
        raise HTTPException(409, "Explicitly confirm the sensitive answers before approving")
    application.approved_hash = payload.content_hash
    application.approvals.append(Approval(content_hash=payload.content_hash, decision="approved", content=application.content))
    record_transition(db, application, "approved", "User approved this exact version of the application")


@router.post("/applications/{application_id}/approve")
def approve_application(application_id: int, payload: ApproveInput, db: DB):
    application = require(db, Application, application_id)
    approve_one(db, application, payload)
    commit(db)
    return application_data(application)


@router.post("/applications/approve-batch")
def approve_applications(payload: BatchApproveInput, db: DB):
    applications = []
    for identifier, digest in payload.approvals.items():
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise HTTPException(422, "A batch approval content hash is invalid")
        application = require(db, Application, identifier)
        approve_one(db, application, ApproveInput(content_hash=digest, confirm_sensitive=payload.confirm_sensitive))
        applications.append(application)
    commit(db)
    return [application_data(item) for item in applications]


@router.post("/applications/{application_id}/reject")
def reject_application(application_id: int, db: DB):
    application = require(db, Application, application_id)
    if application.status == "approval_rejected":
        return application_data(application)
    if application.status not in APPROVAL_STATES:
        raise HTTPException(409, "This application's approval cannot be rejected at its current stage")
    application.approved_hash = ""
    application.approvals.append(Approval(content_hash=application.content_hash, decision="rejected", content=application.content))
    record_transition(db, application, "approval_rejected", "User declined this version of the application")
    commit(db)
    return application_data(application)


@router.post("/applications/{application_id}/transition")
def manual_transition(application_id: int, payload: TransitionInput, db: DB):
    application = require(db, Application, application_id)
    target = payload.status.casefold()
    if target == application.status:
        return application_data(application)
    if target not in TRANSITIONS.get(application.status, set()):
        raise HTTPException(409, f"Cannot move an application from {application.status} to {target}")
    if target in {"form_preparation", "ready_for_submission", "submitted"}:
        enforce_current_content(db, application)
        if application.approved_hash != application.content_hash:
            raise HTTPException(409, "Approve the current application content before continuing")
    if target in {"submitted", "confirmation_received", "under_review", "assessment", "interview", "offer", "rejected"} and not payload.evidence:
        raise HTTPException(422, "Add evidence for the employer's application status")
    if target == "submitted" and not payload.reference:
        raise HTTPException(422, "Enter the employer's application reference to record a manual submission")
    if target == "submitted" and application.job.source == "fixture":
        raise HTTPException(409, "Run the local browser fixture to verify a synthetic submission")
    record_transition(db, application, target, payload.note, payload.reference, payload.evidence)
    commit(db)
    return application_data(application)


@router.get("/applications/{application_id}/documents/{kind}/{format}")
def export_application_document(application_id: int, kind: str, format: str, db: DB):
    application = require(db, Application, application_id)
    field = {"resume": "resume_text", "cover-letter": "cover_letter"}.get(kind)
    if field is None:
        raise HTTPException(404, "Document not found")
    return file_response(application.content.get(field, ""), format, f"{application.job.company}-{kind}")


FORM_URLS = {
    "https://infergent.com/careers/ai-fullstack-engineering-intern",
    "https://careers.codfleet.com/careers/ai-ml-intern-product-ai-r-d-intern-codfleet-in-a8a5",
}
FORM_STAGES = {"approved", "form_preparation", "ready_for_submission"}
LEVER_POSTING = re.compile(r"https://jobs(?:\.eu)?\.lever\.co/[\w-]+/[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", re.ASCII)


def form_destination(url: str, source: str) -> str | None:
    if url in FORM_URLS:
        return url
    if source == "lever" and LEVER_POSTING.fullmatch(url):
        return url + "/apply"
    return None


def form_preparation_enabled(db: Session) -> bool:
    from .automation.models import AutomationControl

    control = db.get(AutomationControl, 1)
    return not control or not (control.paused or control.emergency_stopped)


@router.get("/approved-forms")
def approved_forms(db: DB):
    if not form_preparation_enabled(db):
        return []
    rows = db.execute(select(Job.url, Job.source, Application.approved_hash).join(Application).where(
        or_(Job.url.in_(FORM_URLS), Job.source == "lever"), Job.expired.is_(False), Application.status.in_(FORM_STAGES),
        Application.content_hash == Application.approved_hash))
    return [{"url": dest, "version": digest} for url, source, digest in rows if (dest := form_destination(url, source))]


@router.get("/approved-form")
def approved_form(url: str, db: DB):
    listing = url.removesuffix("/apply") if url.endswith("/apply") else url
    if url not in FORM_URLS and not (url.endswith("/apply") and LEVER_POSTING.fullmatch(listing)):
        raise HTTPException(404, "This form uses manual entry")
    if not form_preparation_enabled(db):
        raise HTTPException(409, "Form preparation is paused")
    app = db.scalar(select(Application).join(Job).where(Job.url == listing))
    if not app or app.status not in FORM_STAGES:
        raise HTTPException(409, "An approved application for this opening is required")
    if (app.approved_hash != app.content_hash or app.content.get("job_url") != listing
            or form_destination(listing, app.job.source) != url):
        raise HTTPException(409, "Application changed since approval")
    enforce_current_content(db, app)
    content = app.content
    pdf = file_response(content["resume_text"], "pdf", "Resume")
    return {"url": url, "version": app.approved_hash, "candidate": content["candidate"],
            "cover_letter": content["cover_letter"], "start_date": content["answers"].get("Earliest start date", ""),
            "resume": base64.b64encode(pdf.body).decode("ascii")}


def interaction_data(item: RecruiterInteraction, duplicate: bool = False) -> dict:
    return {"id": item.id, "kind": item.kind, "message": item.message, "created_at": aware(item.created_at), "duplicate": duplicate}


def recruiter_data(item: Recruiter) -> dict:
    data = {key: getattr(item, key) for key in RecruiterInput.model_fields}
    return {**data, "id": item.id, "follow_up_at": aware(item.follow_up_at), "created_at": aware(item.created_at),
            "interactions": [interaction_data(interaction) for interaction in item.interactions]}


@router.get("/recruiters")
def list_recruiters(db: DB):
    items = db.scalars(select(Recruiter).options(selectinload(Recruiter.interactions)).order_by(Recruiter.updated_at.desc())).all()
    return [recruiter_data(item) for item in items]


@router.post("/recruiters")
def create_recruiter(payload: RecruiterInput, db: DB):
    recruiter_source(payload.contact, payload.source)
    existing = db.scalar(select(Recruiter).where(func.lower(Recruiter.name) == payload.name.casefold(), func.lower(Recruiter.company) == payload.company.casefold()))
    if existing:
        raise HTTPException(409, "A recruiter with this name and company already exists")
    item = Recruiter(**payload.model_dump())
    db.add(item)
    commit(db)
    return recruiter_data(item)


@router.put("/recruiters/{recruiter_id}")
def edit_recruiter(recruiter_id: int, payload: RecruiterInput, db: DB):
    recruiter_source(payload.contact, payload.source)
    item = require(db, Recruiter, recruiter_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, key, value)
    commit(db)
    return recruiter_data(item)


def recruiter_draft(recruiter_id: int, db: Session, payload: RecruiterDraftInput | None = None) -> dict:
    payload = payload or RecruiterDraftInput()
    item = require(db, Recruiter, recruiter_id)
    profile = profile_data(db)
    job = require(db, Job, payload.job_id) if payload.job_id else None
    if job and job.company.casefold() != item.company.casefold():
        raise HTTPException(422, "Choose a job from the recruiter's company")
    role = f"the {job.title} opening" if job else "opportunities"
    signature = f"\n\n{profile['name']}" if profile["verified"] and profile["name"] else ""
    greeting = f"Hi {item.name},\n\n"
    if payload.kind == "follow_up":
        text = f"I’m reaching out about {role} at {item.company}. If there's an update or a preferred way to share my background, I'd appreciate your guidance. Thank you for your time."
    elif payload.kind == "connection":
        text = f"I'm interested in {role} at {item.company} and would appreciate the chance to connect."
    elif payload.kind == "internship_inquiry":
        text = f"I’m looking for an internship at {item.company}. Could you point me toward the right team or application for {role}?"
    elif payload.kind == "referral":
        text = f"I’m considering {role} at {item.company}. If the fit looks right, would you be open to discussing a referral?"
    elif payload.kind == "inmail":
        text = f"I came across {role} at {item.company}. What is the team looking for in an early-career applicant?"
    else:
        text = f"I’m interested in {role} at {item.company}. I’d welcome a conversation about your hiring needs and the best way to introduce my background. Thank you for considering my note."
    if job and profile["verified"] and payload.kind in {"introduction", "inmail", "referral"}:
        skills = [s for s in profile["skills"] if contains_term(job.description, s)]
        if skills:
            text += f" My background includes {', '.join(skills[:3])}."
    message = greeting + text + signature
    digest = stable_hash([payload.kind, message])
    for entry in item.interactions:
        if entry.content_hash == digest:
            return interaction_data(entry, duplicate=True)
    entry = RecruiterInteraction(kind=payload.kind, message=message, content_hash=digest)
    item.interactions.append(entry)
    db.add(WorkspaceDraft(source_key=f"outreach:{stable_hash([item.id, digest])}", kind=payload.kind, body=message,
                          recruiter_id=item.id, job_id=payload.job_id))
    item.updated_at = utcnow()
    commit(db)
    return interaction_data(entry)


@router.post("/recruiters/{recruiter_id}/draft")
def recruiter_draft_route(recruiter_id: int, db: DB, payload: RecruiterDraftInput | None = None):
    return recruiter_draft(recruiter_id, db, payload)


def interview_data(item: Interview) -> dict:
    return {"id": item.id, "application_id": item.application_id, "title": item.title, "scheduled_at": aware(item.scheduled_at),
            "kind": item.kind, "notes": item.notes, "preparation": item.preparation, "completed": item.completed,
            "created_at": aware(item.created_at), "updated_at": aware(item.updated_at)}


@router.get("/interviews")
def list_interviews(db: DB):
    items = db.scalars(select(Interview).order_by(Interview.scheduled_at.is_(None), Interview.scheduled_at.asc(), Interview.id.desc())).all()
    return [interview_data(item) for item in items]


@router.post("/interviews")
def create_interview(payload: InterviewInput, db: DB):
    if payload.application_id is not None:
        require(db, Application, payload.application_id)
    item = Interview(**payload.model_dump())
    db.add(item)
    commit(db)
    return interview_data(item)


@router.put("/interviews/{interview_id}")
def edit_interview(interview_id: int, payload: InterviewInput, db: DB):
    if payload.application_id is not None:
        require(db, Application, payload.application_id)
    item = require(db, Interview, interview_id)
    for key, value in payload.model_dump().items():
        setattr(item, key, value)
    commit(db)
    return interview_data(item)


def interview_prepare(interview_id: int, db: Session) -> dict:
    item = require(db, Interview, interview_id)
    profile = profile_data(db)
    job = item.application.job if item.application else None
    role = job.title if job else item.title
    match = match_job(job, profile) if job else {}
    skills = match.get("matching_skills", []) if profile["verified"] else []
    missing = match.get("missing_skills", [])
    projects = match.get("relevant_projects", []) if profile["verified"] else []
    company = get_research(job.id, db) if job else None
    intro = profile["summary"] if profile["verified"] and profile["summary"] else "Prepare a 60-second summary that connects one verified project or experience to the role."
    item.preparation = {
        "introduction": intro,
        "technical": [f"How have you used {skill}? Walk through the approach, trade-offs, and validation." for skill in skills[:6]] or
                     [f"Which technical decision from a past project would you discuss for {role}? Explain how you evaluated alternatives."],
        "behavioral": [f"What interests you about {role}?", "Describe a time you changed your approach based on feedback.",
                       "Describe a trade-off you made under a deadline. How did you communicate the result?"],
        "projects": [f"Explain the problem, your contribution and verified outcome for {project.get('name', project.get('title', 'this project')) if isinstance(project, dict) else project}." for project in projects],
        "study_plan": [*(f"Review fundamentals and practise an example for {skill}." for skill in missing[:5]),
                       "Rehearse your introduction and two short examples using the situation, task, action and result format.",
                       "Review the official job listing and prepare two substantive questions for the interviewer."],
        "company": company,
    }
    commit(db)
    return interview_data(item)


@router.post("/interviews/{interview_id}/prepare")
def interview_prepare_route(interview_id: int, db: DB):
    return interview_prepare(interview_id, db)


@router.put("/interviews/{interview_id}/progress")
def interview_progress(interview_id: int, payload: ProgressInput, db: DB):
    item = require(db, Interview, interview_id)
    item.completed = list(dict.fromkeys(payload.completed))
    commit(db)
    return interview_data(item)


@router.get("/saved-searches")
def list_saved_searches(db: DB):
    return [{"id": item.id, "name": item.name, "filters": item.filters} for item in db.scalars(select(SavedSearch).order_by(SavedSearch.name)).all()]


@router.post("/saved-searches")
def add_saved_search(payload: SavedSearchInput, db: DB):
    item = SavedSearch(**payload.model_dump())
    db.add(item)
    commit(db)
    return {"id": item.id, "name": item.name, "filters": item.filters}


@router.delete("/saved-searches/{search_id}")
def remove_saved_search(search_id: int, db: DB):
    db.delete(require(db, SavedSearch, search_id))
    commit(db)
    return Response(status_code=204)


@router.get("/analytics")
def analytics(db: DB):
    profile = profile_data(db)
    jobs = db.scalars(select(Job).where(Job.source != "fixture")).all()
    applications = db.scalars(select(Application).join(Application.job).where(Job.source != "fixture")
                              .options(joinedload(Application.job), selectinload(Application.events))).all()
    interviews = db.scalars(select(Interview).where(or_(Interview.application_id.is_(None),
                                                       Interview.application.has(Application.job.has(Job.source != "fixture"))))).all()
    scheduled_applications = {item.application_id for item in interviews}
    interview_count = len(interviews)
    by_status: dict[str, int] = {}
    by_source: dict[str, int] = {}
    source_stats = {}
    missing_skills: dict[str, int] = {}
    role_stats: dict[str, dict] = {}
    company_stats: dict[str, dict] = {}
    resume_stats: dict[int, dict] = {}
    today = utcnow().date()
    daily = {(today - timedelta(days=days)).isoformat(): {"date": (today - timedelta(days=days)).isoformat(),
             "discovered": 0, "prepared": 0, "submitted": 0, "interviews": 0} for days in reversed(range(30))}
    eligible = 0
    for job in jobs:
        match = match_job(job, profile)
        eligible += match["eligibility"] == "eligible"
        for skill in match["missing_skills"]:
            missing_skills[skill] = missing_skills.get(skill, 0) + 1
        by_source[job.source] = by_source.get(job.source, 0) + 1
        date = aware(job.created_at).date().isoformat()
        if date in daily:
            daily[date]["discovered"] += 1
    submitted = responded = interview_stage = offers = 0
    for item in applications:
        by_status[item.status] = by_status.get(item.status, 0) + 1
        events = {}
        for event in item.events:
            events.setdefault(event.status, event)
        was_submitted = "submitted" in events
        has_response = was_submitted and bool(events.keys() & {"assessment", "interview", "offer", "rejected", "under_review"})
        has_interview = "interview" in events
        offers += "offer" in events
        submitted += was_submitted
        responded += has_response
        interview_stage += has_interview
        if has_interview and item.id not in scheduled_applications:
            interview_count += 1
        groups = [(source_stats, item.job.source), (role_stats, item.job.title), (company_stats, item.job.company)]
        if resume_id := item.content.get("resume_id"):
            groups.append((resume_stats, resume_id))
        for group, label in groups:
            summary = group.setdefault(label, {"prepared": 0, "submitted": 0, "responses": 0, "interviews": 0})
            for key, count in (("prepared", 1), ("submitted", was_submitted), ("responses", has_response), ("interviews", has_interview)):
                summary[key] += count
        for status, metric in (("documents_prepared", "prepared"), ("submitted", "submitted"), ("interview", "interviews")):
            if event := events.get(status):
                bucket = daily.get(aware(event.created_at).date().isoformat())
                if bucket is not None:
                    bucket[metric] += 1
    return {
        "discovered": len(jobs), "eligible": eligible, "prepared": len(applications), "pending": by_status.get("awaiting_approval", 0),
        "submitted": submitted, "interviews": interview_count, "offers": offers,
        "response_rate": round(100 * responded / submitted, 1) if submitted else 0,
        "interview_conversion_rate": round(100 * interview_stage / submitted, 1) if submitted else 0,
        "by_status": by_status, "by_source": by_source,
        "daily_activity": [{**point, "applications": point["prepared"]} for point in daily.values()],
        "source_stats": source_stats, "role_stats": role_stats, "company_stats": company_stats, "resume_stats": resume_stats,
        "missing_skills": dict(sorted(missing_skills.items(), key=lambda pair: (-pair[1], pair[0]))[:20]),
    }
