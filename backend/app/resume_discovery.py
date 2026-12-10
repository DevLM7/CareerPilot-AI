import asyncio
import os
import re
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ats import IntegrationState, html_text, sync_board
from .core import SENIOR_ROLE, aware, contains_term, job_data, job_risks, match_job, profile_data, require, stable_hash, upsert_jobs
from .db import SessionLocal
from .models import Job, Resume, utcnow
from .schemas import DEFAULT_ROLES, SUGGESTED_SKILLS, JobInput

router = APIRouter(prefix="/api")
BOARDS = (
    ("ashby", "sarvam", "Sarvam"),
    ("ashby", "certa", "Certa"),
    ("ashby", "ema", "Ema"),
    ("lever", "Wayground", "Wayground"),
    ("lever", "hevodata", "Hevo Data"),
    ("greenhouse", "rubrik", "Rubrik"),
    ("greenhouse", "stripe", "Stripe"),
    ("greenhouse", "datadog", "Datadog"),
    ("lever", "palantir", "Palantir"),
    ("ashby", "notion", "Notion"),
)
REMOTE_SEARCH_URL = "https://himalayas.app/jobs/api/search"
REMOTE_SLOTS = asyncio.Semaphore(1)
OFFLINE_ERRORS = (HTTPException, httpx.HTTPError, ValueError, TypeError, KeyError)
TITLE_FAMILIES = {
    "Software Engineering Intern": ("software engineering intern", "software engineer intern", "software development intern"),
    "AI/ML Intern": ("AI/ML intern", "machine learning intern", "AI intern", "ML intern"),
    "Data Analyst Intern": ("data analyst intern", "data analytics intern", "business intelligence intern"),
    "Research Intern": ("research intern", "research internship"),
    "Frontend Developer": ("frontend developer", "frontend engineer", "front-end developer", "front-end engineer", "UI developer"),
    "Backend Developer": ("backend developer", "backend engineer", "back-end developer", "back-end engineer", "server side developer"),
    "Full Stack Developer": ("full stack developer", "full-stack developer", "full stack engineer", "fullstack engineer"),
    "Software Engineer": ("software engineer", "software developer", "software development engineer", "SDE", "application developer"),
    "Data Analyst": ("data analyst", "analytics analyst", "business intelligence analyst", "BI analyst"),
    "Data Engineer": ("data engineer", "analytics engineer", "data platform engineer", "ETL developer"),
    "Data Scientist": ("data scientist", "decision scientist"),
    "Machine Learning Engineer": ("machine learning engineer", "ML engineer", "AI engineer", "applied scientist"),
    "DevOps Engineer": ("devops engineer", "platform engineer", "site reliability engineer", "cloud engineer"),
    "QA Engineer": ("QA engineer", "test engineer", "quality assurance engineer", "software tester"),
    "Product Manager": ("product manager", "product owner"),
    "Product Designer": ("product designer", "UX designer", "UI designer"),
    "Business Analyst": ("business analyst", "business systems analyst"),
    "Marketing Specialist": ("marketing specialist", "marketing manager", "digital marketer"),
    "Sales Executive": ("sales executive", "account executive", "sales representative", "business development executive"),
    "Finance Analyst": ("finance analyst", "financial analyst", "accountant"),
    "HR Specialist": ("HR specialist", "recruiter", "talent acquisition specialist"),
}
SKILL_ROLES = {
    "Frontend Developer": {"React", "React Native", "Next.js", "Vue", "Angular", "CSS", "JavaScript", "TypeScript"},
    "Backend Developer": {"Python", "Java", "FastAPI", "Django", "Flask", "Spring Boot", "Node.js", "REST APIs", "Go"},
    "Data Analyst": {"SQL", "Power BI", "Tableau", "Excel", "Looker", "data visualization", "pandas"},
    "Data Engineer": {"Spark", "Airflow", "Kafka", "dbt", "Snowflake", "Databricks"},
    "Machine Learning Engineer": {"machine learning", "PyTorch", "TensorFlow", "scikit-learn", "NLP"},
    "DevOps Engineer": {"Kubernetes", "Terraform", "AWS", "Azure", "Docker", "CI/CD"},
}
ADDITIONAL_SKILLS = [
    "Next.js", "Vue", "Angular", "CSS", "HTML", "Django", "Spring Boot", "Go", "C++", "C#", "Kotlin", "Swift",
    "Ruby", "Redis", "MongoDB", "Git", "Excel", "Looker", "data visualization", "Spark", "Airflow", "Kafka", "dbt",
    "Snowflake", "Databricks", "pandas", "NumPy", "PyTorch", "TensorFlow", "scikit-learn", "NLP", "Kubernetes", "Terraform", "AWS",
    "Azure", "Docker", "CI/CD", "Figma", "Salesforce", "SEO", "accounting",
]
COMMON_TITLE_WORDS = {
    "a", "and", "developer", "engineer", "specialist", "senior", "junior", "associate", "lead", "manager",
    "intern", "analyst", "executive", "of", "for", "i", "ii", "iii", "graduate", "staff",
}
REGIONS = {
    "IN": ("india", "bengaluru", "bangalore", "mumbai", "pune", "hyderabad", "chennai", "delhi", "noida", "gurugram", "gurgaon", "kolkata", "ahmedabad", "kochi", "coimbatore"),
    "US": ("united states", "usa", "us", "san francisco", "new york", "seattle", "austin", "boston", "california"),
    "GB": ("united kingdom", "uk", "london", "england", "manchester"),
    "CA": ("canada", "toronto", "vancouver", "montreal"),
    "DE": ("germany", "berlin", "munich", "hamburg"),
    "SG": ("singapore",),
    "AE": ("united arab emirates", "uae", "dubai", "abu dhabi"),
}
CITY_ALIASES = (("bengaluru", "bangalore"), ("gurugram", "gurgaon"), ("mumbai", "bombay"),
                ("kolkata", "calcutta"), ("chennai", "madras"))


