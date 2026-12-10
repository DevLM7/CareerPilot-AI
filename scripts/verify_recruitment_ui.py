"""Exercise the built recruitment UI on an isolated loopback server with disposable credentials."""
import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def serve(assets):
    import uvicorn
    from app import config, security

    config.FRONTEND_DIR = assets
    from app.main import app

    salt = secrets.token_bytes(16)
    with security.PASSWORD.open("x", encoding="utf-8") as handle:
        json.dump({"salt": salt.hex(), "hash": security.password_hash(os.environ["TEST_PASSWORD"], salt)}, handle)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(os.environ["TEST_PORT"]), access_log=False))

    def wait_for_parent():
        sys.stdin.buffer.read()
        server.should_exit = True

    threading.Thread(target=wait_for_parent, daemon=True).start()
    server.run()


def exercise(origin, password):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as pw, pw.chromium.launch() as browser:
        page = browser.new_page(base_url=origin)
        page.set_default_timeout(12000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
        page.goto("/")
        page.get_by_label("Workspace password").fill(password)
        page.get_by_role("button", name="Sign in", exact=True).click()
        nav = page.get_by_role("navigation")
        nav.get_by_role("link", name="Report Imports").click()
        page.get_by_label("Report name", exact=True).fill("Synthetic daily report")
        page.get_by_label("Report content").fill(json.dumps([
            {"type": "lead", "name": "Fixture Recruiter", "company": "Example", "role": "Technical recruiter",
             "contact": "lead@example.test"},
            {"type": "job", "company": "Example", "title": "Python Intern", "url": "https://example.test/jobs/1"},
            {"type": "email", "sender": "lead@example.test", "subject": "Online assessment", "body": "Submit by 2027-01-20."},
        ]))
        page.get_by_role("button", name="Import report", exact=True).click()
        expect(page.get_by_role("status")).to_contain_text("3 added")
        page.get_by_role("button", name="Import report", exact=True).click()
        expect(page.get_by_role("status")).to_contain_text("already imported")
        page.get_by_role("button", name="Lead 1").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("Company opportunity").select_option("1")
        dialog.get_by_role("button", name="Link opportunity").click()
        expect(dialog.get_by_role("button", name="Python Intern", exact=True)).to_be_visible()
        dialog.get_by_label("Role to mention").select_option("1")
        dialog.get_by_label("Outreach type").select_option("referral")
        dialog.get_by_role("button", name="Prepare outreach").click()
        page.get_by_role("button", name="Fixture Recruiter").click()
        dialog.get_by_label("Draft text").fill("Fixture message for review.")
        dialog.get_by_role("button", name="Save edits").click()
        dialog.get_by_role("button", name="Approve this text").click()
        expect(dialog.get_by_role("button", name="I sent this manually")).to_be_visible()
        dialog.get_by_role("button", name="Close dialog").click()
        page.reload()
        expect(page.get_by_role("button", name="Fixture Recruiter")).to_contain_text("Approved")
        nav.get_by_role("link", name="Email Intelligence").click()
        page.get_by_role("button", name="Online assessment").click()
        expect(dialog).to_contain_text("2027-01-20")
        expect(dialog.get_by_label("Recruiter contact")).to_have_value("1")
        dialog.get_by_role("button", name="Close dialog").click()
        csrf = page.request.get("/api/session").json()["csrf"]
        result = page.request.post("/api/resumes/manual", headers={"X-CSRF-Token": csrf},
                                   data={"title": "Synthetic", "text": "Skills: Python, SQL", "verified": True})
        assert result.ok, result.text()
        nav.get_by_role("link", name="LinkedIn Profile").click()
        page.get_by_role("button", name="Prepare draft").click()
        expect(dialog.get_by_label("Draft text")).to_have_value("Python · SQL")
        assert not errors, errors
    print("Production UI passed: sign-in, report replay, CRM linkage, contextual outreach, edit/approval persistence, inbox linkage and verified profile draft.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--assets", type=Path, default=ROOT / "frontend/dist")
    parser.add_argument("--fixture-server", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    assets = args.assets.resolve(strict=True)
    if args.fixture_server:
        assert os.environ.get("TEST_PASSWORD") and Path(os.environ["CAREERPILOT_DATA_DIR"]).name.startswith("careerp-ui-")
        serve(assets)
        return
    with tempfile.TemporaryDirectory(prefix="careerp-ui-") as data:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        env = {**os.environ, "TEST_PORT": str(port), "TEST_PASSWORD": secrets.token_urlsafe(24),
               "PYTHONPATH": str(ROOT / "backend"), "CAREERPILOT_ORIGIN": origin, "CAREERPILOT_DATA_DIR": data,
               "CAREERPILOT_DATABASE_URL": f"sqlite:///{Path(data).as_posix()}/test.db"}
        subprocess.run([sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"], cwd=ROOT, env=env, check=True)
        proc = subprocess.Popen([sys.executable, __file__, "--fixture-server", "--assets", str(assets)], cwd=ROOT,
                                env=env, stdin=subprocess.PIPE)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("Fixture server exited before startup")
                try:
                    with urlopen(origin + "/health", timeout=1):
                        break
                except OSError:
                    time.sleep(0.2)
            exercise(origin, env["TEST_PASSWORD"])
        finally:
            proc.stdin.close()
            proc.wait(timeout=30)


if __name__ == "__main__":
    main()
