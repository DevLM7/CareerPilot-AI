---
name: careerp-verify
description: Verify CareerPilot AI changes that affect local launch, application approvals, job-board sync, or release acceptance.
---

Run verification against a new disposable data directory. Set `CAREERPILOT_DATA_DIR` before importing the backend and apply the Alembic migrations. Use the synthetic browser lab to verify a matching content digest, one receipt, and a durable application transition. Run pytest and the frontend type check, tests, and production build.

For job-board changes, run `scripts/verify_live_boards.py` with a disposable database to check the public Greenhouse, Lever, and Ashby responses and repeat-sync deduplication. Treat OAuth as fixture-only until a real account is authorized for the current test. Report the operations run, their outcomes, and verification gaps.

