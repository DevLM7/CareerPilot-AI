# Development and verification

Run `setup.bat` once. Use a disposable data directory for development and tests. The API schema and interactive specification are available at [API docs](http://127.0.0.1:8765/docs) when the server is running. See the [API guide](api.md) for session and endpoint conventions.

```powershell
$env:PYTHONPATH = 'backend'
$env:CAREERPILOT_DATA_DIR = Join-Path (Get-Location).Path 'data/development'
.venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
.venv/Scripts/python.exe -m alembic -c backend/alembic.ini upgrade head
.venv/Scripts/python.exe -m alembic -c backend/alembic.ini check
.venv/Scripts/python.exe -m pytest backend/tests -q
.venv/Scripts/python.exe -m ruff check backend
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend test
```

Run the API using `python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --no-access-log`. For frontend development, run `npm run dev` from `frontend/`. Bootstrap a password on the dev data directory using `python -m app.security`. The Vite server proxies `/api` to FastAPI.

Use `python scripts/verify_live_boards.py` to verify the three public adapters using fresh disposable data. This reads public postings and may fail if a company renames or removes its board. Use documented fixtures for routine CI.

Compose runs on loopback. Create a password with `docker compose run --rm careerpilot python -m app.security`, then run `docker compose up --build`. Use a persistent volume for `/data`. The orchestration process is designed to recover queued workflows after restart. Run a single API worker for the default Windows deployment.

