import os
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import DATA_DIR


class Base(DeclarativeBase):
    pass


default_file = DATA_DIR / "careerpilot.db"
url = os.getenv("CAREERPILOT_DATABASE_URL") or os.getenv("DATABASE_URL")
if not url:
    default_file.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{default_file.as_posix()}"
sqlite = url.startswith("sqlite")
engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15} if sqlite else {}, pool_pre_ping=True)

if sqlite:
    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def init_db() -> None:
    from . import models  # noqa: F401

    Base.metadata.create_all(engine)
