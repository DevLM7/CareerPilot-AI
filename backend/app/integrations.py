import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from .ai_runtime import providers
from .ats import BoardInput, IntegrationState, capability_matrix, html_text
from .ats import sync_board as sync_board
from .config import PUBLIC_ORIGIN
from .db import Base, SessionLocal
from .models import Application, Interview, Recruiter, utcnow
from .security import cipher, private_digest

router = APIRouter(prefix="/api")
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"
TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
SYNC_LOCK = asyncio.Lock()
TOKEN_LOCK = asyncio.Lock()
GOOGLE_KEY = "google"
RECRUITMENT_QUERY = ("newer_than:90d {subject:application subject:interview subject:assessment "
                     "subject:recruiting subject:job subject:offer}")


class EmailRecord(Base):
    __tablename__ = "recruitment_email"
    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(128), unique=True)
    sender: Mapped[str] = mapped_column(String(300))
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(40), index=True)
    reply: Mapped[str] = mapped_column(Text, default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"))
    interview_id: Mapped[int | None] = mapped_column(ForeignKey("interviews.id", ondelete="SET NULL"))


class EmailInput(BaseModel):
    sender: str = Field(min_length=1, max_length=300)
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=45000)
    application_id: int | None = Field(default=None, ge=1)


class MailContext(Base):
    __tablename__ = "mail_context"
    email_id: Mapped[int] = mapped_column(ForeignKey("recruitment_email.id", ondelete="CASCADE"), primary_key=True)
    recruiter_id: Mapped[int | None] = mapped_column(ForeignKey("recruiters.id", ondelete="SET NULL"))
    thread_id: Mapped[str | None] = mapped_column(String(160), index=True)


class RecruiterAssociation(BaseModel):
    recruiter_id: int = Field(gt=0)


class EventInput(BaseModel):
    start: datetime
    end: datetime
    timezone: str = Field(default="Asia/Kolkata", max_length=100)


class EmailAssociation(BaseModel):
    application_id: int = Field(gt=0)


def google_config():
    return os.getenv("GOOGLE_CLIENT_ID"), os.getenv("GOOGLE_CLIENT_SECRET")


def google_state():
    with SessionLocal() as db:
        state = db.get(IntegrationState, GOOGLE_KEY)
        return dict(state.data) if state else {}


def put_google_state(data):
    with SessionLocal.begin() as db:
        db.merge(IntegrationState(key=GOOGLE_KEY, data=data))


def redirect_uri():
    return f"{PUBLIC_ORIGIN}/api/integrations/google/callback"


def seal(value) -> str:
    return cipher().encrypt(json.dumps(value, ensure_ascii=False).encode()).decode()


def unseal(value, ttl=None):
    return json.loads(cipher().decrypt(value.encode(), ttl=ttl))


@router.get("/integrations")
def integrations():
    google = google_state()
    return {
        "platforms": capability_matrix(), "providers": providers(),
        "google": {"configured": all(google_config()), "connected": bool(google.get("token")),
                   "last_sync": google.get("last_sync"), "active_scopes": google.get("scopes", [])},
    }


@router.post("/integrations/sync")
async def discovery(payload: BoardInput):
    return await sync_board(payload.source, payload.board)


@router.post("/integrations/google/connect")
def connect(request: Request):
    client, secret = google_config()
    if not client or not secret:
        raise HTTPException(409, "Configure the Google web OAuth client in .env and restart")
    verifier = secrets.token_urlsafe(48)
    state = seal({"csrf": request.state.csrf, "verifier": verifier})
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    query = urlencode({"client_id": client, "redirect_uri": redirect_uri(), "response_type": "code",
                       "scope": f"{GMAIL_SCOPE} {CALENDAR_SCOPE}", "access_type": "offline",
                       "prompt": "consent", "state": state, "code_challenge": challenge,
                       "code_challenge_method": "S256"})
    return {"url": f"https://accounts.google.com/o/oauth2/v2/auth?{query}"}


