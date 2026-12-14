"""Deterministic, explainable record ranking and conservative clustering."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date, timedelta
from itertools import combinations
from hashlib import sha256
import re
import unicodedata
from uuid import uuid4

from metaphone import doublemetaphone

from .geography import Place
from .models import (DISCOVERY_POLICY, Candidate, DuplicateObservation, EvidenceField, Fact, Factor, GraphEdge,
                     Observation, Provenance, Record, Search, SmartSearch, SparseSearch, folded, normalized)
from .postal_address import unit_conflicts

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
        "benjamin": ("ben", "benny"), "daniel": ("dan", "danny"), "anthony": ("tony",),
        "christopher": ("chris",), "samantha": ("sam", "sammy"), "christina": ("tina", "christy"),
    }.items()
    for alias in (formal, *aliases)
}
SUFFIX_ALIASES = {name: name for name in ("jr", "sr", "ii", "iii", "iv")} | {"junior": "jr", "senior": "sr"}
SUFFIXES = set(SUFFIX_ALIASES)
ENTITY_NAME = re.compile(r"\b(?:LLC|L\.?L\.?C\.?|INC|LTD|CORP|PLLC|LP|TRUST|ESTATE|ASSOCIATION|COMPANY|FOUNDATION|BANK)\b", re.I)


def display_person_name(value: str) -> str:
    """Format a person for display while preserving publisher strings for matching and citations."""
    clean = " ".join(value.split())
    if not clean or clean.startswith("@") or ENTITY_NAME.search(clean):
        return value
    segments = [part.strip() for part in clean.split(",")]
    if len(segments) in {2, 3} and segments[0] and segments[1] and normalized(segments[1]) not in SUFFIXES:
        clean = " ".join((segments[1], segments[0], *segments[2:]))
    if clean.isupper():
        clean = " ".join(word.upper() if word.casefold() in {"ii", "iii", "iv"} else word.title()
                         for word in clean.split())
    return clean


def display_name_field(field, record):
    if not isinstance(field.value, str):
        return field.value
    personal = {"Name as reported", "Owner on tax roll", "Owner as reported", "Co-owner", "Co-grantee",
                "Co-officer", "Co-filer", "Reported owner", "Officer as filed"}
    if field.label in personal and record.subject_kind in {"person", "parcel"}:
        return display_person_name(field.value)
    return field.value


def conflict_name(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join("".join(char for char in text if not unicodedata.category(char).startswith("P")).split())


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
    return jaro + 0.1 * prefix * (1 - jaro) if jaro > 0.7 else jaro


def name_similarity(a: str, b: str) -> tuple[float, float, bool]:
    first_a, _, last_a = parts(a)
    first_b, _, last_b = parts(b)
    first = jaro_winkler(NICKNAMES.get(first_a, first_a), NICKNAMES.get(first_b, first_b))
    last = jaro_winkler(last_a, last_b) if last_a and last_b else 0
    return first, last, first_a != first_b and first == 1


def phonetic_surname(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return bool((set(doublemetaphone(left)) & set(doublemetaphone(right))) - {""})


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
    if first < 0.9 or last < 0.94 or identity_conflicts(
        Observation(left, "", 1, left.key, authority=subject_authority(left)),
        Observation(right, "", 1, right.key, authority=subject_authority(right)),
    ):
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
    if subject_authority(left) and subject_authority(left) == subject_authority(right):
        return "Stable registry identity"
    return None


def evidence(record: Record):
    if record.subject_kind == "person" and not record.name.startswith("@"):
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
        "co-owner": "Property and household records", "co-grantee": "Property and household records",
        "reported-relative": "Property and household records",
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
        scope = fact.record_key if fact.relation in {"co-owner", "co-grantee", "co-officer", "co-filer", "reported-relative", "reported-co-resident", "public-handle"} else ""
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
    positions = {record.key: (index, factors) for index, (record, factors) in enumerate(ranked)}
    groups = [[(row.record, positions[row.record.key][1]) for row in sorted(
        block, key=lambda row: positions[row.record.key][0])] for block in
        paired_components([Observation(record, "publisher record", 1, record.key) for record, _ in ranked])]
    results = []
    for group in groups:
        anchor, anchor_factors = group[0]
        contexts = Counter(shared_context(a[0], b[0], year) for a, b in combinations(group, 2))
        factors = list(anchor_factors)
        publishers = {record.source.provider for record, _ in group}
        if contexts and len(publishers) > 1 and (label := contexts.most_common(1)[0][0]):
            factors.append(Factor(label=f"{label} ({len(publishers)} sources)", weight=min(12, 4 * (len(publishers) - 1))))
        weights = [factor.weight for factor in factors]
        total = min(100, max(0, round(sum(weights))))
        facts = []
        for record, row_factors in group:
            weight = min(100, max(0, round(sum(f.weight for f in row_factors))))
            for field in evidence(record):
                origin = record.field_sources.get(field.label, record.source)
                value = display_name_field(field, record)
                provenance = Provenance(hop=1, locator=field.label, policy=DISCOVERY_POLICY, lineage=record.key,
                                        status="replay" if origin.kind == "synthetic fixture" else "live",
                                        reported_value=str(field.value)) if value != field.value else None
                facts.append(Fact(**field.model_dump(exclude={"value"}), value=value, source=origin,
                                  record_key=record.key, factors=row_factors, weight=weight, provenance=provenance))
        results.append((Candidate(id=uuid4().hex, name=display_person_name(anchor.name) if anchor.subject_kind == "person" else anchor.name, confidence=total,
                                  records=len(group), factors=factors, facts=facts,
                                  handles=list(dict.fromkeys(r.handle for r, _ in group if r.handle)),
                                  graph=relationship_graph(facts)), [r for r, _ in group]))
    shared_address_edges(results)
    return sorted(results, key=lambda row: (-row[0].confidence, -row[0].records, row[0].name))


def discovery_tokens(name: str) -> tuple[str, str, str, str]:
    """Read exact tokens without dropping accents or collapsing a middle initial into a full name."""
    ordered = [piece.strip() for piece in folded(name).split(",")]
    if len(ordered) > 1 and conflict_name(ordered[1]) not in SUFFIXES:
        tail = ordered[1].split()
        end = SUFFIX_ALIASES.get(conflict_name(ordered[2]), "") if len(ordered) > 2 else ""
        if tail and (written := SUFFIX_ALIASES.get(conflict_name(tail[-1]))):
            tail.pop()
            end = end or written
        return (tail[0], " ".join(tail[1:]), ordered[0], end) if tail else ("", "", "", "")
    words = " ".join(ordered).split()
    end = SUFFIX_ALIASES.get(conflict_name(words[-1]), "") if words else ""
    if end:
        words.pop()
    return (words[0], " ".join(words[1:-1]), words[-1], end) if len(words) > 1 else ("", "", "", end)


def property_owner_kind(value: str) -> str:
    """A closed cue from the published roll label, never a person or occupancy classification."""
    tokens = set(re.findall(r"[A-Z0-9]+", unicodedata.normalize("NFKC", value).upper()))
    entity = corporate_key(value) is not None or bool(tokens & {"LLC", "INC", "CORP"})
    trust = bool(tokens & {"TRUST", "REVOCABLE", "TRUSTEE"})
    if trust and entity:
        return "ambiguous"
    if trust:
        return "trust label"
    if entity:
        return "corporate label"
    return "ambiguous" if "HOLDINGS" in tokens else "unclassified"


def corporate_key(value: str) -> str | None:
    name = " ".join(unicodedata.normalize("NFKC", value).upper().split())
    if not name.isascii():
        return None
    suffix = re.fullmatch(r"([A-Z0-9][A-Z0-9 &.,'()/-]*?)[ ,]+(L\.L\.C\.?|LLC|I\.N\.C\.?|INC\.?|CORP\.?|CORPORATION)", name)
    if not suffix or not suffix[1].rstrip(" ,"):
        return None
    form = suffix[2].replace(".", "")
    return suffix[1].rstrip(" ,") + " " + ("CORP" if form == "CORPORATION" else form)


def smart_criteria(query: SmartSearch, record: Record) -> bool:
    """Compare present criteria. An exact account stays separate from name-only records."""
    if record.handle and query.handle and folded(record.handle) != folded(query.handle):
        return False
    exact_handle = bool(record.handle and query.handle and folded(record.handle) == folded(query.handle))
    given, middle, surname, suffix = discovery_tokens(record.name)
    if not (exact_handle and record.name.startswith("@")):
        if query.given and given not in {folded(variant) for variant in query.variants()}:
            return False
        if query.surname and (expected := folded(query.surname)) != surname:
            if not query.given or jaro_winkler(expected, surname) < 0.82 or not phonetic_surname(expected, surname):
                return False
        if query.person:
            _, expected_middle, _, expected_suffix = discovery_tokens(query.person)
            if middle_conflicts(folded(query.middle) or expected_middle, middle) or (
                expected_suffix and suffix and expected_suffix != suffix
            ):
                return False
    if query.handle and not exact_handle and not (query.given or query.surname or query.keyword):
        return False
    if not (query.given or query.surname or query.keyword or exact_handle or query.city or query.county
            or query.state or query.zip_code or query.locality):
        return False
    if query.keyword:
        keyword = normalized(query.keyword)
        identifier = keyword.replace(" ", "")
        values = [record.name, record.address, record.stable_id]
        values.extend(str(field.value) for field in record.fields if field.section in
                      {"properties", "addresses", "businesses", "licenses"})
        exact_id = bool(identifier) and any(normalized(str(field.value)).replace(" ", "") == identifier
                   for field in record.fields if field.label in {"DBPR license number", "Parcel ID", "National Provider Identifier"})
        if not exact_id and not any(f" {keyword} " in f" {normalized(value)} " for value in values):
            return False
    if record.birth_year is not None:
        age = date.today().year - record.birth_year
        if query.age_min is not None and age + 1 < query.age_min or query.age_max is not None and age - 1 > query.age_max:
            return False
    return True


def subject_authority(record: Record) -> tuple[str, str] | None:
    namespace = {"Florida DBPR": "dbpr", "CMS NPI Registry": "npi", "SEC EDGAR": "sec-reporting-owner",
                 "ORCID": "orcid"}.get(record.source.provider)
    return (namespace, record.stable_id) if namespace and record.stable_id and record.subject_kind == "person" else None


def identity_fields(row: Observation):
    record = row.record
    _, middle, _, ending = discovery_tokens(record.name)
    authority = row.authority or subject_authority(record)
    return (record.subject_kind, conflict_name(middle), ending, record.birth_year,
            (folded(authority[0]), authority[1].strip()) if authority and all(item.strip() for item in authority) else None)


def field_conflicts(a, b):
    return (
        bool(a[0] and b[0] and a[0] != b[0]),
        middle_conflicts(a[1], b[1]),
        bool(a[2] and b[2] and a[2] != b[2]),
        a[3] is not None and b[3] is not None and a[3] != b[3],
        bool(a[4] and b[4] and a[4][0] == b[4][0] and a[4][1] != b[4][1]),
    )


def unit_veto(left: Observation, right: Observation) -> bool:
    return ((right.record.key, right.record.source.retrieved_at) in left.unit_vetoes
            or (left.record.key, left.record.source.retrieved_at) in right.unit_vetoes)


def identity_conflicts(left: Observation, right: Observation) -> tuple[str, ...]:
    names = ("Published subject types conflict", "Published middle names conflict", "Published suffixes conflict",
             "Published birth years conflict", "Published IDs differ in the same authority")
    conflicts = tuple(name for name, conflict in zip(names, field_conflicts(identity_fields(left), identity_fields(right)))
                      if conflict)
    return (*conflicts, "Published units conflict in the same building and period") if unit_veto(left, right) else conflicts


def identity_pair(left: Observation, right: Observation) -> bool:
    a, b = identity_fields(left), identity_fields(right)
    if (not left.lineage or not right.lineage or left.lineage == right.lineage
            or any(field_conflicts(a, b)) or unit_veto(left, right)):
        return False
    return bool(a[4] and a[4] == b[4] or left.record.key in right.references or right.record.key in left.references)


def discard_address_windows(rows: list[Observation]) -> list[Observation]:
    """Project approved parser observations to pair vetoes before retaining them."""
    vetoes = defaultdict(set)
    windows = [(i, row) for i, row in enumerate(rows) if row.address_window is not None]
    if not windows:
        return rows
    for (i, left), (j, right) in combinations(windows, 2):
        if identity_pair(left, right) and unit_conflicts(left.address_window, right.address_window):
            vetoes[i].add((right.record.key, right.record.source.retrieved_at))
            vetoes[j].add((left.record.key, left.record.source.retrieved_at))
    return [replace(row, address_window=None, unit_vetoes=row.unit_vetoes | vetoes[i])
            if row.address_window is not None else row for i, row in enumerate(rows)]


def paired_components(rows: list[Observation]) -> list[list[Observation]]:
    """Only complete authority components join. Incomplete blocks abstain as a whole."""
    ordered = sorted(rows, key=lambda row: (row.record.key, row.lineage, row.record.source.retrieved_at))
    fields = [identity_fields(row) for row in ordered]
    positions = {row.record.key: index for index, row in enumerate(ordered)}
    buckets = defaultdict(list)
    adjacency = [0] * len(ordered)
    bits = [1 << index for index in range(len(ordered))]
    for index, field in enumerate(fields):
        if field[4]:
            buckets[field[4]].append(index)
    def connect(a, b):
        if a == b or not ordered[a].lineage or not ordered[b].lineage or ordered[a].lineage == ordered[b].lineage:
            return
        if not any(field_conflicts(fields[a], fields[b])) and not unit_veto(ordered[a], ordered[b]):
            adjacency[a] |= bits[b]
            adjacency[b] |= bits[a]
    for bucket in buckets.values():
        for a, b in combinations(bucket, 2):
            connect(a, b)
    for index, row in enumerate(ordered):
        for reference in row.references:
            if reference in positions:
                connect(index, positions[reference])
    remaining = (1 << len(ordered)) - 1
    result: list[list[Observation]] = []
    while remaining:
        pending = remaining & -remaining
        connected = 0
        block = []
        while pending:
            bit = pending & -pending
            index = bit.bit_length() - 1
            connected |= bit
            block.append(index)
            pending = (pending | adjacency[index]) & ~connected
        remaining &= ~connected
        if all(adjacency[index].bit_count() == len(block) - 1 for index in block):
            result.append([ordered[index] for index in sorted(block)])
        else:
            result.extend([ordered[index]] for index in sorted(block))
    return result


def sparse_factors(query: SparseSearch | SmartSearch, place: Place, row: Observation, seed: Observation,
                   corroborated: bool) -> list[Factor]:
    name = discovery_tokens(row.record.name)
    anchor = discovery_tokens(seed.record.name)
    variants = tuple(map(folded, query.variants()))
    multiplier = 0.75 ** (row.hop - 1)
    direct = [("Literal given name", 20)] if variants and name[0] == variants[0] else (
        [("Selected alias: " + name[0], 12)] if name[0] in variants[1:] else [])
    if place.scoped and place.match(row.record, role=row.role):
        direct.append(("Exact city and state" if place.name and place.state else "Requested locality", 15))
        if place.zip_code and row.record.zip_code == place.zip_code:
            direct.append(("Exact requested ZIP", 5))
    if isinstance(query, SmartSearch):
        if query.surname and folded(query.surname) == name[2]:
            direct.append(("Exact requested surname", 25))
        elif query.surname and phonetic_surname(folded(query.surname), name[2]):
            direct.append(("Similar surname sound (Double Metaphone)", 6))
        if query.handle and row.record.handle and folded(query.handle) == folded(row.record.handle):
            direct.append(("Exact publisher handle", 25))
        if query.keyword and smart_criteria(query, row.record):
            direct.append(("Publisher field contains keyword", 15))
    if row.hop == 3 and not row.standalone:
        return [Factor(label=f"Inherited context: {label}", weight=int(weight * multiplier)) for label, weight in direct]
    if corroborated and row is not seed:
        direct.append(("Direct subject evidence", 25))
        if name[2] and name[2] == anchor[2] and not (isinstance(query, SmartSearch) and query.surname):
            direct.append(("Corroborated surname", int(25 * multiplier)))
        if (len(name[1]) > 1 and name[1] == anchor[1]) or (name[3] and name[3] == anchor[3]):
            direct.append(("Corroborated middle name or suffix", int(10 * multiplier)))
    return [Factor(label=label, weight=weight) for label, weight in direct]


DISCOVERY_LOCATORS = {
    "Florida DOR · County parcel roll": {"Name as reported": "attributes/OWN_NAME", "Reported city": "attributes/PHY_CITY",
        "Reported county": "attributes/CO_NO", "Reported state": "Florida parcel service scope / attributes/CO_NO",
        "Reported ZIP": "attributes/PHY_ZIPCD", "Parcel situs": "attributes/PHY_ADDR1", "Parcel ID": "attributes/PARCEL_ID",
        "Roll year": "attributes/ASMNT_YR", "Co-owner on tax roll": "attributes/OWN_NAME",
        "Homestead assessed value": "attributes/AV_HMSTD", "Homestead just value": "attributes/JV_HMSTD",
        "Situs street name": "attributes/PHY_ADDR1 (street name only)", "Deed year": "attributes/SALE_YR1",
        "Owner on tax roll": "attributes/OWN_NAME", "Owner mailing address on roll": "attributes/OWN_ADDR1 + OWN_ADDR2 + OWN_CITY + OWN_STATE_ + OWN_ZIPCD",
        "Latest recorded sale month": "attributes/SALE_YR1 + SALE_MO1", "Earlier recorded sale month": "attributes/SALE_YR2 + SALE_MO2",
        "Latest official records book and page": "attributes/OR_BOOK1 + OR_PAGE1",
        "Earlier official records book and page": "attributes/OR_BOOK2 + OR_PAGE2",
        "Latest deed instrument": "attributes/CLERK_NO1", "Earlier deed instrument": "attributes/CLERK_NO2"},
    "Orange County Property Appraiser": {"Parcel ID": "attributes/PARCEL", "Reported city": "attributes/SITUS_CITY",
        "Reported ZIP": "attributes/SITUS_ZIP", "Parcel situs": "attributes/SITUS", "Deeded area (sq ft)": "attributes/DEEDED_SQFT",
        "Reported county": "publisher service jurisdiction", "Reported state": "publisher service jurisdiction"},
    "Palm Beach County Property Appraiser": {"Parcel ID": "attributes/PARID", "Reported city": "attributes/MUNICIPALITY or ZIP_CITY",
        "Reported ZIP": "attributes/ZIP_CODE", "Parcel situs": "attributes/SITE_ADDR_STR",
        "Name as reported": "attributes/OWNER_NAME1 or OWNER_NAME2", "Owner on tax roll": "attributes/OWNER_NAME1 or OWNER_NAME2",
        "Co-owner on tax roll": "attributes/OWNER_NAME1 or OWNER_NAME2",
        "Owner mailing address on roll": "attributes/PADDR1 + PADDR2 + PADDR3 + CITYNAME + STATE + ZIP1",
        "Reported county": "publisher service jurisdiction", "Reported state": "publisher service jurisdiction"},
    "Florida DBPR": {"Name as reported": "CSV column 3", "Reported city": "CSV column 9", "Reported state": "CSV column 10",
        "Reported ZIP": "CSV column 11", "Mailing address": "CSV columns 6-8", "DBPR license number": "CSV column 21 or 13",
        "Specialty": "DBPR extract inventory", "Effective date": "CSV column 17", "Expiration date": "CSV column 18",
        "Primary status code": "CSV column 14"},
    "Federal Election Commission": {"Name as reported": "results/contributor_name", "Reported city": "results/contributor_city",
        "Reported state": "results/contributor_state", "Reported ZIP": "results/contributor_zip",
        "Contribution date": "results/contribution_receipt_date", "FEC item": "results/sub_id",
        "Contribution amount (USD)": "results/contribution_receipt_amount"},
    "SEC EDGAR": {"Name as reported": "reportingOwner/reportingOwnerId/rptOwnerName", "Issuer": "issuer/issuerName",
        "Officer title": "reportingOwner/reportingOwnerRelationship/officerTitle", "Co-reporting owner on filing":
        "reportingOwner/reportingOwnerId/rptOwnerName", "Filing date": "filings/recent/filingDate",
        "Filing form": "filings/recent/form", "Accession number": "filings/recent/accessionNumber"},
    "GitHub public profiles": {"Name as reported": "name", "Public handle": "login", "GitHub username": "login",
        "Public bio": "bio", "Self-reported location": "location", "Self-reported affiliation": "company",
        "Published website": "blog", "Public avatar URL": "avatar_url"},
    "DEV Community": {"Name as reported": "name", "Public handle": "username", "Public bio": "summary",
        "Self-reported location": "location", "Published website": "website_url", "Public avatar URL": "profile_image"},
    "ORCID": {"Name as reported": "given-names + family-names or credit-name", "ORCID iD": "expanded-result/orcid-id",
        "Credit name as reported": "expanded-result/credit-name", "Self-reported institution": "expanded-result/institution-name",
        "Public handle": "record iD", "Public bio": "biography/content"},
    "CourtListener": {"Name as reported": "results/caseName", "Civil docket caption": "results/caseName",
        "Docket number": "results/docketNumber", "Court as listed": "results/court_citation_string or court",
        "Docket filing date": "results/dateFiled"},
}


def discovery_facts(row: Observation, factors: list[Factor], duplicates=()) -> list[Fact]:
    record = row.record
    result = []
    observed = next((str(field.value) for field in record.fields if field.label in
                     {"Filing date", "Effective date", "Roll year", "Contribution date", "Observed date"}), None)
    status = "replay" if record.source.kind == "synthetic fixture" else "cache" if row.cached else "live"
    expiry = None if status == "replay" else record.source.retrieved_at + timedelta(days=30)
    for field in evidence(record):
        # A license mailing address is not a practice location. Keep the typed address as its own fact.
        if field.relation == "practice-location" and row.role != "practice":
            continue
        origin = record.field_sources.get(field.label, record.source)
        if not origin.retrieval_url or not origin.record_id:
            origin = origin.model_copy(update={"retrieval_url": origin.retrieval_url or origin.url,
                                               "record_id": origin.record_id or record.key})
        locator = DISCOVERY_LOCATORS.get(origin.provider, {}).get(field.label, field.label) if status != "replay" else field.label
        formatted = display_name_field(field, record)
        result.append(Fact(**field.model_dump(exclude={"value"}), value=formatted, source=origin, record_key=record.key, factors=factors,
                           weight=min(100, sum(factor.weight for factor in factors)),
                           provenance=Provenance(hop=row.hop, locator=f"{record.key} / {locator}",
                               policy=DISCOVERY_POLICY, lineage=row.lineage, parent=row.parent, observed=observed,
                               reported_value=str(field.value) if formatted != field.value else None,
                               locality_role=row.role, status=status, expires_at=expiry, export=row.export,
                               duplicates=[DuplicateObservation(record_key=peer.record.key, source=peer.record.source,
                                           hop=peer.hop, parent=peer.parent) for peer in duplicates
                                           if peer.export == row.export and
                                           (status == "replay" or peer.record.source.retrieved_at >= record.source.retrieved_at)])))
    return result


def sparse_cards(query: SparseSearch | SmartSearch, place: Place, rows: list[Observation], seed_order: dict[str, int],
                 blocked: set[str], duplicates=None) -> list[tuple[Candidate, list[Record]]]:
    bundles = []
    roots = {row.record.key: row for row in rows if row.hop == 1}
    subjects = [row for row in rows if row.hop < 3 or row.standalone]
    for group in paired_components(subjects):
        group.sort(key=lambda row: (seed_order.get(row.record.key, len(seed_order)), row.record.key))
        anchor = group[0]
        group_keys = {item.record.key for item in group}
        proved = len(group) > 1 and any(item.hop == 1 for item in group)
        inherited = [item for item in rows if item.hop == 3 and not item.standalone and item.parent in group_keys]
        reasons = []
        if anchor.record.key in blocked:
            reasons.append("No pivot: equally ranked seeds straddle the branch cap.")
        if anchor.parent and (anchor.parent in roots or anchor.standalone):
            reasons.append("Separate provider observation from a research pivot. Identity remains unlinked.")
        if isinstance(query, SmartSearch) and anchor.hop == 1 and place.scoped and not place.match(anchor.record, role=anchor.role):
            reasons.append("The publisher record does not verify the requested locality.")
        if isinstance(query, SmartSearch) and query.handle and not anchor.record.handle:
            reasons.append("This publisher record did not supply the requested handle.")
        if not anchor.egress:
            reasons.append("Provider policy withholds this observation from pivots and exports.")
        factors = {}
        facts = []
        for item in (*group, *inherited):
            row_factors = sparse_factors(query, place, item, anchor, proved)
            for factor in row_factors if item.hop < 3 or item.standalone else ():
                key = "given" if factor.label == "Literal given name" or factor.label.startswith("Selected alias:") else factor.label
                if key not in factors or factors[key].weight < factor.weight:
                    factors[key] = factor
            facts.extend(discovery_facts(item, row_factors, (duplicates or {}).get(item.record.key, ())))
        weights = list(factors.values())
        total = int(sum(factor.weight for factor in weights))
        limiter = 40 if not isinstance(query, SmartSearch) or (not query.person and not query.handle and not query.keyword) else 65
        if not proved and total > limiter:
            weights.append(Factor(label="Uncorroborated evidence cap", weight=limiter - total))
            total = limiter
        graph = relationship_graph(facts)
        for edge in graph:
            fact = edge.evidence[0]
            edge.target_kind = {"co-owner": "person", "co-grantee": "person", "co-filer": "person", "co-officer": "person",
                                "public-handle": "account", "organization": "organization",
                                "practice-location": "place"}.get(fact.relation, "link")
            edge.target_id = f"{fact.record_key}/{fact.relation}/{edge.target}"
        for fact in facts:
            kind = {"Parcel ID": "parcel", "Accession number": "instrument", "Shared instrument": "instrument",
                    "Latest deed instrument": "instrument", "Earlier deed instrument": "instrument"}.get(fact.label)
            if kind:
                graph.append(GraphEdge(label=fact.label, target=str(fact.value), category=("Property and household records"
                                      if kind == "parcel" else "Business and professional affiliations"),
                                      strength="Direct record", target_kind=kind, target_id=f"{kind}:{fact.value}", evidence=[fact]))
        name = anchor.record.reported_name or anchor.record.name
        if anchor.record.subject_kind == "person":
            name = display_person_name(name)
        component_id = sha256(repr(sorted((item.record.source.provider, item.record.key) for item in group)).encode()).hexdigest()
        candidate = Candidate(id=uuid4().hex, component_id=component_id, name=name, confidence=min(100, total), records=len(group), factors=weights,
                              facts=facts, graph=graph, status="corroborated" if proved else "provisional", reasons=reasons,
                              handles=list(dict.fromkeys(str(fact.value).removeprefix("@") for fact in facts
                                                         if fact.relation == "public-handle")))
        bundles.append((candidate, [item.record for item in (*group, *inherited)]))
    # Shared practice observations require explicit roles, dates and exact unit text from both sources.
    practices = [(candidate, fact) for candidate, _ in bundles for fact in candidate.facts
                 if fact.relation == "practice-location" and fact.provenance.observed]
    practice_edges = Counter()
    for (left, a), (right, b) in combinations(practices, 2):
        if (left.id != right.id and a.provenance.lineage != b.provenance.lineage and folded(str(a.value)) == folded(str(b.value))):
            for origin, own, target, other in ((left, a, right, b), (right, b, left, a)):
                if practice_edges[origin.id] >= 8:
                    continue
                practice_edges[origin.id] += 1
                origin.graph.append(GraphEdge(label="Shared reported practice address", target=target.name,
                                               category="Business and professional affiliations", strength="Multiple citations",
                                               evidence=[own, other], target_kind="place", target_id=f"practice:{folded(str(a.value))}"))
    if isinstance(query, SmartSearch):
        return sorted(bundles, key=lambda pair: (-pair[0].confidence, pair[1][0].source.provider.encode(),
                                                  pair[1][0].key.encode()))
    return sorted(bundles, key=lambda pair: (min((seed_order.get(record.key, len(seed_order)) for record in pair[1]),
                                                default=len(seed_order)), -pair[0].confidence, pair[1][0].key))
