# PublicScope-OSINT v8 live qualification

The production transport ran `python -m tests.v8_live_check` with no operator API keys and OpenFEC evaluation enabled. It exited 0 after printing the counts from 18:22:56 to 18:23:13 UTC on 2026-12-13. The script prints bounded observations or index leads from each adapter. A dash indicates that the adapter produced no validated count. Live qualification is partial. Several providers did not allow or complete the named searches.

| Connector | John Smith, Miami, FL | Alex, Boynton Beach, FL |
| --- | --- | --- |
| Florida DBPR real estate | 0 | 27 |
| Florida DBPR auctioneers | 0 | 0 |
| Florida DBPR electrical contractors | 0 | 0 |
| Miami-Dade County property GIS | — robots HTTP 302 | — outside county scope |
| Palm Beach County property GIS | — outside county scope | 9 bounded |
| Florida DOR statewide ArcGIS | — robots HTTP 403 | — robots HTTP 403 |
| SEC EDGAR reporting owners | — robots HTTP 403 | — direct lookup requires a full name or issuer |
| OpenFEC Schedule A | — robots disallows `/v1/*` | — robots disallows `/v1/*` |
| CMS NPI v2.1 | — robots URL returned HTML, HTTP 200 | — robots URL returned HTML, HTTP 200 |
| CourtListener v4 | — robots HTTP 403 | — direct lookup requires a full caption name |
| GDELT DOC news index | — connection timed out before robots review | — connection timed out before robots review |
| Brave Search | — provider authorization and key absent | — provider authorization and key absent |
| Sunbiz, county clerks, DuckDuckGo, mainstream social | — operator opened | — operator opened |

The DBPR adapter uses the entered first name and enabled nickname variants for first-name-only searches. The separate `--workstation` run exercised the worker's live preview and owner stream with the default settings. It returned 0 candidate cards for John Smith and 10 for Alex. Alex's coverage included 27 DBPR observations and 9 Palm Beach observations. Both runs delivered 0 web leads to the workstation. OpenFEC was disabled in the default workstation run. First-name-only searches can attempt full-name follow-ups after an eligible registry record is admitted. The observed follow-ups to EDGAR and CourtListener were blocked.

### Separate connectivity controls

- Orange, Hillsborough, Lee and Volusia each returned 25 bounded observations on separate public-entity or street queries. [Orange](https://vgispublic.ocpafl.org/server/rest/services/Nearby_Amenities_MIL1/MapServer/14), [Hillsborough](https://gisdextweb1.hillsboroughcounty.org/arcgis/rest/services/Accela_GIS/MapServer/1), [Lee](https://gismapserver.leegov.com/gisserver910/rest/services/Layers/ParcelAddress/MapServer/0), [Volusia](https://maps5.vcgov.org/arcgis/rest/services/MarketAreaMap/MapServer/6)
- The Pinellas public parcel layer returned 27 bounded observations for Myrtle Ave in Clearwater. A parcel with multiple listed owners can yield more than one observation. [Pinellas public parcel layer](https://maps.pinellas.gov/gis/rest/services/PublicWebGIS/Parcels/MapServer/1)
- The Broward ArcGIS host returned HTTP 403 for `robots.txt`. The county appraiser offers a manual lookup. [Broward ArcGIS layer](https://services5.arcgis.com/62o2qANhRqripAuB/ArcGIS/rest/services/Broward_County_Parcels/FeatureServer/0), [Broward Property Appraiser](https://bcpa.net/)
- The Apple Inc. SEC submissions control was blocked after an HTTP 403 on `data.sec.gov/robots.txt`. The transport uses the default SEC User-Agent on both EDGAR origins. CourtListener's v4 examples use token authentication. [SEC submissions API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces), [CourtListener v4 search documentation](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search)

### Automated verification

TypeScript, lint, 12 Node tests, 174 Python tests, the production build and 29 Chromium tests passed. The automated suite verifies transport, policy, rendering, accessibility and replay behavior. The live counts above came from the separate real-internet commands.