async def token_request(form):
    client, secret = google_config()
    if not client or not secret:
        raise HTTPException(409, "Configure Google OAuth first")
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False) as api:
            result = await api.post(TOKEN_URL, data={**form, "client_id": client, "client_secret": secret})
            result.raise_for_status()
            data = result.json()
            if not data.get("access_token"):
                raise ValueError("Missing access token")
            data["expires_at"] = utcnow().timestamp() + int(data.get("expires_in", 3600))
            return data
    except (httpx.HTTPError, ValueError, TypeError) as error:
        raise HTTPException(502, "Google authorization failed. Reconnect in Settings.") from error


@router.get("/integrations/google/callback", include_in_schema=False)
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error:
        return RedirectResponse("/?google=declined")
    if not code or len(state) > 2048 or not state:
        raise HTTPException(403, "Missing authorization response")
    try:
        claims = unseal(state, ttl=600)
        if not hmac.compare_digest(claims["csrf"], request.state.csrf):
            raise InvalidToken()
    except (InvalidToken, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(403, "Google OAuth state is invalid or expired") from exc
    async with TOKEN_LOCK:
        data = await token_request({"code": code, "redirect_uri": redirect_uri(),
                                    "code_verifier": claims["verifier"], "grant_type": "authorization_code"})
        put_google_state({"token": seal(data), "scopes": data.get("scope", "").split()})
    return RedirectResponse("/?google=connected")


@router.post("/integrations/google/disconnect")
async def disconnect():
    async with TOKEN_LOCK:
        data = google_state()
        revoked = False
        if data.get("token"):
            try:
                token = unseal(data["token"])
                async with httpx.AsyncClient(timeout=10) as api:
                    response = await api.post("https://oauth2.googleapis.com/revoke", data={
                        "token": token.get("refresh_token") or token["access_token"],
                    })
                    revoked = response.is_success
            except (httpx.HTTPError, InvalidToken, KeyError, ValueError):
                pass
        put_google_state({})
    return {"connected": False, "revoked": revoked}


async def access_token(scope: str):
    async with TOKEN_LOCK:
        state = google_state()
        if scope not in state.get("scopes", []) or not state.get("token"):
            raise HTTPException(409, "Authorize this Google integration in Settings")
        try:
            token = unseal(state["token"])
        except (InvalidToken, ValueError) as exc:
            raise HTTPException(409, "Stored Google grant is invalid. Reconnect in Settings.") from exc
        if token.get("expires_at", 0) < utcnow().timestamp() + 90:
            renewal = token.get("refresh_token")
            if not renewal:
                raise HTTPException(409, "Google authorization expired. Reconnect in Settings.")
            token = {**token, **await token_request({"refresh_token": renewal, "grant_type": "refresh_token"})}
            put_google_state({**state, "token": seal(token)})
        return token["access_token"]


PATTERNS = [
    ("suspicious", r"(?:pay|send|transfer).{0,35}(?:registration fee|security deposit|gift card|crypto)|(?:send|share).{0,30}(?:one.time password|bank login|your otp)"),
    ("incomplete", r"incomplete application|application is incomplete|finish your application|complete your application"),
    ("rejected", r"not (?:be moving|move forward)|unfortunately.{0,60}(?:application|position)|not selected"),
    ("offer", r"offer letter|pleased to offer|employment offer"),
    ("interview", r"interview (?:invitation|schedule|with|request)|invite.{0,45}interview|schedule.{0,30}interview"),
    ("assessment", r"assessment invitation|coding challenge|complete.{0,30}assessment|online assessment"),
    ("confirmation", r"application (?:confirmation|received)|received your application|thank you for applying"),
    ("alert", r"job alert|new jobs|jobs for you"),
    ("recruiter_response", r"reaching out (?:about|regarding)|thanks for your interest|your background|available to discuss"),
]
TRANSITIONS = {"confirmation": "confirmation_received", "interview": "interview",
               "offer": "offer", "assessment": "assessment", "rejected": "rejected"}
REPLIES = {
    "incomplete": "Thank you for the reminder. Could you confirm which part of my application is outstanding?",
    "recruiter_response": "Thank you for reaching out. Could you share the role details and next steps?",
    "interview": "Thank you for the invitation. I’m interested in learning more about the role. Could you confirm the time zone, format, and anything I should prepare?",
    "assessment": "Thank you for sharing the assessment. Could you confirm the deadline and any instructions about permitted resources?",
    "offer": "Thank you for the offer. I appreciate the opportunity and would like to review the written terms and response deadline.",
    "rejected": "Thank you for considering my application and for the update.",
}


def classify(subject: str, body: str):
    joined = f"{subject}\n{body[:3500]}".casefold()
    for link in re.findall(r"https?://[^\s<>]+", joined):
        try:
            target = urlsplit(link)
            if target.username is not None or target.password is not None:
                return "suspicious"
        except ValueError:
            return "suspicious"
    return next((kind for kind, pattern in PATTERNS if re.search(pattern, joined)), "other")


def application_for_reference(db, payload):
    latest = db.scalars(select(Application).where(Application.reference != "")).all()
    joined = f"{payload.subject}\n{payload.body}"
    matches = [row for row in latest if len(row.reference) >= 8 and
               re.search(rf"(?<![\w-]){re.escape(row.reference)}(?![\w-])", joined, re.I)]
    return matches[0] if len(matches) == 1 else None


def interview_time(text: str):
    # A date without an explicit offset remains unconfirmed in the interview record.
    matched = re.search(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})", text)
    if matched:
        try:
            return datetime.fromisoformat(matched.group(0)).astimezone(timezone.utc)
        except ValueError:
            pass
    return None


