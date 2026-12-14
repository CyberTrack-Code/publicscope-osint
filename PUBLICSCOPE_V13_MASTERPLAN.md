# PublicScope V13 root-cause audit and Florida discovery design

Baseline `cd5f745`. Architecture only. Preserve loopback 4319/4320, same-origin POSTs, worker secret, local SQLite and fixed exports. Keyless search is independent. Fail closed on unknown robots or terms; honor source quotas.

## V13-G1 Failure matrix

Live robots controls use baseline transport, 2026-12-14 01:42:57–58 UTC. UI 200, unauthenticated worker 403. Prior = [V8 receipt](PUBLICSCOPE_V8_LIVE_QUALIFICATION.md). Stored = redacted local evidence. Reported = unverified incident.

| Route or state | Cause and permanent workstation behavior |
| --- | --- |
| DOR statewide/Broward | Live robots 403 on services9/services5.arcgis.com. Fail closed, use independently approved county/NAL/SDF imports or manual appraiser. |
| Miami-Dade GIS | Live robots 302. Stop without redirect. Offer county portal or approved county extract. |
| CMS NPI | Live HTTP 200 non-text at npiregistry.cms.hhs.gov/robots.txt. Treat policy as unreadable. Import authorized NPPES V2. |
| GDELT DOC | Live connection failure/timeout at robots in 6.20 s, also prior. Show unavailable, bound retries, offer native news. |
| OpenFEC | Live robots denies `/v1/*`. Default evaluation off is policy disabled. Offer manual FEC. Exclude and purge historical contributor data from index, pivots, models and exports. |
| SEC EDGAR | Live robots 403 on both SEC hosts. Keep blocked. Manual issuer/CIK or separately cleared bulk route with monitored contact and SEC fair access. |
| CourtListener | Live v4 robots 403. Portal only until anonymous access and policy are verified. |
| Wikimedia | Stored Wikipedia/Wikidata robots denials. Native links; API requires reviewed policy per origin. |
| WUSF Chrome | Reported ERR_FAILED unreproduced. Robots allowed /search; signed-out production browse control 200/ready at 01:49:42 UTC. Differentiate guarded abort from browser failure via redacted main-frame code/status/stage. Manual WUSF until classified. |
| DBPR/property/0 matches | Stored DBPR hop exceeded transport body cap (30 MB regional, 6 MB other CSVs; exact file unrecorded). Use approved streamed snapshots; no active imports observed. Prior bounded zeroes stand. Label completed empty, failed, out of scope and missing/stale data separately. |
| Tavily/Brave/Serper | Rights, setup, credits or scope can block preview/dispatch. Show prerequisite, quota, rejection, timeout or validated empty. |
| Built-In Strategist | Prior process key absent. cd5f745 loads User settings at launch. Local worker reported key present and Terra selected at 01:49:20 UTC. Rate/tokenizer preflight unverified in worker; absent in audit shell. No billable probe. Automatic can become offline before preview, or fall back on deadline/invalid output. Report requested/used mode and failed stage. |

FAA/FCC/FDACS, Sunbiz and clerk links are manual coverage. Each route emits one immutable terminal status + stage/cause. Before dispatch, policy/scope/quota denial wins. After dispatch, distinguish Stop, timeout, navigation abort, HTTP, size/schema failure and validated results. Replay all matrix states plus DNS/TLS, 401/429/5xx and stale permits. Assert zero data-route bytes after denial.

## V13-G2 Florida registry ingestion

Reuse official FTS5. Default deny until dated publisher/legal approval records route, fields, uses, display, retention and redistribution. Bind publisher ID, URL/UTC, release, locator, hash and parser version. Bound ZIP/XML; reject traversal/entities. Validate schema/counts, apply ordered contiguous deltas idempotently, quarantine conflicting same-version IDs or gaps, then swap atomically. Suppressions tombstone before reimport and purge FTS, caches, graphs and managed exports. Verify zero dangling refs and receipt with export expiry/revocations; copies beyond workstation control require recipient notice.

