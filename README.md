# PublicScope-OSINT v4.0

A local-first Windows 11 deductive workstation for Florida and US public records. Combine first name, last name, city, county, ZIP, public handle and company, license or street keywords. Compare ranked Person Cards, use the Evidence Board to inspect deductive threads, and export a cited chronological dossier.

The previous qualification history is in the [v3 acceptance plan](PUBLICSCOPE_V3_MASTERPLAN.md) and the [debate log](DEBATE_LOG.md).

## Start the workstation

Install Python 3.12 and Node.js 22 or later. From the repository directory, run the launcher in PowerShell.

```powershell
.\launch-publicscope.ps1
```

The first launch installs free dependencies and builds the workstation. Routine launch and offline searches work without internet access. The browser opens at **http://127.0.0.1:4319**. The internal engine listens at **127.0.0.1:4320** and requires a per-launch secret. Press Ctrl+C in the launcher window to stop the services. Use `-Rebuild` after pulling source updates and `-NoBrowser` to suppress the browser launch.

Select **Load sample**, then **Search records** to explore a synthetic case with distinct people who share a name. Search for `@publicscope-example` in fixture mode for a handle-only example. **Live public registries** sends the relevant search terms to enabled providers. Expand **Source coverage** to see search status and scope. Cached searches retain their original source retrieval timestamps.

