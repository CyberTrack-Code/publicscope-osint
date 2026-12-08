"""Deterministic, explainable record ranking and conservative clustering."""

from collections import Counter
from datetime import date
from itertools import combinations
from uuid import uuid4

from .models import Candidate, EvidenceField, Fact, Factor, GraphEdge, Record, Search, normalized

NICKNAMES = {
    alias: formal
    for formal, aliases in {
        "robert": ("bob", "bobby", "rob", "robby"),
        "william": ("bill", "billy", "will", "liam"),
        "michael": ("mike", "mikey"), "elizabeth": ("liz", "beth", "betty"),
        "katherine": ("kate", "kathy", "kathryn"), "james": ("jim", "jimmy"),
        "richard": ("rick", "dick", "rich"), "joseph": ("joe", "joey"),
        "margaret": ("meg", "maggie", "peggy"), "jennifer": ("jen", "jenny"),
        "patrick": ("pat",), "thomas": ("tom", "tommy"),
    }.items()
    for alias in (formal, *aliases)
}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv"}


def parts(name: str) -> tuple[str, str, str]:
    text = name.casefold().replace("'", "").replace("’", "")
    raw = text.split(",")
    last_first = len(raw) > 1 and normalized(raw[1]) not in SUFFIXES
    words = normalized(raw[1] if last_first else text).split()
    if words and words[-1] in SUFFIXES:
        words.pop()
    if not words:
        return "", "", ""
    if last_first:
        return words[0], "".join(words[1:]), normalized(raw[0]).replace(" ", "")
    return words[0], "".join(words[1:-1]), words[-1] if len(words) > 1 else ""


