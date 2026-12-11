# PublicScope-OSINT v3.1

A local-first Windows 11 workstation for Florida and US public records. Combine first name, last name, city, county, ZIP, public handle and company, license or street keywords. Compare ranked Person Cards, inspect the publisher behind every relationship, and export a cited Markdown or JSON dossier.

The release gates and review history are in the [v3 acceptance plan](PUBLICSCOPE_V3_MASTERPLAN.md) and the [debate log](DEBATE_LOG.md).

## Start the workstation

Install Python 3.12 and Node.js 22 or later. From the repository directory, run the launcher in PowerShell.

```powershell
.\launch-publicscope.ps1
```

The first launch installs free dependencies and builds the workstation. Routine launch and offline searches work without internet access. The browser opens at **http://127.0.0.1:4319**. The internal engine listens at **127.0.0.1:4320** and requires a per-launch secret. Press Ctrl+C in the launcher window to stop the services. Use `-Rebuild` after pulling source updates and `-NoBrowser` to suppress the browser launch.

Select **Load sample**, then **Search records** to explore a synthetic case with distinct people who share a name. Search for `@publicscope-example` in fixture mode for a handle-only example. **Live public registries** sends the relevant search terms to enabled providers. Expand **Source coverage** to see search status and scope. Cached searches retain their original source retrieval timestamps.

