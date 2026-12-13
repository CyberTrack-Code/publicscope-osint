"""Print real HTTPS counts. Use --workstation for the preview and owner stream path."""

import asyncio
import json
import os
import secrets
import sys
from collections.abc import Awaitable
from datetime import datetime, timezone

import httpx

from engine.geography import locality
from engine.main import create_app
from engine.models import SearchResult, SmartSearch
from engine.registries import (BRAVE, CMS, COUNTY_LAYERS, COURTLISTENER, DBPR, DISCOVERY_SOURCES, GDELT, OPEN_FEC,
                               ORANGE_PARCEL, PARCEL, DiscoveryBatch, county_parcels, courtlistener, edgar, live_news,
                               orange_parcels, smart_dbpr, smart_dbpr_extracts, smart_fec, smart_npi, smart_parcels,
                               sparse_brave, sparse_edgar)
from engine.storage import ROOT, Storage
from engine.transport import RegistryClient, UpstreamBlocked, UpstreamError, UpstreamNotFound, UpstreamRateLimited


def utc():
    return datetime.now(timezone.utc)


def report(label, endpoint, count, status, detail=""):
    print(f"{utc().isoformat()} | {label} | hits={count if count is not None else '-'} | "
          f"{status} | {endpoint} | {detail}", flush=True)


def cite(sources):
    assert all(item.kind != "synthetic fixture" and item.retrieved_at.utcoffset().total_seconds() == 0
               and item.url.startswith("https://") and item.response_sha256 for item in sources)


async def probe(label: str, endpoint: str, lookup: Awaitable):
    try:
        result = await lookup
        if isinstance(result, DiscoveryBatch):
            if result.status not in {"ok", "empty", "capped"}:
                report(label, endpoint, None, result.status, result.detail)
                return
            cited = [row.record.source for row in result.observations] + [lead.source for lead in result.leads]
            status, detail = result.status, result.detail
        else:
            cited = [record.source for record in result]
            status, detail = "ok" if cited else "empty", ""
        cite(cited)
        report(label, endpoint, len(cited), status, detail)
        return len(cited)
    except UpstreamNotFound as error:
        report(label, endpoint, None, "HTTP 404", str(error))
    except UpstreamRateLimited as error:
        report(label, endpoint, None, "rate-limited", str(error))
    except UpstreamBlocked as error:
        report(label, endpoint, None, "blocked", str(error))
    except UpstreamError as error:
        report(label, endpoint, None, "unavailable", str(error))


async def search(client, query):
    place = locality(query)
    subject = query.person or query.given
    print(f'\n"{subject}" "{place.name}, {place.state}" | county FIPS {place.fips}', flush=True)
    layer = COUNTY_LAYERS[place.fips]
    county_name, _, county_url = DISCOVERY_SOURCES[layer.provider]
    sec = "https://www.sec.gov/Archives/edgar/cik-lookup-data.txt"
    court = COURTLISTENER + "/api/rest/v4/search/"
    jobs = [
        probe("Florida DOR", PARCEL + "/query", smart_parcels(client, query, place)),
        probe(county_name, county_url + "/query", county_parcels(client, query, place)),
        probe("CMS NPI v2.1", CMS + "/api/", smart_npi(client, query, place)),
        probe("OpenFEC Schedule A", OPEN_FEC, smart_fec(client, query, place)),
        probe("GDELT DOC", GDELT, live_news(client, subject, place.name)),
        probe("Brave Search", BRAVE, sparse_brave(client, subject, place.name, utc(), hop=1)),
    ]
    for filename, specialty in smart_dbpr_extracts(query, place):
        jobs.append(probe(f"Florida DBPR {specialty}", DBPR + "/sto/file_download/extracts/" + filename,
                          smart_dbpr(client, query, place, filename, specialty)))
    if query.person:
        jobs.extend((probe("SEC EDGAR reporting owner", sec, sparse_edgar(client, query)),
                     probe("CourtListener civil captions", court, courtlistener(client, query))))
    else:
        report("SEC EDGAR reporting owner", sec, None, "not applicable", "Full name or issuer required.")
        report("CourtListener civil captions", court, None, "not applicable", "Full caption name required.")
    counts = await asyncio.gather(*jobs)
    for key in ("sunbiz-officer", "clerk-directory", "index"):
        name, _, endpoint = DISCOVERY_SOURCES[key]
        report(name, endpoint, None, "operator opened")
    print("Scope: other counties, developer indexes and the seven social sites receive no automated request for this query.",
          flush=True)
    return sum(count or 0 for count in counts)