def email_output(record, context=None):
    data = {key: getattr(record, key) for key in (
        "id", "sender", "subject", "body", "category", "reply", "received_at", "application_id", "interview_id"
    )}
    if record.received_at.tzinfo is None:
        data["received_at"] = record.received_at.replace(tzinfo=timezone.utc)
    category = classify(record.subject, record.body)
    data.update(category=category, reply=REPLIES.get(category, ""), suggested_status=TRANSITIONS.get(category))
    data["recruiter_id"] = context.recruiter_id if context else None
    data["thread_id"] = context.thread_id if context else None
    actions = {"suspicious": "Verify the sender through the employer’s official careers site before responding.",
               "incomplete": "Open the original application and review the missing items.",
               "assessment": "Check the assessment instructions and confirm the deadline.",
               "interview": "Confirm the time zone and prepare for the interview.",
               "recruiter_response": "Review the recruiter's question and draft a reply.",
               "offer": "Review the written terms and response deadline."}
    data["next_action"] = actions.get(category)
    deadline = re.search(r"(?:deadline|due|complete by|submit by|before|by)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)?)",
                         f"{record.subject}\n{record.body}", re.I)
    data["deadline_text"] = deadline[1] if deadline else None
    return data


def apply_email_status(db, record, app):
    from .core import TRANSITIONS as application_transitions
    from .core import aware, record_transition

    next_status = TRANSITIONS.get(classify(record.subject, record.body))
    if not app.reference or next_status not in application_transitions.get(app.status, set()):
        return False
    latest = app.events[-1] if app.events else None
    if latest and aware(record.received_at) < aware(latest.created_at):
        return False
    record_transition(db, app, next_status, note=record.subject,
                      evidence=f"User-linked recruitment email from {record.sender} · {record.external_id}")
    return True


