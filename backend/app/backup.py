import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from .db import engine


def database_path() -> Path:
    file = engine.url.database
    if engine.dialect.name != "sqlite" or not file or file == ":memory:":
        raise ValueError("This command requires a file-based SQLite database")
    return Path(file).resolve()


def copy(source: Path, target: Path, *, remove_connection: bool):
    source = source.resolve(strict=True)
    target = target.resolve()
    if target == source or target.exists():
        raise ValueError("Choose a new target path")
    target.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
        if original.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Source database failed the integrity check")
        original.execute("SELECT version_num FROM alembic_version").fetchone()
        os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        try:
            with closing(sqlite3.connect(target)) as snapshot:
                original.backup(snapshot)
                if remove_connection:
                    snapshot.execute("DELETE FROM integration_state WHERE key = 'google'")
                    if snapshot.execute("SELECT 1 FROM sqlite_schema WHERE name = 'session_grants'").fetchone():
                        snapshot.execute("DELETE FROM session_grants")
                    snapshot.commit()
                if snapshot.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("Snapshot failed the integrity check")
        except (sqlite3.Error, OSError):
            target.unlink(missing_ok=True)
            raise


def cli():
    parser = argparse.ArgumentParser(description="Back up or restore a local CareerPilot database")
    actions = parser.add_subparsers(dest="action", required=True)
    backup = actions.add_parser("backup")
    backup.add_argument("target", type=Path)
    restore = actions.add_parser("restore")
    restore.add_argument("snapshot", type=Path)
    restore.add_argument("target", type=Path)
    args = parser.parse_args()
    try:
        source = database_path() if args.action == "backup" else args.snapshot
        copy(source, args.target, remove_connection=True)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Backup operation failed: {exc}\n")
    print(f"Verified SQLite snapshot written to {args.target.resolve()}")


if __name__ == "__main__":
    cli()

