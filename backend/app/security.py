import hashlib
import hmac
import json
import os
import secrets
import time
from collections import deque
from getpass import getpass
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import BigInteger, String, delete
from sqlalchemy.orm import Mapped, mapped_column
from starlette.responses import JSONResponse

from .config import DATA_DIR, PUBLIC_ORIGIN
from .db import Base, SessionLocal

router = APIRouter(prefix="/api")
COOKIE = "careerp_session"
PASSWORD = DATA_DIR / "password.json"
KEY = DATA_DIR / "local.key"
TTL = 12 * 3600
LOGIN_ATTEMPTS: deque[float] = deque()
ORIGINS = {PUBLIC_ORIGIN, "http://127.0.0.1:5173", "http://localhost:5173"}
if PUBLIC_ORIGIN == "http://127.0.0.1:8765":
    ORIGINS.add("http://localhost:8765")


class SessionGrant(Base):
    __tablename__ = "session_grants"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[int] = mapped_column(BigInteger, index=True)


def session_digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def cipher() -> Fernet:
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with os.fdopen(os.open(KEY, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(Fernet.generate_key())
    except FileExistsError:
        pass
    return Fernet(KEY.read_bytes())


def private_digest(namespace: str) -> str:
    cipher()
    return hmac.new(KEY.read_bytes(), namespace.encode(), "sha256").hexdigest()


def password_hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def password_valid(password: str) -> bool:
    if not PASSWORD.exists():
        return False
    data = json.loads(PASSWORD.read_text(encoding="utf-8"))
    return hmac.compare_digest(data["hash"], password_hash(password, bytes.fromhex(data["salt"])))


def read_session(request: Request) -> str | None:
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 400:
        return None
    try:
        csrf = cipher().decrypt(token.encode(), ttl=TTL).decode()
    except (InvalidToken, ValueError, TypeError):
        return None
    with SessionLocal() as db:
        grant = db.get(SessionGrant, session_digest(csrf))
        return csrf if grant and grant.expires_at > int(time.time()) else None


async def guard(request: Request, call_next):
    path = request.url.path
    expected_hosts = {"127.0.0.1", "localhost", "::1", urlsplit(PUBLIC_ORIGIN).hostname}
    if request.url.hostname not in expected_hosts:
        return JSONResponse({"detail": "Unrecognized host"}, 400)
    session = read_session(request) if path.startswith("/api/") else None
    request.state.csrf = session
    if path.startswith("/api/"):
        size = request.headers.get("content-length")
        if size and (not size.isdecimal() or int(size) > 12 * 1024 * 1024):
            return JSONResponse({"detail": "Request exceeds the 12 MB upload limit"}, 413)
        if path != "/api/session" and not session:
            return JSONResponse({"detail": "Sign in to CareerPilot AI"}, 401)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin and origin not in ORIGINS:
                return JSONResponse({"detail": "Unrecognized request origin"}, 403)
            signing_in = path == "/api/session" and request.method == "POST"
            if not signing_in and (not session or not hmac.compare_digest(
                request.headers.get("x-csrf-token", ""), session
            )):
                return JSONResponse({"detail": "Invalid CSRF token"}, 403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


class Login(BaseModel):
    password: str = Field(min_length=1, max_length=512)


@router.get("/session")
def session(request: Request):
    return {"authenticated": bool(request.state.csrf), "csrf": request.state.csrf,
            "configured": PASSWORD.exists()}


@router.post("/session")
async def login(data: Login, response: Response):
    now = time.monotonic()
    while LOGIN_ATTEMPTS and LOGIN_ATTEMPTS[0] < now - 60:
        LOGIN_ATTEMPTS.popleft()
    if len(LOGIN_ATTEMPTS) >= 8:
        return JSONResponse({"detail": "Try again in a minute"}, 429)
    if not PASSWORD.exists():
        return JSONResponse({"detail": "Run setup.ps1 to set your local password"}, 503)
    if not password_valid(data.password):
        LOGIN_ATTEMPTS.append(now)
        return JSONResponse({"detail": "Incorrect password"}, 401)
    LOGIN_ATTEMPTS.clear()
    csrf = secrets.token_urlsafe(32)
    now_seconds = int(time.time())
    with SessionLocal.begin() as db:
        db.execute(delete(SessionGrant).where(SessionGrant.expires_at <= now_seconds))
        db.add(SessionGrant(digest=session_digest(csrf), expires_at=now_seconds + TTL))
    response.set_cookie(COOKIE, cipher().encrypt(csrf.encode()).decode(), max_age=TTL, httponly=True,
                        samesite="lax", secure=PUBLIC_ORIGIN.startswith("https://"))
    return {"authenticated": True, "csrf": csrf}


@router.delete("/session")
def logout(request: Request, response: Response):
    with SessionLocal.begin() as db:
        db.execute(delete(SessionGrant).where(SessionGrant.digest == session_digest(request.state.csrf)))
    response.delete_cookie(COOKIE)
    return {"authenticated": False, "csrf": None}


def setup_password():
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if PASSWORD.exists():
        print("Local sign-in is configured.")
        return
    password = getpass("Set a local CareerPilot password (at least 12 characters): ")
    if len(password) < 12 or len(password) > 512 or password != getpass("Confirm password: "):
        raise SystemExit("Passwords must match and contain 12–512 characters. Run setup again.")
    salt = secrets.token_bytes(16)
    with os.fdopen(os.open(PASSWORD, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as stream:
        json.dump({"salt": salt.hex(), "hash": password_hash(password, salt)}, stream)
    cipher()


if __name__ == "__main__":
    setup_password()