def ingest_email(db, payload: EmailInput, external_id: str, *, received=None, associate=False, thread_id=None):
    previous = db.scalar(select(EmailRecord).where(EmailRecord.external_id == external_id))
    if previous:
        return previous, False
    # Distinct Gmail messages may have identical text. Reconcile only across manual/report imports.
    same = select(EmailRecord).where(EmailRecord.sender == payload.sender, EmailRecord.subject == payload.subject,
                                     EmailRecord.body == payload.body)
    if external_id.startswith("gmail:"):
        same = same.where(EmailRecord.external_id.not_like("gmail:%"))
    previous = db.scalar(same.order_by(EmailRecord.id).limit(1))
    if previous and not payload.application_id:
        if external_id.startswith("gmail:"):
            previous.external_id, previous.received_at = external_id, received or previous.received_at
            context = db.get(MailContext, previous.id) or MailContext(email_id=previous.id)
            context.thread_id = thread_id
            db.add(context)
        return previous, False
    app = db.get(Application, payload.application_id) if payload.application_id else None
    if payload.application_id and not app:
        raise HTTPException(404, "Application not found")
    if not app and associate:
        app = application_for_reference(db, payload)
        if app is None and thread_id:
            related = db.scalars(select(EmailRecord.application_id).join(MailContext).where(
                MailContext.thread_id == thread_id, EmailRecord.application_id.is_not(None)).distinct().limit(2)).all()
            if len(related) == 1:
                app = db.get(Application, related[0])
    category = classify(payload.subject, payload.body)
    record = EmailRecord(external_id=external_id, **payload.model_dump(exclude={"application_id"}),
                         category=category, reply=REPLIES.get(category, ""),
                         application_id=app.id if app else None, received_at=received or utcnow())
    db.add(record)
    # A reference match associates imported mail. User linkage is needed before changing tracked status.
    if payload.application_id:
        apply_email_status(db, record, app)
    if category == "interview":
        when = interview_time(f"{payload.subject}\n{payload.body}")
        title = f"{app.job.company} · {app.job.title}" if app else payload.subject
        interview = db.scalar(select(Interview).where(
            Interview.application_id == (app.id if app else None), Interview.title == title[:220],
            Interview.scheduled_at == when,
        ).limit(1))
        if interview is None:
            interview = Interview(application_id=app.id if app else None, title=title[:220], scheduled_at=when,
                                  notes=f"From {payload.sender}. Verify the schedule before publishing.", kind="Interview")
            db.add(interview)
            db.flush()
        record.interview_id = interview.id
    db.flush()
    address = parseaddr(payload.sender)[1].casefold()
    contacts = [r.id for r in db.scalars(select(Recruiter)) if address and "@" in address and
                parseaddr(r.contact)[1].casefold() == address]
    db.add(MailContext(email_id=record.id, thread_id=thread_id, recruiter_id=contacts[0] if len(contacts) == 1 else None))
    return record, True


@router.get("/email")
def emails():
    with SessionLocal() as db:
        records = db.execute(select(EmailRecord, MailContext).outerjoin(MailContext)
                             .order_by(EmailRecord.received_at.desc()).limit(250))
        return [email_output(row, context) for row, context in records]


@router.post("/email/{email_id}/recruiter")
def link_email_recruiter(email_id: int, payload: RecruiterAssociation):
    with SessionLocal.begin() as db:
        if not db.get(EmailRecord, email_id) or not db.get(Recruiter, payload.recruiter_id):
            raise HTTPException(404, "Email or recruiter not found")
        link = db.get(MailContext, email_id) or MailContext(email_id=email_id)
        link.recruiter_id = payload.recruiter_id
        db.add(link)
        return {"email_id": email_id, "recruiter_id": link.recruiter_id}


@router.post("/email/import")
def import_email(payload: EmailInput):
    identity = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
    with SessionLocal.begin() as db:
        row, created = ingest_email(db, payload, f"manual:{identity}")
        return {**email_output(row), "created": created}


@router.post("/email/{email_id}/associate")
def associate_email(email_id: int, payload: EmailAssociation):
    with SessionLocal.begin() as db:
        record = db.get(EmailRecord, email_id)
        application = db.get(Application, payload.application_id)
        if not record or not application or application.job.source == "fixture":
            raise HTTPException(404, "Email or application not found")
        if record.application_id and record.application_id != application.id:
            raise HTTPException(409, "This email is already associated with another application")
        record.application_id = application.id
        if record.interview_id:
            interview = db.get(Interview, record.interview_id)
            if interview and not interview.application_id:
                interview.application_id = application.id
        applied = apply_email_status(db, record, application)
        return {**email_output(record), "applied": applied}


def gmail_text(message):
    plain, html = [], []

    def scan(part, depth=0):
        if depth > 12 or part.get("filename"):
            return
        mime = part.get("mimeType")
        content = (part.get("body") or {}).get("data", "")
        if mime in {"text/plain", "text/html"} and content:
            decoded = base64.urlsafe_b64decode(content[:120000] + "==").decode("utf-8", "replace")
            (plain if mime == "text/plain" else html).append(decoded)
        for child in part.get("parts", [])[:50]:
            scan(child, depth + 1)

    scan(message["payload"])
    return ("\n".join(plain) if plain else html_text("\n".join(html)))[:45000]