| Source and contracted use | Qualification fixture and control |
| --- | --- |
| **DBPR** Cosmetology, Barbers, CILB certified/registered, CAM, Accountancy, Food Service and Lodging. Separate person/business/establishment by board, ID, role and status. | Per extract: license or establishment ID, role/status parity, malformed row. [DBPR](https://www2.myfloridalicense.com/instant-public-records/) |
| **Sunbiz** fixed-width corporate shards + ordered daily filings. Officer, managing member, agent. Separate DBA registration/event layouts for `ficdata.zip`/`ficevt.zip`; qualify both before use. | Document/registration ID, changed roles, collision/shard boundary. [Bulk](https://dos.fl.gov/sunbiz/other-services/data-downloads/quarterly-data/) |
| **990** ProPublica v2 organization/EIN discovery; IRS electronic Part VII officers/directors by filing object, EIN, period and row. Label form type/amendment. No donors/compensation. | Exact filing/role, amendment and organization-only when XML absent. [ProPublica](https://projects.propublica.org/nonprofits/api/) · [IRS](https://www.irs.gov/charities-non-profits/form-990-series-downloads) |
| **NPPES** V2 monthly/weekly/deactivations. FL Type 1/2, taxonomy and practice locations only. NPI indicates enumeration; board records establish licensure. | Type 1/2 IDs, deactivation, relocation, secondary FL practice. [CMS](https://download.cms.gov/nppes/NPI_Files.html) |
| **County** Palm Beach NAL/SDF pilot; manual public civil, marriage index and deeds under §28.2221 and Fla. R. Gen. Prac. & Jud. Admin. 2.420. Approve schema/access/suppression per county. | Parcel/year and instrument, sealed/missing-unit controls. [DOR](https://www.floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx) · [Clerk](https://erec.mypalmbeachclerk.com/) |

## V13-G3 Credential setup, Tavily, native discovery

**Connect OpenAI** offers **Save and test Terra** after masked paste and cost consent. Next relays one secret-authenticated POST to same-user worker, sole Windows Credential Manager reader/writer. No echo, logs, browser storage or SQLite key. Clear form. Vault wins; legacy environment only with explicit opt-in and no vault key. Vault error fails closed. Disconnect deletes key and persists disabled state until reconnect. Verify one synthetic strict Chat Completions call with no tools, `store:false`, exact approved `gpt-6.1-terra` ID and valid usage. Pin dated model, tokenizer hash, rates ($1/$5 per million Standard at audit), and atomically reserve cumulative USD 0.02 / 1,024 completion tokens per consented run; refuse absent pins or budget. Show missing, untested, verified, vault/pin/auth/model/quota/deadline/refusal/schema failures. Test restart, revoke, legacy precedence and process-boundary secret sentinels. [Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra)

**Tavily** off until written query/field/purpose/retention rights and zero-charge credits. Basic angles: name/city, confirmed nickname/coarse ZIP, public professional/civic context. Reject sensitive/unauthorized fields. Preview exact queries and bind consent to their digest. Reserve <=3 calls atomically within 10/day, 250/month and trial/account caps. Disable raw content, images, extract and answers. Tab pins expire in 15 min. **Pin & Re-Synthesize with Terra** requires consent. Model payload is anonymous categories and run-local option numbers only. Validate options locally. Test wire sentinels for zero PII to models and exact consented fields to Tavily. Pins have zero identity weight and stay out of FTS, SQLite and exports. [Tavily](https://www.tavily.com/terms)

**Native social discovery** provides operator-opened Instagram, TikTok, X, Facebook, LinkedIn, YouTube and Reddit links. Attest URL only. No automated platform requests, private capture, CAPTCHA/WAF circumvention or biometrics.

## V13-G4 Bounded cross-record comparison

Compare documented situs versus mailing, tri-state homestead and roles across qualified DBPR, DBA, 990 and deed records. Civil/marriage indexes stay manual. Traverse publisher filing/parcel/instrument/org IDs, two hops and 20 total leads; stop at degree >500. Dedup and order by hop, explicit role priority, publication descending then canonical ID. Comparison leads are transient; persist only publisher-stated edges with URL/UTC, ID and date precision. Schema vetoes tenancy, residence, household, kinship and beneficial ownership. Merge requires same namespaced authoritative person ID or publisher field explicitly citing the other person record's ID; conflicts veto first. Replay homonyms, shared addresses/agents and marriage index negatives. Exclude protected, sealed and motor vehicle records. [§119.071](https://www.flsenate.gov/laws/statutes/2026/119.071) · [DPPA](https://uscode.house.gov/us/usc/119-134/t18/s2721/)

## V13-G5 Recovery UX

Baby-blue glass pairs plain-English cause and coverage with **Open official lookup**, **Import approved release**, **Check Terra setup** or **Continue locally**. One eligible transient GET retry, fixed 250 ms backoff unless server requests longer. Cap in-run wait at 2 s; longer Retry-After becomes cooldown. Stop cancels queued work. No denial retry. Redacted provider/endpoint/UTC/stage/status/elapsed diagnostics. Provenance modal with focus return.

## V13-G6 Release evidence

Require source, fault, egress, FTS, resolver and Chromium receipts. Per dataset freeze rights, artifact hash and 20 exact publisher controls; label live/manual/replay/fixture separately. Freeze >=500k FTS rows, 120 stratified queries and expected digests. Record Windows hardware; 3 warm passes of 500 calls/query. Per-query nearest-rank p95 <5 ms each pass, bind through consumption. Report cold/p99 and deterministic replay. Zero false merges on >=3,000 labeled hard negatives (one-sided 95% upper bound <0.1% under independent sampling). >=100 positive controls; per-source held-out recall >=85% dense/60% sparse; abstention <=15%/40%. Inject atomic import loss, suppression, outages and quota races. Separate allowlisted live probes from zero-external-network Chromium replay. At 320×800/1440×900 archive screenshots, >=8 px gaps, >=7:1 contrast measurements, no overflow, visible focus, both transparency modes and modal focus return.
