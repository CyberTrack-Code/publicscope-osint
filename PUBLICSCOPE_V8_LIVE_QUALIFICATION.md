# PublicScope-OSINT v8 live qualification

`python -m tests.v8_live_check` exited 0 on 2026-12-13 UTC. It called the real HTTPS providers through the production transport and printed bounded, parsed hit counts. A number is a count of records or leads returned by that adapter. A dash indicates no validated count. Qualification is partial because several providers did not allow or complete the named queries.

| Connector | John Smith, Miami, FL | Alex, Boynton Beach, FL |
| --- | --- | --- |
| Florida DBPR real estate | 0 | 27 |
| Florida DBPR auctioneers | 0 | 0 |
| Florida DBPR electrical contractors | 0 | 0 |
| County property GIS | — Miami-Dade robots request redirected | — Palm Beach connection failed |
| Florida DOR statewide ArcGIS | — robots HTTP 403 | — same route closed after HTTP 403 |
| SEC EDGAR reporting owners | — robots HTTP 403 | — full name or issuer required |
| OpenFEC Schedule A | — robots disallows `/v1/*` | — robots disallows `/v1/*` |
| CMS NPI v2.1 | — robots URL returned HTML, HTTP 200 | — robots URL returned HTML, HTTP 200 |
| CourtListener v4 | — robots HTTP 403 | — full caption name required |
| GDELT DOC news index | — connection failed before robots could be checked | — same connection failure |
| Brave Search | — provider authorization and key absent | — provider authorization and key absent |
| Sunbiz, county clerks, DuckDuckGo, mainstream social | — operator opened | — operator opened |

The DBPR adapter uses the entered first name and enabled nickname variants for first-name-only searches. The normal keyless workstation API also completed both live runs. John Smith returned 0 candidate cards, with several sources blocked or unavailable. Alex returned 1 provisional candidate card and reported 27 live DBPR license observations in coverage.

### Separate connectivity controls

- Orange County situs, Hillsborough County GIS, and Volusia County GIS each returned 25 records up to the requested bound. These were separate public-entity or street queries. [Orange](https://vgispublic.ocpafl.org/server/rest/services/Nearby_Amenities_MIL1/MapServer/14), [Hillsborough](https://gisdextweb1.hillsboroughcounty.org/arcgis/rest/services/Accela_GIS/MapServer/1), [Volusia](https://maps5.vcgov.org/arcgis/rest/services/MarketAreaMap/MapServer/6)
- Pinellas returned HTTP 200 and a valid schema on a zero-row probe. The subsequent bounded City of Clearwater check timed out. [Pinellas layer](https://egisportal.pinellas.gov/portalagsfed/rest/services/Accela/AccelaMobile/MapServer/2)
- Broward and Lee rejected the robots request with HTTP 403. Their county portals remain available as manual links. [Broward layer](https://services5.arcgis.com/62o2qANhRqripAuB/ArcGIS/rest/services/Broward_County_Parcels/FeatureServer/0), [Lee layer](https://services2.arcgis.com/LvWGAAhHwbCJ2GMP/arcgis/rest/services/Lee_County_Parcels/FeatureServer/0)
- The separate Apple Inc. SEC submissions control hit HTTP 403 on `data.sec.gov/robots.txt`. The default SEC User-Agent was present. CourtListener's published v4 examples use token authentication. [SEC submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [CourtListener v4 search documentation](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search)

### Automated verification

TypeScript, lint, 12 Node tests, 173 Python tests and the production build passed. All 29 Chromium tests passed. The deterministic qualification suite logged 40/40 top-five sparse recall, 20/20 abstentions, zero false merges, 30 fault-storm runs and maximum 500-row deduplication times of 3.04 ms mixed and 46.95 ms all-collision. These numbers measure the automated suite. The live coverage counts above came from the Internet.
