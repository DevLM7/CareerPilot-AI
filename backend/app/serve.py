import asyncio
import os
from contextlib import suppress

import uvicorn

from .config import DATA_DIR


async def serve():
    server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=8765, access_log=False))
    request = DATA_DIR / "stop.request"
    pid = str(os.getpid())

    async def watch():
        while not server.should_exit:
            with suppress(OSError):
                if request.read_text(encoding="ascii").strip() == pid:
                    request.unlink(missing_ok=True)
                    server.should_exit = True
            await asyncio.sleep(0.35)

    watcher = asyncio.create_task(watch())
    try:
        await server.serve()
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher


if __name__ == "__main__":
    asyncio.run(serve())

