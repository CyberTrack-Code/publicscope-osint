# PublicScope-OSINT v13.7

The launcher starts automatic source sync in the background. It checks reviewed DBPR division extracts, FAA releasable Florida records and the FCC amateur license archive. The engine checks publisher access and release dates, verifies the downloaded bytes with SHA-256, and activates each validated release atomically in the local SQLite FTS index. A failed refresh leaves an eligible prior release available until its expiry. **Local official snapshots → Data Manager → Automatic source sync** shows each source’s current state.

**Source coverage** evaluates 17 source groups and counts a group as active when it has a completed live or local lookup or an official direct lookup. Expand a group for its individual publisher receipts. Standard discovery searches the current DBPR extracts together in SQLite FTS5, including all 14 real-estate files and the approved trade files. GitHub and ORCID accept eligible name queries. DEV Community and Gravatar require exact handles. CMS uses its official NPI API and approved NPPES snapshots. Publisher denials, outages and offline replay retain their own statuses. [Florida DBPR](https://www2.myfloridalicense.com/real-estate-commission/public-records/), [Sunbiz](https://dos.fl.gov/sunbiz/other-services/data-downloads/quarterly-data/), [Florida Health](https://flhealthsource.gov/data-portal/), [The Florida Bar](https://www.floridabar.org/about/faq/rec-request/), [Florida DOR](https://floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx), [Florida FDACS](https://www.fdacs.gov/divisions-offices/licensing/statistical-reports)

**Open All Official Portals in Chrome** opens the current search's applicable publisher lookups in one private Chrome window. Sunbiz, the Florida Bar, CMS NPI and authorized FEC lookups carry supported search parameters. Florida Health MQA, FDACS, FAA and county sites with interactive forms open directly at the publisher's search page. You can also open each link separately under **Coverage & Direct Lookup**. FAA snapshots sync in the background. The airmen sync checks the previous publisher release when the expected monthly ZIP has yet to appear. A denied or throttled archive uses its official portal. [FAA Airmen](https://www.faa.gov/licenses_certificates/airmen_certification/releasable_airmen_download), [FAA Aircraft](https://www.faa.gov/licenses_certificates/aircraft_certification/aircraft_registry/releasable_aircraft_download)

For additional publisher releases, use **Local official snapshots** or `.venv/Scripts/python.exe -m engine.snapshots import MANIFEST ARTIFACT`. For approved DBPR CSVs, `download-dbpr MANIFEST` checks robots, byte count and SHA-256 before activation. Additional mapped sources require dated authorization, the exact published headers and an expected admitted count. Florida Bar membership files require publisher approval. NPPES records document enumeration.

Enter a phone in the main command field to search active registry snapshots. Imports require an explicitly published business or practice phone column and field approval. Sending a matching number to Tavily requires separate written phone scope and exact-query consent.

**Florida nonprofit filings** requires current ProPublica organization API approval in `.runtime/nonprofit-approval.json`. Import approved IRS electronic Form 990 filings separately for Part VII roles. In **Connect provider**, choose **Test & Activate Terra** to run a billable synthetic preflight. Leave the key field blank to use the configured Windows Credential Manager or environment key. [V13.3 verification](PUBLICSCOPE_V133_VERIFICATION.md)

The keyless workstation uses the pinned 2020 Census Florida crosswalk. The v12.2 baseline qualified four reviewed DBPR extracts. The baseline receipts and source boundaries are in the [verification record](PUBLICSCOPE_V12_VERIFICATION.md).

Open **Social Matrix** to preview public search links. Use **Quick-Pin Public Social URL** after confirming a profile while signed out. The **Bio-Link Pivot Drawer** accepts links you observed on an approved hub and never fetches the hub. The **Saved case bookmarks and recent searches** panel can load a query for review or clear its local history. Use a one-use transfer code to hand an active search to another tab. [V12 design and qualification criteria](PUBLICSCOPE_V12_MASTERPLAN.md)

Automatic uses the built-in strategist until Terra passes preflight and the operator consents to a paid call for that search. The Terra connection uses the published standard `gpt-6.1-terra` rates. Optional local rate overrides require a matching tokenizer pin. The Windows launcher passes `OPENAI_API_KEY` and `TAVILY_API_KEY` from the process or Windows User environment to the Python worker only. [GPT-6.1 Terra standard rates](https://developers.openai.com/api/docs/models/gpt-6.1-terra)

## Official snapshots, capture and provider setup

Open **Local official snapshots** and choose **Data Manager** to import or refresh a reviewed local publisher artifact. The import requires a JSON manifest and the exact CSV, fixed-width text file or ZIP it describes. The app verifies the checksum and limits before publishing a generation. A failed or stale replacement leaves the last allowed generation in place. Search locally by approved name, organization or exact publisher ID. [V9 access plan](PUBLICSCOPE_V9_ACCESS_PLAN.md)

For DBPR, use units such as `dbpr:RE_rgn8.csv` with layout `dbpr-license-v1` and the agency's exact download URL. All 14 regional files and the five named trade extracts are inventoried. Miami-Dade and Monroe are in Region 10. For Sunbiz, use `sunbiz:0` through `sunbiz:9` for the quarterly fixed-width shards or `sunbiz:daily` for a dated corporate filing feed, with layout `sunbiz-corporate-1440`. Review one shard per quarterly import and point its `member` to the corresponding file in `cordata.zip`. For Florida DOR, a county unit such as `dor:12099:nal` or `dor:12099:sdf` uses the corresponding `dor-public-nal-v1` or `dor-public-sdf-v1` named-header public CSV layout. Each manifest also supplies a publisher URL, publication date, UTC pickup and expiry, exact byte count and SHA-256, a row limit and `public_distribution_confirmed: true`. For a ZIP, add its exact selected `member` name. Encoding defaults to `cp1252`. Use `utf-8-sig` for a reviewed UTF-8 artifact. The CLI below can import large archives directly from disk. [DBPR extracts](https://www2.myfloridalicense.com/real-estate-commission/public-records/), [Sunbiz quarterly downloads](https://dos.fl.gov/sunbiz/other-services/data-downloads/quarterly-data/), [DOR public roll portal](https://www.floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx)

```powershell
.venv\Scripts\python.exe -m engine.snapshots inventory
.venv\Scripts\python.exe -m engine.snapshots import .runtime\reviewed-manifest.json .runtime\publisher-file.csv
.venv\Scripts\python.exe -m engine.snapshots revoke dbpr:RE_rgn8.csv PUBLIC-LICENSE-ID
```

Parcel views show owner-label cues and cited sale or instrument fields where available. The situs/mailing comparison requires explicit publisher legal-entity fields. **Check exact Sunbiz entity name** shows the entity suggestion and the related role count. Read individual roles in a separate Sunbiz lookup. [V10 entity discovery plan](PUBLICSCOPE_V10_ENTITY_DISCOVERY_PLAN.md)

Use **Assisted Browser Capture** inside a candidate's Evidence Board after inspecting the exact unrestricted public record while signed out. The owner reviews and confirms the typed fields. Pins appear in their own section in Markdown and JSON with `operator_attested` provenance, UTC and an immutable revision digest. They carry zero identity and graph weight. Revoking a pin removes managed exports that included it. Copies an operator saved elsewhere are outside the workstation's control.

**Connect provider** opens the optional licensed-search modal. Brave, Tavily and Serper use separate Windows Credential Manager slots. Save written scope, downstream display and retention rights, verified free credits and a zero-charge account. With saved Tavily name and locality rights, **Start live discovery** also sends the single unquoted query shown in the preview. A failed GDELT lookup can trigger one cached-only Tavily news search for those same terms. The option defaults to on when ready and remembers an operator's selection across reloads. A saved Tavily Researcher authorization stays valid until its recorded expiry or reserved credits run out. Organization and business-phone requests retain their separate preview and confirmation. Dispatches count toward 10 per UTC day and 250 per UTC month for Tavily or 50 for Brave and Serper. Tavily leads and pins stay in the requesting tab for up to 15 minutes. [Tavily Search API](https://docs.tavily.com/documentation/api-reference/endpoint/search)

A local-first Windows 11 research workstation for Florida and US public records. Enter a question, locality, name, public handle, company or license term in **Ask or Search Anything**. Review the interpreted query, inspect cited evidence on the Evidence Board, and export a chronological dossier.

The [V12 masterplan](PUBLICSCOPE_V12_MASTERPLAN.md) defines the release gates. The [debate log](DEBATE_LOG.md) preserves the architecture and implementation reviews.

**Live public registries + open web** is the default. A preview lists the publishers and fields that may be sent. Search starts after adult-subject and lawful-purpose confirmation. **Official Florida public records** offers a 67-county selector for the Property Appraiser and Clerk directories and links to Sunbiz, DBPR and FDACS. GitHub, ORCID and DEV Community are optional publisher choices after entering an eligible handle, ORCID iD or provider name.

**Connect the Dots** and the **Evidence Board** offer seven operator-opened social search nodes. **Pin Verified Public Social URL** previews the canonical profile URL for a signed-out check and stores the operator's attestation, URL, time and policy locally. Dossiers include active observations. Revoke a pin to remove it from the case and invalidate affected managed dossier files. Pins expire after seven days. Their evidence describes an operator observation and carries no identity weight.

## Start the workstation

Install Python 3.12 and Node.js 22 or later. From the repository directory, run the launcher in PowerShell.

```powershell
.\launch-publicscope.ps1
```

The first launch installs free dependencies and builds the workstation. Routine launch and offline searches work without internet access. The browser opens at **http://127.0.0.1:4319**. The internal engine listens at **127.0.0.1:4320** and requires a per-launch secret. Press Ctrl+C in the launcher window to stop the services. Use `-Rebuild` after pulling source updates and `-NoBrowser` to suppress the browser launch.

Try `Alex in Boynton` in the command bar. The plan resolves Boynton Beach, Palm Beach County, FL (FIPS 12099) and displays postal search hints. Expand **Source coverage** to see search status and scope. Select **Offline fixtures** before a command-bar replay or **Load sample** for the structured replay. Cached searches retain their original source retrieval timestamps.

The fixture sample replays a Florida case through three registry hops. A search for first name `Cora`, last name `Meridian`, city `Lakeland` and ZIP `33801` exercises the timeline and middle-name veto. You can deselect nickname variants. The pinned Census crosswalk covers all 67 Florida counties and accepts county names and full or short FIPS codes. A straddling ZIP lists the available counties. An unresolved ZIP can stay in scope without claiming a verified postal mapping. Enter an explicit state for searches outside Florida. [Census ZCTA documentation](https://www.census.gov/geographies/guidance/geo-areas/zctas.html)

Live searches require confirmation of a preview. The command-bar workflow sweeps independent public sources concurrently and selects up to two cited follow-ups in each of Hops 2 and 3 when eligible leads are available. Provider and hop time limits let other sources continue after a slow endpoint. The summary strip counts provider hits as responses arrive. Review queued URLs under **Outbound requests** or select **Stop discovery** to keep the admitted results.

`Vance Boca` offers Boca Raton and Boca Grande and waits for a locality selection before a live sweep. **Watch active search** opens read-only telemetry from another tab. The owner can reconnect or give another tab a one-use transfer code. After transfer, the destination tab can stop the run. A two-second grace period covers lost owner connections.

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
| Licenses | [CMS NPI](https://npiregistry.cms.hhs.gov/api-page), [Florida DBPR public extracts](https://www2.myfloridalicense.com/real-estate-commission/public-records/) | DBPR filters approved license extracts by name, supported license number or keyword. NPI accepts supported sparse name and practice locality filters. For [FAA Airmen](https://aircraft.faa.gov/airmeninquiry/), [FAA Aircraft](https://registry.faa.gov/aircraftinquiry/Search/NNumberInquiry), and [FCC ULS](https://www.fcc.gov/wireless/universal-licensing-system), the workstation searches active Florida snapshots from reviewed releases and offers the publisher's direct lookup. |
| Campaign finance | [OpenFEC Schedule A](https://api.open.fec.gov/developers/) | The live search confirmation covers eligible noncommercial, non-solicitation use. Uses `DEMO_KEY` or an optional `OPENFEC_API_KEY` when the publisher permits automated access. Contributor records stay local and outside the index, model inputs, pivots and dossiers. [FEC contributor-use restrictions](https://www.fec.gov/updates/sale-or-use-contributor-information/) |
| Open indexes | [GDELT DOC](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/) and optional licensed organization search | GDELT is keyless and returns news headlines and links when the route is available. Set up Brave, Tavily or Serper through **Connect provider** using an eligible zero-charge account and documented rights for the requested purpose and fields. |
| Dockets | [CourtListener RECAP](https://www.courtlistener.com/recap/) | Its [v4 search API](https://wiki.free.law/c/courtlistener/help/api/rest/v4/search) documents token authentication. Use the public website link for operator lookup when the API is blocked. |

A live search is bounded per source. No matches, direct lookup, automated access blocked, service unavailable, and skipped each have separate coverage badges. Historical or county records can have different publication dates and field meanings. Co-ownership and co-officer links describe a particular filing. A shared address does not establish a residence, household or family relationship.

## Match estimates

Each pair in a merged card must share a namespaced authoritative person ID or an explicit source-bound subject reference. Conflicting known identity fields veto an otherwise authorized pair. When a connected block lacks a qualifying cross-pair, the resolver keeps the whole block disjoint. The 0–100 match scores are heuristic and shared addresses, co-filing and equal handles remain comparison leads.

## AI Analyst Mode

- **Automatic** displays **Analyst: gpt-6.1-terra Live** when the active key passes preflight. Select the OpenAI consent checkbox for the current search to allow one advisory call. The results show which strategist completed the search. [GPT-6.1 Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra), [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- **Built-In AI Strategist** uses deterministic planning, ranking, follow-ups and synthesis with zero model network calls.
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
