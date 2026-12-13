"""Run the production ASGI app with one controllably slow fixture for stream tests."""

import asyncio
from dataclasses import replace
from pathlib import Path
import sys

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from engine.discovery import Replay
from engine.main import app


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


if __name__ == "__main__":
    Replay.jobs = fixture_jobs
    uvicorn.run(app, host="127.0.0.1", port=4320, access_log=False, proxy_headers=False)
