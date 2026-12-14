"""Synchronize reviewed public snapshots without delaying workstation startup."""

import asyncio
import csv
import logging
import sqlite3
import tempfile
import zipfile
from collections import Counter
from datetime import timedelta
from urllib.parse import urlsplit

from .registries import SEARCH_LANES
from .snapshots import bootstrap_artifacts, bootstrap_manifests, faa_airmen_artifact, now_utc, read_artifact
from .transport import UpstreamBlocked, UpstreamError, UpstreamNotFound, UpstreamRateLimited

LOGGER = logging.getLogger(__name__)
RECHECK_SECONDS = 30 * 60
RETRY_SECONDS = 6 * 60 * 60


class Bootstrap:
    def __init__(self, store, client, import_lock, *, enabled=True, artifacts=bootstrap_artifacts):
        self.store = store
        self.client = client
        self.import_lock = import_lock
        self.enabled = enabled
        self.artifacts = artifacts
        self.activity = {}
        self.retry_at = {}
        self.task = None
        self.timer = None
        self.paused = False

    def schedule(self):
        if self.enabled and self.timer is None:
            self.timer = asyncio.create_task(self._periodic())

    async def _periodic(self):
        while True:
            self.start(resume=False)
            await asyncio.sleep(RECHECK_SECONDS)

    def start(self, *, resume=True):
        if resume:
            self.paused = False
        if not self.enabled or self.paused or self.running:
            return False
        self.task = asyncio.create_task(self.sync())
        return True

    @property
    def running(self):
        return self.task is not None and not self.task.done()

    async def pause(self):
        self.paused = True
        if self.running:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        self.activity.clear()
        self.retry_at.clear()

    async def close(self):
        if self.timer:
            self.timer.cancel()
            await asyncio.gather(self.timer, return_exceptions=True)
        await self.pause()

    async def sync(self):
        try:
            active, revoked = await asyncio.to_thread(self.store.bootstrap_inventory)
            sources = {}
            for spec in self.artifacts(now_utc().date()):
                sources.setdefault(urlsplit(spec.url).netloc, []).append(spec)

            async def sync_host(specs):
                for spec in specs:
                    await self._sync_source(spec, active, revoked)

            async with asyncio.TaskGroup() as tasks:
                for specs in sources.values():
                    tasks.create_task(sync_host(specs))
        except asyncio.CancelledError:
            raise
        except (OSError, sqlite3.Error):
            LOGGER.warning("Automatic snapshot storage is temporarily unavailable.")

    async def _sync_source(self, spec, active, revoked):
        now = now_utc()
        due = []
        for unit, _ in spec.units:
            if unit in revoked or unit.split(":")[0] in revoked:
                continue
            expires, receipt = active.get(unit, (0, {}))
            fresh = (expires > now.timestamp() and receipt.get("artifact_url") == spec.url
                     and receipt.get("retrieved_at", "") > (now - timedelta(days=spec.refresh_days)).isoformat())
            if not fresh:
                due.append(unit)
        if not due or self.retry_at.get(spec.url, 0) > now.timestamp():
            return
        for unit in due:
            self.activity[unit] = "syncing"
        try:
            with tempfile.TemporaryFile(dir=self.store.directory) as file:
                release = spec
                try:
                    page = await self.client.download_bootstrap(spec.url, file)
                except UpstreamNotFound:
                    if spec.layout != "faa-airmen-basic":
                        raise
                    release = faa_airmen_artifact(now.date().replace(day=1) - timedelta(days=1))
                    file.seek(0)
                    file.truncate()
                    page = await self.client.download_bootstrap(release.url, file)
                for manifest in bootstrap_manifests(release, page):
                    if manifest.unit not in due:
                        continue
                    file.seek(0)
                    async with self.import_lock:
                        work = asyncio.create_task(asyncio.to_thread(self.store.import_snapshot, manifest,
                            read_artifact(file, manifest), automatic_policy=release.policy_url))
                        try:
                            await asyncio.shield(work)
                        except asyncio.CancelledError:
                            # The file and import lock must stay open until the transaction has finished.
                            await asyncio.gather(work, return_exceptions=True)
                            raise
                    self.activity[manifest.unit] = "active"
        except UpstreamRateLimited:
            self._failed(due, spec.url, "rate-limited")
        except UpstreamBlocked:
            self._failed(due, spec.url, "blocked")
        except UpstreamError:
            self._failed(due, spec.url, "upstream unavailable")
        except (ValueError, TypeError, csv.Error, zipfile.BadZipFile, UnicodeError):
            self._failed(due, spec.url, "release rejected")
        except (OSError, sqlite3.Error):
            self._failed(due, spec.url, "local storage unavailable")
        else:
            self.retry_at[spec.url] = now.timestamp() + RETRY_SECONDS

    def _failed(self, units, url, status):
        self.retry_at[url] = now_utc().timestamp() + RETRY_SECONDS
        for unit in units:
            if self.activity.get(unit) == "syncing":
                self.activity[unit] = status

    async def status(self):
        inventory, revoked = await asyncio.to_thread(self.store.bootstrap_inventory)
        now = now_utc()
        active = [receipt["publisher"] for expires, receipt in inventory.values() if expires > now.timestamp()]
        counts = Counter(active)
        sources = []
        specs = self.artifacts(now.date())
        for lane in SEARCH_LANES:
            units = [unit for spec in specs for unit, _ in spec.units if unit.split(":")[0] == lane.key]
            statuses = Counter("revoked" if unit in revoked or lane.key in revoked else self.activity.get(
                unit, "active" if inventory.get(unit, (0,))[0] > now.timestamp() else "scheduled") for unit in units)
            sources.append({"key": lane.key, "label": lane.label, "url": lane.url, "detail": lane.detail,
                            "availability": lane.availability, "active_snapshots": sum(counts[p] for p in lane.snapshots),
                            "sync": statuses})
        return {"running": self.running, "enabled": self.enabled, "paused": self.paused, "sources": sources,
                "active_snapshots": len(active)}
