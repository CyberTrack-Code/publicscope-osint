"""Rank cited leads. Models select bounded ordinal IDs; local code writes every claim."""

from __future__ import annotations

import asyncio
import json
import os
import re

import httpx
from pydantic import ValidationError

from .models import AnalystCitation, AnalystPivot, SmartSearch
from .transport import PublicNetwork

LIMIT = 16
LOCATION_FIELDS = {"Reported city", "Reported county", "Reported state", "Reported ZIP"}
PIVOT_ROLES = {"co-owner": "co-owner", "co-officer": "co-officer", "co-filer": "co-filer"}
SIGNALS = {
    "Name as reported": "reports a name matching the lead",
    "Reported city": "reports a locality consistent with the search",
    "Reported county": "reports a county consistent with the search",
    "Reported ZIP": "reports a ZIP consistent with the search",
    "Public handle": "publishes the matching account handle",
    "Practice location as listed": "lists a professional practice address",
    "Parcel ID": "identifies a specific parcel",
    "DBPR license number": "identifies a specific license",
    "Issuer": "names an issuer in a filing",
}
KEYWORD_SECTIONS = {"properties", "addresses", "businesses", "licenses"}


def citation(fact):
    return AnalystCitation(record_key=fact.record_key, label=fact.label, source=fact.source)


def permitted(fact):
    return (not fact.provenance or fact.provenance.export) and (
        fact.source.kind == "synthetic fixture" or fact.source.provider != "Federal Election Commission")


def phrase(fact, factors):
    if fact.label in LOCATION_FIELDS and not any(label in factors for label in ("Exact city and state", "Requested locality")):
        return "publishes locality information"
    if fact.label == "Public handle" and "Exact publisher handle" not in factors:
        return "publishes an account handle"
    if fact.label == "Name as reported" and not any(
        label in factors or any(value.startswith(label) for value in factors)
        for label in ("Literal given name", "Selected alias:", "Exact requested surname")
    ):
        return "publishes a name"
    return SIGNALS.get(fact.label, "contains the cited evidence for this lead")


def pivots(query: SmartSearch, place, facts, *, limit=2):
    base = {field: getattr(query, field) for field in ("first_name", "last_name", "full_name", "handle", "keyword")
            if getattr(query, field)}
    offers = {}
    for fact in facts:
        value = str(fact.value)
        if fact.relation in PIVOT_ROLES:
            criteria = {"full_name": value}
            label = f"Search {PIVOT_ROLES[fact.relation]} {value}"
        elif fact.label == "Reported ZIP" and base and re.fullmatch(r"[0-9]{5}", value) and value != place.zip_code:
            criteria = {**base, "zip_code": value}
            if place.state:
                criteria["state"] = place.state
            label = f"Filter by ZIP {value}"
        else:
            continue
        try:
            SmartSearch.model_validate(criteria)
        except ValidationError:
            continue
        offers.setdefault(label, AnalystPivot(label=label, query=criteria, citation=citation(fact)))
    return list(offers.values())[:limit]


def evidence_options(card):
    facts = card.facts
    def order(fact):
        return (fact.provenance.hop if fact.provenance else 1, fact.label not in LOCATION_FIELDS,
                fact.label not in SIGNALS, fact.record_key, fact.label)
    ordered = sorted(facts, key=order)
    return facts, list({fact.label: fact for fact in reversed(ordered)}.values())[::-1][:6]


def validate_choice(data, options):
    if type(data) is not dict or set(data) != {"order", "evidence"}:
        raise ValueError("Invalid analyst object")
    order, evidence = data["order"], data["evidence"]
    if (type(order) is not list or any(type(index) is not int for index in order)
            or sorted(order) != list(range(len(options))) or type(evidence) is not list
            or len(evidence) != len(options)
            or any(type(choice) is not int or not 0 <= choice < len(options[index])
                   for index, choice in enumerate(evidence))):
        raise ValueError("Invalid analyst ordinal")
    return order, evidence


