# PublicScope-OSINT v8.0

A local-first Windows 11 research workstation for Florida and US public records. Enter a question, locality, name, public handle, company or license term in **Ask or Search Anything**. Review the interpreted query, inspect cited evidence on the Evidence Board, and export a chronological dossier.

The [v7 masterplan](PUBLICSCOPE_V7_MASTERPLAN.md) defines the release gates. The [debate log](DEBATE_LOG.md) preserves the architecture review.

**Live public registries + open web** is the default. A preview lists the publishers and fields that may be sent. Search starts after adult-subject and lawful-purpose confirmation. **Official Florida public records** offers a 67-county selector for the Property Appraiser and Clerk directories and links to Sunbiz, DBPR and FDACS. GitHub, ORCID and DEV Community are optional publisher choices after entering an eligible handle, ORCID iD or provider name.

**Connect the Dots** and the **Evidence Board** offer seven operator-opened social search nodes. **Pin Verified Public Social URL** previews the canonical profile URL for a signed-out check and stores the operator's attestation, URL, time and policy locally. Dossiers include active observations. Revoke a pin to remove it from the case and invalidate affected managed dossier files. Pins expire after seven days. Their evidence describes an operator observation and carries no identity weight.

## Start the workstation

Install Python 3.12 and Node.js 22 or later. From the repository directory, run the launcher in PowerShell.

```powershell
.\launch-publicscope.ps1
```

The first launch installs free dependencies and builds the workstation. Routine launch and offline searches work without internet access. The browser opens at **http://127.0.0.1:4319**. The internal engine listens at **127.0.0.1:4320** and requires a per-launch secret. Press Ctrl+C in the launcher window to stop the services. Use `-Rebuild` after pulling source updates and `-NoBrowser` to suppress the browser launch.

Try `Alex in Boynton` in the command bar. The plan resolves Boynton Beach, Palm Beach County, FL (FIPS 12099) and displays postal search hints. Expand **Source coverage** to see search status and scope. Select **Offline fixtures** before a command-bar replay or **Load sample** for the structured replay. Cached searches retain their original source retrieval timestamps.

