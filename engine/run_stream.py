"""Run capabilities and bounded, cursor-based SSE telemetry."""

import asyncio
import hashlib
import hmac
import json
import re
import time
from collections import deque
from secrets import token_hex

OWNER_LEASE_SECONDS = 2
MAX_SUBSCRIBERS = 8
HISTORY_LENGTH = 256


def owner_digest(run_id: str, token: str) -> str:
    return hashlib.sha256(f"{run_id}:0:{token}".encode("ascii")).hexdigest()


def owns_run(run_id: str, digest: str | None, token: str | None) -> bool:
    return bool(digest and token and re.fullmatch(r"[a-f0-9]{64}", token)
                and hmac.compare_digest(digest, owner_digest(run_id, token)))


def event_frame(sequence, name, data):
    payload = data.model_dump_json() if hasattr(data, "model_dump_json") else json.dumps(
        data, separators=(",", ":"), default=lambda value: value.model_dump(mode="json"))
    return f"id: {sequence}\nevent: {name}\ndata: {payload}\n\n"


class RunStream:
    def __init__(self, run_id, secret, stop, *, schedule=None):
        self.run_id = run_id
        self.digest = owner_digest(run_id, secret)
        self.stop = stop
        self.schedule = schedule
        self.sequence = 0
        self.events = deque(maxlen=HISTORY_LENGTH)
        self.coverage = []
        self.progress = {"stage": "Prepare", "outgoing": [], "leads": [], "pivots": []}
        self.terminal = None
        self.signal = asyncio.Event()
        self.generation = 0
        self.observers = 0
        self.timer = None
        self.task = None
        self.leads_until = 0.0
        self.transfer_offer = None

    @classmethod
    def issue(cls, run_id, stop):
        secret = token_hex(32)
        return cls(run_id, secret, stop), secret

    def owns(self, token):
        return owns_run(self.run_id, self.digest, token)

    def offer_transfer(self):
        code = token_hex(16)
        self.transfer_offer = (hashlib.sha256(code.encode()).digest(), time.monotonic() + 60)
        return code

    def accept_transfer(self, code):
        ticket = self.transfer_offer
        if not ticket or time.monotonic() >= ticket[1] or self.terminal is not None or not hmac.compare_digest(
            ticket[0], hashlib.sha256(code.encode()).digest(),
        ):
            return None
        token = token_hex(32)
        self.transfer_offer = None
        self.digest = owner_digest(self.run_id, token)
        self.generation += 1
        if self.timer:
            self.timer.cancel()
        schedule = self.schedule or asyncio.get_running_loop().call_later
        self.timer = schedule(OWNER_LEASE_SECONDS, self.owner_expired, self.generation)
        self.signal.set()
        return token

    def connect(self, owner):
        if owner:
            self.generation += 1
            if self.timer:
                self.timer.cancel()
                self.timer = None
            self.signal.set()
            return self.generation
        if self.observers >= MAX_SUBSCRIBERS - 1:
            return None
        self.observers += 1
        return 0

    def disconnect(self, generation):
        if not generation:
            self.observers -= 1
        elif generation == self.generation and self.terminal is None:
            schedule = self.schedule or asyncio.get_running_loop().call_later
            self.timer = schedule(OWNER_LEASE_SECONDS, self.owner_expired, generation)

    def owner_expired(self, generation):
        if generation == self.generation and self.terminal is None:
            self.timer = None
            self.stop()

    def publish(self, name, data):
        if self.terminal is not None:
            return
        self.sequence += 1
        if name == "progress":
            # Freeze mutable telemetry before yielding to any subscriber.
            self.progress = {**data, "outgoing": [item.copy() for item in data["outgoing"]],
                             "leads": list(data["leads"]), "pivots": list(data["pivots"])}
        elif name == "coverage":
            self.coverage.append(data)
        if name in {"result", "error"}:
            # Keep a result marker. Each delivery reopens the committed, policy-filtered snapshot.
            self.terminal = (name, data)
            if name == "result":
                self.leads_until = time.monotonic() + 120
            if self.timer:
                self.timer.cancel()
        else:
            replay = {**self.progress, "leads": []} if name == "progress" else data
            self.events.append((self.sequence, name, event_frame(self.sequence, name, replay)))
        self.signal.set()

    async def frames(self, cursor, generation, read):
        try:
            while not generation or generation == self.generation:
                if self.terminal is not None and cursor >= self.sequence:
                    return
                self.signal.clear()
                if self.events and cursor < self.events[0][0] - 1:
                    cursor = self.sequence - int(self.terminal is not None)
                    progress = {**self.progress, "leads": []}
                    yield event_frame(cursor, "snapshot", {"progress": progress, "coverage": self.coverage})
                for sequence, name, frame in tuple(self.events):
                    if generation and generation != self.generation:
                        return
                    if sequence > cursor:
                        cursor = sequence
                        yield event_frame(sequence, name, self.progress) if (
                            generation and name == "progress" and sequence == self.sequence
                        ) else frame
                if self.terminal is not None:
                    if cursor < self.sequence - 1:
                        continue
                    name, data = self.terminal
                    if name == "result":
                        data = await read()
                        if generation and generation != self.generation:
                            return
                        if data is None:
                            name, data = "error", {"detail": "This snapshot was removed by local retention policy."}
                        elif generation and self.progress["leads"] and time.monotonic() < self.leads_until:
                            data = data.model_copy(update={"leads": self.progress["leads"]})
                    yield event_frame(self.sequence, name, data)
                    return
                if self.sequence > cursor:
                    continue
                # A live subscriber sees the most recent state, never an old transient link.
                yield event_frame(cursor, "progress", self.progress if generation else {**self.progress, "leads": []})
                if self.sequence > cursor or (generation and generation != self.generation):
                    continue
                try:
                    await asyncio.wait_for(self.signal.wait(), timeout=10)
                except TimeoutError:
                    continue
        finally:
            self.disconnect(generation)
