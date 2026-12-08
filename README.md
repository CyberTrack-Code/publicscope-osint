# PublicScope-OSINT v1.0

A local-first Windows 11 public-records workstation. Enter a person's name and any known locality, age bracket or business context. Compare ranked candidates, open the source behind an attribute, and export a cited Markdown or JSON dossier.

**Qualification status.** The offline workstation passed the local verification suite. Live registry coverage is partial, and the six-call council did not grant unanimous sign-off. See [the full council record](DEBATE_LOG.md).

## Start the workstation

Install Python 3.12 and Node.js 22 or later. From the repository directory, run the launcher in PowerShell.

```powershell
.\launch-publicscope.ps1
```

The first launch installs free dependencies and builds the workstation. Routine launch and offline searches work without internet access. The browser opens at **http://127.0.0.1:4319**. The internal engine listens at **127.0.0.1:4320** and requires a per-launch secret. Press Ctrl+C in the launcher window to stop the services. Use `-Rebuild` after pulling source updates and `-NoBrowser` to suppress the browser launch.

Select **Load sample**, then **Search records** to explore a synthetic case with distinct people who share a name. **Live public registries** sends the relevant search terms to enabled providers. Expand **Source coverage** to see search status and scope. Cached searches retain their original source retrieval timestamps.

SQLite research data lives in `.runtime/publicscope.db`. Dossiers are stored there and written to `.runtime/dossiers/` when exported. A dossier includes search mode, candidate match score, source coverage and individually cited facts. Treat dossiers and the database as local research files.

## Registry coverage

| Family | Live adapter | Additional coverage and limits |
| --- | --- | --- |
| Corporations | [Florida Sunbiz officer or agent search](https://dos.fl.gov/sunbiz/search/guides/corporation-records) and [SEC EDGAR](https://www.sec.gov/about/developer-resources) ownership forms by exact issuer name or ticker | Sunbiz checks up to three matching filings. EDGAR checks up to three recent Forms 3, 4 or 5 and matches the reporting owner explicitly. A browser challenge or upstream denial is reported as unavailable. |
| Property | [Florida DOR county-supplied parcel roll](https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0) | Supports Palm Beach, Broward, Miami-Dade, Orange, Hillsborough and Duval county filters. Includes roll owner, situs, mailing address, assessments and available recorded sale months. Historical owners and exact deed transfer dates require the underlying county deed. |
| Licenses | [CMS NPI](https://npiregistry.cms.hhs.gov/api-page) and [Florida DBPR public extracts](https://www2.myfloridalicense.com/instant-public-records/) | DBPR searches the auctioneer extract by default or electrical contractors when the keyword contains electrical or electrician. NPI is a provider identifier and its taxonomy license fields are self-reported. [FAA airmen data](https://www.faa.gov/licenses_certificates/airmen_certification/releasable_airmen_download) and [FCC ULS files](https://www.fcc.gov/wireless/data/public-access-files-database-downloads) are linked for manual access. |
| Campaign finance | [Florida Division of Elections](https://dos.elections.myflorida.com/campaign-finance/contributions/?vm=r) contribution form and [OpenFEC](https://fec-dev-api.app.cloud.gov/developers/) adapter | Florida form availability varies. [OpenFEC's robots policy](https://api.open.fec.gov/robots.txt) disallows its API route. The workstation displays the denial and links to the [FEC public lookup](https://www.fec.gov/data/receipts/individual-contributions/). |
| Open indexes | [GitHub public profiles](https://docs.github.com/en/rest/search/search) | The GitHub adapter reads up to three profile leads, labeled as open-index evidence. [ORCID](https://orcid.org/orcid-search/search) and [CourtListener](https://www.courtlistener.com/) are manual links because automated search is restricted by upstream policy or requires authentication. |

A live search is bounded per source. Zero hits, a provider outage and a skipped source have separate status. The license, campaign and docket categories contain richer synthetic fixtures than the live connections currently return. Historical or county records can have different publication dates and field meanings. Co-ownership and co-officer links describe a particular filing. A shared address does not establish a residence, household or family relationship.

## Match estimates

Name normalization, Jaro–Winkler and common nicknames retrieve and rank plausible records. Middle name, place and age evidence contribute to the score when a source supplies those fields. A cross-record merge requires a shared registry identity or a matching full middle name or birth year alongside geographic and address or co-officer evidence. The 0–100 scores are heuristic match estimates. The project has no population calibration or measured head-to-head comparison against a commercial people-search product. The adversarial synthetic check covers eight records with five true same-person pairs. It links two correctly and links zero of the 23 distinct-person pairs. That test measures only the supplied sample.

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

The browser tests require both loopback ports to be free. They use a separate ignored runtime directory and synthetic fixtures. See [the master plan](PUBLICSCOPE_MASTERPLAN.md) for source and security decisions and [the council record](DEBATE_LOG.md) for independent release qualification.
