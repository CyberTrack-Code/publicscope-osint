"""Translate operator intent locally and choose among cited, allowlisted research options."""

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from pydantic import ValidationError

from .ai_ranker import permitted
from .geography import BOYNTON_POSTAL_HINTS, DATA, LocalityError, Place, alias_choices, locality, research_places
from .model_provider import MODEL_FAILURES, ORDINAL_ARRAY, VERIFIED_MODEL, VERIFIED_SCHEMA, model_json, selected_provider
from .models import (STATES, DEVELOPER_PROVIDERS, ORCID_ID, BriefingLine, ExecutiveBriefing, Observation, ResearchPivot, ResearchPlan, ResearchRequest,
                     SmartSearch, SteeringChoice, SteeringPanel, SteeringQuestion, folded)
from .resolve import discovery_facts, discovery_tokens, sparse_factors

PROPERTY = "Property records"
LICENSES = "Professional licenses"
BUSINESS = "Company filings"
PROFILES = "Public profiles"
DOCKETS = "Civil docket index"
FINANCE = "Campaign finance"
WEB = "Public index leads"
ANGLES = (PROPERTY, LICENSES, BUSINESS, PROFILES, DOCKETS, FINANCE, WEB)
SUMMARY_CATEGORIES = ("public topics", "filed roles", "timeline", "record overview", "operator-reviewed public pages")
TOPIC_FIELDS = {"Public bio", "Public video title", "Public video description", "Published hashtag", "Published topic"}
ROLE_FIELDS = {"Issuer", "Doing business as", "Employer as filed", "Self-reported affiliation", "Self-reported institution",
               "Owner on tax roll", "Registered agent", "Officer title", "Co-owner on tax roll", "Co-grantee on deed"}
ROLE_RELATIONS = {"co-owner", "co-grantee", "co-filer", "co-officer", "organization"}

LEAD_IN = re.compile(r"^(?:(?:please )?(?:find|look up|search(?: for)?|research|show me|who is|tell me about)\s+"
                     r"(?:public records (?:for|on|about)\s+)?|(?:public records (?:for|on|about))\s+)", re.I)
HANDLE = re.compile(r"(?<![\w@])@[A-Za-z0-9][A-Za-z0-9_.-]{0,38}(?![\w@.-])")
ZIP = re.compile(r"(?<![\d-])\d{5}$")
LEADING_ZIP = re.compile(r"^(\d{5})[\s,]+(?=\D)")
KEYWORDS = re.compile(r"\b(?:llc|inc|corp(?:oration)?|company|pllc|llp|ltd|trust|foundation|association|"
                      r"real estate|realty|license|licence|parcel|property|properties|street|road|avenue|"
                      r"contractor|services|holdings|technologies|group|management|district)\b", re.I)
COMPANY_SUFFIX = re.compile(r"\b(?:llc|inc|corp(?:oration)?|company|pllc|llp|ltd)\.?$", re.I)
EXPLICIT_PLACE = re.compile(r"\s+(?:in|near|around|from)\s+", re.I)


def clean(value, limit):
    return " ".join(re.sub(r"[^\w\s.,'’&/\-]|_", " ", value).split())[:limit].strip()


def extract_place(text):
    original = text
    area = ""
    state = ""
    zip_code = ""
    leading = LEADING_ZIP.match(text)
    if leading and next((span[0] == 0 for span, _, _ in research_places(text[leading.end():])), False):
        zip_code, text = leading[1], text[leading.end():]
    elif match := ZIP.search(text):
        if match[0] in DATA["counties"] and (match.start() == 0 or re.search(r"(?:\bfips|\bcounty)\s+$", text[:match.start()], re.I)):
            return re.sub(r"\b(?:fips|county)\s*$", "", text[:match.start()], flags=re.I).strip(), {"county": match[0]}, match[0]
        if re.match(r"^(?:parcel|license|licence|NPI)\s+", text, re.I):
            return re.sub(r"^(?:parcel|license|licence|NPI)\s+", "", text, flags=re.I), {}, ""
        zip_code = match[0]
        text = text[:match.start()].rstrip(" ,")
    if match := re.search(r"(?:,\s*|\s+)([A-Z]{2}|Florida)$", text):
        code = "FL" if match[1] == "Florida" else match[1]
        if code in STATES and ("," in match[0] or code not in {"IN", "OR", "ME", "CO", "HI"}):
            state, text = code, text[:match.start()].rstrip(" ,")
    explicit = list(EXPLICIT_PLACE.finditer(text))
    for (start, end), city, county in research_places(text):
        before, after = text[:start].strip(" ,"), text[end:].strip(" ,")
        separator = re.search(r"\s+(?:in|near|around|from)$", before, re.I)
        # A place-shaped middle token inside a company/name is simply part of the subject.
        strong = (not before and not after) or bool(separator) or (not after and start > 0)
        if not before and after and KEYWORDS.search(after) and not (COMPANY_SUFFIX.fullmatch(after) or explicit):
            strong = True
        if not strong or (state and state != "FL"):
            continue
        if after and separator and not KEYWORDS.search(after):
            continue
        if before and KEYWORDS.search(before) and not separator and "," not in text[:start]:
            continue
        area = text[start:end]
        subject = " ".join(filter(None, (before[:separator.start()] if separator else before, after)))
        return subject, {"city": city, "county": county, "state": state, "zip_code": zip_code}, area
    if explicit:
        marker = explicit[-1]
        area = clean(text[marker.end():], 64)
        return text[:marker.start()], {"city": area, "state": state, "zip_code": zip_code}, area
    if state and "," in text:
        subject, area = text.rsplit(",", 1)
        return subject.rstrip(), {"city": clean(area, 64), "state": state, "zip_code": zip_code}, area.strip()
    return text or (original if not zip_code else ""), {"state": state, "zip_code": zip_code}, area


