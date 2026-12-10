# API guide

The API origin is `http://127.0.0.1:8765` on Windows. [Swagger UI](http://127.0.0.1:8765/docs) and the [OpenAPI document](http://127.0.0.1:8765/openapi.json) show request and response schemas.

## Authentication

Send `POST /api/session` with a JSON object containing the `password` chosen during setup. Save the HTTP-only session cookie and the `csrf` value in the response. Include the cookie on all API requests. Include `X-CSRF-Token` on writes. `GET /api/session` returns the current state and CSRF value. `DELETE /api/session` revokes the session grant.

## Common operations

| Resource | Example requests |
| --- | --- |
| Candidate | `GET /api/profile`, `PUT /api/profile` |
| Jobs | `GET /api/jobs`, `POST /api/jobs`, `POST /api/jobs/{id}/shortlist`, `PUT /api/jobs/{id}/requirements` |
| Resume | `POST /api/resumes` with multipart fields `file` and `title`, then `PUT /api/resumes/{id}` to verify reviewed content |
| Resume job search | `GET /api/resume-job-search/{id}` suggests titles, skills, and location. `POST /api/resume-job-search/{id}` searches public feeds with optional `role`, `location`, and `include_remote` overrides. |
| Applications | `POST /api/jobs/{id}/prepare`, `GET /api/applications/{id}`, `POST /api/applications/{id}/approve` |
| Workflow | `GET /api/automation/templates`, `POST /api/automation/runs`, `GET /api/automation/runs/{id}/stream` |
| Public boards | `POST /api/integrations/sync` with `source` and `board` |
| Email | `POST /api/email/import`, `POST /api/email/sync`, `POST /api/email/{id}/associate` |
| Calendar | `POST /api/calendar/{interview_id}` with offset-aware `start`, `end`, and IANA `timezone` |
| Advice | `POST /api/ai/assist` with `provider`, `task`, and `text` |
| Export | `GET /api/export` |

Approve the exact latest `content_hash` returned by the application detail endpoint. A 409 means a conflict or a stale or disallowed operation. Fetch the current record before retrying. A 422 indicates rejected inputs. Application workflow runs are asynchronous and return a persisted run identifier. Use the run endpoint or the authenticated event stream to follow progress.

