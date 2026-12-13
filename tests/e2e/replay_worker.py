"""Run the production ASGI app with one controllably slow fixture for stream tests."""

import asyncio
from dataclasses import replace
import os
from pathlib import Path
import sys

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from engine.discovery import Replay
from engine.main import create_app


jobs = Replay.jobs


def fixture_jobs(self, run, case, hop, parents):
    scheduled = jobs(self, run, case, hop, parents)
    if hop == 1 and run.research and run.research.query == "Research Alex in Boynton":
        def slow(job):
            async def execute():
                await asyncio.sleep(7)
                return await job.execute()
            return replace(job, execute=execute)
        return [slow(job) if job.provider == "dbpr" else job for job in scheduled]
    return scheduled


async def serve():
    runtime = Path(os.environ["PUBLICSCOPE_RUNTIME"])
    marker = runtime / "chromium-restart"
    while True:
        server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=4320, access_log=False,
                                               proxy_headers=False, timeout_graceful_shutdown=0))
        worker = asyncio.create_task(server.serve())
        while not worker.done() and not marker.is_file():
            await asyncio.sleep(0.05)
        restarting = marker.is_file() and not worker.done()
        if restarting:
            server.should_exit = True
        await worker
        if not restarting:
            break
        marker.unlink()


if __name__ == "__main__":
    Replay.jobs = fixture_jobs
    asyncio.run(serve())
