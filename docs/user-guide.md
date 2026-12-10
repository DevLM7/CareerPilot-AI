# Using CareerPilot AI

## Start a career search

1. Enter career preferences in **Settings**. Save candidate details and explicitly confirm them after review.
2. In **Resume Studio**, choose **Extract resume** and select a PDF, DOCX, or TXT file. Review contact details, skills, and sections alongside the editable text before saving. Verified resumes can copy contacts and skills into your profile while preserving existing contact details. English scanned PDFs use the local [Tesseract language model](https://github.com/tesseract-ocr/tessdata_fast/releases/tag/4.1.0) installed by setup.
3. In **Resume Studio** or **Job Discovery**, select **Find jobs from resume**. Choose a saved resume, review the suggested title, and edit your preferred location. **Find matching jobs** checks public employer boards and Himalayas and ranks openings against the resume. **Search LinkedIn**, **Search Indeed**, and **Search Naukri** open portal search results using those terms. For Unstop, copy the suggested title and use the site's search box. Manual listing records are still available under **Manual portal tools**.
4. Review scores and mandatory eligibility separately. A listing from a public source may omit degree, experience, graduation, or work authorization requirements. Review and enter hard requirements before relying on eligibility.
5. Shortlist relevant jobs. Prepare an application from the job detail view, then review the verified document snapshot and answers in **Approvals**. Add verified missing details and ask for a fresh approval after material edits.
6. Open the original listing to complete a manual application. Record the external receipt or confirmation evidence before advancing the tracker.

Matching compares titles, resume skills, and advertised locations. Review the reasons shown beside each result. Your full resume stays local. Himalayas receives the search title and an eligible country or worldwide filter.

## Background search and form filling

On Windows, open **start-assistant.bat** to start CareerPilot and its bundled Chromium browser with the form filler already loaded. Sign in to the local dashboard in that browser. It uses its own persistent browser profile. You can leave the browser minimized. Supported forms include official Lever-hosted applications discovered through Lever and the two employer openings below.

In Automation Studio, select **Background application assistant** and schedule it daily. Pick internships or jobs and internships. The default uses your latest verified master resume, your preferred location, and up to five new drafts per run. The local server and computer must be running. Manage schedules or pause the worker in Automation Studio.

Save your availability, internship duration, and relocation preference in Settings. New drafts use these verified profile values. Verified answers named **Earliest start date**, **Internship duration**, and **Open to relocation** take precedence for their respective fields. Use an ISO date such as 2030-09-16 for a date input. Review several drafts at once in Approval Center.

For the Infergent Labs AI / Full-Stack internship and CodFleet Product AI & R&D internship, load the project's **browser-assistant** folder once using **Load unpacked** in developer mode on the Chrome or Edge extensions page. Keep CareerPilot open and signed in at `http://127.0.0.1:8765` in the same browser. Every two minutes the extension checks for newly approved versions and opens each supported form in a background tab. It fills recognized empty fields and attaches the approved resume. Existing entries, consent and declarations stay with the applicant. Pausing Automation Studio stops new fills. Check the form and submit on the employer site. Other employer forms use manual entry. Record a receipt after successful submission.

## Browser lab

Open **Automation Studio** and create the clearly labeled lab application. Review the synthetic candidate content and approve it in **Approvals**. Launch the browser workflow for that application. The isolated browser exercises form filling, file upload, submission verification, and duplicate prevention. Its receipt begins with `LAB-`. Lab applications are excluded from career analytics.

## Email and Calendar

Create a Google Cloud OAuth web client, enable Gmail and Calendar APIs, and register `http://127.0.0.1:8765/api/integrations/google/callback` exactly. Add its client ID and secret to your ignored `.env` file and restart. Follow the authorization button in Settings and sync in **Email Intelligence**. You can also import an individual recruitment message manually. CareerPilot can create a private interview calendar event after you enter its dates and explicitly request publication.

When a Gmail message matches an application reference, CareerPilot suggests the association and a status. Confirm the message before applying a status change to the tracker.

## AI options

Local advice, matching and document preparation are available on first launch. The manual Codex option produces a prompt you can inspect and paste into Codex. To run Codex from the app, verify `codex login status`, set `CAREERPILOT_ENABLE_CODEX=1`, and restart. Configure `CAREERPILOT_CODEX_BINARY` if Codex is outside PATH. Choosing this option sends the text you enter to Codex under your existing sign-in. For local model advice, install Ollama, download a model, and set `CAREERPILOT_OLLAMA_MODEL`.

## Data export and backups

Download a JSON export in Settings. For a recoverable SQLite snapshot, run these commands from the repository root in PowerShell.

```powershell
$env:PYTHONPATH = 'backend'
.venv/Scripts/python.exe -m app.backup backup 'C:/path/to/careerp-backup.db'
.venv/Scripts/python.exe -m app.backup restore 'C:/path/to/careerp-backup.db' 'C:/path/to/careerp-restored.db'
```

A restore writes a new file. Stop the app, set `CAREERPILOT_DATABASE_URL=sqlite:///C:/path/to/careerp-restored.db` in `.env`, and restart. Reconnect Google if needed. Backups contain personal career data and omit Google OAuth tokens. Store them somewhere private.

