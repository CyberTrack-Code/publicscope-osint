"""Run with python -m tests.v8_live_check. Uses real HTTPS and prints counts only."""

import asyncio
import os
import sys
from collections.abc import Awaitable
from datetime import datetime, timezone

from engine.geography import locality
from engine.models import SmartSearch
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
        assert all(item.kind != "synthetic fixture" and item.retrieved_at.utcoffset().total_seconds() == 0
                   and item.url.startswith("https://") and item.response_sha256 for item in cited)
        report(label, endpoint, len(cited), status, detail)
    except UpstreamNotFound as error:
        report(label, endpoint, 0, "not found", str(error))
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
    await asyncio.gather(*jobs)
    for key in ("sunbiz-officer", "clerk-directory", "index"):
        name, _, endpoint = DISCOVERY_SOURCES[key]
        report(name, endpoint, None, "operator opened")
    print("Scope: other counties, developer indexes and the seven social sites receive no automated request for this query.",
          flush=True)


async def main():
    # Make the default credential-free path reproducible even on a configured workstation.
    for key in ("OPENFEC_API_KEY", "BRAVE_SEARCH_API_KEY", "OPENAI_API_KEY", "PUBLICSCOPE_SEC_CONTACT"):
        os.environ.pop(key, None)
    client = RegistryClient(quota=Storage(ROOT / ".runtime" / "v8-live-check"))
    try:
        await search(client, SmartSearch(mode="live", full_name="John Smith", city="Miami", state="FL"))
        await search(client, SmartSearch(mode="live", first_name="Alex", city="Boynton Beach", state="FL"))
        print("\nSeparate EDGAR issuer connectivity control (Apple Inc., CIK 320193)", flush=True)
        await probe("SEC EDGAR public submissions", "https://data.sec.gov/submissions/CIK0000320193.json",
                    edgar(client, SmartSearch(mode="live", keyword="CIK 320193")))
        print("\nSeparate public-entity and parcel GIS controls", flush=True)
        orange = SmartSearch(mode="live", keyword="Orange Ave", city="Orlando", state="FL")
        checks = [probe("Orange County situs control", ORANGE_PARCEL + "/query",
                        orange_parcels(client, orange, locality(orange)))]
        for entity, city in (("City of Tampa", "Tampa"), ("City of DeLand", "DeLand"), ("City of Clearwater", "Clearwater")):
            query = SmartSearch(mode="live", keyword=entity, city=city, state="FL")
            place = locality(query)
            title, _, endpoint = DISCOVERY_SOURCES[COUNTY_LAYERS[place.fips].provider]
            checks.append(probe(title + " (" + entity + ")", endpoint + "/query", county_parcels(client, query, place)))
        await asyncio.gather(*checks)
    finally:
        await client.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main())
