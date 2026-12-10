import base64
import hashlib
import html
import os
from email import policy
from email.parser import BytesParser

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from ..db import SessionLocal
from .models import FixtureReceipt

FIXTURE_ROOT = "http://careerpilot.invalid/lab"
FIXTURE_REVIEW = f"{FIXTURE_ROOT}/review"
FIXTURE_SUBMIT = f"{FIXTURE_ROOT}/submit"
FIXTURE_URL = f"{FIXTURE_ROOT}/application"

FORM = """<!doctype html><html lang="en"><meta charset="utf-8"><title>CareerPilot browser lab</title>
<h1>Browser lab application</h1><p>Local controlled test environment</p>
<form method="post" action="/lab/review" enctype="multipart/form-data">
<label>Full name <input name="name" required maxlength="150"></label>
<label>Email <input name="email" type="email" required maxlength="254"></label>
<label>Phone <input name="phone" type="tel"></label>
<label>Location <input name="location"></label>
<label>Cover letter <textarea name="cover_letter" required></textarea></label>
<label>Screening answers <textarea name="answers"></textarea></label>
<label>Resume <input name="resume" type="file" accept=".docx" required></label>
<label>Cover letter document <input name="cover_document" type="file" accept=".docx" required></label>
<button type="submit">Review application</button>
</form></html>"""


class BrowserUnavailable(RuntimeError):
    pass


def approved_snapshot(application_id: int, expected_hash: str | None = None) -> tuple[dict, str]:
    from ..core import enforce_current_content
    from ..models import Application, Job

    with SessionLocal() as db:
        application = db.get(Application, application_id)
        if not application:
            raise HTTPException(404, "Application not found")
        job = db.get(Job, application.job_id)
        if not job or job.source != "fixture" or job.url != FIXTURE_URL:
            raise HTTPException(422, "This workflow only submits to the controlled browser lab")
        approved = application.approved_hash
        if (
            application.status not in {"approved", "ready_for_submission", "submitted"}
            or not approved
            or approved != application.content_hash
            or (expected_hash and expected_hash != approved)
        ):
            raise HTTPException(409, "Application content must be approved before the browser can submit it")
        if application.status != "submitted":
            enforce_current_content(db, application)
        return application.content, approved


def submission_parts(body: bytes | None, content_type: str) -> dict[str, bytes]:
    if not body or len(body) > 5_000_000 or not content_type.startswith("multipart/form-data;"):
        return {}
    envelope = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    message = BytesParser(policy=policy.default).parsebytes(envelope + body)
    parts = {}
    for part in message.iter_parts():
        parameter = part.get_param("name", header="content-disposition")
        if not parameter or parameter in parts:
            return {}
        parts[parameter] = part.get_payload(decode=True) or b""
    return parts


def create_receipt(application_id: int, key: str, approved_hash: str) -> str:
    from ..core import enforce_current_content
    from ..models import Application

    reference = f"LAB-{key[:24].upper()}"
    with SessionLocal() as db:
        existing = db.scalar(select(FixtureReceipt).where(FixtureReceipt.application_id == application_id))
        if existing:
            if existing.idempotency_key != key:
                raise HTTPException(409, "The browser lab already recorded a different submission")
            return existing.reference
        # Take the application row's write lock while checking the approved hash and storing the receipt.
        locked = db.execute(update(Application).where(
            Application.id == application_id, Application.approved_hash == approved_hash,
            Application.content_hash == approved_hash, Application.status.in_({"approved", "ready_for_submission"}),
        ).values(updated_at=Application.updated_at)).rowcount
        if not locked:
            raise HTTPException(409, "The browser lab approval is no longer current")
        enforce_current_content(db, db.get(Application, application_id))
        try:
            db.add(FixtureReceipt(application_id=application_id, idempotency_key=key, reference=reference))
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = db.get(FixtureReceipt, key)
            if not existing:
                raise HTTPException(409, "The browser lab already recorded a different submission") from None
            return existing.reference
        return reference


def finalize(application_id: int, approved_hash: str, key: str, reference: str, screenshot: bytes | None) -> dict:
    from ..core import record_transition
    from ..models import Application

    with SessionLocal() as db:
        application = db.get(Application, application_id)
        receipt = db.get(FixtureReceipt, key)
        if not application or not receipt or receipt.reference != reference:
            raise HTTPException(409, "No matching browser receipt was recorded")
        if application.status == "submitted" and application.reference == reference:
            return {"application_id": application_id, "reference": reference, "fixture": True, "screenshot": bool(receipt.screenshot)}
        if (
            application.status not in {"approved", "ready_for_submission"}
            or application.approved_hash != approved_hash
            or application.content_hash != approved_hash
        ):
            raise HTTPException(409, "The approved application changed while the browser was running")
        if application.status == "approved":
            record_transition(db, application, "form_preparation", note="Prepared the isolated browser lab form")
            record_transition(db, application, "ready_for_submission", note="Checked the form against the approved application")
        record_transition(
            db, application, "submitted", note="Verified a receipt in the local browser lab",
            reference=reference, evidence="Controlled Playwright fixture",
        )
        if screenshot:
            receipt.screenshot = base64.b64encode(screenshot).decode("ascii")
        db.commit()
        return {"application_id": application_id, "reference": reference, "fixture": True, "screenshot": bool(receipt.screenshot)}


