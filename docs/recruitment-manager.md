# Unified recruitment manager

## What changed

The existing React, TypeScript, Tailwind and Vite dashboard, FastAPI API, SQLite database and Python workflow runner already supported verified resumes, public-board search, matching, approvals, Gmail OAuth and interview preparation. The recruiter CRM could generate individual messages, but had no cross-contact review queue. Tasks from ChatGPT had no structured path into the database. The new workspaces reuse the existing login, profile, job, application, contact and email records.

| Implementation stage | Delivered |
| --- | --- |
| Reconcile incoming work | Transactional JSON, CSV and TSV imports, import history, record links and canonical listing reconciliation |
| Prioritize recruitment | Resume-based internship matching, pay and recency signals, checks for structured deadlines, availability and duration |
| Work with recruiters | Sales Navigator filters, reusable searches, lead capture, company opportunity links, CRM history and individual message review |
| Coordinate work | Twelve persisted specialist steps with dependency ordering, retry checkpoints, run logs and an opt-in local calendar schedule |
| Prepare public profile material | Editable drafts from verified career facts, exact-text approval and manual publication tracking |
| Verify and release | Alembic revision 0003, a legacy-data upgrade test and a browser check against the built app and a disposable API |

## Daily use

1. Open **Report Imports** for the output of your existing 8 AM IST job search and 9 AM IST recruitment email tasks. Paste one report at a time. The import result shows which records were added and which were matched. Choose a record to open it.
2. In **Sales Navigator**, filter saved contacts by role, company, location or school. Save the filter set to reuse it. **Search on LinkedIn** opens the official search page, where you apply the filters with your own subscription. Capture an individual profile or import an authorized contact list. Link a lead to an open role at their company.
3. Open **Automation Studio → Recruitment manager**. A new run defaults to public job boards and stored messages. Leave role and location blank to use resume-derived roles and saved relocation preferences, or enter a specific target. Select **View results** in the execution history to see matched jobs and open each prepared application. Choose **Stored opportunities** to search only the local catalog.
4. Review locally prepared applications in **Approval Center**. Review contact notes in **Outreach Review**. You can edit, approve and copy a message. After sending it yourself, choose **I sent this manually** to record the contact in the CRM. Editing approved text returns it to draft.
5. Open **LinkedIn Profile** for a headline, About, education, experience, skills, certifications, project descriptions or a project post. Drafting prefers verified master resume facts, with verified profile fields as fallback. Save your edits and approve the exact text before copying it. Manual publication can be recorded separately.

The recruitment manager prioritizes opportunities, eligibility, tailored resume versions, applications, company evidence, recruiter matching, personalized networking, recruitment mail, follow-ups and interviews. Its profile step runs after these, followed by a summary containing record IDs and database-derived analytics. The specialist steps use local deterministic logic. Provider-assisted advice is available separately in AI Command Center.

In **Email Intelligence**, review suggested actions and explicit ISO-format deadlines, confirm recruiter or application associations, then write a reply in Gmail. Google message thread IDs are stored for authorized Gmail messages. Warnings flag recognizable fee, credential and payment requests. Verify ambiguous dates and senders directly. Scheduled work runs while the Windows service process is running. A daily or weekly local start time accepts an IANA timezone such as `Asia/Kolkata`.

If a Recruitment manager run requests Gmail sync and Google authorization is unavailable, the Inbox step logs a warning and reviews stored messages. Follow-ups, interview preparation and reporting continue. To include new Gmail messages, connect Google under Settings → Integrations and start another run.

## Report formats

JSON accepts one record, an array of records, or an object with a `records` array. CSV and tab-separated paste require column headers. Each request accepts up to 500 records and one million characters. An invalid row rolls back the entire import. An exact replay, including reordered rows, returns the original receipt. Overlapping reports reuse matching records.

| Type | Required fields | Common optional fields |
| --- | --- | --- |
| job | type, title, company, url | location, description, posted_at, deadline, start_date, duration_months, salary_min, salary_max, currency, graduation_year, degree, min_years_experience |
| lead | type, name, company | role, location, alumni, contact, source, notes |
| email | type, sender, subject, body | Association is based on known references and recruiter contact information |

Use individual posting URLs. Dates use YYYY-MM-DD. Typed requirements from reports enter the database as unreviewed. Existing listings keep their stored information when matched by an import. A report cannot approve an application, record a send, or change its submission stage. The authenticated **Settings → Workspace** data export includes the local recruitment tables.

## Configuration and limits

| Integration | Requirements and scope |
| --- | --- |
| Local reports, CRM, drafts and coordinator | Local password and verified candidate information for candidate-specific drafting. Local mode requires no paid service. |
| LinkedIn and Sales Navigator | The candidate signs in on LinkedIn. Lead capture, authorized imports and copy-ready drafts are local. Sales Navigator searches and LinkedIn publication use the candidate's own session. |
| Job sites | Greenhouse, Lever, Ashby and supported public feeds use fixed endpoints. LinkedIn, Indeed, Unstop and Naukri offer search handoffs or authorized listing imports. |
| Gmail | Configure the Google OAuth client in the environment template and authorize the account in Settings. The Gmail scope is read-only. Replies are drafts for manual sending. |
| ChatGPT | Paste structured output from your existing tasks. There is no private task feed or subscription-credit dependency. |
| Optional LLM providers | The existing local rules, manual prompt, Ollama and opt-in Codex CLI workflows are supported. AI Command Center counts advice requests and input/output characters per provider. Token billing is available only from the provider. |
| Employer submissions | Approved browser-assisted preparation is available on supported forms. Automated submission and receipt verification run in the built-in test lab. Record actual external submissions using employer evidence. |

Company matching uses the stored company name. Aliases and subsidiaries require candidate reconciliation. Company briefs cite saved listing facts and research notes. Free-form start dates, deadlines and complex eligibility language may require review. An absent fact does not generate experience, credentials or a confirmed eligibility claim.

## Reproduce the release checks

Use a disposable `CAREERPILOT_DATA_DIR`, a disposable SQLite URL and `PYTHONPATH=backend`. Apply `python -m alembic -c backend/alembic.ini upgrade head`, then run `python -m alembic -c backend/alembic.ini check` and `python -m pytest backend/tests -q` using the project virtual environment. Install the bundled Playwright Chromium for browser tests. Run `npm --prefix frontend test`, `npm --prefix frontend run build` and `npm --prefix frontend run test:e2e -- --workers=1`.

Run `python scripts/verify_recruitment_ui.py` after building the frontend. The script creates a new SQLite database, temporary login and loopback server, then checks report replay, job-to-lead links, outreach edits and approvals, email associations and profile drafting. Supply `--assets DIRECTORY` for a staged frontend build. Public-board verification uses `python scripts/verify_live_boards.py`.