def jaro_winkler(left: str, right: str) -> float:
    if left == right:
        return 1.0
    if not left or not right:
        return 0.0
    window = max(0, max(len(left), len(right)) // 2 - 1)
    right_matches: set[int] = set()
    left_matches: list[str] = []
    for i, char in enumerate(left):
        for j in range(max(0, i - window), min(len(right), i + window + 1)):
            if j not in right_matches and right[j] == char:
                right_matches.add(j)
                left_matches.append(char)
                break
    count = len(left_matches)
    if not count:
        return 0.0
    other = [right[j] for j in sorted(right_matches)]
    transpositions = sum(a != b for a, b in zip(left_matches, other, strict=True)) / 2
    jaro = (count / len(left) + count / len(right) + (count - transpositions) / count) / 3
    prefix = 0
    for a, b in zip(left[:4], right[:4]):
        if a != b:
            break
        prefix += 1
    return jaro + 0.1 * prefix * (1 - jaro) if jaro >= 0.7 else jaro


def name_similarity(a: str, b: str) -> tuple[float, float, bool]:
    first_a, _, last_a = parts(a)
    first_b, _, last_b = parts(b)
    first = jaro_winkler(NICKNAMES.get(first_a, first_a), NICKNAMES.get(first_b, first_b))
    last = jaro_winkler(last_a, last_b) if last_a and last_b else 0
    return first, last, first_a != first_b and first == 1


def ages(record: Record, *, current_year: int) -> tuple[int, int] | None:
    if record.birth_year is not None:
        return current_year - record.birth_year - 1, current_year - record.birth_year
    if record.age_min is not None and record.age_max is not None:
        elapsed = current_year - record.source.retrieved_at.year
        return record.age_min + elapsed, record.age_max + elapsed
    return None


def overlaps(left: tuple[int, int], right: tuple[int, int]) -> bool:
    return max(left[0], right[0]) <= min(left[1], right[1])


def middle_conflicts(left: str, right: str) -> bool:
    return bool(left and right and (left[0] != right[0] or (min(len(left), len(right)) > 1 and left != right)))


def suffix(name: str) -> str:
    for segment in name.split(","):
        words = normalized(segment).split()
        if words and words[-1] in SUFFIXES:
            return words[-1]
    return ""


def county_name(value: str) -> str:
    return normalized(value).removesuffix(" county")


def score(query: Search, record: Record, year: int) -> list[Factor]:
    exact_handle = bool(query.handle and record.handle.casefold() == query.handle.casefold())
    handle_factor = Factor(label="Exact handle reported by publisher", weight=60)
    if not query.full_name:
        return [handle_factor] if exact_handle else []
    first, last, nickname = name_similarity(query.full_name, record.name)
    if first < 0.79 or last < 0.86:
        if not exact_handle:
            return []
        if record.name.startswith("@"):
            return [handle_factor]
        return [handle_factor, Factor(label="Published name conflicts with query", weight=-25)]
    factors = [
        Factor(label="Given name (nickname equivalence)" if nickname else "Given name", weight=round(25 * first, 1)),
        Factor(label="Surname", weight=round(32 * last, 1)),
    ]
    if exact_handle:
        factors.append(Factor(label=handle_factor.label, weight=22))
    middle = normalized(query.middle) or parts(query.full_name)[1]
    reported = parts(record.name)[1]
    if middle and reported:
        factors.append(Factor(label="Middle name or initial", weight=-30 if middle_conflicts(middle, reported) else 9))
    for field, title, weight in (
        ("city", "City", 9), ("county", "County", 6), ("state", "State", 5), ("zip_code", "ZIP", 10)
    ):
        expected, actual = (getattr(value, field) for value in (query, record))
        if expected and actual:
            canonical = county_name if field == "county" else normalized
            factors.append(Factor(label=title, weight=weight if canonical(expected) == canonical(actual) else -weight * 2))
    bracket = ages(record, current_year=year)
    if bracket and (query.age_min is not None or query.age_max is not None):
        expected = (query.age_min if query.age_min is not None else 0, query.age_max if query.age_max is not None else 120)
        factors.append(Factor(label="Age bracket alignment", weight=10 if overlaps(bracket, expected) else -30))
    keyword = normalized(query.keyword)
    if keyword and any(
        item.section in {"businesses", "licenses"} and f" {keyword} " in f" {normalized(str(item.value))} "
        for item in record.fields
    ):
        factors.append(Factor(label="Company or license keyword", weight=8))
    return factors


def shared_context(left: Record, right: Record, year: int) -> str | None:
    first, last, _ = name_similarity(left.name, right.name)
    middle_a, middle_b = parts(left.name)[1], parts(right.name)[1]
    suffix_a, suffix_b = suffix(left.name), suffix(right.name)
    if first < 0.9 or last < 0.94 or middle_conflicts(middle_a, middle_b):
        return None
    if suffix_a and suffix_b and suffix_a != suffix_b:
        return None
    age_left, age_right = (ages(record, current_year=year) for record in (left, right))
    if age_left and age_right and not overlaps(age_left, age_right):
        return None
    if left.birth_year and right.birth_year and left.birth_year != right.birth_year:
        return None
    for field in ("state", "county", "city", "zip_code"):
        a, b = (getattr(record, field) for record in (left, right))
        canonical = county_name if field == "county" else normalized
        if a and b and canonical(a) != canonical(b):
            return None
    if left.source.provider == right.source.provider and left.stable_id and left.stable_id == right.stable_id:
        return "Stable registry identity"
    same_full_middle = len(middle_a) > 1 and middle_a == middle_b
    same_birth_year = left.birth_year is not None and left.birth_year == right.birth_year
    corroborated = same_full_middle or same_birth_year
    if corroborated and first == last == 1 and left.address and normalized(left.address) == normalized(right.address):
        street = normalized(left.address).split()
        if len(street) > 2 and street[0].isdigit() and left.address_kind != "parcel" and right.address_kind != "parcel":
            if left.zip_code and left.zip_code == right.zip_code or (
                left.city and normalized(left.city) == normalized(right.city) and left.state and left.state == right.state
            ):
                return "Shared street and locality with middle name or birth year"
    common = {normalized(name) for name in left.co_officers} & {normalized(name) for name in right.co_officers}
    same_locality = left.city and normalized(left.city) == normalized(right.city) and left.state and left.state == right.state
    if common and same_locality and corroborated and first == last == 1:
        return "Shared co-officer, middle name and locality"
    return None


def evidence(record: Record):
    if not record.name.startswith("@"):
        yield EvidenceField(section="identity", label="Name as reported", value=record.reported_name or record.name)
    for field, label in (
        ("city", "Reported city"), ("county", "Reported county"), ("state", "Reported state"),
        ("zip_code", "Reported ZIP"), ("birth_year", "Reported birth year"),
        ("age_min", "Reported minimum age"), ("age_max", "Reported maximum age"),
    ):
        value = getattr(record, field)
        if value != "" and value is not None:
            yield EvidenceField(section="identity", label=label, value=value)
    if record.address:
        label = {
            "mailing": "Mailing address", "business": "Business or practice address",
            "parcel": "Parcel situs", "residence": "Reported residential address",
            "": "Address as reported",
        }[record.address_kind]
        if record.current_address and record.address_kind == "residence":
            label = "Source-reported current residence"
        yield EvidenceField(section="addresses", label=label, value=record.address)
        if record.source.provider in {"CMS NPI Registry", "Florida DBPR"}:
            address = ", ".join(filter(None, (record.address, record.city, " ".join(filter(None, (record.state, record.zip_code))))))
            kind = "Practice location as listed" if record.source.provider == "CMS NPI Registry" else "License mailing address as listed"
            yield EvidenceField(section="licenses", label=kind, value=address, relation="practice-location")
    for field in record.fields:
        if field.section == "businesses" and field.label in {"Business name", "Issuer"}:
            yield field.model_copy(update={"relation": "organization"})
        else:
            yield field


def relationship_graph(facts: list[Fact]) -> list[GraphEdge]:
    categories = {
        "co-owner": "Property and household records", "reported-relative": "Property and household records",
        "reported-co-resident": "Property and household records", "co-officer": "Business and professional affiliations",
        "organization": "Business and professional affiliations", "practice-location": "Business and professional affiliations",
        "co-filer": "Business and professional affiliations",
        "public-handle": "Public accounts and websites", "published-website": "Public accounts and websites",
        "published-profile": "Public accounts and websites",
    }
    grouped: dict[tuple[str, str, str], list[Fact]] = {}
    for fact in facts:
        if fact.relation not in categories:
            continue
        target = str(fact.value)
        # Individual roles stay scoped to their filing. Identical published sites may share a node.
        scope = fact.record_key if fact.relation in {"co-owner", "co-officer", "co-filer", "reported-relative", "reported-co-resident", "public-handle"} else ""
        key = (fact.label, target.casefold(), scope)
        grouped.setdefault(key, []).append(fact)
    return [
        GraphEdge(label=group[0].label, target=str(group[0].value), category=categories[group[0].relation],
                  strength="Multiple citations" if len({fact.source.url for fact in group}) > 1 else (
                      "Publisher-reported" if group[0].source.kind == "open index" else "Direct record"
                  ), evidence=group)
        for group in grouped.values()
    ]


def shared_address_edges(results: list[tuple[Candidate, list[Record]]]) -> None:
    sites: dict[tuple[str, str], list[tuple[Candidate, Fact]]] = {}
    for candidate, records in results:
        by_key = {record.key: record for record in records}
        for fact in candidate.facts:
            record = by_key[fact.record_key]
            if fact.relation == "practice-location":
                kind = "Business and professional affiliations"
            elif fact.label == "Source-reported current residence":
                kind = "Property and household records"
            else:
                continue
            if not (record.address and record.city and record.state and record.zip_code):
                continue
            address = normalized(" ".join((record.address, record.city, record.state, record.zip_code)))
            sites.setdefault((kind, address), []).append((candidate, fact))
    for (kind, _), members in sites.items():
        if len({candidate.id for candidate, _ in members}) < 2:
            continue
        for a, b in combinations(members, 2):
            left, left_fact = a
            right, right_fact = b
            if (left.id == right.id or normalized(left.name) == normalized(right.name)
                    or left_fact.source == right_fact.source):
                continue
            household = kind == "Property and household records"
            if household and parts(left.name)[2] != parts(right.name)[2]:
                continue
            label = "Shared source-reported residential address" if household else "Shared address in professional records"
            for start, target, a_fact, b_fact in ((left, right, left_fact, right_fact), (right, left, right_fact, left_fact)):
                if not any(edge.label == label and edge.target == target.name for edge in start.graph):
                    start.graph.append(GraphEdge(label=label, target=target.name, category=kind,
                                                strength="Multiple citations", evidence=[a_fact, b_fact]))


def resolve(query: Search, records: list[Record], *, year: int | None = None) -> list[tuple[Candidate, list[Record]]]:
    year = year if year is not None else date.today().year
    ranked = [(record, score(query, record, year)) for record in records]
    ranked = [(r, f) for r, f in ranked if f]
    ranked.sort(key=lambda item: (-sum(f.weight for f in item[1]), item[0].key))
    groups: list[list[tuple[Record, list[Factor]]]] = []
    for record, factors in ranked:
        compatible = [g for g in groups if all(shared_context(record, r, year) for r, _ in g)]
        if len(compatible) == 1:
            compatible[0].append((record, factors))
        else:
            groups.append([(record, factors)])
    results = []
    for group in groups:
        anchor, anchor_factors = group[0]
        contexts = Counter(shared_context(a[0], b[0], year) for a, b in combinations(group, 2))
        factors = list(anchor_factors)
        publishers = {record.source.provider for record, _ in group}
        if contexts and len(publishers) > 1:
            label = contexts.most_common(1)[0][0]
            factors.append(Factor(label=f"{label} ({len(publishers)} sources)", weight=min(12, 4 * (len(publishers) - 1))))
        weights = [factor.weight for factor in factors]
        total = min(100, max(0, round(sum(weights))))
        facts = [
            Fact(**field.model_dump(), source=record.field_sources.get(field.label, record.source),
                 record_key=record.key, factors=row_factors,
                 weight=min(100, max(0, round(sum(f.weight for f in row_factors)))))
            for record, row_factors in group for field in evidence(record)
        ]
        results.append((Candidate(id=uuid4().hex, name=anchor.name, confidence=total,
                                  records=len(group), factors=factors, facts=facts,
                                  handles=list(dict.fromkeys(r.handle for r, _ in group if r.handle)),
                                  graph=relationship_graph(facts)), [r for r, _ in group]))
    shared_address_edges(results)
    return sorted(results, key=lambda row: (-row[0].confidence, -row[0].records, row[0].name))
