"""Read public boards into a disposable database and verify repeat synchronizations."""
import asyncio
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


async def verify():
    from app.core import Job
    from app.db import SessionLocal, init_db
    from app.integrations import sync_board
    from sqlalchemy import func, select
    from fastapi import HTTPException

    init_db()
    boards = (("greenhouse", "datadog"), ("lever", "palantir"), ("ashby", "notion"))
    async def retry(pair):
        for attempt in range(3):
            try:
                return await sync_board(*pair)
            except HTTPException as exc:
                if exc.status_code not in {429, 502} or attempt == 2:
                    raise
                await asyncio.sleep(4)

    first = await asyncio.gather(*(retry(pair) for pair in boards))
    for result in first:
        print(f"{result['source']}: {result['received']} public listings", flush=True)
    with SessionLocal() as db:
        first_count = db.scalar(select(func.count(Job.id)))
    await asyncio.sleep(3.1)
    second = await asyncio.gather(*(retry(pair) for pair in boards))
    with SessionLocal() as db:
        second_count = db.scalar(select(func.count(Job.id)))
    if (any(item["received"] <= 0 for item in first + second)
            or any(item["imported"] for item in second) or first_count != second_count):
        raise SystemExit(f"Live boards empty or changed between calls ({first_count} → {second_count})")
    print(f"Repeat sync retained {second_count} unique listings.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="careerp-live-", ignore_cleanup_errors=True) as directory:
        os.environ.pop("CAREERPILOT_DATABASE_URL", None)
        os.environ.pop("DATABASE_URL", None)
        os.environ["CAREERPILOT_DATA_DIR"] = directory
        asyncio.run(verify())