class DiscoveryOptions(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    role: str = Field(default="", max_length=100)
    location: str | None = Field(default=None, max_length=100)
    include_remote: bool = True


def role_families(text: str) -> set[str]:
    return {name for name, aliases in TITLE_FAMILIES.items() if any(contains_term(text, alias) for alias in aliases)}


def plan_search(db: Session, resume_id: int, options: DiscoveryOptions) -> dict:
    resume = require(db, Resume, resume_id)
    profile = profile_data(db)
    skills = [skill for skill in (SUGGESTED_SKILLS + ADDITIONAL_SKILLS) if contains_term(resume.text, skill)]
    prominent = "\n".join((resume.title, *resume.text.splitlines()[:9]))
    heading_roles = role_families(prominent)
    mentioned_roles = role_families(resume.text)
    preferences = profile["roles"] if profile["roles"] != DEFAULT_ROLES else []
    related = [role for role in preferences if role_families(role) & mentioned_roles or contains_term(resume.text, role)]
    inferred = [role for role in TITLE_FAMILIES if role in heading_roles]
    inferred.extend(role for role in TITLE_FAMILIES if role in mentioned_roles and role not in heading_roles)
    ranked_skills = sorted(SKILL_ROLES, key=lambda role: -len(SKILL_ROLES[role].intersection(skills)))
    inferred.extend(role for role in ranked_skills if SKILL_ROLES[role].intersection(skills))
    roles = list(dict.fromkeys([*related, *inferred, *preferences]))[:8]
    location = options.location if options.location is not None else next(iter(profile["locations"]), "")
    return {
        "role": options.role or (roles[0] if roles else ""),
        "roles": roles,
        "location": location,
        "skills": skills[:24],
        "include_remote": options.include_remote,
    }


def country_for(location: str) -> str:
    return next((country for country, names in REGIONS.items() if any(contains_term(location, name) for name in names)), "")


def recent(data: dict, ttl: timedelta) -> bool:
    timestamp = data.get("last_sync")
    if not timestamp or data.get("health") != "ok":
        return False
    try:
        return utcnow() - datetime.fromisoformat(timestamp) < ttl
    except (ValueError, TypeError):
        return False


async def refresh_board(source: str, board: str, company: str) -> dict:
    with SessionLocal() as db:
        state = db.get(IntegrationState, f"{source}:{board.lower()}")
        if state and recent(state.data, timedelta(minutes=15)):
            return {"name": company, "status": "cached"}
    try:
        result = await asyncio.wait_for(sync_board(source, board), timeout=27)
        return {"name": company, "status": "updated", "count": result["received"]}
    except (*OFFLINE_ERRORS, TimeoutError):
        return {"name": company, "status": "unavailable"}


def normalize_remote(row: dict, now: datetime) -> JobInput | None:
    title = row.get("title")
    company = row.get("companyName")
    url = row.get("applicationLink")
    expires = row.get("expiryDate")
    if not (title and company and url) or (expires and expires <= now.timestamp()):
        return None
    regions = row.get("locationRestrictions") or []
    location = "Remote · " + (", ".join(regions) if regions else "Worldwide")
    posted = row.get("pubDate")
    return JobInput(title=title[:250], company=company[:160], source="himalayas", url=url,
                    external_id=stable_hash(row.get("guid") or url), location=location[:200],
                    description=html_text(row.get("description") or "")[:45000],
                    posted_at=datetime.fromtimestamp(posted, UTC) if posted else None)


async def search_remote(role: str, location: str) -> tuple[dict, list[int]]:
    country = country_for(location)
    key = f"himalayas:{stable_hash([role.casefold(), country])}"
    async with REMOTE_SLOTS:
        with SessionLocal() as db:
            state = db.get(IntegrationState, key)
            if state and recent(state.data, timedelta(hours=1)):
                return {"name": "Himalayas", "status": "cached"}, state.data["job_ids"]
        params = {"q": role, "country": country} if country else {"q": role, "worldwide": "true"}
        token = os.getenv("CAREERPILOT_HIMALAYAS_API_KEY")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
                response = await client.get(REMOTE_SEARCH_URL, params=params, headers=headers)
                response.raise_for_status()
                now = utcnow()
                records = []
                for row in response.json()["jobs"][:25]:
                    try:
                        job = normalize_remote(row, now)
                    except (ValueError, TypeError, AttributeError, OverflowError, OSError):
                        continue
                    if job:
                        records.append(job.model_dump())
            with SessionLocal.begin() as db:
                job_ids = [job.id for job in upsert_jobs(db, records, public_feed=True)]
                db.merge(IntegrationState(key=key, data={"health": "ok", "last_sync": now.isoformat(), "job_ids": job_ids}))
            return {"name": "Himalayas", "status": "updated", "count": len(job_ids)}, job_ids
        except OFFLINE_ERRORS:
            return {"name": "Himalayas", "status": "unavailable"}, []


def rank_jobs(db: Session, plan: dict, remote_ids: list[int], *, new_only=False, internships_only=False) -> list[dict]:
    role, location = plan["role"], plan["location"]
    role_terms = set(re.findall(r"[\w+#]+", role.casefold())) - COMMON_TITLE_WORDS
    families = role_families(role)
    for additional in plan.get("related_roles", []):
        families.update(role_families(additional))
    desired_locations = {part.strip().casefold() for part in location.split(",") if part.strip()}
    for aliases in CITY_ALIASES:
        if desired_locations.intersection(aliases):
            desired_locations.update(aliases)
    preferred_country = country_for(location)
    profile = profile_data(db)
    early_career = internships_only or not SENIOR_ROLE.search(role)
    matches = []
    statement = select(Job).where(Job.source != "fixture", Job.expired.is_(False))
    if new_only:
        from .models import Application

        statement = statement.where(~select(Application.id).where(Application.job_id == Job.id).exists())
    for job in db.scalars(statement):
        if early_career and SENIOR_ROLE.search(job.title):
            continue
        if job_risks(job):
            continue
        if internships_only and not re.search(r"\b(interns?|internships?)\b", job.title, re.I):
            continue
        if new_only and not internships_only and re.search(r"\b(graduate|entry.level|junior|new grad)\b", role, re.I):
            if not re.search(r"\b(graduate|entry.level|junior|new grad|early career|university grad)\b", job.title, re.I):
                continue
        if job.source == "himalayas" and job.id not in remote_ids:
            continue
        remote = contains_term(job.location, "remote") or contains_term(job.location, "worldwide")
        if remote and not plan["include_remote"] and not contains_term(location, "remote"):
            continue
        title_terms = set(re.findall(r"[\w+#]+", job.title.casefold())) - COMMON_TITLE_WORDS
        title_families = role_families(job.title)
        direct = contains_term(job.title, role) or bool(role_terms and role_terms <= title_terms)
        alias = bool(families & title_families)
        related = (
            "Software Engineer" in title_families and bool(role_terms)
            and any(contains_term(role, term) for term in ("Developer", "Engineer"))
            and all(contains_term(job.description, term) for term in role_terms)
        )
        if not direct and not alias and not related:
            continue
        match = match_job(job, profile)
        if match["eligibility"] == "ineligible":
            continue
        matching_skills = [skill for skill in plan["skills"] if contains_term(f"{job.title}\n{job.description}", skill)]
        new_location = country_for(job.location)
        local = any(contains_term(job.location, item) for item in desired_locations)
        if preferred_country and location.casefold() == REGIONS[preferred_country][0] and preferred_country == new_location:
            local = True
        compatible_remote = remote and (not preferred_country or not new_location or preferred_country == new_location)
        if new_only and remote and preferred_country:
            compatible_remote = (job.id in remote_ids or preferred_country == new_location
                                 or contains_term(job.location, "worldwide"))
        if remote and not compatible_remote:
            continue
        location_match = local or compatible_remote
        if new_only and location and not location_match:
            continue
        score = (60 if direct else 52 if alias else 40) + min(25, len(matching_skills) * 5) + (15 if location_match else 0)
        reasons = ["Role keywords in title" if direct else "Related role title" if alias else "Role keywords in the job description"]
        if re.search(r"\bintern(?:ship)?\b", job.title, re.I) and (
            (job.salary_min or 0) > 0 or re.search(r"\bpaid internship\b|\bstipend of\b", job.description, re.I)
        ):
            score = min(100, score + 4)
            reasons.append("Listing specifies paid internship compensation")
        if job.posted_at and timedelta(0) <= utcnow() - aware(job.posted_at) <= timedelta(days=7):
            score = min(100, score + 3)
            reasons.append("Posted within the last seven days")
        if matching_skills:
            reasons.append(f"Resume skills mentioned: {', '.join(matching_skills[:7])}")
        if location:
            if local:
                reasons.append("Preferred location appears in listing")
            elif compatible_remote:
                reasons.append("Remote listing · check hiring locations")
            else:
                reasons.append("Outside the preferred location, or location not listed")
        matches.append((location_match, score, aware(job.posted_at or job.retrieved_at), job, reasons))
    matches.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return [{**job_data(job), "resume_score": score, "resume_reasons": reasons}
            for _, score, _, job, reasons in matches[:30]]


@router.get("/resume-job-search/{resume_id}")
def resume_search_plan(resume_id: int):
    with SessionLocal() as db:
        return plan_search(db, resume_id, DiscoveryOptions())


@router.post("/resume-job-search/{resume_id}")
async def find_jobs_from_resume(resume_id: int, options: DiscoveryOptions):
    with SessionLocal() as db:
        plan = plan_search(db, resume_id, options)
    if not plan["role"]:
        raise HTTPException(422, "Enter the role you want to find.")
    return await run_search(plan)


async def run_search(plan: dict, *, new_only=False, internships_only=False):
    tasks = [refresh_board(*board) for board in BOARDS]
    if plan["include_remote"] or contains_term(plan["location"], "remote"):
        results = await asyncio.gather(search_remote(plan["role"], plan["location"]), *tasks)
        remote_status, remote_ids = results[0]
        sources = [remote_status, *results[1:]]
    else:
        sources = await asyncio.gather(*tasks)
        remote_ids = []
    with SessionLocal() as db:
        return {**plan, "jobs": rank_jobs(db, plan, remote_ids, new_only=new_only, internships_only=internships_only), "sources": sources}

