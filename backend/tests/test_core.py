from io import BytesIO

import pymupdf
import pytest
from app import resume_discovery
from app.automation import models as automation_models  # noqa: F401 - register all workflow tables in isolated databases
from app.core import document_bytes, parse_resume, router
from app.db import Base, get_db
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{(tmp_path / 'core.db').as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    def test_db():
        with factory() as db:
            yield db

    api = FastAPI()
    api.include_router(router)
    api.include_router(resume_discovery.router)
    monkeypatch.setattr(resume_discovery, "SessionLocal", factory)
    api.dependency_overrides[get_db] = test_db
    with TestClient(api) as test_client:
        yield test_client
    engine.dispose()


def assert_ok(response):
    assert response.is_success, response.text
    return response.json()


def setup_candidate(client):
    candidate = {"name": "Test Candidate", "email": "candidate@example.test", "location": "Pune", "skills": ["Python", "SQL"],
                 "locations": ["Pune"],
                 "projects": ["Python data pipeline"], "summary": "I built a Python data pipeline.", "verified": True,
                 "education": [{"degree": "BTech", "graduation_year": 2027}]}
    assert_ok(client.put("/api/profile", json=candidate))
    text = "Test Candidate\ncandidate@example.test\nSkills: SQL, Python\nProjects\nPython data pipeline"
    resume = assert_ok(client.post("/api/resumes", files={"file": ("candidate.txt", text, "text/plain")}))
    assert resume["extraction"]["skills"] == ["Python", "SQL"]
    assert resume["verified"] is False
    assert_ok(client.put(f"/api/resumes/{resume['id']}", json={"title": "Master", "text": text, "verified": True}))
    return candidate, resume["id"]


def make_job(client, **changes):
    payload = {"title": "Python Developer", "company": "Example Company", "description": "Use Python and FastAPI", "location": "Pune",
               "url": "https://example.test/jobs/python", "requirements": {"graduation_year": 2027, "reviewed": True}}
    return assert_ok(client.post("/api/jobs", json={**payload, **changes}))


def test_match_rank_and_verified_eligibility(client):
    setup_candidate(client)
    job = make_job(client)
    assert job["match"]["eligibility"] == "eligible"
    assert job["match"]["matching_skills"] == ["Python"]
    assert job["match"]["missing_skills"] == ["FastAPI"]
    assert job["match"]["relevant_projects"] == ["Python data pipeline"]
    assert make_job(client, url=job["url"] + "?utm_source=mail#description")["id"] == job["id"]
    assert len(assert_ok(client.get("/api/jobs"))) == 1
    invalid = make_job(client, url="https://example.test/jobs/ineligible", requirements={"graduation_year": 2030, "reviewed": True})
    assert invalid["match"]["eligibility"] == "ineligible"
    assert client.post(f"/api/jobs/{invalid['id']}/prepare").status_code == 409
    assert [record["id"] for record in assert_ok(client.get("/api/jobs", params={"eligibility": "ineligible"}))] == [invalid["id"]]


def test_autofill_reuses_routine_facts_and_requires_current_approval(client):
    import base64

    setup_candidate(client)
    url = "https://infergent.com/careers/ai-fullstack-engineering-intern"
    job = make_job(client, url=url)
    for question, answer in (("Earliest start date", "2030-09-16"), ("Visa status", "Private")):
        assert_ok(client.post("/api/answers", json={"question": question, "answer": answer}))
    draft = assert_ok(client.post(f"/api/jobs/{job['id']}/prepare"))
    assert draft["content"]["answers"]["Earliest start date"] == "2030-09-16"
    assert "Visa status" not in draft["content"]["answers"]
    lookup = "/api/approved-form"
    assert client.get(lookup, params={"url": url}).status_code == 409
    assert_ok(client.post(f"/api/applications/{draft['id']}/approve", json={"content_hash": draft["content_hash"]}))
    assert assert_ok(client.get("/api/approved-forms")) == [{"url": url, "version": draft["content_hash"]}]
    assert_ok(client.post("/api/answers", json={"question": "Unrelated", "answer": "One"}))
    assert_ok(client.post("/api/answers", json={"question": "Unrelated", "answer": "Two"}))
    packet = assert_ok(client.get(lookup, params={"url": url}))
    assert packet["version"] == draft["content_hash"] and base64.b64decode(packet["resume"]).startswith(b"%PDF")
    assert client.get(lookup, params={"url": url + "/other"}).status_code == 404
    assert_ok(client.patch(f"/api/applications/{draft['id']}", json={"content_hash": draft["content_hash"], "cover_letter": "Edited"}))
    assert client.get(lookup, params={"url": url}).status_code == 409
    assert assert_ok(client.get("/api/approved-forms")) == []


def test_background_search_prepares_only_new_internships(client, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    from app.automation import templates

    _, resume_id = setup_candidate(client)
    intern = make_job(client, title="Python Developer Intern")
    make_job(client, title="Python Developer", url="https://example.test/jobs/senior")
    monkeypatch.setattr(templates, "SessionLocal", resume_discovery.SessionLocal)
    monkeypatch.setattr(resume_discovery, "refresh_board", AsyncMock(return_value={"status": "cached", "name": "Example"}))
    monkeypatch.setattr(resume_discovery, "search_remote", AsyncMock(return_value=({"status": "cached", "name": "Remote"}, [])))
    options = templates.validated_inputs("resume_application_assistant", {"role": "Python Developer"})
    context = AsyncMock()
    found = asyncio.run(templates.discover_for_resume(context, options, {}))
    assert found["job_ids"] == [intern["id"]] and found["resume_id"] == resume_id
    prepared = asyncio.run(templates.prepare_discovered(context, options, {"discover": found}))
    draft = assert_ok(client.get(f"/api/applications/{prepared['application_ids'][0]}"))
    assert draft["status"] == "awaiting_approval" and draft["content"]["resume_id"] == resume_id
    assert not asyncio.run(templates.discover_for_resume(context, options, {}))["job_ids"]


def test_lever_form_requires_canonical_approved_posting(client):
    from app.core import upsert_jobs

    setup_candidate(client)
    url = "https://jobs.lever.co/example/12345678-abcd-abcd-abcd-123456789abc"
    with resume_discovery.SessionLocal.begin() as db:
        job = upsert_jobs(db, [{"source": "lever", "url": url, "company": "Fixture", "title": "Python Intern"}])[0]
        identifier = job.id
    draft = assert_ok(client.post(f"/api/jobs/{identifier}/prepare"))
    assert_ok(client.post(f"/api/applications/{draft['id']}/approve", json={"content_hash": draft["content_hash"]}))
    assert assert_ok(client.get("/api/approved-forms")) == [{"url": url + "/apply", "version": draft["content_hash"]}]
    assert assert_ok(client.get("/api/approved-form", params={"url": url + "/apply"}))["version"] == draft["content_hash"]
    assert client.get("/api/approved-form", params={"url": url + "/other/apply"}).status_code == 404


@pytest.mark.parametrize(("portal", "url"), [
    ("linkedin", "https://www.linkedin.com/jobs/view/example-123456789/"),
    ("indeed", "https://in.indeed.com/viewjob?jk=0123456789abcdef"),
    ("naukri", "https://www.naukri.com/job-listings-test-engineer-123456789"),
    ("unstop", "https://unstop.com/internships/test-engineer-123456"),
])
def test_portal_import_detects_source_and_ignores_tracking(client, portal, url):
    first = make_job(client, url=url)
    separator = "&" if "?" in url else "?"
    second = make_job(client, url=url + separator + "utm_source=alert&trackingId=test", source=portal)
    assert first["source"] == portal
    assert first["id"] == second["id"]
    assert assert_ok(client.get("/api/job-sources")) == [portal]
    assert [job["id"] for job in assert_ok(client.get("/api/jobs", params={"q": "Python", "source": portal}))] == [first["id"]]
    assert assert_ok(client.get("/api/jobs", params={"source": portal, "offset": 1})) == []


def test_portal_rejects_search_and_mismatched_links(client):
    payload = {"title": "Engineer", "company": "Example", "source": "linkedin"}
    for url in ("https://www.linkedin.com/jobs/search/?keywords=Python", "https://linkedin.com.example.test/jobs/view/12345"):
        assert client.post("/api/jobs", json={**payload, "url": url}).status_code == 422
    recruiter = {"name": "Example Person", "company": "Example", "source": "LinkedIn Sales Navigator"}
    assert client.post("/api/recruiters", json={**recruiter, "contact": "https://www.linkedin.com/sales/search/people"}).status_code == 422
    contact = assert_ok(client.post("/api/recruiters", json={**recruiter, "contact": "https://www.linkedin.com/sales/lead/example,NAME_SEARCH"}))
    assert contact["source"] == "LinkedIn Sales Navigator"


def test_resume_preview_and_profile_copy(client):
    text = "Sample Candidate\nsample@example.test\n+91 98765 43210\nhttps://github.com/sample\nSkills: Python, SQL\nEducation\nBTech Computer Science"
    preview = assert_ok(client.post("/api/resumes/extract", files={"file": ("sample.txt", text)}))
    extraction = preview["extraction"]
    assert extraction["phones"] == ["+91 98765 43210"]
    assert extraction["links"] == ["https://github.com/sample"]
    assert extraction["sections"]["education"] == ["BTech Computer Science"]
    assert assert_ok(client.get("/api/resumes")) == []
    assert_ok(client.put("/api/profile", json={"name": "Existing Name", "skills": ["python"]}))
    saved = assert_ok(client.post("/api/resumes/manual", json={"title": preview["title"], "text": preview["text"], "verified": True}))
    response = assert_ok(client.post(f"/api/resumes/{saved['id']}/profile-draft"))
    assert response["changed"] is True
    profile = assert_ok(client.get("/api/profile"))
    assert profile["name"] == "Existing Name"
    assert profile["email"] == "sample@example.test"
    assert profile["skills"] == ["python", "SQL"]
    assert profile["verified"] is False


def test_resume_search_uses_resume_evidence_and_explicit_location(client, monkeypatch):
    resume = assert_ok(client.post("/api/resumes/manual", json={
        "title": "Master",
        "text": "Synthetic Candidate\nBackend Engineer\nname@example.test\nSkills: Python, SQL, FastAPI",
        "verified": True,
    }))
    endpoint = f"/api/resume-job-search/{resume['id']}"
    plan = assert_ok(client.get(endpoint))
    assert plan["role"] == "Backend Developer"
    assert set(plan["skills"]) == {"Python", "SQL", "FastAPI"}
    assert "name@example.test" not in str(plan)

    local = make_job(client, title="Backend Engineer", location="Bengaluru, India")
    make_job(client, title="Sales Executive", url="https://example.test/sales")
    make_job(client, title="Backend Engineer", location="Remote · USA", url="https://example.test/us")
    remote = make_job(client, title="Backend Developer", location="Remote · Worldwide",
                      source="himalayas", url="https://himalayas.app/companies/fixture/jobs/engineer")

    async def updated_board(source, board, company):
        return {"name": company, "status": "updated", "count": 1}

    async def matched_remote(role, location):
        assert role == "Backend Developer" and location == "Bengaluru"
        return {"name": "Himalayas", "status": "updated", "count": 1}, [remote["id"]]

    monkeypatch.setattr(resume_discovery, "refresh_board", updated_board)
    monkeypatch.setattr(resume_discovery, "search_remote", matched_remote)
    result = assert_ok(client.post(endpoint, json={"location": "Bengaluru", "include_remote": True}))
    assert {job["id"] for job in result["jobs"]} == {local["id"], remote["id"]}
    assert any("Python" in reason for reason in result["jobs"][0]["resume_reasons"])
    assert result["sources"][0]["name"] == "Himalayas"

    location_only = assert_ok(client.post(endpoint, json={"role": "Backend Developer", "location": "Bengaluru", "include_remote": False}))
    assert [job["id"] for job in location_only["jobs"]] == [local["id"]]


def test_remote_job_parser_keeps_provider_listing_and_rejects_expired_postings():
    from datetime import UTC, datetime

    now = datetime(2026, 12, 2, tzinfo=UTC)
    row = {"title": "Backend Engineer", "companyName": "Fixture Company", "guid": "fixture",
           "applicationLink": "https://himalayas.app/companies/fixture/jobs/engineer",
           "description": "<p>Build Python services</p>", "locationRestrictions": ["India"],
           "pubDate": int(now.timestamp()) - 86_400, "expiryDate": int(now.timestamp()) + 100}
    job = resume_discovery.normalize_remote(row, now)
    assert job.location == "Remote · India"
    assert job.url.startswith("https://himalayas.app/")
    assert job.description == "Build Python services"
    assert resume_discovery.normalize_remote({**row, "expiryDate": now.timestamp() - 1}, now) is None


def test_profile_approval_revision_and_confirmation(client):
    candidate, resume_id = setup_candidate(client)
    job = make_job(client)
    job_url = f"/api/jobs/{job['id']}"
    assert assert_ok(client.post(job_url + "/shortlist", json={"shortlisted": True}))["shortlisted"]
    draft = assert_ok(client.post(job_url + "/prepare"))
    assert draft["status"] == "awaiting_approval"
    assert "Skills: Python, SQL" in draft["content"]["resume_text"]
    assert "FastAPI" not in draft["content"]["cover_letter"]
    request_url = f"/api/applications/{draft['id']}"
    edited = assert_ok(client.patch(request_url, json={"content_hash": draft["content_hash"], "answers": {"Expected salary": "Discuss in interview"}}))
    assert client.post(request_url + "/approve", json={"content_hash": draft["content_hash"]}).status_code == 409
    assert client.post(request_url + "/approve", json={"content_hash": edited["content_hash"]}).status_code == 409
    approval = assert_ok(client.post(request_url + "/approve", json={"content_hash": edited["content_hash"], "confirm_sensitive": True}))
    assert approval["status"] == "approved"
    assert approval["approved_hash"] == edited["content_hash"]
    assert len(approval["approval_history"]) == 1
    assert assert_ok(client.post(job_url + "/prepare"))["content_hash"] == approval["content_hash"]
    assert_ok(client.put("/api/profile", json={**candidate, "name": "Reverified Candidate"}))
    assert assert_ok(client.get(request_url))["status"] == "requires_information"
    draft = assert_ok(client.post(job_url + "/prepare"))
    assert draft["content_hash"] != approval["content_hash"]
    assert_ok(client.post(request_url + "/approve", json={"content_hash": draft["content_hash"]}))
    assert_ok(client.post(request_url + "/transition", json={"status": "ready_for_submission"}))
    assert client.post(request_url + "/transition", json={"status": "submitted"}).status_code == 422
    confirmed = assert_ok(client.post(request_url + "/transition", json={"status": "submitted", "reference": "LOCAL-TEST-01", "evidence": "Employer confirmation page recorded"}))
    assert confirmed["reference"] == "LOCAL-TEST-01"
    assert assert_ok(client.get("/api/analytics"))["submitted"] == 1
    assert assert_ok(client.post(job_url + "/prepare"))["status"] == "submitted"
    assert len(assert_ok(client.get(f"/api/resumes/{resume_id}/versions"))) == 2


@pytest.mark.parametrize("format", ["docx", "pdf"])
def test_documents_roundtrip_and_resume_parsing(format):
    text = "Candidate résumé\nSkills: Python, SQL\nExperience\nBuilt a reporting system"
    binary = document_bytes(text, format)
    extracted = parse_resume(f"resume.{format}", binary)
    assert "Candidate résumé" in extracted
    assert "Built a reporting system" in extracted
    if format == "docx":
        assert Document(BytesIO(binary)).paragraphs[0].text == "Candidate résumé"
    else:
        with pymupdf.open(stream=binary, filetype="pdf") as pdf:
            assert pdf.page_count == 1


def test_interview_preparation_and_recruiter_draft_deduplication(client):
    setup_candidate(client)
    job = make_job(client)
    application = assert_ok(client.post(f"/api/jobs/{job['id']}/prepare"))
    interview = assert_ok(client.post("/api/interviews", json={"title": "Technical interview", "application_id": application["id"]}))
    prepared = assert_ok(client.post(f"/api/interviews/{interview['id']}/prepare"))
    assert "Python" in prepared["preparation"]["technical"][0]
    assert prepared["preparation"]["projects"]
    recruiter = assert_ok(client.post("/api/recruiters", json={"name": "Test Recruiter", "company": job["company"]}))
    draft_url = f"/api/recruiters/{recruiter['id']}/draft"
    first = assert_ok(client.post(draft_url, json={"kind": "email", "job_id": job["id"]}))
    second = assert_ok(client.post(draft_url, json={"kind": "email", "job_id": job["id"]}))
    assert second["duplicate"] is True
    assert first["id"] == second["id"]
