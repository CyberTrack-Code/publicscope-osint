"""Run explicitly with python -m tests.v6_live_smoke. Print route outcomes only."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from engine.storage import ROOT, Storage
from engine.transport import RegistryClient, UpstreamBlocked, UpstreamError, UpstreamNotFound, UpstreamRateLimited


PROBES = (
    ("GitHub organizational profile", "https://api.github.com/users/github", {}, lambda data: data["type"] == "Organization"),
    ("CMS NPI bounded zero-hit", "https://npiregistry.cms.hhs.gov/api/",
     {"version": "2.1", "enumeration_type": "NPI-1", "last_name": "PublicScopeSyntheticQualification", "limit": 1},
     lambda data: data["result_count"] == 0),
    ("Florida DOR 67-county parcel service", "https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0/query",
     {"where": "1=0", "returnCountOnly": "true", "f": "json"}, lambda data: data["count"] == 0),
)


async def main(directory: Path):
    client = RegistryClient(quota=Storage(directory))
    try:
        for label, url, params, expected in PROBES:
            try:
                page = await client.get(url, params=params)
                status = f"HTTP {page.status}, {'validated' if expected(page.json()) else 'unexpected response'}"
                when = page.retrieved_at
            except (UpstreamError, KeyError, TypeError) as error:
                when = datetime.now(timezone.utc)
                category = {UpstreamBlocked: "blocked", UpstreamRateLimited: "rate-limited",
                            UpstreamNotFound: "not found"}.get(type(error), "unavailable")
                status = f"{category}, {error}" if isinstance(error, UpstreamError) else "unexpected response"
            print(f"V6-G2 live {label} | {url} | {when.isoformat()} | {status}")
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main(ROOT / ".runtime" / f"v6-probes-{uuid4().hex[:12]}"))
