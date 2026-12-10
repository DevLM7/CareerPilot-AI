# Architecture

```mermaid
flowchart LR
    UI[React workspace] --> API[FastAPI]
    API --> Records[(SQLite or PostgreSQL)]
    API --> Queue[Persistent workflow runner]
    Queue --> Records
    Queue --> Boards[Public job boards]
    Queue --> Lab[Isolated Chromium lab]
    API --> Google[Authorized Gmail and Calendar]
    API --> Advice[Local advice, Codex, or Ollama]
```

| Layer | Implementation |
| --- | --- |
| Interface | React and TypeScript SPA with Vite, query caching, application views and live workflow events |
| API | FastAPI routers for session, career records, integration, provider advice, and workflows |
| Database | SQLAlchemy, explicit Alembic revisions, foreign keys, unique constraints, SQLite WAL locally |
| Workflow execution | Persistent schedules and queued runs, bounded concurrent work, leases, retries, pause and emergency stop |
| Candidate and application services | Structured candidate data, verified resumes, explainable matching, content-bound approvals, audited status history |
| Integration | Public knowledge sources, user-authorized Gmail read access, explicit Google Calendar event publishing, isolated browser lab |
| AI | Deterministic fallback, manual Codex prompts, optional documented `codex exec`, optional Ollama |

The dashboard and API share an origin in production. The server validates the request host, uses a local password hash and encrypted HTTP-only login cookie, and requires a session-bound CSRF token on state changes. Google OAuth uses PKCE and state bound to the login session. OAuth tokens are encrypted at rest, and data export excludes the connection table.

Job ingestion canonicalizes posting URLs and uses provider identifiers, timestamps, and closed status. Candidate data stays local unless the user chooses a provider or external action involving that data. Job descriptions, emails, and AI suggestions can inform a review. They have no authority to advance an application to automated submission.

The browser lab tests forms on an intercepted origin and aborts unrelated requests. It checks the current approval hash, verifies the posted content and document bytes, and validates the receipt before it records submission. Changes to approval-bound information require a new preparation and review cycle.

PostgreSQL can be configured using a SQLAlchemy URL. The production launch checklist still includes verifying PostgreSQL and configuring transport, logging, backups, and operations for the target installation.

