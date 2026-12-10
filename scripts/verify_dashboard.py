"""Smoke-test the production dashboard served by the Windows launcher."""
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pymupdf
from playwright.sync_api import expect, sync_playwright


def synthetic_scanned_resume():
    with pymupdf.open() as source, pymupdf.open() as scanned:
        page = source.new_page()
        page.insert_text(
            (55, 55), "Synthetic Candidate\nfixture@example.test\n+91 98765 43210\nSkills: Python, SQL\nEducation\nBTech",
            fontsize=22, lineheight=1.55
        )
        image = page.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
        raster = scanned.new_page()
        raster.insert_image(raster.rect, stream=image)
        return scanned.tobytes()


def exercise_imports(page, nav):
    nav.get_by_role("link", name="Job Discovery").click()
    page.get_by_text("Manual portal tools", exact=True).click()
    page.get_by_role("button", name="Import from LinkedIn Jobs").click()
    page.get_by_label("Job title").fill("Synthetic Portal Engineer")
    page.get_by_label("Company").fill("Fixture Company")
    page.get_by_label("Original listing URL").fill("https://www.linkedin.com/jobs/view/9999999988/?trk=fixture")
    page.get_by_label("Job description").fill("Engineering with Python.")
    page.get_by_role("button", name="Add and match listing").click()
    expect(page.get_by_role("heading", name="Synthetic Portal Engineer")).to_be_visible()
    page.get_by_role("button", name="Close dialog").click()

    nav.get_by_role("link", name="Recruiter CRM").click()
    page.get_by_role("button", name="Save Sales Navigator lead").click()
    page.get_by_label("Full name").fill("Synthetic Recruiter")
    page.get_by_label("Company").fill("Fixture Company")
    page.get_by_label("Sales Navigator lead URL").fill("https://www.linkedin.com/sales/lead/fixture,NAME_SEARCH")
    page.get_by_role("button", name="Save contact").click()
    expect(page.get_by_role("button", name="Synthetic Recruiter", exact=False)).to_be_visible()

    nav.get_by_role("link", name="Resume Studio").click()
    page.get_by_role("button", name="Extract resume", exact=True).click()
    page.get_by_label("Resume file").set_input_files({
        "name": "synthetic-scanned-resume.pdf", "mimeType": "application/pdf",
        "buffer": synthetic_scanned_resume(),
    })
    page.get_by_role("button", name="Extract and review").click()
    expect(page.get_by_role("heading", name="Review extracted resume")).to_be_visible()
    expect(page.get_by_text("+91 98765 43210", exact=False).first).to_be_visible()
    page.get_by_label("I have verified the edited resume.").check()
    page.get_by_role("button", name="Save resume").click()
    page.get_by_role("button", name="Copy contacts and skills to profile").click()
    expect(page.get_by_text("Details copied to your candidate profile.", exact=False).first).to_be_visible()
    page.get_by_role("button", name="Close dialog").click()
    print("LinkedIn import, Sales Navigator lead, and scanned resume extraction passed.")


def exercise_discovery(page, nav):
    session = page.request.get("/api/session").json()
    response = page.request.post("/api/resumes/manual", headers={"X-CSRF-Token": session["csrf"]}, data={
        "title": "Synthetic software engineering resume",
        "text": "Synthetic Candidate\nSoftware Engineer\nSkills: Python, JavaScript, SQL\nExperience\nBuilt web services",
        "verified": True,
    })
    assert response.ok, response.text()
    nav.get_by_role("link", name="Resume Studio").click()
    page.get_by_role("button", name="Find jobs from resume", exact=True).click()
    expect(page.get_by_label("Target job title")).to_have_value("Software Engineer")
    page.get_by_label("Preferred job location").fill("India")
    linked_url = urlsplit(page.get_by_role("link", name="Search LinkedIn").get_attribute("href"))
    assert linked_url.hostname == "www.linkedin.com"
    assert parse_qs(linked_url.query) == {"keywords": ["Software Engineer"], "location": ["India"]}
    with page.expect_response(lambda result: "/api/resume-job-search/" in result.url and result.request.method == "POST", timeout=55_000) as search:
        page.get_by_role("button", name="Find matching jobs").click()
    response = search.value
    assert response.ok, response.text()
    result = response.json()
    assert result["jobs"], result["sources"]
    assert any(source["status"] == "updated" and source["count"] > 0 for source in result["sources"]), result["sources"]
    expect(page.get_by_role("heading", name="Matches found in CareerPilot")).to_be_visible()
    expect(page.get_by_role("link", name="Original listing").first).to_be_visible()
    page.get_by_role("button", name="Close dialog").click()
    print(f"Resume discovery displayed {len(result['jobs'])} matched listings and a prefilled LinkedIn search.")
    print(", ".join(f"{source['name']}: {source.get('count', source['status'])}" for source in result["sources"]))


def main():
    password = os.environ["CAREERPILOT_SMOKE_PASSWORD"]
    root = Path(os.environ["CAREERPILOT_DATA_DIR"])
    origin = os.environ.get("CAREERPILOT_SMOKE_ORIGIN", "http://127.0.0.1:8765/")
    with sync_playwright() as playwright:
        with playwright.chromium.launch() as browser:
            page = browser.new_page(base_url=origin, viewport={"width": 1440, "height": 1000}, reduced_motion="reduce")
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto("/", wait_until="networkidle")
            expect(page.get_by_role("heading", name="Sign in to CareerPilot")).to_be_visible()
            page.get_by_label("Workspace password").fill(password)
            page.get_by_role("button", name="Sign in", exact=True).click()
            nav = page.get_by_role("navigation", name="Main navigation")
            expect(nav.get_by_role("link", name="Dashboard", exact=True)).to_have_attribute("aria-current", "page")
            page.wait_for_load_state("networkidle")
            page.screenshot(path=root / "dashboard.png", animations="disabled")
            if "--exercise-imports" in sys.argv:
                exercise_imports(page, nav)
            if "--exercise-discovery" in sys.argv:
                exercise_discovery(page, nav)
            for destination in nav.get_by_role("link").all():
                label = destination.inner_text().strip()
                destination.click()
                expect(nav.get_by_role("link", name=label, exact=True)).to_have_attribute("aria-current", "page")
                expect(page.get_by_role("main").get_by_role("heading", level=1)).to_be_visible()
            page.get_by_role("button", name="Workspace", exact=True).click()
            expect(page.get_by_role("button", name="Sign out", exact=True)).to_be_visible()
            with page.expect_response(lambda r: r.url.endswith("/api/session") and r.request.method == "DELETE", timeout=20_000) as logout:
                page.get_by_role("button", name="Sign out", exact=True).click()
            assert logout.value.ok, f"Sign-out failed ({logout.value.status})"
            assert logout.value.json()["authenticated"] is False
            expect(page.get_by_role("heading", name="Sign in to CareerPilot")).to_be_visible()
            if errors:
                raise AssertionError("Browser JavaScript errors: " + " | ".join(errors))
    print("Production dashboard sign-in, all navigation pages, and sign-out passed.")


if __name__ == "__main__":
    main()

