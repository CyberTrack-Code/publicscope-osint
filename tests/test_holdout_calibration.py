"""Evaluate a frozen synthetic cohort with labels withheld from the resolver."""

import asyncio
import json
from dataclasses import replace
from datetime import date
from hashlib import sha256
from pathlib import Path

from engine.discovery import Discovery
from engine.models import SparseSearch
from engine.postal_address import AddressWindow
from engine.resolve import discard_address_windows, paired_components
from engine.storage import Storage

FIXTURE = Path(__file__).with_name("fixtures") / "blinded_holdout.json"
DIGEST = "28e6f1ecfb327d0c7135b458d300f7cfc9a3ff1a2f306af75669033e80f90ac6"

# Frozen synthetic development bins: upper score, matched count, total.
# The holdout labels are used for evaluation only.
DEVELOPMENT = [(10, 0, 20), (20, 3, 20), (30, 6, 20),
               (40, 5, 20), (65, 13, 20), (100, 19, 20)]


def isotonic_bins(bins):
    blocks = []
    for ceiling, hits, total in bins:
        blocks.append((ceiling, hits, total))
        while len(blocks) > 1:
            previous, current = blocks[-2:]
            if previous[1] * current[2] <= current[1] * previous[2]:
                break
            blocks[-2:] = [(current[0], previous[1] + current[1], previous[2] + current[2])]
    return [(ceiling, hits / total) for ceiling, hits, total in blocks]


def test_frozen_synthetic_holdout(tmp_path):
    data = FIXTURE.read_bytes().replace(b"\r\n", b"\n")
    assert sha256(data).hexdigest() == DIGEST
    fixture = json.loads(data)
    discovery = Discovery(None, Storage(tmp_path), FIXTURE, live=False)
    curve = isotonic_bins(DEVELOPMENT)
    mapped = [next(value for ceiling, value in curve if score <= ceiling) for score in range(101)]
    assert mapped == sorted(mapped)

    async def evaluate():
        positive = recall = abstentions = false_merges = 0
        losses = []
        for case in fixture["cases"]:
            inputs = {key: case[key] for key in ("query", "seed")}
            query = SparseSearch.model_validate(inputs["query"])
            result = await discovery.run(discovery.prepare(query)["id"], fixture_case=inputs)
            truth = case["truth"]
            assert result.status == truth["status"], case["id"]
            target = truth.get("target")
            groups = [{fact.record_key for fact in card.facts} for card in result.candidates]
            positive += bool(target)
            if target:
                recall += any(target in group for group in groups[:5])
            else:
                abstentions += result.status.startswith("abstained")
            false_merges += sum(len(group) > 1 for group in groups)
            losses.extend((mapped[card.confidence] - (target in group)) ** 2
                          for card, group in zip(result.candidates, groups, strict=True))
        return positive, recall, abstentions, false_merges, sum(losses) / len(losses)

    positive, recall, abstentions, false_merges, brier = asyncio.run(evaluate())
    for case in fixture["collisions"]:
        ident, kind, surname, zip_code = (case[key] for key in ("id", "kind", "surname", "zip"))
        names = {"initial": ("Avery Ann", "Avery A."), "suffix": ("Avery", "Avery"), "unit": ("Avery", "Avery")}[kind]
        left_name, right_name = (name + " " + surname for name in names)
        if kind == "suffix":
            left_name += " Jr"
            right_name += " Sr"
        left = discovery.replay.observation({"id": ident + "a", "name": left_name, "publisher": "dbpr",
                                             "zip": zip_code, "authority": ["fixture", ident]}, 1)
        right = discovery.replay.observation({"id": ident + "b", "name": right_name, "publisher": "dbpr",
                                              "zip": zip_code, "authority": ["fixture", ident]}, 1)
        if kind == "unit":
            window = AddressWindow("123 Example Street Apartment 01-B", zip_code, date(2026, 1, 1), date(2026, 6, 1))
            left = replace(left, address_window=window)
            right = replace(right, address_window=replace(window, line="123 EXAMPLE ST APT 02-B"))
        if kind == "initial":
            assert len(paired_components([left, right])) == 1
            right = replace(right, authority=("fixture", ident + "-other"))
        groups = paired_components(discard_address_windows([left, right]))
        false_merges += sum(len(group) > 1 for group in groups)
    assert positive == 30 and recall >= 28
    assert abstentions == len(fixture["collisions"]) == 15 and false_merges == 0
    print(f"Gate 2 / V12-G3,G8 synthetic holdout: {recall}/30 top-five; {abstentions}/15 abstentions; "
          f"15 collision controls; {false_merges} false merges; monotonic across 101 scores; "
          f"diagnostic Brier={brier:.4f}; SHA-256 {DIGEST}")