async def workstation(queries):
    token = secrets.token_hex(32)
    app = create_app(ROOT / ".runtime", token=token)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:4320",
        headers={"X-PublicScope-Internal": token},
    ) as browser:
        for query in queries:
            print(f'\nWorkstation | "{query.person or query.given}" "{query.city}, {query.state}"', flush=True)
            plan = (await browser.post("/smart-plan", json=query.model_dump(mode="json"))).raise_for_status().json()
            response = await browser.post("/search-stream", json={"run_id": plan["id"], "owner_token": plan["owner_token"]})
            response.raise_for_status()
            results = [json.loads(frame.split("data: ", 1)[1]) for frame in response.text.split("\n\n")
                       if "\nevent: result\n" in frame]
            assert len(results) == 1, "The live stream did not return a terminal result."
            result, = results
            assert result["mode"] == "live"
            snapshot = SearchResult.model_validate(result)
            cite(fact.source for candidate in snapshot.candidates for fact in candidate.facts)
            cite(lead.source for lead in snapshot.leads)
            for row in snapshot.coverage:
                assert row.status not in {"fixture", "cached"}
                report(row.provider, row.url, row.count if row.status in {"ok", "empty"} or row.count else None,
                       row.status, row.detail)
            print(f"Candidate cards={len(snapshot.candidates)} | web leads={len(snapshot.leads)}", flush=True)


async def main():
    # Make the default credential-free path reproducible even on a configured workstation.
    for key in ("OPENFEC_API_KEY", "BRAVE_SEARCH_API_KEY", "OPENAI_API_KEY", "PUBLICSCOPE_SEC_CONTACT"):
        os.environ.pop(key, None)
    queries = [SmartSearch(mode="live", confirm_public_research=True, full_name="John Smith", city="Miami", state="FL"),
               SmartSearch(mode="live", confirm_public_research=True, first_name="Alex", city="Boynton Beach", state="FL")]
    if "--workstation" in sys.argv[1:]:
        await workstation(queries)
        return
    client = RegistryClient(quota=Storage(ROOT / ".runtime" / "v8-live-check"))
    try:
        counts = [await search(client, query) for query in queries]
        print("\nSeparate EDGAR issuer connectivity control (Apple Inc., CIK 320193)", flush=True)
        await probe("SEC EDGAR public submissions", "https://data.sec.gov/submissions/CIK0000320193.json",
                    edgar(client, SmartSearch(mode="live", keyword="CIK 320193")))
        print("\nSeparate public-entity and parcel GIS controls", flush=True)
        orange = SmartSearch(mode="live", keyword="Orange Ave", city="Orlando", state="FL")
        checks = [probe("Orange County situs control", ORANGE_PARCEL + "/query",
                        orange_parcels(client, orange, locality(orange)))]
        for term, city in (("City of Tampa", "Tampa"), ("City of DeLand", "DeLand"),
                           ("Myrtle Ave", "Clearwater"), ("City of Fort Myers", "Fort Myers")):
            query = SmartSearch(mode="live", keyword=term, city=city, state="FL")
            place = locality(query)
            title, _, endpoint = DISCOVERY_SOURCES[COUNTY_LAYERS[place.fips].provider]
            checks.append(probe(title + " (" + term + ")", endpoint + "/query", county_parcels(client, query, place)))
        await asyncio.gather(*checks)
        assert any(counts), "Neither named search returned a positive live result."
    finally:
        await client.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
