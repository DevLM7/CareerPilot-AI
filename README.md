# CareerPilot AI

CareerPilot AI is a Windows-first, local career workspace. Upload a resume, find jobs and internships that match your skills, and track each application from shortlist to employer confirmation. The React dashboard and FastAPI service run on your computer. SQLite stores your profile, documents and application history.

## Quick start on Windows

Install Python 3.11 or newer and Node.js 22.12+ in the 22.x line or Node.js 24 LTS. Make sure `python`, `node` and `npm` are on your PATH. The first setup needs internet access to download dependencies.

1. Clone or download this repository and run **setup.bat**. When prompted, create a local password of at least 12 characters. Setup creates the Python environment, initializes the database, builds the dashboard and prepares Chromium and English OCR.
2. Run **start.bat** and sign in to [the local dashboard](http://127.0.0.1:8765).
3. Open **Resume Studio → Extract resume**. Upload a PDF, DOCX or TXT file, review the extracted information and verify the saved resume.
4. In **Settings**, save your availability and location preferences. In **Job Discovery**, choose **Find jobs from resume**, select your resume and run the search. Open a match to see the listing, shortlist it or prepare an application.
5. To stop the local service, run `.\stop.ps1` from PowerShell in the project folder.

## What the app can do

| Area | What you can do |
| --- | --- |
| Discovery | Rank public Greenhouse, Lever, Ashby and Himalayas openings against your resume. Open tailored searches on LinkedIn Jobs, Indeed and Naukri, or use the suggested search title on Unstop. |
| Applications | Prepare application drafts, review the saved documents and answers, and track progress and confirmation receipts. |
| Form filling | Run **start-assistant.bat** to open the bundled browser. The assistant fills recognized fields for approved drafts on supported forms. You review and submit the employer form. Automated submission runs only in the built-in practice lab. |
| Recruiter tracking | Save Sales Navigator leads, link them with openings, and prepare outreach drafts. |
| Follow-up | Import recruitment reports and optionally connect Gmail or Google Calendar to review messages and manage interviews. |
| Scheduling | Schedule built-in searches and preparation workflows in Automation Studio. The computer and local service must be running for a scheduled job to execute. |

## Configuration and data

Setup copies `.env.example` to `.env`. A fresh installation needs no external account to extract a resume or track applications. To enable Google integrations, configure your OAuth client in the local environment file and authorize access in Settings. See the [integration guide](docs/integrations.md).

On Windows the default data directory is `%LOCALAPPDATA%\CareerPilot-AI`. It contains private records, the local sign-in hash and the credential key. Set `CAREERPILOT_DATA_DIR` to choose another location. Keep private files, backups and browser profiles outside the repository.

## Development

The API and migrations are in `backend/`, the React and TypeScript dashboard is in `frontend/`, and the optional browser extension is in `browser-assistant/`. The Windows launch scripts live at the repository root. After setup, run these checks from the repository root in PowerShell with a fresh fixture database:

```powershell
$env:CAREERPILOT_DATA_DIR = Join-Path $env:TEMP ("careerp-test-" + [guid]::NewGuid())
$env:CAREERPILOT_DATABASE_URL = "sqlite:///" + (Join-Path $env:CAREERPILOT_DATA_DIR "test.db").Replace('\','/')
New-Item -ItemType Directory -Path $env:CAREERPILOT_DATA_DIR | Out-Null
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini check
.\.venv\Scripts\python.exe -m pytest backend/tests -q
npm.cmd --prefix frontend test
npm.cmd --prefix frontend run build
```

Read the [user guide](docs/user-guide.md) for the full workflow, the [developer guide](docs/developer-guide.md) for local development, and the [known limitations](docs/limitations.md) for coverage and deployment details.