@router.post("/email/sync")
async def sync_gmail():
    async with SYNC_LOCK:
        token = await access_token(GMAIL_SCOPE)
        token_tag = hashlib.sha256(token.encode()).digest()
        page = google_state().get("mail_cursor")
        imported = total = 0
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=False, headers={
                "Authorization": f"Bearer {token}"
            }) as client:
                messages = []
                for index in range(3):
                    params = {"q": RECRUITMENT_QUERY, "maxResults": 50}
                    if page:
                        params["pageToken"] = page
                    result = await client.get(f"{GMAIL}/messages", params=params)
                    if result.status_code == 400 and index == 0 and page:
                        result = await client.get(f"{GMAIL}/messages",
                                                  params={"q": RECRUITMENT_QUERY, "maxResults": 50})
                    result.raise_for_status()
                    data = result.json()
                    messages.extend(data.get("messages", [])[:50])
                    page = data.get("nextPageToken")
                    if not page:
                        break
                for item in messages:
                    identifier = item.get("id", "")
                    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", identifier):
                        continue
                    external_id = f"gmail:{identifier}"
                    with SessionLocal() as db:
                        if db.scalar(select(EmailRecord.id).where(EmailRecord.external_id == external_id)):
                            continue
                    response = await client.get(f"{GMAIL}/messages/{identifier}", params={"format": "full"})
                    if response.status_code == 404:
                        continue
                    response.raise_for_status()
                    raw = response.json()
                    headers = {header["name"].casefold(): header["value"]
                               for header in raw["payload"].get("headers", [])}
                    body = gmail_text(raw) or raw.get("snippet") or "(Empty message)"
                    sender = headers.get("from") or "(Unknown)"
                    subject = headers.get("subject") or "(No subject)"
                    total += 1
                    if classify(subject, body) == "other":
                        continue
                    received = datetime.fromtimestamp(int(raw["internalDate"]) / 1000, tz=timezone.utc)
                    with SessionLocal.begin() as db:
                        _, created = ingest_email(db, EmailInput(sender=sender[:300], subject=subject[:500],
                                                                  body=body[:45000]), external_id,
                                                  received=received, associate=True, thread_id=str(raw.get("threadId", ""))[:160] or None)
                        imported += int(created)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(502, "Gmail did not complete this sync. Check authorization and retry.") from exc
        async with TOKEN_LOCK:
            current = google_state()
            if current.get("token"):
                try:
                    current_tag = hashlib.sha256(unseal(current["token"])["access_token"].encode()).digest()
                    if hmac.compare_digest(token_tag, current_tag):
                        put_google_state({**current, "last_sync": utcnow().isoformat(), "mail_cursor": page})
                except (InvalidToken, ValueError, KeyError):
                    pass
        return {"imported": imported, "received": total, "more": bool(page)}


@router.post("/calendar/{interview_id}")
async def publish_calendar(interview_id: int, payload: EventInput):
    if (payload.start.tzinfo is None or payload.end.tzinfo is None or
            not timedelta(0) < payload.end - payload.start <= timedelta(hours=12)):
        raise HTTPException(422, "Enter timezone-aware start and end times within 12 hours")
    try:
        tz = ZoneInfo(payload.timezone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(422, "Choose a valid timezone") from exc
    with SessionLocal() as db:
        row = db.get(Interview, interview_id)
        if not row:
            raise HTTPException(404, "Interview not found")
        title = row.title
    token = await access_token(CALENDAR_SCOPE)
    # Stable per-interview event ID prevents duplicate events after a timeout.
    event_id = private_digest(f"interview:{interview_id}")
    data = {"id": event_id, "summary": title, "visibility": "private",
            "start": {"dateTime": payload.start.astimezone(tz).isoformat(), "timeZone": payload.timezone},
            "end": {"dateTime": payload.end.astimezone(tz).isoformat(), "timeZone": payload.timezone}}
    try:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False, headers={
            "Authorization": f"Bearer {token}"
        }) as client:
            result = await client.post(CALENDAR, params={"sendUpdates": "none"}, json=data)
            if result.status_code == 409:
                result = await client.patch(f"{CALENDAR}/{event_id}", params={"sendUpdates": "none"},
                                            json={key: value for key, value in data.items() if key != "id"})
            result.raise_for_status()
            event = result.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(502, "Google Calendar did not confirm the event") from exc
    return {"id": event["id"], "url": event.get("htmlLink")}

