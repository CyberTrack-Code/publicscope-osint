# PublicScope-OSINT v13.2 verification

Architecture baseline `835def7`. Tested tree before adding this receipt and the council transcript `9b4c7cd221be02e710a97b8c2fda775c152e430c`. Verification on Windows 11 build 26300 during 2026-12-14 UTC. The automated results establish implementation coverage for the exercised paths. Live publisher qualification remains partial.

## V13-G1 failure behavior

The DBPR snapshot transport streams to a temporary file under the local runtime directory and verifies manifest length and SHA-256 before SQLite activation. The synthetic stream was 32,768,000 bytes, above the legacy 30,000,000-byte regional live-response bound. Tests distinguish blocked, failed, empty and manual sources. Missing authorization blocks the data route. The WUSF historical ERR_FAILED trace remains unresolved. The full terminal-cause matrix lacks a release receipt.

These live controls used the production transport to check robots policy without requesting publisher data routes.

~~~text
2026-12-14T02:23:03+00:00 www2.myfloridalicense.com True
2026-12-14T02:23:03+00:00 projects.propublica.org True
2026-12-14T02:23:04+00:00 data.sec.gov UpstreamBlocked: The provider denied the robots.txt policy request (HTTP 403).
2026-12-14T02:23:04+00:00 services9.arcgis.com UpstreamBlocked: The provider denied the robots.txt policy request (HTTP 403).
2026-12-14T02:23:03+00:00 npiregistry.cms.hhs.gov UpstreamBlocked: The provider returned non-text content for the robots.txt policy (HTTP 200).
2026-12-14T02:23:03+00:00 api.open.fec.gov False
2026-12-14T02:23:03+00:00 api.gdeltproject.org TransientFailure: The provider connection failed or timed out.
~~~

## V13-G2 registry breadth

