"""Four bounded passes over admitted evidence. Deduction never changes entity membership."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date, datetime
from itertools import combinations

from .ai_ranker import permitted, pivots
from .geography import CLERK_DIRECTORY, CLERK_PORTALS, DATA, county_matches
from .models import (DeductiveCase, DeductiveStep, DeductiveThread, EvidencePin, InvestigativeMove,
                     SmartSearch, TimelineEvent, folded)
from .resolve import corporate_key, discovery_tokens, identity_conflicts, identity_pair, property_owner_kind

MAX_RECORDS_PER_CARD = 12
MAX_COMPARISONS = 48
MAX_THREADS = 12
MAX_EVENTS = 24
DATE_LABELS = {
    "Observed date", "Roll year", "Latest recorded sale month", "Earlier recorded sale month",
    "Most recent recorded sale month", "Original issue date", "Effective date", "Expiration date",
    "Filing date", "Docket filing date", "NPI enumeration date", "NPI last update",
    "Contribution date", "Profile created", "Reported birth year",
}
DATED_ADDRESS_FIELDS = {"Parcel situs", "Mailing address", "Owner mailing address on roll", "Business or practice address",
                        "Practice location as listed", "Reported residential address", "Source-reported current residence"}
ID_LABELS = {"DBPR license number", "SEC reporting owner CIK", "National Provider Identifier", "ORCID iD"}
INSTRUMENT_LABELS = {"Accession number", "Shared instrument", "Latest deed instrument", "Earlier deed instrument"}


def event_date(value):
    value = str(value)
    if re.fullmatch(r"[12][0-9]{3}", value):
        return value, "year"
    if re.fullmatch(r"[12][0-9]{3}-(?:0[1-9]|1[0-2])", value):
        return value, "month"
    try:
        if re.fullmatch(r"[0-9]{8}", value):
            return datetime.strptime(value, "%Y%m%d").date().isoformat(), "day"
        if re.fullmatch(r"[0-9]{2}/[0-9]{2}/[0-9]{4}", value):
            return datetime.strptime(value, "%m/%d/%Y").date().isoformat(), "day"
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[^ ]+)?", value):
            return (datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
                    if "T" in value else date.fromisoformat(value).isoformat()), "day"
    except ValueError:
        return None
    return None


def timeline(groups):
    events = []
    for facts in groups.values():
        address = next((fact for fact in facts if fact.label in DATED_ADDRESS_FIELDS), None)
        for fact in facts:
            if fact.label not in DATE_LABELS or not (when := event_date(fact.value)):
                continue
            same_observation = fact.label in {"Observed date", "Roll year"} and address
            events.append(TimelineEvent(date=when[0], precision=when[1], label=fact.label,
                                        detail=f"Address reported on this record · {address.value}" if same_observation else "",
                                        evidence=[fact, address] if same_observation else [fact]))
    return sorted(events, key=lambda event: (event.date.split("-"), event.label, event.evidence[0].record_key))[:MAX_EVENTS]


def find(facts, labels):
    return next((fact for fact in facts if fact.label in labels), None)


def pin(key, fact):
    categories = {
        "properties": "Parcel", "addresses": "Address", "licenses": "License",
        "businesses": "Corporate filing", "finance": "Campaign record",
        "indexes": "Public profile or index", "relationships": "Recorded relationship",
    }
    return EvidencePin(id=key, category=categories.get(fact.section, "Public record") if fact.section != "identity" else
                       categories.get(next((section for token, section in (("DBPR", "licenses"), ("parcel", "properties"),
                                            ("EDGAR", "businesses"), ("Election Commission", "finance"),
                                            ("GitHub", "indexes"), ("DEV", "indexes"))
                                            if token in fact.source.provider), ""), "Public record"),
                       label=fact.source.provider, fact=fact)


def comparable(left, right):
    a, b = discovery_tokens(left.record.name), discovery_tokens(right.record.name)
    return (bool(a[0] and a[2] and b[0] and b[2]) and (a[0], a[2]) == (b[0], b[2])) or (
        left.record.key in right.references or right.record.key in left.references)


def handle_root(fact):
    return re.sub(r"[^a-z0-9]", "", folded(str(fact.value))) if fact else ""


def published_link(facts, target):
    return next((fact for fact in facts if fact.relation in {"published-profile", "published-website"} and
                 fact.value == target.record.source.url), None)


def link(left, right, a, b):
    if left.lineage == right.lineage:
        return None
    an, bn = find(a, {"Name as reported"}), find(b, {"Name as reported"})
    if comparable(left, right):
        for reason in identity_conflicts(left, right):
            evidence = [an, bn]
            if "birth years" in reason:
                evidence = [find(a, {"Reported birth year"}), find(b, {"Reported birth year"})]
            if "IDs" in reason:
                evidence = [find(a, ID_LABELS), find(b, ID_LABELS)]
            if all(evidence):
                return "conflict", reason + ". Keep the observations separate.", evidence
    if identity_pair(left, right):
        cross = (find(a, {"Subject-bound record reference"}) if right.record.key in left.references else None) or (
            find(b, {"Subject-bound record reference"}) if left.record.key in right.references else None)
        if cross and an and bn:
            return "confirmed", "The publisher explicitly references the other subject record.", [an, bn, cross]
        ids = [find(a, ID_LABELS), find(b, ID_LABELS)]
        if all(ids) and folded(str(ids[0].value)) == folded(str(ids[1].value)):
            return "confirmed", "Both records publish the same identifier in one authority.", ids
    for one in a:
        if one.label in INSTRUMENT_LABELS and (two := next((fact for fact in b if fact.label == one.label and
                fact.value == one.value and fact.source.provider == one.source.provider and
                fact.source.url == one.source.url), None)):
            return "confirmed", "Both observations cite the same publisher instrument.", [one, two]
    aa, ba = find(a, DATED_ADDRESS_FIELDS), find(b, DATED_ADDRESS_FIELDS)
    ad, bd = find(a, DATE_LABELS), find(b, DATE_LABELS)
    if aa and ba and ad and bd and aa.source.url != ba.source.url and event_date(ad.value) and event_date(bd.value) and (
            left.record.zip_code and left.record.zip_code == right.record.zip_code and
            folded(str(aa.value)) == folded(str(ba.value))):
        return "address", "The dated records repeat the exact address text and ZIP. Treat the overlap as a location lead.", [aa, ba, ad, bd]
    if explicit := published_link(a, right):
        return "web", "One publisher provides the exact link to the other record. Verify the account relationship.", [explicit, b[0]]
    if explicit := published_link(b, left):
        return "web", "One publisher provides the exact link to the other record. Verify the account relationship.", [explicit, a[0]]
    ah, bh = find(a, {"Public handle"}), find(b, {"Public handle"})
    if len(handle_root(ah)) >= 4 and handle_root(ah) == handle_root(bh):
        return "web", "The published handles share a root. Verify the accounts separately.", [ah, bh]
    for labels in ({"Employer as filed", "Self-reported affiliation", "Issuer", "Doing business as"},
                   {"Occupation as filed", "Reported taxonomy"}, {"Co-officer on ownership filing", "Co-grantee on deed"}):
        af, bf = find(a, labels), find(b, labels)
        if af and bf and folded(str(af.value)) == folded(str(bf.value)):
            return "context", "The records repeat a published affiliation, occupation or named role. Check the record context.", [af, bf]
    if comparable(left, right) and an and bn:
        at, bt = discovery_tokens(left.record.name), discovery_tokens(right.record.name)
        if at[1] and bt[1] and at[1][0] == bt[1][0] or at[3] and at[3] == bt[3]:
            return "context", "The reported names align on a middle initial or suffix. Keep checking for a subject identifier.", [an, bn]
    return None


def next_moves(query, place, facts, preferred=()):
    facts = [fact for fact in facts if permitted(fact)]
    ordered = []
    for fact in facts:
        if fact.relation == "co-grantee":
            try:
                SmartSearch(full_name=str(fact.value))
            except ValueError:
                continue
            ordered.append(InvestigativeMove(label=f"Search co-grantee {fact.value}",
                                            query={"full_name": str(fact.value)}, fact=fact))
    for move in (*preferred, *pivots(query, place, facts, limit=3)):
        fact = next((fact for fact in facts if (fact.record_key, fact.label, fact.source) ==
                     (move.citation.record_key, move.citation.label, move.citation.source)), None)
        if fact:
            ordered.append(InvestigativeMove(label=move.label, query=move.query, fact=fact))
    for fact in facts:
        if fact.label == "Public handle":
            handle = str(fact.value).removeprefix("@")
            if handle.casefold() != query.handle.casefold() and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,38}", handle):
                ordered.append(InvestigativeMove(label=f"Check published handle @{handle}", query={"handle": handle}, fact=fact))
        if fact.label == "Reported county" and str(fact.value) and place.state == "FL":
            code = next((code for code, name in DATA["counties"].items() if county_matches(str(fact.value), code, name)), "")
            ordered.append(InvestigativeMove(label=f"Open the {fact.value} county clerk",
                                            url=CLERK_PORTALS.get(code, CLERK_DIRECTORY), fact=fact))
    return list({move.label: move for move in reversed(ordered)}.values())[::-1][:3]


def roll_entity_lookup(owners):
    """Permit one corporate-name suggestion. Roll descriptions never become identity authority."""
    if len(owners) != 1:
        return None
    name, context = owners[0]
    if json.loads(context).get("owner_kind") != "corporate label" or property_owner_kind(name) != "corporate label":
        return None
    return corporate_key(name)


def reported_locality_context(facts):
    """Compare two already admitted publisher observations without creating a relationship."""
    observed = {}
    approved = {"Florida DBPR", "CMS NPI Registry", "Florida DOR", "Florida DOR · County parcel roll"}
    for fact in facts:
        if fact.label != "Reported city" or not fact.value or fact.source.provider not in approved:
            continue
        if not fact.provenance or not fact.provenance.export:
            continue
        city = folded(str(fact.value))
        prior = observed.setdefault(city, fact)
        if prior.source.provider != fact.source.provider and prior.record_key != fact.record_key:
            return [prior, fact]
    return []


def reconstruct(query, place, cards, observations, status, stage=lambda name: None):
    by_key = {row.record.key: row for row in observations}
    groups = defaultdict(list)
    for card, _ in cards:
        for fact in card.facts:
            groups[fact.record_key].append(fact)
    stage("Observe")
    examined = {}
    for card, _ in cards:
        keys = list(dict.fromkeys(fact.record_key for fact in card.facts))[:MAX_RECORDS_PER_CARD]
        known = [key for key in keys if key in by_key]
        examined[card.id] = (keys, known)
    stage("Hypothesize")
    proposals = {}
    for card, _ in cards:
        _, known = examined[card.id]
        own = set(known)
        internal = list(combinations(known, 2))[:24]
        external = []
        others = sorted(by_key.keys() - own)
        for key in known:
            root = handle_root(find(groups[key], {"Public handle"}))
            for peer in others:
                facts = groups.get(peer)
                if facts and (comparable(by_key[key], by_key[peer]) or
                              published_link(groups[key], by_key[peer]) or published_link(facts, by_key[key]) or
                              len(root) >= 4 and root == handle_root(find(facts, {"Public handle"}))):
                    external.append((key, peer))
                    if len(external) >= MAX_COMPARISONS - len(internal):
                        break
            if len(external) >= MAX_COMPARISONS - len(internal):
                break
        proposals[card.id] = internal + external
    stage("Cross-Examine")
    checked = {}
    priority = {"conflict": 0, "confirmed": 1, "address": 2, "web": 3, "context": 4}
    for card, _ in cards:
        threads = []
        for left, right in proposals[card.id]:
            if verdict := link(by_key[left], by_key[right], groups[left], groups[right]):
                kind, explanation, evidence = verdict
                threads.append(DeductiveThread(kind=kind, left=left, right=right, explanation=explanation, evidence=evidence))
        checked[card.id] = sorted(threads, key=lambda thread: (priority[thread.kind], thread.left, thread.right))[:MAX_THREADS]
    stage("Reconstruct")
    for card, _ in cards:
        keys, _ = examined[card.id]
        if not keys:
            continue
        threads = checked[card.id]
        pins = [pin(key, find(groups[key], {"Parcel ID", "Issuer", "DBPR license number", "FEC item", "Public handle",
                                           "National Provider Identifier", "Shared instrument"}) or groups[key][0])
                for key in dict.fromkeys(keys + [thread.right for thread in threads])]
        events = timeline({key: groups[key] for key in keys})
        selected = card.ai_citations[0] if card.ai_citations else None
        anchor = next((fact for fact in card.facts if selected and (fact.record_key, fact.label, fact.source) ==
                       (selected.record_key, selected.label, selected.source)), pins[0].fact)
        strongest = next((thread for thread in threads if thread.kind != "conflict"), None)
        conflict = next((thread for thread in threads if thread.kind == "conflict"), None)
        locality = reported_locality_context(card.facts)
        roll_owner = find(card.facts, {"Owner on tax roll"})
        label = property_owner_kind(str(roll_owner.value)) if roll_owner else "unclassified"
        if strongest:
            hypothesis, hypothesis_evidence = strongest.explanation, strongest.evidence
        elif roll_owner and label != "unclassified":
            hypothesis = f"The roll has a {label}. Review the publisher's deed or entity filing for explicit roles."
            hypothesis_evidence = [roll_owner]
        elif locality:
            hypothesis = "Two publishers report the same city in different records. Occupancy and tenancy remain unknown."
            hypothesis_evidence = locality
        else:
            hypothesis = "Treat the recorded field as a lead for comparison."
            hypothesis_evidence = [anchor]
        confidence = "abstained ambiguous" if conflict or status == "abstained ambiguous" else card.status or "provisional"
        card.deduction = DeductiveCase(confidence=confidence, pins=pins, threads=threads, timeline=events,
            narrative=[
                DeductiveStep(stage="Observe", explanation="Start with the publisher's recorded field.", evidence=[anchor]),
                DeductiveStep(stage="Hypothesize", explanation=hypothesis, evidence=hypothesis_evidence),
                DeductiveStep(stage="Cross-Examine", explanation=conflict.explanation if conflict else
                              "Apply the subject-identifier, source-independence and conflict checks to the admitted evidence.",
                              evidence=conflict.evidence if conflict else strongest.evidence if strongest else [anchor]),
                DeductiveStep(stage="Reconstruct", explanation="Arrange the publisher's dated observations in chronological order."
                              if events else "Keep this observation available for a sourced follow-up.",
                              evidence=events[0].evidence if events else [anchor]),
            ], next_moves=next_moves(query, place, card.facts, card.next_best_pivots))
