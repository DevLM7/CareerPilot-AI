from pathlib import Path

import pytest
from playwright.async_api import async_playwright


@pytest.mark.asyncio
@pytest.mark.parametrize("posting", [
    "https://infergent.com/careers/ai-fullstack-engineering-intern",
    "https://careers.codfleet.com/careers/ai-ml-intern-product-ai-r-d-intern-codfleet-in-a8a5",
    "https://jobs.lever.co/example/12345678-abcd-abcd-abcd-123456789abc/apply",
])
async def test_extension_opens_and_fills_only_approved_form(tmp_path, posting):
    extension = Path(__file__).resolve().parents[2] / "browser-assistant"
    origin = "http://127.0.0.1:8765"
    version = "a" * 64
    packet = {"url": posting, "version": version, "candidate": {"name": "Fixture Name", "email": "user@example.test"},
              "cover_letter": "Approved project example.", "resume": "JVBERi0=", "start_date": ""}
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(
            str(tmp_path), channel="chromium", headless=True,
            args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}",
                  "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
        )
        try:
            async def fixture(route):
                url = route.request.url
                if route.request.method != "GET":
                    await route.abort()
                    pytest.fail("Unexpected submission during form preparation")
                elif url == origin + "/api/approved-forms":
                    await route.fulfill(json=[{"url": posting, "version": version}])
                elif url.startswith(origin + "/api/approved-form?"):
                    await route.fulfill(json=packet)
                elif url == posting:
                    await route.fulfill(content_type="text/html", body="""<form>
                        <h1>Offline employer fixture</h1>
                        <label>Full name<input name=name></label><label>Email<input name=email type=email value="existing@example.test"></label>
                        <label>Why you? (optional)<textarea name=comments></textarea></label>
                        <label>Resume<input name=resume type=file accept=".pdf,.docx"></label>
                        <label>Work authorization<input></label><button>Submit</button></form>""")
                elif url == origin + "/":
                    await route.fulfill(content_type="text/html", body="<title>Local test workspace</title>")
                else:
                    await route.abort()

            await context.route("**/*", fixture)
            await context.set_offline(True)
            await context.pages[0].goto(origin)
            worker = next(iter(context.service_workers), None) or await context.wait_for_event("serviceworker")
            async with context.expect_page() as opened:
                await worker.evaluate("openApprovedForms()")
            page = await opened.value
            await page.goto(posting)
            await page.get_by_text("Offline employer fixture").wait_for()
            await page.get_by_role("status").wait_for()
            assert await page.get_by_label("Full name").input_value() == "Fixture Name"
            assert await page.get_by_label("Email").input_value() == "existing@example.test"
            assert await page.get_by_label("Why you? (optional)").input_value() == packet["cover_letter"]
            assert await page.get_by_label("Resume").evaluate("e => e.files[0].name") == "Resume.pdf"
            assert await page.get_by_label("Work authorization").input_value() == ""
            await worker.evaluate("openApprovedForms()")
            assert len(context.pages) == 2
        finally:
            await context.close()