The fixture sample replays a Florida case through three registry hops. A search for first name `Cora`, last name `Meridian`, city `Lakeland` and ZIP `33801` exercises the v4 timeline, address overlap and middle-name veto. You can deselect nickname variants. The pinned Census crosswalk covers all 67 Florida counties and accepts county names, full FIPS codes and three-digit county codes. It requires a county when a city or ZIP crosses jurisdictions. Miami-area neighborhood aliases disclose the parent municipal search area. Enter an explicit state for US searches outside Florida. [Census ZCTA documentation](https://www.census.gov/geographies/guidance/geo-areas/zctas.html), [Miami neighborhood GIS](https://gis.miami.gov/gis/rest/services/PublicWorks/RPW_Neighborhood/MapServer/legend)

Live searches require confirmation of a preview. The command-bar workflow sweeps independent public sources concurrently and selects up to two cited follow-ups in each of Hops 2 and 3 when eligible leads are available. Provider and hop time limits let other sources continue after a slow endpoint. The summary strip counts provider hits as responses arrive. Review queued URLs under **Outbound requests** or select **Stop discovery** to keep the admitted results.

`Vance Boca` offers Boca Raton and Boca Grande and waits for a locality selection before a live sweep. **Watch active search** opens read-only telemetry from another tab. The initiating tab can reconnect using its in-memory run credential and remains the only tab that can stop the run. A two-second grace period covers lost owner connections.

The **AI Executive Intelligence Briefing** opens every observation in the provenance drawer. Follow-up questions retain their supporting record, and clicking one uses the same preview and search controls. The workstation builds factual statements from admitted records and preserves publisher roles, date precision and uncertainty.

**Web presence** shows cited account observations and manual profile and search links for Instagram, TikTok, X, LinkedIn, Facebook, YouTube and Reddit. **Connect the Dots** opens the citations behind each graph edge. A shared address is a documented lead. Only a reporting source can establish a family or co-resident connection. A shared handle string cannot establish that two accounts have the same operator.

**Evidence Board** pins records by publisher and labels each thread by evidence type. Select a pin, a string or its text control to open the provenance drawer. **Deductive case narrative** follows Observe, Hypothesize, Cross-Examine and Reconstruct. These local passes run after record admission and compare up to 48 record pairs per card. A case can show up to 12 threads and 24 dated events. The timeline keeps published year, month and day precision. **Investigative next moves** offers up to three cited actions. Live search pivots retain the confirmation step. The reference-photo pin opens the local attachment receipt.

**Reference photo** accepts a single JPEG, PNG or WebP up to 8 MiB and 16 million pixels. The workstation stores a fresh PNG under `.runtime/photos/` after inspecting EXIF and stripping metadata. The **Saved evidence and photo drafts** panel can sanitize and open an image before a candidate exists. Compare visually with a cited GitHub or Gravatar avatar loaded on request.

SQLite research data lives in `.runtime/publicscope.db`. Dossiers are stored there and written to `.runtime/dossiers/` when exported. Dossiers include match factors, provenance, AI analysis and pivots, coverage, and sanitized photo metadata. Other images and local photo bytes stay out of dossier exports.

**Search saved evidence** runs literal searches against a local SQLite FTS5 index. Use a Python runtime bundled with SQLite 3.42 or later and FTS5 enabled. The index follows evidence retention and serves discovery without adding identity authority.

PublicScope reapplies retention and policy when reopening a snapshot or exporting it. **Local data → Clear all local data** removes saved searches, the cache, local dossier copies and attached reference photos. Provider cooldowns persist so a purge cannot reset quotas.

## Registry coverage

| Family | Live adapter | Additional coverage and limits |
| --- | --- | --- |
| Corporations | [SEC EDGAR](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | Sends a versioned SEC User-Agent by default. Override its contact with a monitored email via `PUBLICSCOPE_SEC_CONTACT`. Search by exact ticker, issuer name, or `CIK 320193` syntax for recent filings. Names and issuer scopes support bounded ownership filings when the publisher permits access. [Florida Sunbiz](https://dos.fl.gov/sunbiz/search/guides/corporation-records) opens on operator action. |
| Property | [Florida DOR county-supplied roll](https://services9.arcgis.com/Gh9awoU677aKree0/ArcGIS/rest/services/Florida_Statewide_Cadastral/FeatureServer/0), [Palm Beach](https://gis.pbcgov.org/hosting/rest/services/Parcels/PARCELS_DETAILS/MapServer/14), [Orange](https://vgispublic.ocpafl.org/server/rest/services/Nearby_Amenities_MIL1/MapServer/14), [Miami-Dade](https://gisweb.miamidade.gov/arcgis/rest/services/MD_LandInformation/MapServer/24), [Polk](https://gis.polkfl.gov/hosting/rest/services/Accela/APO_Layer_Map/MapServer/7), [Pinellas](https://maps.pinellas.gov/gis/rest/services/PublicWebGIS/Parcels/MapServer/1), [Hillsborough](https://gisdextweb1.hillsboroughcounty.org/arcgis/rest/services/Accela_GIS/MapServer/1), [Lee](https://gismapserver.leegov.com/gisserver910/rest/services/Layers/ParcelAddress/MapServer/0), [Volusia](https://maps5.vcgov.org/arcgis/rest/services/MarketAreaMap/MapServer/6) | DOR covers 67 county codes. County roll ownership, parcel situs and mailing locality retain distinct roles. Orange supports situs and parcel criteria. [Broward](https://bcpa.net/) provides an operator-opened lookup. |
| Licenses | [CMS NPI](https://npiregistry.cms.hhs.gov/api-page), [Florida DBPR public extracts](https://www2.myfloridalicense.com/real-estate-commission/public-records/) | DBPR filters selected regional real-estate license records and the auctioneer and electrical extracts by name, supported license number or keyword. NPI accepts supported sparse name and practice locality filters. [FAA Airmen](https://aircraft.faa.gov/airmeninquiry/), [FAA Aircraft](https://registry.faa.gov/aircraftinquiry/Search/NNumberInquiry), and [FCC ULS](https://www.fcc.gov/wireless/universal-licensing-system) are operator-opened live lookups with separate offline replay coverage. |
| Campaign finance | [OpenFEC Schedule A](https://api.open.fec.gov/developers/) | Set `PUBLICSCOPE_FEC_EVALUATION=1` only for eligible noncommercial, non-solicitation research. Uses `DEMO_KEY` or optional `OPENFEC_API_KEY`. Contributor records stay local and outside the index, model inputs, pivots and dossiers. [FEC contributor-use restrictions](https://www.fec.gov/updates/sale-or-use-contributor-information/) |
| Open indexes | [GDELT DOC](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/), [Brave Search API](https://api-dashboard.search.brave.com/documentation/resources/terms-of-service) | GDELT is keyless and returns news headlines and links. Brave needs a free plan, `BRAVE_SEARCH_API_KEY` and `PUBLICSCOPE_BRAVE_AUTHORIZATION` with provider-approved purpose, scope, expiry and display rights. Its agreement must authorize `"fields": "title-url-snippet"` to display text. |
| Dockets | [CourtListener RECAP](https://www.courtlistener.com/recap/) | Its [v4 search API](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search) documents token authentication. Use the public website link for operator lookup when the API is blocked. |

A live search is bounded per source. No matches, direct lookup, automated access blocked, service unavailable, and skipped each have separate coverage badges. Historical or county records can have different publication dates and field meanings. Co-ownership and co-officer links describe a particular filing. A shared address does not establish a residence, household or family relationship.

## Match estimates

Each pair in a merged card must share a namespaced authoritative person ID or an explicit source-bound subject reference. Conflicting known identity fields veto an otherwise authorized pair. When a connected block lacks a qualifying cross-pair, the resolver keeps the whole block disjoint. The 0–100 match scores are heuristic and shared addresses, co-filing and equal handles remain comparison leads.

## AI Analyst Mode

- **Automatic** can use a configured `OPENAI_API_KEY` once you select that mode. The default provider model is `gpt-6.1-terra`. Use `PUBLICSCOPE_OPENAI_MODEL` to pin a compatible Chat Completions model with Structured Outputs. A verified response changes the status to **OpenAI GPT-6.1 Terra Connected**. Configured OpenAI requests are billable. With the key unset, Automatic uses the built-in strategist. [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- **Built-In AI Strategist** is the default. It uses deterministic planning, ranking, follow-ups and synthesis with zero model network calls.
- **Local Ollama** runs only when explicitly selected. It uses `127.0.0.1:11434` and an already running Ollama with the local tag in `PUBLICSCOPE_OLLAMA_MODEL`, which defaults to `gemma4`. [Ollama API](https://docs.ollama.com/api/chat)
- **OpenRouter** runs only when explicitly selected with `OPENROUTER_API_KEY` and a `:free` model in `PUBLICSCOPE_OPENROUTER_MODEL`. The request sets zero model pricing and denies provider data collection. [OpenRouter API](https://openrouter.ai/docs/api_reference/overview)

Model requests contain predefined signal categories and run-local option numbers. The local worker keeps names, queries, primary record identifiers, source URLs, registry content and photos. The planner resolves names and geography locally. Model responses prioritize offered search angles, follow-ups and briefing observations. The deterministic resolver governs scores, conflict vetoes, abstention and card membership. Unavailable providers and invalid responses fall back to the built-in strategist.

Index leads cite the exact retrieval URL and UTC time. The initiating tab can review them in the briefing, candidate cards and **Connect the Dots**. The local resolver and exports use admitted record fields. DuckDuckGo shortcuts and the seven mainstream social platforms open in the browser on operator action.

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

Run the separate real-internet check to print current adapter counts for the two release queries and independent GIS controls.

```powershell
.venv\Scripts\python.exe -m tests.v8_live_check
.venv\Scripts\python.exe -m tests.v8_live_check --workstation
```

The script prints counts and provider status. A dash indicates that the adapter produced no validated count. `--workstation` goes through the worker's normal preview and owner stream and saves the two searches in the local workstation database. The optional OpenFEC evaluation setting still enforces the publisher's robots policy. See [the v8 live qualification receipt](PUBLICSCOPE_V8_LIVE_QUALIFICATION.md).
