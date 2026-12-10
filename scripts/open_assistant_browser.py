"""Open the local dashboard in the bundled Chromium with the form filler enabled."""
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.config import DATA_DIR  # noqa: E402


def main():
    with sync_playwright() as playwright:
        executable = Path(playwright.chromium.executable_path)
    if not executable.is_file():
        raise SystemExit("Run setup.bat to install the bundled Chromium browser.")
    extension = ROOT / "browser-assistant"
    subprocess.Popen([str(executable), f"--user-data-dir={DATA_DIR / 'assistant-browser'}",
                      f"--load-extension={extension}", "--no-first-run", "--no-default-browser-check",
                      "http://127.0.0.1:8765/#automation/resume_application_assistant"])


if __name__ == "__main__":
    main()
