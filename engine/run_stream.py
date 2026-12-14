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
CONFIRM_SECONDS = 60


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
        self.chrome_state = None
        self.signal = asyncio.Event()
        self.generation = 0
        self.observers = 0
        self.timer = None
        self.task = None
        self.tavily_preview = None
        self.tavily_topics = set()
        self.tavily_status = ""
        self.leads_until = 0.0
        self.transfer_offer = None
        self.prepared_transfer = None
        self.last_transfer = None
        self.owner_epoch = 0
        self.reset_nonce = None
        self.resetting = False

    @classmethod
    def issue(cls, run_id, stop):
        secret = token_hex(32)
        return cls(run_id, secret, stop), secret

    @classmethod
    def completed(cls, run_id, digest, epoch, sequence):
        channel, _ = cls.issue(run_id, lambda: None)
        channel.digest = digest
        channel.owner_epoch = epoch
        channel.sequence = sequence
        channel.terminal = ("result", None)
        return channel

    def owns(self, token, epoch=None):
        return (not self.resetting and (epoch is None or epoch == self.owner_epoch)
                and owns_run(self.run_id, self.digest, token))

    def offer_transfer(self):
        code = token_hex(16)
        self.transfer_offer = (hashlib.sha256(code.encode()).digest(), time.monotonic() + CONFIRM_SECONDS)
        self.prepared_transfer = None
        return code

    def prepare_transfer(self, code, proof):
        ticket = self.transfer_offer
        if not ticket or time.monotonic() >= ticket[1] or self.resetting or not hmac.compare_digest(
                ticket[0], hashlib.sha256(code.encode()).digest()):
            return None
        digest = owner_digest(self.run_id, proof)
        if hmac.compare_digest(digest, self.digest):
            return None
        if self.prepared_transfer and not hmac.compare_digest(self.prepared_transfer, digest):
            return None
        self.prepared_transfer = digest
        return self.owner_epoch

    def recovered_transfer(self, code, proof, epoch):
        previous = self.last_transfer
        return bool(previous and epoch + 1 == self.owner_epoch and self.owns(proof)
                    and hmac.compare_digest(previous, hashlib.sha256(code.encode()).digest()))

    def commit_transfer(self, code, proof, epoch):
        digest = owner_digest(self.run_id, proof)
        if (epoch != self.owner_epoch or not self.prepared_transfer
                or not hmac.compare_digest(self.prepared_transfer, digest)
                or self.prepare_transfer(code, proof) is None):
            return False
        self.transfer_offer = None
        self.prepared_transfer = None
        self.last_transfer = hashlib.sha256(code.encode()).digest()
        self.digest = digest
        self.owner_epoch += 1
        self.reset_nonce = None
        self.generation += 1
        if self.timer:
            self.timer.cancel()
        schedule = self.schedule or asyncio.get_running_loop().call_later
        self.timer = schedule(OWNER_LEASE_SECONDS, self.owner_expired, self.generation)
        self.signal.set()
        return True

    def offer_reset(self):
        nonce = token_hex(16)
        self.reset_nonce = (hashlib.sha256(nonce.encode()).digest(), time.monotonic() + CONFIRM_SECONDS)
        return nonce

    def begin_reset(self, nonce):
        ticket = self.reset_nonce
        if not ticket or time.monotonic() >= ticket[1] or not hmac.compare_digest(
                ticket[0], hashlib.sha256(nonce.encode()).digest()):
            return False
        self.reset_nonce = None
        self.transfer_offer = None
        self.prepared_transfer = None
        self.resetting = True
        self.generation += 1
        if self.timer:
            self.timer.cancel()
            self.timer = None
        self.signal.set()
        return True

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
        elif name in {"chrome_status", "chrome_needs_human"}:
            self.chrome_state = data
        if name in {"result", "error"}:
            # Keep a result marker. Each delivery reopens the committed, policy-filtered snapshot.
            self.terminal = (name, data)
            if name == "result":
                self.leads_until = time.monotonic() + 120
            if self.timer:
                self.timer.cancel()
        else:
            replay = {**self.progress, "leads": [], "parcel_links": {}} if name == "progress" else data
            self.events.append((self.sequence, name, event_frame(self.sequence, name, replay)))
        self.signal.set()

    async def frames(self, cursor, generation, read):
        try:
            while not self.resetting and (not generation or generation == self.generation):
                if self.terminal is not None and cursor >= self.sequence:
                    return
                self.signal.clear()
                if self.events and cursor < self.events[0][0] - 1:
                    cursor = self.sequence - int(self.terminal is not None)
                    progress = {**self.progress, "leads": [], "parcel_links": {}}
                    yield event_frame(cursor, "snapshot", {"progress": progress, "coverage": self.coverage,
                                                           "chrome": self.chrome_state})
                for sequence, name, frame in tuple(self.events):
                    if self.resetting or generation and generation != self.generation:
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
                        if self.resetting or generation and generation != self.generation:
                            return
                        if data is None:
                            name, data = "error", {"detail": "This snapshot was removed by local retention policy."}
                        elif generation and time.monotonic() < self.leads_until:
                            admitted = {context.parcel.record_key for card in data.candidates for context in card.parcel_context}
                            data = data.model_copy(update={"leads": self.progress["leads"], "parcel_links": {
                                key: links for key, links in self.progress.get("parcel_links", {}).items() if key in admitted}})
                    yield event_frame(self.sequence, name, data)
                    return
                if self.sequence > cursor:
                    continue
                # A live subscriber sees the most recent state, never an old transient link.
                yield event_frame(cursor, "progress", self.progress if generation else {
                    **self.progress, "leads": [], "parcel_links": {}})
                if self.sequence > cursor or (generation and generation != self.generation):
                    continue
                try:
                    await asyncio.wait_for(self.signal.wait(), timeout=10)
                except TimeoutError:
                    continue
        finally:
            self.disconnect(generation)
