"""Synthetic, reproducible V13 FTS and phone benchmark. Run from the repository root."""

import hashlib
import json
import math
import platform
import random
import sqlite3
import tempfile
import time
from pathlib import Path

from engine.snapshots import SnapshotQuery
from engine.storage import Storage

ROWS = 500_000
RUNS = 3
SAMPLES = 500


def fixture(index):
    number = str(index).zfill(6)
    digits = str(5612000000 + index)
    return ("dbpr:benchmark", "dbpr", f"FL{number}", "Practice", f"Fixture Practice {number}",
            "Miami", "miami", "", "", "Current", number, f"Organization {index % 20000:05}", None,
            json.dumps({"business_phone": digits}))


def percentile(samples, fraction):
    return sorted(samples)[math.ceil(len(samples) * fraction) - 1] / 1_000_000


def run():
    print(f"Windows workload: {platform.platform()} | {platform.processor()} | SQLite {sqlite3.sqlite_version}")
    root = Path(".runtime")
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="v132-bench-", dir=root) as directory:
        store = Storage(Path(directory))
        with store.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("INSERT INTO official_snapshot VALUES(?,?,?,?,?)",
                               ("dbpr:benchmark", "dbpr", "2026-01-01", time.time() + 86400, "{}"))
            connection.executemany("INSERT INTO official_record VALUES(NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                   (fixture(index) for index in range(ROWS)))
        with store.connect() as connection:
            connection.execute("PRAGMA cache_size=-262144")
            indexes = random.Random(132).sample(range(ROWS), 120)
            cases = []
            for position, index in enumerate(indexes):
                if position < 35:
                    query = SnapshotQuery(text=f"Fixture Practice {index:06}")
                elif position < 60:
                    query = SnapshotQuery(text=f"FL{index:06}", exact_id=True)
                elif position < 90:
                    query = SnapshotQuery(text=f"Organization {index % 20000:05}")
                else:
                    query = None
                cases.append((index, query))

            def lookup(index, query):
                if query is None:
                    return store.search_registry_phone(str(5612000000 + index), connection=connection)
                return store.search_snapshots(query, connection=connection)

            expected = {
                index: sorted(f"FL{item:06}" for item in range(index % 20000, ROWS, 20000))
                if query and query.text.startswith("Organization") else [f"FL{index:06}"]
                for index, query in cases
            }
            print("Rows", connection.execute("SELECT count(*) FROM official_record").fetchone()[0],
                  "| cases", len(cases), "| expected SHA-256",
                  hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest())
            cold = []
            for index, query in cases:
                start = time.perf_counter_ns()
                actual = sorted(row["publisher_id"] for row in lookup(index, query))
                cold.append(time.perf_counter_ns() - start)
                assert actual == expected[index]
            print(f"First pass p95 {percentile(cold, .95):.3f} ms, p99 {percentile(cold, .99):.3f} ms")
            for run_id in range(1, RUNS + 1):
                ordered = list(cases)
                random.Random(run_id).shuffle(ordered)
                per_case = []
                phones = []
                combined = []
                for index, query in ordered:
                    samples = []
                    for _ in range(SAMPLES):
                        start = time.perf_counter_ns()
                        found = lookup(index, query)
                        samples.append(time.perf_counter_ns() - start)
                    assert sorted(row["publisher_id"] for row in found) == expected[index]
                    measured = percentile(samples, .95)
                    per_case.append(measured)
                    if query is None:
                        phones.append(measured)
                    combined.extend(samples)
                print(f"Warm pass {run_id}: worst per-query p95 {max(per_case):.3f} ms; "
                      f"worst phone p95 {max(phones):.3f} ms; pooled p99 {percentile(combined, .99):.3f} ms")
                assert max(per_case) < 5


if __name__ == "__main__":
    run()
