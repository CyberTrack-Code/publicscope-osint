"""Run with python -m tests.v10_snapshot_benchmark --runtime .runtime/v10-proof."""

import argparse
import hashlib
import itertools
import json
import math
import sys
from pathlib import Path
from random import Random
from time import perf_counter_ns

from engine.snapshots import SnapshotQuery
from engine.storage import Storage


def cohort(db):
    rows = db.execute("""SELECT publisher_id,name,city FROM (
        SELECT publisher_id,name,city,unit,row_number() OVER(PARTITION BY unit ORDER BY publisher_id,locator) ordinal
        FROM official_record WHERE length(name)>3)
        ORDER BY ordinal,unit LIMIT 120""").fetchall()
    if not rows:
        raise SystemExit("Import an eligible official snapshot before the benchmark.")
    queries = []
    for i, (identifier, name, city) in enumerate(itertools.islice(itertools.cycle(rows), 40)):
        queries.extend((SnapshotQuery(text=identifier, exact_id=True), SnapshotQuery(text=name[:150], city=city),
                        SnapshotQuery(text=f"NoEntryQ{i}" if i % 2 else name.split()[0][:150], prefix=i % 2 == 0)))
    return queries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--warm-samples", type=int, default=0)
    spec = parser.parse_args()
    if not 0 <= spec.warm_samples <= 500:
        parser.error("--warm-samples must be between 0 and 500")
    attempts = []

    def reject(event, args):
        if event.startswith(("socket.", "subprocess.", "os.startfile", "os.system", "os.spawn")):
            attempts.append(event)
            raise AssertionError("SQL benchmark attempted network access or child process creation.")

    sys.addaudithook(reject)
    storage = Storage(spec.runtime)
    with storage.connect() as db:
        queries = cohort(db)
        sqlite = db.execute("SELECT sqlite_version()").fetchone()[0]
        records = db.execute("SELECT count(*) FROM official_record").fetchone()[0]

    def measure(order, connection=None):
        durations, outcomes = [], {}
        for i in order:
            start = perf_counter_ns()
            rows = storage.search_snapshots(queries[i], connection=connection)
            durations.append((perf_counter_ns() - start) / 1_000_000)
            outcomes[i] = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        ordered = sorted(durations)
        percentiles = {f"p{p}": ordered[math.ceil(len(ordered) * p / 100) - 1] for p in (50, 95, 99)}
        return {**percentiles, "max": ordered[-1]}, outcomes

    def timing(stats):
        return " ".join(f"{label}={ms:.3f} ms" for label, ms in stats.items())

    cold, expected = measure(range(120))
    with storage.connect() as db:
        for query in queries[:10]:
            storage.search_snapshots(query, connection=db)
        for i, order in enumerate((range(120), reversed(range(120)), (*range(60, 120), *range(60))), 1):
            stats, observed = measure(order, db)
            assert observed == expected
            assert stats["p95"] < 10, f"warm pass {i} {timing(stats)}"
            print(f"warm pass {i} {timing(stats)}")
        for seed in range(10):
            order = list(range(len(queries)))
            Random(seed).shuffle(order)
            _, observed = measure(order, db)
            assert observed == expected
        print("V12-G4/G8 pilot: 10 seeded query orders produced identical result digests.")
        if spec.warm_samples:
            times = []
            for repeat in range(spec.warm_samples):
                order = [((index * 17) + repeat) % len(queries) for index in range(len(queries))]
                for index in order:
                    start = perf_counter_ns()
                    storage.search_snapshots(queries[index], connection=db)
                    times.append(perf_counter_ns() - start)
            p95 = sorted(times)[math.ceil(len(times) * .95) - 1] / 1_000_000
            print(f"V12-G4/G8 pilot: {len(times)} warm timings, {spec.warm_samples}/query, nearest-rank p95={p95:.3f} ms")
            assert p95 < 10
    assert not attempts
    digest = hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()
    print(f"SQLite {sqlite} | admitted rows={records} | queries=120 | fresh connection {timing(cold)} | socket events={len(attempts)} | result sha256={digest}")


if __name__ == "__main__":
    main()