The fixture sample replays a Florida case through three hops. You can deselect nickname variants. The pinned 2020 Census crosswalk requires a county when a city or ZIP crosses jurisdictions. Enter an explicit state for US queries outside Florida. A ZCTA approximates a ZIP service area. [Census ZCTA documentation](https://www.census.gov/geographies/guidance/geo-areas/zctas.html)

Live searches require confirmation of a preview. The summary strip counts provider hits as responses arrive. Source coverage distinguishes no hits, bounds, manual lookups, configuration and upstream access denials. Review queued URLs under **Outbound requests** or select **Stop discovery** to keep the admitted results.

**Web presence** shows cited account observations and manual profile and search links for Instagram, TikTok, X, LinkedIn, Facebook, YouTube and Reddit. **Connect the Dots** opens the citations behind each graph edge. A shared address is a documented lead. Only a reporting source can establish a family or co-resident connection. A shared handle string cannot establish that two accounts have the same operator.

**Reference photo** accepts a single JPEG, PNG or WebP up to 8 MiB and 12 million pixels. The workstation stores a fresh PNG under `.runtime/photos/` after inspecting EXIF and stripping metadata. Compare it visually with a cited GitHub or Gravatar avatar loaded on request. The original photo and its metadata values never leave the workstation.

SQLite research data lives in `.runtime/publicscope.db`. Dossiers are stored there and written to `.runtime/dossiers/` when exported. Dossiers include match factors, provenance, AI analysis and pivots, coverage, and sanitized photo metadata. Other images and local photo bytes stay out of dossier exports.

PublicScope reapplies retention and policy when reopening a snapshot or exporting it. **Local data → Clear all local data** removes saved searches, the cache, local dossier copies and attached reference photos. Provider cooldowns persist so a purge cannot reset quotas.

## Registry coverage

| Family | Live adapter | Additional coverage and limits |
| --- | --- | --- |
| Corporations | [SEC EDGAR](https://www.sec.gov/about/developer-resources) | Set `PUBLICSCOPE_SEC_CONTACT` to a monitored email. Exact issuer name or ticker returns recent filing metadata. A person plus issuer can return bounded Forms 3, 4 or 5 with explicit reporting owners and officer roles. [Florida Sunbiz](https://dos.fl.gov/sunbiz/search/guides/corporation-records) opens on operator action. |
| Property | [Florida DOR county-supplied roll](https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0), [Orange County Property Appraiser](https://vgispublic.ocpafl.org/server/rest/services/Nearby_Amenities_MIL1/MapServer/14) | Florida DOR queries support the 67 county codes, owner and situs filters, mailing address, and available recent sale and instrument references. The independent Orange County layer supports street and parcel identifiers. For full deed history or actual legal signers, use the underlying county records. |
| Licenses | [CMS NPI](https://npiregistry.cms.hhs.gov/api-page), [Florida DBPR public extracts](https://www2.myfloridalicense.com/real-estate-commission/public-records/) | DBPR filters selected regional real-estate license records and the auctioneer and electrical extracts locally. DBPR mailing fields describe the licensee's reported mailing locality. NPI practice locations and reported taxonomies retain their source roles. |
| Campaign finance | [OpenFEC Schedule A](https://api.open.fec.gov/developers/) | Uses `DEMO_KEY` or optional `OPENFEC_API_KEY` in the request header. Denied robots routes link to official manual lookup. Contributor records remain local and are excluded from pivots and dossiers. [FEC contributor-use restrictions](https://www.fec.gov/updates/sale-or-use-contributor-information/) |
| Open indexes | [GitHub](https://docs.github.com/en/rest/users/users), [Gravatar](https://docs.gravatar.com/sdk/profiles/), [DEV Community](https://developers.forem.com/api/v1), [Wikipedia and Wikidata](https://www.mediawiki.org/wiki/API:Query), [ORCID](https://info.orcid.org/documentation/api-tutorials/api-tutorial-searching-the-orcid-registry/), and [CourtListener RECAP](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search) | Public requests are anonymous and honor robots and service rules. Gravatar and DEV require a handle. ORCID accepts a name or exact ORCID iD. Docket leads require a matching name in a civil caption. |

A live search is bounded per source. No matches, direct lookup, automated access blocked, service unavailable, and skipped each have separate coverage badges. Historical or county records can have different publication dates and field meanings. Co-ownership and co-officer links describe a particular filing. A shared address does not establish a residence, household or family relationship.

## Match estimates

Sparse discovery keeps unknown and conflicting pairs separate. Each pair in a merged card must share a namespaced authoritative person ID or an explicit source-bound subject reference. Shared addresses, co-filing and equal handle strings can provide leads. The 0–100 scores are uncalibrated. A corroborated card describes the linked records. The unified browser search applies these rules to every input combination.

## AI Analyst Mode

- **Offline Analyst** runs by default with zero model network calls. It ranks leads, writes source-backed explanations and offers up to two public pivots.
- **Local Ollama** uses `127.0.0.1:11434` and a locally installed model. Set `PUBLICSCOPE_OLLAMA_MODEL` to its tag. The default tag is `gemma4`.
- **OpenRouter** requires selecting the mode, setting `OPENROUTER_API_KEY`, and configuring `PUBLICSCOPE_OPENROUTER_MODEL` to an explicit `:free` model. The request contains anonymous signal categories and ordinal IDs. Names, queries, citations, record content and photos stay on the workstation. The request sets zero model pricing and denies provider data collection.

Optional modes fall back to the Offline Analyst when the provider is unavailable or its response fails validation. The deterministic score, conflict vetoes, abstention and card membership still govern identity resolution. A live pivot opens the usual preview before sending any query. An offline pivot runs immediately. [Ollama API](https://docs.ollama.com/api/chat), [OpenRouter API](https://openrouter.ai/docs/api_reference/overview)

Public-index links show quoted search terms and open on operator action. The optional Brave adapter requires a free authorized plan, `BRAVE_SEARCH_API_KEY` and a current `PUBLICSCOPE_BRAVE_AUTHORIZATION` record for the proposed purpose and transient display. Standard Brave terms limit use and retention. Authorized index results are transient leads. [Brave API terms](https://api-dashboard.search.brave.com/terms-of-service)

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

The browser tests require both loopback ports to be free. They use a separate ignored runtime directory and synthetic fixtures. See the [v3 acceptance plan](PUBLICSCOPE_V3_MASTERPLAN.md) and [verbatim council record](DEBATE_LOG.md).