The fixture sample replays a Florida case through three registry hops. A search for first name `Cora`, last name `Meridian`, city `Lakeland` and ZIP `33801` exercises the v4 timeline, address overlap and middle-name veto. You can deselect nickname variants. The pinned Census crosswalk covers all 67 Florida counties and accepts county names, full FIPS codes and three-digit county codes. It requires a county when a city or ZIP crosses jurisdictions. Miami-area neighborhood aliases disclose the parent municipal search area. Enter an explicit state for US searches outside Florida. [Census ZCTA documentation](https://www.census.gov/geographies/guidance/geo-areas/zctas.html), [Miami neighborhood GIS](https://gis.miami.gov/gis/rest/services/PublicWorks/RPW_Neighborhood/MapServer/legend)

Live searches require confirmation of a preview. The summary strip counts provider hits as responses arrive. Source coverage distinguishes no hits, bounds, manual lookups, configuration and upstream access denials. Review queued URLs under **Outbound requests** or select **Stop discovery** to keep the admitted results.

**Web presence** shows cited account observations and manual profile and search links for Instagram, TikTok, X, LinkedIn, Facebook, YouTube and Reddit. **Connect the Dots** opens the citations behind each graph edge. A shared address is a documented lead. Only a reporting source can establish a family or co-resident connection. A shared handle string cannot establish that two accounts have the same operator.

**Evidence Board** pins records by publisher and labels each thread by evidence type. Select a pin, a string or its text control to open the provenance drawer. **Deductive case narrative** follows Observe, Hypothesize, Cross-Examine and Reconstruct. These local passes run after record admission and compare up to 48 record pairs per card. A case can show up to 12 threads and 24 dated events. The timeline keeps published year, month and day precision. **Investigative next moves** offers up to three cited actions. Live search pivots retain the confirmation step. The reference-photo pin opens the local attachment receipt.

**Reference photo** accepts a single JPEG, PNG or WebP up to 8 MiB and 12 million pixels. The workstation stores a fresh PNG under `.runtime/photos/` after inspecting EXIF and stripping metadata. Compare it visually with a cited GitHub or Gravatar avatar loaded on request. The original photo and its metadata values never leave the workstation.

SQLite research data lives in `.runtime/publicscope.db`. Dossiers are stored there and written to `.runtime/dossiers/` when exported. Dossiers include match factors, provenance, AI analysis and pivots, coverage, and sanitized photo metadata. Other images and local photo bytes stay out of dossier exports.

PublicScope reapplies retention and policy when reopening a snapshot or exporting it. **Local data → Clear all local data** removes saved searches, the cache, local dossier copies and attached reference photos. Provider cooldowns persist so a purge cannot reset quotas.

## Registry coverage

| Family | Live adapter | Additional coverage and limits |
| --- | --- | --- |
| Corporations | [SEC EDGAR](https://www.sec.gov/about/developer-resources) | Set `PUBLICSCOPE_SEC_CONTACT` to a monitored email. Exact issuer name or ticker returns recent filing metadata. A person plus issuer can return bounded Forms 3, 4 or 5 with explicit reporting owners and officer roles. [Florida Sunbiz](https://dos.fl.gov/sunbiz/search/guides/corporation-records) opens on operator action. |
| Property | [Florida DOR county-supplied roll](https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0), [Orange](https://vgispublic.ocpafl.org/server/rest/services/Nearby_Amenities_MIL1/MapServer/14), [Miami-Dade](https://gisweb.miamidade.gov/arcgis/rest/services/MD_LandInformation/MapServer/24), [Polk](https://gis.polkfl.gov/hosting/rest/services/Accela/APO_Layer_Map/MapServer/7), [Pinellas](https://egisportal.pinellas.gov/portalagsfed/rest/services/Accela/AccelaMobile/MapServer/2) | DOR covers 67 county codes. The supplemental county layers retain each publisher's fields and report policy blocks. The named Florida county portals are available for direct lookup. The underlying county instrument supplies deed history and signers. |
| Licenses | [CMS NPI](https://npiregistry.cms.hhs.gov/api-page), [Florida DBPR public extracts](https://www2.myfloridalicense.com/real-estate-commission/public-records/) | DBPR filters selected regional real-estate license records and the auctioneer and electrical extracts by name, supported license number or keyword. NPI accepts supported sparse name and practice locality filters. [FAA Airmen](https://aircraft.faa.gov/airmeninquiry/), [FAA Aircraft](https://registry.faa.gov/aircraftinquiry/Search/NNumberInquiry), and [FCC ULS](https://www.fcc.gov/wireless/universal-licensing-system) are operator-opened live lookups with separate offline replay coverage. |
| Campaign finance | [OpenFEC Schedule A](https://api.open.fec.gov/developers/) | Uses `DEMO_KEY` or optional `OPENFEC_API_KEY` in the request header. Denied robots routes link to official manual lookup. Contributor records remain local and are excluded from pivots and dossiers. [FEC contributor-use restrictions](https://www.fec.gov/updates/sale-or-use-contributor-information/) |
| Open indexes | [GitHub](https://docs.github.com/en/rest/users/users), [Gravatar](https://docs.gravatar.com/sdk/profiles/), [DEV Community](https://developers.forem.com/api/v1), [Wikipedia and Wikidata](https://www.mediawiki.org/wiki/API:Query), [ORCID](https://info.orcid.org/documentation/api-tutorials/api-tutorial-searching-the-orcid-registry/), and [CourtListener RECAP](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search) | Public requests are anonymous and honor robots and service rules. Gravatar and DEV require a handle. ORCID accepts a name or exact ORCID iD. Docket leads require a matching name in a civil caption. |

A live search is bounded per source. No matches, direct lookup, automated access blocked, service unavailable, and skipped each have separate coverage badges. Historical or county records can have different publication dates and field meanings. Co-ownership and co-officer links describe a particular filing. A shared address does not establish a residence, household or family relationship.

## Match estimates

Sparse discovery keeps unknown and conflicting pairs separate. Each pair in a merged card must share a namespaced authoritative person ID or an explicit source-bound subject reference. Shared addresses, co-filing and equal handle strings can provide leads. The 0–100 scores are uncalibrated. A corroborated card describes the linked records. The unified browser search applies these rules to every input combination.

## AI Analyst Mode

- **Offline Analyst** runs by default with zero model network calls. It ranks leads and selects cited evidence for the deductive case and follow-up actions.
- **Local Ollama** uses `127.0.0.1:11434` and a locally installed model. Set `PUBLICSCOPE_OLLAMA_MODEL` to its tag. The default tag is `gemma4`.
- **OpenRouter** requires selecting the mode, setting `OPENROUTER_API_KEY`, and configuring `PUBLICSCOPE_OPENROUTER_MODEL` to an explicit `:free` model. The request contains anonymous signal categories and ordinal IDs. Names, queries, citations, record content and photos stay on the workstation. The request sets zero model pricing and denies provider data collection.

Optional modes fall back to the Offline Analyst when the provider is unavailable or its response fails validation. Model responses select among existing evidence. The local synthesizer writes the four-stage narrative. The deterministic score, conflict vetoes, abstention and card membership govern identity resolution. A live pivot opens the preview before sending a query. An offline pivot runs immediately. [Ollama API](https://docs.ollama.com/api/chat), [OpenRouter API](https://openrouter.ai/docs/api_reference/overview)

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
