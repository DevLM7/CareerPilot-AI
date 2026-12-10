import asyncio
import json
import re
import time
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, SessionLocal
from .models import utcnow
from .portals import PORTALS

ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true",
}
MANUAL = [
    "Internshala", "Wellfound", "Glassdoor", "Foundit", "Cutshort", "Instahyre", "Workday", "SmartRecruiters",
    "Google Careers", "Microsoft Careers", "Amazon Jobs", "Other company career portals",
]
NAMES = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby"}
LAST_REQUEST = {}
DISCOVERY_SLOTS = asyncio.Semaphore(3)


class IntegrationState(Base):
    __tablename__ = "integration_state"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class BoardInput(BaseModel):
    source: str = Field(max_length=20)
    board: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in {"br", "div", "p", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag in {"div", "p", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_text(value: str) -> str:
    parser = TextExtractor()
    parser.feed(unescape(value))
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())


def parse_date(raw):
    if not raw:
        return None
    try:
        if isinstance(raw, (int, float)):
            return datetime.fromtimestamp(raw / 1000, tz=UTC)
        return datetime.fromisoformat(raw)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def annual_salary(source, row):
    if source == "lever":
        value = row.get("salaryRange") or {}
        if str(value.get("interval", "")).lower() not in {"per-year", "year", "annual", "annually"}:
            return {}
        low, high, currency = value.get("min"), value.get("max"), value.get("currency")
    elif source == "ashby":
        components = (row.get("compensation") or {}).get("summaryComponents") or []
        salary = [item for item in components
                  if item.get("compensationType") == "Salary" and item.get("interval") == "1 YEAR"]
        if len(salary) != 1:
            return {}
        low, high = salary[0].get("minValue"), salary[0].get("maxValue")
        currency = salary[0].get("currencyCode")
    else:
        return {}
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        return {}
    if not all(type(value) in (int, float) and 0 <= value <= 2_000_000_000 for value in (low, high)):
        return {}
    if low > high:
        return {}
    return {"salary_min": round(low), "salary_max": round(high), "currency": currency}


def normalize(source, board, data):
    from .schemas import JobInput

    rows = data if source == "lever" else data["jobs"]
    company = (data.get("name") if isinstance(data, dict) else None) or board
    for row in rows:
        if source == "greenhouse":
            title, url, key = row.get("title"), row.get("absolute_url"), row.get("id")
            location = (row.get("location") or {}).get("name")
            description = html_text(row.get("content") or "")
            posted = row.get("first_published")
        elif source == "lever":
            title, url, key = row.get("text"), row.get("hostedUrl"), row.get("id")
            location = (row.get("categories") or {}).get("location")
            description = row.get("descriptionPlain") or html_text(row.get("description") or "")
            description += "\n" + "\n".join(html_text(f"{item.get('text', '')}\n{item.get('content', '')}")
                                           for item in row.get("lists") or [])
            posted = row.get("createdAt")
        else:
            if not row.get("isListed", True):
                continue
            title, url, key = row.get("title"), row.get("jobUrl"), row.get("id") or row.get("jobUrl")
            location = row.get("location")
            description = row.get("descriptionPlain") or html_text(row.get("descriptionHtml") or "")
            posted = row.get("publishedAt")
        if not (title and url and key):
            continue
        workplace = str(row.get("workplaceType") or "").casefold()
        if workplace in {"remote", "hybrid"} and workplace not in (location or "").casefold():
            location = f"{workplace.title()} · {location}" if location else workplace.title()
        yield JobInput(title=title[:250], url=url, external_id=f"{board}:{key}"[:350],
                       source=source, company=company[:160], location=(location or "")[:200],
                       description=description[:45000], posted_at=parse_date(posted),
                       **annual_salary(source, row))


async def sync_board(source: str, board: str) -> dict:
    from sqlalchemy import select

    from .core import upsert_jobs
    from .models import Job

    if source not in ENDPOINTS or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", board):
        raise HTTPException(422, "Choose Greenhouse, Lever or Ashby and enter a valid board slug")
    lookup = board
    board = board.lower()
    state_key = f"{source}:{board}"
    async with DISCOVERY_SLOTS:
        now = time.monotonic()
        if now - LAST_REQUEST.get(state_key, -60) < 3:
            raise HTTPException(429, "Wait at least three seconds before syncing this board again")
        if len(LAST_REQUEST) >= 256:
            oldest = min(LAST_REQUEST, key=LAST_REQUEST.get)
            LAST_REQUEST.pop(oldest)
        LAST_REQUEST[state_key] = now
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                async with client.stream("GET", ENDPOINTS[source].format(board=lookup)) as response:
                    response.raise_for_status()
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 20 * 1024 * 1024:
                            raise ValueError("Public board response exceeds limit")
                rows = list(normalize(source, board, json.loads(body)))
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError) as error:
            with SessionLocal.begin() as db:
                state = db.get(IntegrationState, state_key)
                data = dict(state.data) if state else {}
                db.merge(IntegrationState(key=state_key, data={**data, "health": "failed"}))
            raise HTTPException(502, f"{NAMES[source]} could not return a valid public board") from error
        with SessionLocal.begin() as db:
            created = []
            result = upsert_jobs(db, [row.model_dump() for row in rows], created=created, public_feed=True)
            db.flush()
            job_ids = [row.id for row in result]
            present = {row.external_id for row in rows}
            previous = db.scalars(select(Job).where(
                Job.source == source, Job.external_id.startswith(f"{board}:", autoescape=True)
            ))
            for job in previous:
                job.expired = job.external_id not in present
            db.merge(IntegrationState(key=state_key, data={"last_sync": utcnow().isoformat(), "health": "ok"}))
        return {"source": source, "board": board, "received": len(rows), "imported": len(created), "job_ids": job_ids}


def capability_matrix():
    with SessionLocal() as db:
        states = {entry.key: entry.data for entry in db.query(IntegrationState).all()}
    items = []
    for key, name in NAMES.items():
        boards = [state for state_key, state in states.items() if state_key.startswith(f"{key}:")]
        dates = [state["last_sync"] for state in boards if "last_sync" in state]
        items.append({"name": name, "status": "Fully Supported", "discovery": "Public board API",
                      "applications": "Assisted Only", "auth": "None for discovery",
                      "rate_limit": "One request per board per 3 seconds",
                      "health": "failed" if any(row.get("health") == "failed" for row in boards)
                      else "ok" if dates else "not synced", "last_sync": max(dates, default=None)})
    items.append({"name": "Himalayas", "status": "Fully Supported", "discovery": "Remote jobs matched from a resume",
                  "applications": "Open original listing", "url": "https://himalayas.app/jobs", "last_sync": None})
    items.extend({
        "name": name, "url": url, "status": "Assisted Only",
        "discovery": "Save leads in Recruiter CRM" if key == "sales_navigator" else "Open a search from your resume",
        "applications": "Draft outreach" if key == "sales_navigator" else "Open original listing", "last_sync": None,
    } for key, (name, url) in PORTALS.items())
    items.extend({"name": name, "status": "Assisted Only", "discovery": "Manual link import",
                  "applications": "Open original listing", "last_sync": None} for name in MANUAL)
    return items