async def execute(context, application_id: int) -> dict:
    import json

    from ..core import document_bytes

    try:
        from playwright.async_api import Error, async_playwright
    except ImportError:
        raise BrowserUnavailable("Install the Playwright Python package and Chromium to run the browser lab") from None

    content, approved_hash = approved_snapshot(application_id)
    key = hashlib.sha256(f"fixture:{application_id}:{approved_hash}".encode()).hexdigest()
    with SessionLocal() as db:
        previous = db.get(FixtureReceipt, key)
        previous_reference = previous.reference if previous else None
    if previous_reference:
        return finalize(application_id, approved_hash, key, previous_reference, None)

    candidate = content.get("candidate", {})
    name, email = candidate.get("name"), candidate.get("email")
    cover_letter = content.get("cover_letter")
    resume_text = content.get("resume_text")
    if not all((name, email, cover_letter, resume_text)) or content.get("requires_information"):
        raise HTTPException(422, "Complete the verified profile and application content before running this workflow")
    resume = document_bytes(resume_text, "docx")
    cover_document = document_bytes(cover_letter, "docx", "Cover letter")
    values = {"name": name, "email": email, "cover_letter": cover_letter, "phone": candidate.get("phone") or "",
              "location": candidate.get("location") or "", "answers": json.dumps(content.get("answers", {}), ensure_ascii=False, indent=2)}
    expected = {key: value.replace("\r\n", "\n").replace("\n", "\r\n").encode() for key, value in values.items()}
    expected.update(resume=resume, cover_document=cover_document)
    reviewed = False
    observed_reference: str | None = None

    async def handle(route):
        nonlocal observed_reference, reviewed
        request = route.request
        if request.url == FIXTURE_URL and request.method == "GET":
            await route.fulfill(content_type="text/html; charset=utf-8", body=FORM)
            return
        if request.method != "POST" or request.url not in {FIXTURE_REVIEW, FIXTURE_SUBMIT}:
            await route.abort()
            return
        actual = submission_parts(request.post_data_buffer, request.headers.get("content-type", ""))
        if request.url == FIXTURE_REVIEW:
            if actual != expected:
                await route.fulfill(status=422, body="The form contents did not match the approved snapshot")
                return
            reviewed = True
            await route.fulfill(content_type="text/html; charset=utf-8", body=f"""<!doctype html><html lang="en">
                <meta charset="utf-8"><title>Review browser lab application</title><h1>Review test application</h1>
                <p>The fixture matched the form and both attachments to the approved content.</p>
                <form method="post" action="/lab/submit" enctype="multipart/form-data">
                <input type="hidden" name="submission" value="{key}">
                <button type="submit">Submit test application</button></form></html>""")
            return
        if not reviewed or actual != {"submission": key.encode()}:
            await route.fulfill(status=422, body="Review the approved form first")
            return
        try:
            await context.checkpoint()
            approved_snapshot(application_id, approved_hash)
            observed_reference = create_receipt(application_id, key, approved_hash)
        except (HTTPException, RuntimeError):
            await route.fulfill(status=409, body="The browser lab could not verify current approval")
            return
        safe_reference = html.escape(observed_reference)
        await route.fulfill(content_type="text/html; charset=utf-8", body=f"""<!doctype html><html lang="en">
            <meta charset="utf-8"><title>CareerPilot browser lab receipt</title>
            <style>body{{background:#111827;color:#fff;font:18px system-ui;padding:4rem}}code{{color:#a5b4fc}}</style>
            <h1>Test application received</h1><p>This receipt applies only to the local browser lab.</p>
            <p>Reference <code id="reference">{safe_reference}</code></p></html>""")

    try:
        async with async_playwright() as playwright:
            channel = os.getenv("CAREERPILOT_BROWSER_CHANNEL")
            try:
                browser = await playwright.chromium.launch(channel=channel or None, timeout=15000)
            except Error:
                raise BrowserUnavailable("Chromium could not start. Run python -m playwright install chromium") from None
            async with browser:
                session = await browser.new_context(service_workers="block", accept_downloads=False)
                async with session:
                    await session.route("**/*", handle)
                    page = await session.new_page()
                    page.set_default_timeout(8000)
                    await page.goto(FIXTURE_URL)
                    await page.get_by_label("Full name").fill(name)
                    await page.get_by_label("Email").fill(email)
                    await page.get_by_label("Phone").fill(values["phone"])
                    await page.get_by_label("Location").fill(values["location"])
                    await page.get_by_label("Cover letter", exact=True).fill(cover_letter)
                    await page.get_by_label("Screening answers").fill(values["answers"])
                    for label, file_name, attachment in (("Resume", "approved-resume.docx", resume),
                                                           ("Cover letter document", "approved-cover-letter.docx", cover_document)):
                        await page.get_by_label(label).set_input_files({
                            "name": file_name,
                            "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            "buffer": attachment,
                        })
                    async with page.expect_navigation(url=FIXTURE_REVIEW) as review:
                        await page.get_by_role("button", name="Review application").click()
                    review_response = await review.value
                    if not review_response or review_response.status != 200:
                        raise HTTPException(409, "The browser lab could not validate the form and attachments")
                    await context.checkpoint()
                    async with page.expect_navigation(url=FIXTURE_SUBMIT) as navigation:
                        await page.get_by_role("button", name="Submit test application").click()
                    response = await navigation.value
                    if not response or response.status != 200 or not observed_reference:
                        raise HTTPException(409, "The browser lab did not return a verified receipt")
                    await page.get_by_role("heading", name="Test application received").wait_for()
                    if (await page.locator("#reference").inner_text()) != observed_reference:
                        raise HTTPException(409, "The browser lab receipt did not match the submission")
                    screenshot = await page.screenshot()
                    return finalize(application_id, approved_hash, key, observed_reference, screenshot)
    except Error:
        raise BrowserUnavailable("The browser lab interrupted the form interaction before confirmation") from None