def deterministic_plan(request: ResearchRequest):
    explicit = request.model_dump(exclude={"query"}, exclude_defaults=True)
    text = LEAD_IN.sub("", request.query).strip(" ,?!")
    subject, filters, area = extract_place(text)
    filters = {key: value for key, value in filters.items() if value}
    subject = re.sub(r"^(?:parcel|license|licence|npi)\s+(?=[\w-]*\d)", "", subject, flags=re.I)
    choices = alias_choices(area or explicit.get("city", ""), explicit.get("county", ""),
                            explicit.get("zip_code", filters.get("zip_code", "")), explicit.get("state", ""))
    handle = HANDLE.search(subject)
    if handle:
        filters["handle"] = handle[0]
        subject = subject[:handle.start()] + " " + subject[handle.end():]
    if (identifier := re.fullmatch(r"(?:ORCID\s*:?\s*)?([0-9-]{18}[0-9Xx])", subject, re.I)) and (
        ORCID_ID.fullmatch(identifier[1])
    ):
        filters["handle"] = identifier[1]
        subject = ""
    subject = clean(subject, 100).strip(" ,.")
    if (filters or any(explicit.get(key) for key in ("city", "county", "state", "zip_code", "locality"))) and \
            re.fullmatch(r"(?:public )?(?:records?|properties|parcels?|owners?|property)", subject, re.I):
        subject = ""
    if subject and not explicit.keys() & {"full_name", "first_name", "last_name", "keyword", "handle"}:
        words = subject.replace(",", " ").split()
        name_like = all(re.fullmatch(r"[^\W\d_]+(?:[.'’-][^\W\d_]+)*\.?", word) for word in words)
        if name_like and not KEYWORDS.search(subject) and 2 <= len(words) <= 4 and not handle:
            filters["full_name"] = subject
        elif name_like and not KEYWORDS.search(subject) and len(words) == 1 and len(subject) <= 40 and area and not handle:
            filters["first_name"] = subject
        elif not handle:
            filters["keyword"] = subject
    if explicit.keys() & {"city", "county", "state", "zip_code", "locality"}:
        if explicit.get("locality") or explicit.get("city"):
            filters.pop("city", None)
            filters.pop("county", None)
        if explicit.get("locality"):
            filters.pop("state", None)
            filters.pop("zip_code", None)
        elif explicit.get("state") and explicit["state"] != "FL" and not explicit.get("city"):
            filters.pop("city", None)
            filters.pop("county", None)
    if explicit.get("handle_provider"):
        for key in ("full_name", "first_name", "last_name", "keyword"):
            filters.pop(key, None)
    data = {**filters, **explicit, "analyst_mode": request.analyst_mode}
    if choices and not explicit.get("locality") and (not explicit.get("city") or folded(explicit["city"]) == "boca"):
        data["city"] = choices[0][0]
        if len(choices) == 1:
            data["county"] = choices[0][1]
    elif explicit.get("city") or explicit.get("locality"):
        choices = ()
    if not any(data.get(key) for key in ("full_name", "first_name", "last_name", "handle", "keyword",
                                         "city", "county", "state", "zip_code", "locality")):
        # Punctuation alone has no provider-facing term.
        data["keyword"] = clean(request.query, 100).strip(" ,.?!") or "public records"
    query = SmartSearch.model_validate(data)
    ambiguous = len(choices) > 1
    try:
        place = locality(query)
        note = "Choose a locality before live discovery." if ambiguous else ""
    except LocalityError as error:
        if not request.query:
            raise
        # Do not substitute a different municipality. Search unscoped providers and show the original hint.
        area = area or query.city or query.locality or query.county or query.zip_code
        place = Place("", "", "", "", (), query.state)
        note = f"Place filter needs clarification. {error}"
        ambiguous = True
    intent = "handle" if query.handle else "person" if query.given or query.surname else "keyword" if query.keyword else "locality"
    subject = "@" + query.handle if intent == "handle" else query.person or query.given or query.surname or query.keyword
    postal = tuple(dict.fromkeys((*BOYNTON_POSTAL_HINTS, *place.zctas))) if place.name == "Boynton Beach" else place.zctas
    alternate = query.first_name if filters.get("first_name") and not EXPLICIT_PLACE.search(text) and not explicit.get("first_name") else ""
    angles = {
        "locality": (PROPERTY, LICENSES, WEB),
        "person": ANGLES,
        "handle": (PROFILES, WEB),
        "keyword": (BUSINESS, LICENSES, PROPERTY, PROFILES, DOCKETS, WEB),
    }[intent]
    plan = ResearchPlan(query=request.query, intent=intent, subject=subject, location_hint=area, note=note,
                        locality_choices=choices if len(choices) > 1 else (), live_blocked=ambiguous,
                        zip_hints=postal, alternate_surname=alternate, angles=angles, order=tuple(range(len(angles))))
    return query, place, plan


