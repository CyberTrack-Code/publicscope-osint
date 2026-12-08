# PublicScope-OSINT v1.1

A local-first Windows 11 public-records workstation. Enter a person's name and any known locality, age bracket or business context. Compare ranked candidates, open the source behind an attribute, and export a cited Markdown or JSON dossier.

**Qualification status.** Sonnet, Neon and DeepSeek each awarded 10.0 / 10 against the declared v1.1 gates. The [council record](DEBATE_LOG.md#publicscope-osint-v11-council-record) includes the verbatim reviews, test results, and observed upstream access limits.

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
| Corporations | [SEC EDGAR](https://www.sec.gov/about/developer-resources) ownership forms by exact issuer name or ticker | EDGAR checks up to three recent Forms 3, 4 or 5 and matches the reporting owner explicitly. [Florida Sunbiz](https://dos.fl.gov/sunbiz/search/guides/corporation-records) is an official direct lookup with offline fixtures. |
| Property | [Florida DOR county-supplied parcel roll](https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0) | Supports Palm Beach, Broward, Miami-Dade, Orange, Hillsborough and Duval county filters. Includes roll owner, situs, mailing address, assessments and available recorded sale months. Historical owners and exact deed transfer dates require the underlying county deed. |
| Licenses | [CMS NPI](https://npiregistry.cms.hhs.gov/api-page) and [Florida DBPR public extracts](https://www2.myfloridalicense.com/instant-public-records/) | DBPR searches the auctioneer extract by default or electrical contractors when the keyword contains electrical or electrician. NPI is a provider identifier and its taxonomy license fields are self-reported. [FAA airmen data](https://www.faa.gov/licenses_certificates/airmen_certification/releasable_airmen_download) and [FCC ULS files](https://www.fcc.gov/wireless/data/public-access-files-database-downloads) are linked for manual access. |
| Campaign finance | [OpenFEC Schedule A](https://api.open.fec.gov/developers/) | Uses the public DEMO_KEY or optional free `OPENFEC_API_KEY` in the request header. The current [robots policy](https://api.open.fec.gov/robots.txt) disallows the data path, so the coverage panel shows the block and links to the official lookup. [Florida Division of Elections](https://dos.elections.myflorida.com/campaign-finance/contributions/?vm=r) is an official direct lookup with offline fixtures. |
| Open indexes | [GitHub public profiles](https://docs.github.com/en/rest/search/search), [ORCID expanded search](https://info.orcid.org/documentation/api-tutorials/api-tutorial-searching-the-orcid-registry/), and [CourtListener RECAP](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search) | ORCID and CourtListener accept optional public-read credentials in `ORCID_ACCESS_TOKEN` and `COURTLISTENER_API_TOKEN`. Robots and upstream access rules still apply. Docket leads require the name in an explicitly civil caption. These sources are labeled open indexes. |

A live search is bounded per source. No matches, direct lookup, automated access blocked, service unavailable, and skipped each have separate coverage badges. Historical or county records can have different publication dates and field meanings. Co-ownership and co-officer links describe a particular filing. A shared address does not establish a residence, household or family relationship.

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