- Synthetic DBPR fixtures exercised cosmetology, barbers, CILB, CAM and Region 14. Import support also includes Accountancy, Food/Lodging and all 14 regions. Engineers and veterinary extracts use approved publisher column maps. Sunbiz corporate import reuses the existing shards and daily lane. DBA registration and event parsers require signed-off byte ranges. The new DBA fixture exercises registration and registrant roles. [DBPR](https://www2.myfloridalicense.com/instant-public-records/) · [Sunbiz](https://dos.fl.gov/sunbiz/other-services/data-downloads/quarterly-data/)
- Synthetic MQA, Florida Bar and DFS fixtures exercise approved mapped columns. The Bar-name URL prefills first/last/city. MQA, DFS, OFR and FLDOE links are operator-opened. Verified query parameters for MQA prefill were unavailable. NPPES V2 primary Florida practice, taxonomy and deactivation layouts are implemented. Secondary practice reference coverage remains open. [MQA](https://flhealthsource.gov/data-portal/) · [Bar data requests](https://www.floridabar.org/about/faq/rec-request/) · [CMS](https://download.cms.gov/nppes/NPI_Files.html)
- Synthetic NAL and SDF rows exercise every Florida county code. The ProPublica API control uses mock HTTP with real request validation and synthetic IRS electronic 990 Part VII officers with filing IDs. Live activation requires separately documented publisher rights. The dated artifact and 20 exact publisher controls per source have not been collected. [DOR](https://www.floridarevenue.com/property/Pages/DataPortal_RequestAssessmentRollGISData.aspx) · [ProPublica](https://projects.propublica.org/nonprofits/api/) · [IRS](https://www.irs.gov/charities-non-profits/form-990-series-downloads)

## V13-G3 Terra, Tavily and public phones

The Windows Credential Manager path, legacy opt-in, anonymous payload, readiness badge and disconnect behavior passed fixture or mock checks. Live OpenAI metadata returned HTTP 200 for the exact model. This is a model-access check without inference. Live Chat Completions preflight was gated by missing approved tokenizer and price pins. No inference usage or completion cost receipt exists. The documentation lists the model and Structured Outputs. [Terra](https://developers.openai.com/api/docs/models/gpt-6.1-terra) · [Retrieve model](https://developers.openai.com/api/reference/resources/models/methods/retrieve)

~~~text
2026-12-14T02:21:42.932Z OpenAI model metadata HTTP 200 exact model listed true
{"utc":"2026-12-14T02:22:22.7704104Z","route":"terra-provider","http":200,"status":"missing-key","subject_scope":null,"phone_scope":null}
{"utc":"2026-12-14T02:22:22.8025609Z","route":"licensed-provider","http":200,"status":"ready","subject_scope":false,"phone_scope":false}
{"tokenizer_present":false,"price_pins_present":false}
~~~

The running Tavily configuration reported organization-lane readiness and both subject/phone scopes off. No live Tavily query or charge was incurred in this verification. Mock/fixture tests cover query preview and consent, transient pins, broker filtering, authorized phone snippet extraction and anonymous synthesis ordering. The exact indexed phone lookup covers approved publisher fields. Registry and snippet values carry publisher/source link and UTC retrieval. Phone search uses a local index first. Tavily reverse requires an active registry match, written phone rights and separate consent, restricting search to official publishers. Candidate enrichment uses same-publisher DBPR license and NPI references. Other approved registry phones appear in separate local observations. No private carrier or commercial broker integration exists.

## V13-G4 comparison and source text

The resolver retained zero false merges on 3,000 synthetic hard negatives and accepted 100 same-authority controls. These fixtures do not estimate real-world false merges. Bounded filing/parcel comparisons carry published source roles; no tenancy or identity is inferred from overlaps. Normalized names retain the original spelling in provenance on the changed display paths. Exact telephone pivots identify published records, not a person or household. Old V12 parcel comparisons and same-street/subdivision controls also ran. Per-source held-out recall and abstention remain unmeasured.

## V13-G5 workstation UX

Chromium exercises the pre-opened parcel explorer, selected same-street parcel, mocked satellite tile URLs, Google Earth link, no-overflow layout, masked Terra form, local phone cards, and accessible provenance. Live-confirmed official parcel points load Esri tiles with referrer suppression. Coverage provides plain-language explanations and official alternatives. The Node suite measured the following minimum contrast.

~~~text
PS5 WCAG 1.4.6 min 7.10:1 across glass 0.82 over #ffffff, #38bdf8, #0284c7, #0c2d48, #c4e6ff, #000000 and solid/hover/selected palettes
~~~

## V13-G6 reproducible receipts

Commands `npx tsc --noEmit`, `npm run lint`, `npm test`, `.venv/Scripts/python.exe -m pytest -q`, `npm run build`, `npm run test:e2e` and `.venv/Scripts/python.exe -u -m tests.v132_fts_benchmark` exited 0. Node 19, pytest 297 and Chromium 40. Existing Starlette test-client deprecation warning remains. Chromium used an isolated replay database. The production workstation was restarted after replay.

~~~text
ℹ tests 19
ℹ pass 19
ℹ fail 0
297 passed, 1 warning in 117.54s (0:01:57)
✓ Compiled successfully in 209ms
40 passed (40.0s)
~~~

Synthetic provenance-drawer screenshots are kept locally in Playwright artifacts. Chromium measured at least 8 px between tested groups and no horizontal overflow at both sizes.

~~~text
v132-provenance-1440x900.png d8829eaa0ceb83be01e60eb2b6cddc4f968fd5f1b98f2a05a04bdd32cb435856
v132-provenance-320x800.png d4b0fdd6f06d6f422a761372924420e89d0fd441569e7b82f68223a7e2378c24
~~~

Benchmark host AMD Ryzen 7 9800X3D, 33,351,974,912 bytes RAM. Synthetic 500,000 rows and 120 queries, 500 calls per query in each of three warm passes. Timed bind through result consumption; seeded order and expected digests verified. SQLite FTS retains conjunctive matching and uses deterministic exact-label priority and stable registry ordering instead of BM25 over frequent postings.

~~~text
Windows workload: Windows-11-10.0.26300-SP0 | AMD64 Family 26 Model 68 Stepping 0, AuthenticAMD | SQLite 3.49.1
Rows 500000 | cases 120 | expected SHA-256 59f405f214a7fb1b91f6663d0ce29533c8d4dff6055e61a0d41219620f5948d3
First pass p95 0.529 ms, p99 0.600 ms
Warm pass 1: worst per-query p95 0.956 ms; worst phone p95 0.087 ms; pooled p99 0.556 ms
Warm pass 2: worst per-query p95 0.950 ms; worst phone p95 0.063 ms; pooled p99 0.641 ms
Warm pass 3: worst per-query p95 0.707 ms; worst phone p95 0.027 ms; pooled p99 0.519 ms
~~~