def developer_choices(query, research):
    command = research.query if research else ""
    named = next((key for key, label in (("github", "GitHub"), ("orcid", "ORCID"), ("dev", "DEV Community"))
                  if re.search(rf"(?<![\w@]){label}(?![\w.-])", command, re.I)), None)
    if named:
        providers = (named,)
    elif query.handle:
        providers = ("orcid",) if ORCID_ID.fullmatch(query.handle) else ("github", "dev")
    else:
        providers = ()
    return [{"provider": provider, "label": DEVELOPER_PROVIDERS[provider]} for provider in providers]


async def order_options(requested, task, instruction, options, *, limit=None):
    """Send safe categories and run-local ordinals only. Validate selections independently."""
    provider = selected_provider(requested)
    keep = len(options) if limit is None else min(limit, len(options))
    if provider and options:
        try:
            reply = await model_json(provider, task, instruction + f" Return JSON with an order array of {keep} "
                                     "distinct zero-based option numbers in priority order.", options, {"order": ORDINAL_ARRAY})
            if type(reply) is not dict or set(reply) != {"order"} or type(reply["order"]) is not list:
                raise ValueError("Invalid model selection")
            order = reply["order"]
            if len(order) != keep or any(type(index) is not int or not 0 <= index < len(options) for index in order) \
                    or len(set(order)) != keep:
                raise ValueError("Invalid option order")
            return order, provider
        except MODEL_FAILURES:
            pass
    return list(range(keep)), "offline"


async def plan_research(request: ResearchRequest):
    query, place, plan = deterministic_plan(request)
    signals = [{"angle": angle, "intent": plan.intent, "locality_resolved": bool(place.name or place.county),
                "sparse_name": bool(query.given and not query.surname)} for angle in plan.angles]
    order, provider = await order_options(query.analyst_mode, "publicscope_search_plan",
        "Prioritize research angles for the supplied anonymous intent. Preserve all offered angles.", signals)
    model = VERIFIED_MODEL.get() if provider == "openai" else ""
    return query, place, plan.model_copy(update={"angles": tuple(plan.angles[index] for index in order), "order": tuple(order),
                                                "strategist": provider, "model_id": model,
                                                "schema_sha256": VERIFIED_SCHEMA.get() if provider == "openai" else ""})


@dataclass(frozen=True)
class PivotOption:
    kind: Literal["name", "parcel", "handle"]
    target: str
    publisher: str
    parent: Observation
    pivot: ResearchPivot
    priority: int

    @property
    def signature(self):
        target = " ".join(discovery_tokens(self.target)) if self.kind == "name" else folded(self.target)
        return self.kind, self.publisher, target


PROFILE_PROVIDERS = {"GitHub public profiles": "github", "DEV Community": "dev", "Gravatar": "gravatar",
                     "ORCID": "orcid", "Wikipedia": "wikipedia", "Wikidata": "wikidata"}