async def provider_choice(mode, options, profiles):
    headers = {}
    transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0)
    if mode == "ollama":
        model = os.getenv("PUBLICSCOPE_OLLAMA_MODEL", "gemma4")
        # Explicit loopback mode must not resolve to Ollama's hosted models.
        if not re.fullmatch(r"[A-Za-z0-9_.-]+(?::[A-Za-z0-9_.-]+)?", model) or "cloud" in model.casefold():
            raise ValueError("A locally installed Ollama model is required")
        endpoint = "http://127.0.0.1:11434/api/chat"
        configuration = {"format": "json", "stream": False, "options": {"num_predict": 400, "temperature": 0}}
    else:
        key = os.getenv("OPENROUTER_API_KEY", "").strip()
        model = os.getenv("PUBLICSCOPE_OPENROUTER_MODEL", "").strip()
        if not key or not model.endswith(":free"):
            raise ValueError("An OpenRouter key and explicit free model are required")
        endpoint = "https://openrouter.ai/api/v1/chat/completions"
        transport._pool._network_backend = PublicNetwork()
        headers = {"Authorization": f"Bearer {key}"}
        configuration = {"max_tokens": 400, "temperature": 0,
                         "provider": {"data_collection": "deny", "allow_fallbacks": False,
                                      "max_price": {"prompt": 0, "completion": 0}}}
    messages = [{
        "role": "system", "content": "Rank only the provided candidates within equal evidence tiers. "
        "Choose their most useful cited signal. Return only JSON with keys order and evidence. "
        "order is a permutation of every candidate's zero-based index; evidence is one zero-based "
        "option per candidate in original input order. Do not return text or add facts."
    }, {
        "role": "user", "content": json.dumps(profiles, separators=(",", ":"))
    }]
    async with httpx.AsyncClient(transport=transport, follow_redirects=False, trust_env=False,
                                 timeout=httpx.Timeout(5), headers=headers) as client:
        async with client.stream("POST", endpoint, json={"model": model, "messages": messages, **configuration}) as response:
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes(4096):
                body.extend(chunk)
                if len(body) > 65_536:
                    raise ValueError("Analyst response exceeds limit")
    payload = json.loads(body)
    reply = payload["message"] if mode == "ollama" else payload["choices"][0]["message"]
    return validate_choice(json.loads(reply["content"]), options)


async def analyze(query, place, cards, status, *, allow_provider=True, choose=provider_choice):
    requested = query.analyst_mode
    profiles = [evidence_options(card) for card, _ in cards]
    indices = [i for i, (facts, options) in enumerate(profiles) if options and all(map(permitted, facts))][:LIMIT]
    options = [profiles[i][1] for i in indices]
    model_order, choices = {}, {}
    mode = "offline"
    if requested != "offline" and allow_provider and indices:
        # Only hard-coded categories and aggregate values leave the worker.
        # Record keys, names, query strings, URLs, photos and FEC rows stay local.
        compact = [
            {"candidate": index, "corroborated": cards[i][0].status == "corroborated",
             "options": [fact.label if fact.label in SIGNALS else "Cited record field" for fact in options[index]]}
            for index, i in enumerate(indices)
        ]
        try:
            async with asyncio.timeout(6):
                order, evidence = await choose(requested, options, compact)
            order, evidence = validate_choice({"order": order, "evidence": evidence}, options)
            model_order = {indices[i]: rank for rank, i in enumerate(order)}
            choices = dict(zip(indices, evidence, strict=True))
            mode = requested
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
            pass
    def priority(index):
        candidate = cards[index][0]
        facts = profiles[index][0]
        direct_sources = {fact.source.provider for fact in facts if not fact.provenance or fact.provenance.hop < 3}
        return (not facts, candidate.status != "corroborated", -candidate.confidence, -len(direct_sources),
                model_order.get(index, LIMIT + index), index)

    for rank, index in enumerate(sorted(range(len(cards)), key=priority), 1):
        candidate = cards[index][0]
        facts, allowed = profiles[index]
        if not allowed:
            continue
        primary = allowed[choices.get(index, 0)]
        secondary = next((fact for fact in allowed if fact.record_key != primary.record_key), None)
        chosen = [primary, secondary] if secondary else [primary]
        candidate.ai_rank = rank
        if status == "abstained ambiguous" or (facts and candidate.confidence < 20):
            candidate.ai_signal_badge = "Ambiguous / Needs Disambiguation"
        elif rank == 1:
            candidate.ai_signal_badge = "Top Signal Match"
        elif candidate.status == "corroborated" and len({fact.source.provider for fact in facts}) > 1:
            candidate.ai_signal_badge = "Strong Multi-Source Lead"
        else:
            candidate.ai_signal_badge = "Single-Source Lead"
        factors = {factor.label for factor in primary.factors}
        first = f"Record [{primary.record_key}] {phrase(primary, factors)}."
        if secondary:
            second = f"Record [{secondary.record_key}] {phrase(secondary, {factor.label for factor in secondary.factors})}."
        else:
            second = f"The deterministic result for record [{primary.record_key}] is {candidate.status or 'provisional'}."
        candidate.ai_rationale = f"{first} {second}"
        candidate.ai_citations = [citation(fact) for fact in chosen]
        candidate.next_best_pivots = pivots(query, place, facts) if all(map(permitted, facts)) else []
    unranked = len(cards) + 1
    cards.sort(key=lambda pair: pair[0].ai_rank or unranked)
    return {"requested": requested, "used": mode, "fallback": requested != mode}
