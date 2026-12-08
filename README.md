# PublicScope-OSINT v2.0

A local-first Windows 11 public-records workstation. Search by first name and Florida city, full name, an exact public handle, or name and handle together. Compare Person Cards, inspect cited records and relationships, and export a local Markdown or JSON dossier.

The V2 implementation and council receipts are recorded in the [debate log](DEBATE_LOG.md).

## Start the workstation

Install Python 3.12 and Node.js 22 or later. From the repository directory, run the launcher in PowerShell.

```powershell
.\launch-publicscope.ps1
```

The first launch installs free dependencies and builds the workstation. Routine launch and offline searches work without internet access. The browser opens at **http://127.0.0.1:4319**. The internal engine listens at **127.0.0.1:4320** and requires a per-launch secret. Press Ctrl+C in the launcher window to stop the services. Use `-Rebuild` after pulling source updates and `-NoBrowser` to suppress the browser launch.

Select **Load sample**, then **Search records** to explore a synthetic case with distinct people who share a name. Search for `@publicscope-example` in fixture mode for a handle-only example. **Live public registries** sends the relevant search terms to enabled providers. Expand **Source coverage** to see search status and scope. Cached searches retain their original source retrieval timestamps.

Select **First Name + City** and load the sample to replay a Florida case through all three hops. You can deselect nickname variants. The pinned 2020 Census place and ZCTA crosswalk requires a county when the locality is ambiguous. A ZCTA is an area approximation. A bounded lookup can miss records that lie beyond the provider, page or scope limits. [Census ZCTA documentation](https://www.census.gov/geographies/guidance/geo-areas/zctas.html)

Sparse live mode requires `PUBLICSCOPE_SPARSE_LIVE=1` in the launch environment and confirmation of a preview in the workstation. Set `PUBLICSCOPE_SEC_CONTACT` to a monitored email to enable sparse EDGAR requests. `PUBLICSCOPE_FEC_EVALUATION=1` enables evaluation-only Schedule A requests with a specified ZIP. FEC contributor observations stay local and supply no outbound pivots or dossier facts. Search-index automation stays disabled under the default configuration. Index shortcuts show the exact terms before opening DuckDuckGo.

**Web presence** shows cited account observations and manual profile and search links for Instagram, TikTok, X, LinkedIn, Facebook, YouTube and Reddit. **Connect the Dots** opens the citations behind each graph edge. A shared address is a documented lead. Only a reporting source can establish a family or co-resident connection. A shared handle string cannot establish that two accounts have the same operator.

**Reference photo** accepts a single JPEG, PNG or WebP up to 8 MiB and 12 million pixels. The workstation stores a fresh PNG under `.runtime/photos/` after inspecting EXIF and stripping metadata. Compare it visually with a cited GitHub or Gravatar avatar loaded on request. The original photo and its metadata values never leave the workstation.

SQLite research data lives in `.runtime/publicscope.db`. Dossiers are stored there and written to `.runtime/dossiers/` when exported. Dossiers include candidate match scores, coverage, handle and relationship citations, and sanitized photo metadata without image bytes.

V2 reapplies retention and policy when reopening a snapshot or exporting it. **Local data → Clear all local data** removes saved searches, the cache, local dossier copies and attached reference photos. Provider cooldowns persist so a purge cannot reset quotas.

## Registry coverage

| Family | Live adapter | Additional coverage and limits |
| --- | --- | --- |
| Corporations | [SEC EDGAR](https://www.sec.gov/about/developer-resources) ownership forms by exact issuer name or ticker | EDGAR checks up to three recent Forms 3, 4 or 5 and matches the reporting owner explicitly. [Florida Sunbiz](https://dos.fl.gov/sunbiz/search/guides/corporation-records) is an official direct lookup with offline fixtures. |
| Property | [Florida DOR county-supplied parcel roll](https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0) | Supports Palm Beach, Broward, Miami-Dade, Orange, Hillsborough and Duval county filters. Includes roll owner, situs, mailing address, assessments and available recorded sale months. Historical owners and exact deed transfer dates require the underlying county deed. |
| Licenses | [CMS NPI](https://npiregistry.cms.hhs.gov/api-page) and [Florida DBPR public extracts](https://www2.myfloridalicense.com/instant-public-records/) | DBPR searches the auctioneer extract by default or electrical contractors when the keyword contains electrical or electrician. NPI is a provider identifier and its taxonomy license fields are self-reported. [FAA airmen data](https://www.faa.gov/licenses_certificates/airmen_certification/releasable_airmen_download) and [FCC ULS files](https://www.fcc.gov/wireless/data/public-access-files-database-downloads) are linked for manual access. |
| Campaign finance | [OpenFEC Schedule A](https://api.open.fec.gov/developers/) | Uses the public DEMO_KEY or optional free `OPENFEC_API_KEY` in the request header. The current [robots policy](https://api.open.fec.gov/robots.txt) disallows the data path, so the coverage panel shows the block and links to the official lookup. [Florida Division of Elections](https://dos.elections.myflorida.com/campaign-finance/contributions/?vm=r) is an official direct lookup with offline fixtures. |
| Open indexes | [GitHub](https://docs.github.com/en/rest/users/users), [Gravatar](https://docs.gravatar.com/sdk/profiles/), [DEV Community](https://developers.forem.com/api/v1), [Wikipedia and Wikidata](https://www.mediawiki.org/wiki/API:Query), [ORCID](https://info.orcid.org/documentation/api-tutorials/api-tutorial-searching-the-orcid-registry/), and [CourtListener RECAP](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search) | Public requests are anonymous and honor robots and service rules. Gravatar and DEV require a handle. ORCID accepts a name or exact ORCID iD. Docket leads require a matching name in a civil caption. |

A live search is bounded per source. No matches, direct lookup, automated access blocked, service unavailable, and skipped each have separate coverage badges. Historical or county records can have different publication dates and field meanings. Co-ownership and co-officer links describe a particular filing. A shared address does not establish a residence, household or family relationship.

## Match estimates

Sparse discovery keeps unknown and conflicting pairs separate. Each pair in a merged card must share a namespaced authoritative person ID or an explicit source-bound subject reference. Shared addresses, co-filing and equal handle strings can provide leads. The 0–100 scores are uncalibrated. A corroborated card describes the linked records. The original name and handle modes retain their existing scoring behavior.

## Verification

```powershell
npm ci
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
$env:NEXT_TELEMETRY_DISABLED = '1'
npx tsc --noEmit
npm run lint
npm test
.venv\Scripts\python.exe -m pytest -q
npm run build
npx playwright install chromium
npm run test:e2e
```

The browser tests require both loopback ports to be free. They use a separate ignored runtime directory and synthetic fixtures. See the [V2 masterplan](PUBLICSCOPE_V2_MASTERPLAN.md) and [verbatim council record](DEBATE_LOG.md).