def pivot_options(query, place: Place, rows, hop, seen=(), *, dispatched=()):
    offers = {}
    for row in rows:
        if not row.egress or not row.export:
            continue
        record = row.record
        name = record.name
        published = PROFILE_PROVIDERS.get(record.source.provider, "")
        factors = sparse_factors(query, place, row, row, False)
        parent_score = min(row.pivot_ceiling, int(sum(factor.weight for factor in factors)))
        facts = {fact.label: fact for fact in discovery_facts(row, factors)}
        identifier = facts.get("ORCID iD") if published == "orcid" else facts.get("Public handle")
        handle = record.handle or (str(identifier.value) if identifier and published == "orcid" else "")
        # A GitHub name lookup already fetches the exact handle's API receipt.
        if published == "github" and any(provider == "github" and urlsplit(url).path.casefold() == f"/users/{handle}".casefold()
                                         for provider, url in dispatched):
            handle = ""
        for kind, target, publisher, field, criteria, priority in (
            ("name", name, "", "Name as reported", {"full_name": name}, 2),
            ("parcel", str(facts["Parcel ID"].value) if "Parcel ID" in facts else "", "",
             "Parcel ID", {}, 1),
            ("handle", handle, published, identifier.label if identifier else "Public handle",
             {"handle": handle, "handle_provider": published}, 0),
        ):
            if publisher in DEVELOPER_PROVIDERS and publisher != query.handle_provider:
                continue
            if not target or field not in facts or (kind == "name" and
                    (record.subject_kind != "person" or not discovery_tokens(name)[2]
                     or discovery_tokens(name) == discovery_tokens(query.person))) \
                    or (kind == "handle" and (not publisher or folded(target) == folded(query.handle))) \
                    or (kind == "parcel" and (not place.fips or folded(target) == folded(query.keyword))):
                continue
            if kind == "parcel":
                criteria = {"keyword": target, "county": place.fips, "state": "FL"}
            elif kind == "name":
                criteria.update({key: value for key, value in (("city", place.name), ("state", place.state),
                                                                 ("county", place.fips or place.county)) if value})
            try:
                SmartSearch.model_validate(criteria)
            except ValidationError:
                continue
            label = {"name": f"What other records mention {target}?", "parcel": f"What does the roll publish for parcel {target}?",
                     "handle": f"What does {record.source.provider} publish for @{target}?"}[kind]
            precision = {"name": 30, "parcel": 65, "handle": 65}[kind]
            score = min(parent_score * 3 // 4, precision)
            option = PivotOption(kind, target, publisher, row, ResearchPivot(
                hop=hop, label=label, query=criteria, evidence=facts[field], score=score), priority)
            if option.signature not in seen:
                current = offers.get(option.signature)
                if current is None or option.parent.record.key < current.parent.record.key:
                    offers[option.signature] = option
    return sorted(offers.values(), key=lambda item: (item.priority, -place.match(item.parent.record, role=item.parent.role),
                                                      item.parent.record.key, item.signature))


async def choose_pivots(query, options):
    options = options[:12]
    signals = [{"type": option.kind, "official": option.parent.record.source.kind == "official"} for option in options]
    order, _ = await order_options(query.analyst_mode, "publicscope_follow_up",
        "Select useful new public research pivots. Prefer precise publisher identifiers.", signals, limit=2)
    return [options[index] for index in order]


def steering_questions(rows):
    from .deduction import parcel_signal
    cities, zips, names, roles = set(), set(), set(), set()
    for row in rows:
        record = row.record
        if record.city:
            cities.add(record.city)
        if record.zip_code:
            zips.add(record.zip_code)
        _, middle, _, suffix = discovery_tokens(record.name)
        if middle:
            names.add(middle[0].upper())
        if suffix:
            names.add(suffix.upper())
        if any(field.label == "Parcel ID" for field in record.fields):
            roles.add("Tax roll owners" if any(field.label == "Owner on tax roll" for field in record.fields) else "Parcels")
        if record.address_kind == "parcel" and parcel_signal(record):
            roles.add("Non-homestead / rental situs leads")
        if record.source.provider == "Florida DBPR":
            roles.add("DBPR licensees")
        if record.source.provider == "CMS NPI Registry":
            roles.add("CMS providers")
        if record.source.provider in {"Florida Sunbiz", "SEC EDGAR"}:
            roles.add("Business filings")
        if record.source.kind == "open index" or record.handle:
            roles.add("Public profiles")
    fields = [("city", "Narrow to a reported city?", cities), ("zip", "Narrow to a reported ZIP?", zips),
              ("middle", "Filter by middle initial or suffix?", names), ("role", "Focus on a published record type?", roles)]
    fields.sort(key=lambda item: -min(len(item[2]), 6))
    return [SteeringQuestion(label=label, choices=[SteeringChoice(category=category, value=value)
            for value in sorted(values, key=str.casefold)[:6]]) for category, label, values in fields if values]


async def advise(query, questions):
    baseline = SteeringPanel(questions=questions)
    if query.analyst_mode != "openai" or not query.allow_remote_analyst or selected_provider("openai") is None or not questions:
        return baseline, SUMMARY_CATEGORIES
    count = len(questions)
    signals = [[question.choices[0].category, len(question.choices)] for question in questions] + list(SUMMARY_CATEGORIES)
    try:
        result = await model_json("openai", "publicscope_steering",
            "Order all zero-based options. Rank narrowing facets by usefulness and summary categories by evidentiary value. "
            "Return a JSON order array with each ordinal once.", signals, {"order": ORDINAL_ARRAY})
        if type(result) is not dict or set(result) != {"order"} or type(result["order"]) is not list:
            raise ValueError("Invalid advisory response")
        order = result["order"]
        if any(type(index) is not int for index in order) or sorted(order) != list(range(len(signals))):
            raise ValueError("Invalid advisory order")
        return (SteeringPanel(strategist="openai", model_id=VERIFIED_MODEL.get(),
                              questions=[questions[index] for index in order if index < count]),
                tuple(SUMMARY_CATEGORIES[index - count] for index in order if index >= count))
    except MODEL_FAILURES:
        return baseline, SUMMARY_CATEGORIES


def summary_category(fact, dated):
    if fact.label in TOPIC_FIELDS:
        return "public topics"
    if fact.label in ROLE_FIELDS or fact.relation in ROLE_RELATIONS:
        return "filed roles"
    if (fact.record_key, fact.label, fact.value) in dated:
        return "timeline"
    return "record overview"


async def brief(query, cards, options, *, allow_provider=True, advisory=None):
    lines = []
    categories = []
    seen = set()

    def add(fact, category):
        key = (fact.record_key, fact.label, fact.value, fact.source.url, fact.source.retrieved_at)
        if key not in seen and fact.source.record_id and permitted(fact):
            seen.add(key)
            lines.append(BriefingLine.from_fact(fact))
            categories.append(category)

    for candidate, _ in cards:
        facts = [fact for fact in candidate.facts if permitted(fact) and fact.source.record_id]
        if not facts:
            continue
        name = next((fact for label in ("Name as reported", "Owner on tax roll", "Issuer", "Public handle",
                                       "DBPR license number", "Parcel ID") for fact in facts if label == fact.label), facts[0])
        add(name, "reported candidate")
        dated = {(fact.record_key, fact.label, fact.value) for event in candidate.deduction.timeline
                 for fact in event.evidence} if candidate.deduction else set()
        groups = {category: [] for category in SUMMARY_CATEGORIES}
        for fact in facts:
            category = summary_category(fact, dated)
            if category != "record overview" or fact is name:
                groups[category].append(fact)
        priorities = advisory[1] if advisory else SUMMARY_CATEGORIES
        candidate.intelligence = [BriefingLine.from_fact(fact) for category in priorities for fact in groups[category][:3]]
        for category in priorities:
            for fact in groups[category][:2]:
                add(fact, category)
        if candidate.deduction:
            for event in candidate.deduction.timeline[:3]:
                for fact in event.evidence:
                    add(fact, "dated observation")
            for thread in candidate.deduction.threads[:3]:
                for fact in thread.evidence:
                    add(fact, thread.kind + " comparison premise")
    # Rank opening highlights while keeping the remaining cited candidate and timeline entries available.
    mode = query.analyst_mode if allow_provider and advisory is None else "offline"
    signal_limit = 6 if mode == "openai" else 24
    order, provider = await order_options(mode, "publicscope_briefing",
        "Order the strongest cited categories for the executive briefing.",
        [{"type": category, "citations": len(line.evidence)}
         for line, category in zip(lines[:signal_limit], categories[:signal_limit])], limit=6)
    if advisory:
        panel, priorities = advisory
        priority = {category: index for index, category in enumerate(priorities)}
        order = sorted(range(len(lines)), key=lambda index: priority.get(categories[index], len(priority)))[:6]
        provider = panel.strategist
    front = set(order)
    return ExecutiveBriefing(strategist=provider, model_id=(advisory[0].model_id if advisory else VERIFIED_MODEL.get())
        if provider == "openai" else "",
        lines=[*(lines[index] for index in order), *(line for index, line in enumerate(lines) if index not in front)],
        follow_ups=[option.pivot for option in options[:4]])
