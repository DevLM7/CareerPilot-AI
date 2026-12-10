import logging
import os
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from . import ai_runtime, automation, core, integrations, recruitment, resume_discovery, security
from .config import FRONTEND_DIR
from .db import Base, SessionLocal
from .models import Interview, Recruiter, utcnow

log = logging.getLogger("careerp")


@asynccontextmanager
async def lifespan(_app):
    await automation.start()
    try:
        yield
    finally:
        await automation.stop()


app = FastAPI(
    title="CareerPilot AI", version="0.1.0", description="Local career operations API", lifespan=lifespan,
)
app.middleware("http")(security.guard)
for module in (security, core, ai_runtime, integrations, automation, resume_discovery, recruitment):
    app.include_router(module.router)


@app.get("/health")
def health():
    return {"status": "ok", "pid": os.getpid()}


@app.get("/api/notifications")
def notifications():
    now = utcnow()
    soon = now + timedelta(days=7)
    with SessionLocal() as db:
        interviews = db.scalars(select(Interview).where(Interview.scheduled_at.between(now, soon)))
        recruiters = db.scalars(select(Recruiter).where(Recruiter.follow_up_at <= soon))
        records = [
            {"id": f"interview:{item.id}", "title": item.title, "kind": "Interview", "due_at": core.aware(item.scheduled_at)}
            for item in interviews
        ] + [
            {"id": f"recruiter:{item.id}", "title": item.name, "kind": "Follow-up", "due_at": core.aware(item.follow_up_at)}
            for item in recruiters
        ]
    return sorted(records, key=lambda record: record["due_at"].isoformat())


@app.get("/api/export")
def export():
    with SessionLocal() as db:
        data = {table.name: [dict(row) for row in db.execute(select(table)).mappings()]
                for table in Base.metadata.sorted_tables if table.name not in {"integration_state", "session_grants"}}
    return JSONResponse(jsonable_encoder({"version": 1, "tables": data}), headers={
        "Content-Disposition": 'attachment; filename="careerp-data.json"',
    })


if (FRONTEND_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIR / "assets"), name="assets")


@app.get("/{route:path}", include_in_schema=False)
def frontend(route: str):
    if route.startswith("api/"):
        return JSONResponse({"detail": "Endpoint not found"}, 404)
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return FileResponse(index, headers={
            "Cache-Control": "no-cache",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; "
                "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'"
            )
        })
    return HTMLResponse("<h1>CareerPilot AI</h1><p>Run setup.ps1 to build the dashboard.</p>", status_code=503)

