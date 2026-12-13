# PublicScope-OSINT v12.1 verification

Verification date 2026-12-13 UTC. The four v12.1 checks extend the [V12 masterplan](PUBLICSCOPE_V12_MASTERPLAN.md). Full implementation qualification remains open. The independent reviews and their recorded scores appear in the [council archive](DEBATE_LOG.md).

## Source rights and coverage

| Scope | Evidence and authorized use | Qualification |
| --- | --- | --- |
| Florida geography | The [pinned crosswalk](engine/florida_geography.json) contains 1,013 Census ZIP rows and all 67 county FIPS codes. Census geometry provides locality context. [Census relationships](https://www.census.gov/geographies/reference-files/time-series/geo/relationship-files.2020.html) | Active USPS inventory count remains unknown. USPS lists licensed City State and delivery-type products. HUD explicitly excludes PO Box-only ZIPs. No current authorized HUD vintage was supplied to rank straddles. [USPS City State](https://postalpro.usps.com/address-quality/city-state-product) · [HUD crosswalk](https://www.huduser.gov/portal/datasets/usps_crosswalk.html) |
| Postal controls | 33498 is the West Boca context in Palm Beach County, FIPS 12099. 34141 has Census overlap with Collier, Miami-Dade and Monroe. USPS named 32302 as an historical Park Avenue Station ZIP. UCF publishes 32816 as its institutional ZIP in Orange County. [Palm Beach map](https://discover.pbc.gov/pzb/MapGallery/zipcodes.pdf) · [USPS facility reference](https://about.usps.com/news/state-releases/fl/2016/fl_2016_0815.htm) · [UCF institutional facts](https://www.research.ucf.edu/institutionalinfofacts/) | Pinned source observations and fallback controls. Current USPS facility status, delivery classification and inventory equality require a licensed vintage. |
| Publisher-live registry and index routes | Earlier bounded observations and denials are recorded per route. [V8 live qualification](PUBLICSCOPE_V8_LIVE_QUALIFICATION.md) | This slate produced zero new approved publisher-live coverage receipts. Prior observations keep their original scope and UTC. |
| Local SQLite FTS5 | The pilot covers 152,803 admitted records from two DBPR real estate extracts, one electrical extract and one auctioneer extract. Uses reviewed public extracts with an operator-attested distribution manifest. [DBPR instant public records](https://www2.myfloridalicense.com/instant-public-records/) | Local pilot only. Publisher proof for all DBPR, Sunbiz and DOR partitions and field-specific approvals remains open. |
| Operator-opened | Social and hub URLs, search previews, and county, clerk and Sunbiz portals open by user action. Quick-Pin stores the user's signed-out observation with the exact URL and UTC. [Social routes](engine/social_routes.json) · [Florida Clerks public records](https://www.flclerks.com/page/PublicRecords) | Fixture and Chromium checks cover the UI and zero automatic hub fetching. Provider access, approved personal-site manifests and written rights and price cutoffs for licensed indexes remain open. |
| Live model | Terra accepted one synthetic integer prompt and returned the expected strict-schema object and model alias. Credentials stayed in the process environment. [Terra catalog and Standard rates](https://developers.openai.com/api/docs/models/gpt-6.1-terra) | Live connectivity verified. A reviewed tokenizer file and pricing configuration are required for the paid briefing path. The live check uses synthetic data and exercises the structured transport. |

### DBPR pilot artifacts

| Publisher artifact | Publication | UTC pickup | SHA-256 |
| --- | --- | --- | --- |
| [RE_rgn8.csv](https://www2.myfloridalicense.com/sto/file_download/extracts/RE_rgn8.csv) | 2026-12-13 | 2026-12-13T18:49:19.076114Z | `22370e6f604c85f76436193826d4649207db53b22a624363b4c25bbc300c0b30` |
| [RE_rgn10.csv](https://www2.myfloridalicense.com/sto/file_download/extracts/RE_rgn10.csv) | 2026-12-13 | 2026-12-13T18:49:22.290513Z | `bd29d516c1b54a230521e543f87ee237c44901543cc4435036ab492ad609cf30` |
| [lic08el.csv](https://www2.myfloridalicense.com/sto/file_download/extracts/lic08el.csv) | 2026-12-13 | 2026-12-13T18:49:23.788289Z | `c23423b1193debe24859e67dd06c3bc090f73c93055a05cd674f9d5d2195b789` |
| [lic48auc.csv](https://www2.myfloridalicense.com/sto/file_download/extracts/lic48auc.csv) | 2026-12-12 | 2026-12-13T18:49:25.074162Z | `2e4743d57e432ebb2640df807ae93c208bd91cce0e62f7862fa82b8af3b44589` |

All four used `dbpr-license-v1` and expire locally at 2026-12-20T19:12:36.546215Z. The receipts describe the existing workstation imports. They grant no additional acquisition, redistribution or retention rights.

## V12 gate disposition

| Gate | Evidence | Remaining qualification requirement |
| --- | --- | --- |
| V12-G1 | County sweep, ZIP controls and fallback with a pinned SHA-256 | Authorized, dated active USPS inventory equality, facility delivery types and current HUD rankings |
| V12-G2 | 18 route families × 8 vectors, signed-out operator workflow and no automated hub fetch in Chromium | Approved personal-site manifest and all policy, platform and applicable provider-rights receipts |
| V12-G3 | Separate synthetic holdout and unit, middle-initial and suffix controls. The resolver receives only query and candidate records. Truth labels are read after retrieval. | Independent blinded raters, publisher address-window authorization, production per-mask calibration and confidence-bound evidence |
| V12-G4 | Four local DBPR imports and stable SQLite FTS5 timing and result digests | Full authorized DBPR, Sunbiz and 67-county DOR warehouse, continuity and OS process-tree isolation |
| V12-G5 | Fixture checks for entity role separation and cited parcel fields | Approved live field and instrument coverage, deed-chain and eligible civil/source receipts |
| V12-G6 | Live strict-schema connectivity, six-second cancellation, refusal and invalid-ordinal fallback, missing credential and tokenizer mismatch deny before dispatch | Approved production tokenizer and catalog/cost receipt for the end-to-end paid briefing |
| V12-G7 | Abrupt SQLite writer exit and Chromium worker restart. Old run capabilities retire and held citations remain consistent. Observer disconnect and owner reconnect use the 2-second lease. | Complete tab/epoch-bound handoff, acknowledgment recovery and owner reset receipts |
| V12-G8 | Frozen 40+20 replay, separate 30+15 synthetic holdout and 15 collision controls, pilot timings and browser regression | Masterplan-sized independent holdout, independent raters, full-warehouse query-plan and Windows canary receipts, and full fault-storm and live coverage |

The holdout's diagnostic isotonic map is fitted separately from its synthetic labels and is exercised over all 101 raw score points. Its results measure behavior on the supplied cohort. The workstation continues to label its scores as heuristic estimates. The benchmark ran in a dedicated Python process with a socket and subprocess audit fence. The Windows account was non-elevated and its firewall profiles had no configured default outbound block.

## Verification command receipts

`npx tsc --noEmit`, `npm run lint`, `npm test`, `python -m pytest -q`, `npm run build`, `npm run test:e2e -- --reporter=line`, the targeted receipts, the SQL benchmark and the synthetic live probe each exited 0. TypeScript emitted no stdout. The excerpts below preserve the command output for each check.

### ESLint, Node and production build

```text
> eslint .
V12-G2 fixtures: 18 route families × 8 vectors; year egress excluded; hub dedupe and unsafe URL refusal.
PS5 WCAG 1.4.6 min 7.10:1 across glass 0.82 over #ffffff, #38bdf8, #0284c7, #0c2d48, #c4e6ff, #000000 and solid/hover/selected palettes
ℹ tests 14
ℹ pass 14
ℹ fail 0
✓ Compiled successfully in 202ms
  Running TypeScript ...
  Finished TypeScript in 1004ms ...
```

### Python full suite and targeted replay

```text
252 passed, 1 warning in 107.30s (0:01:47)
V7-G6 frozen replay top-five recall 40/40, four 10-case partitions [10, 10, 10, 10], abstention 20/20, 0 false merges across four seeds and reversal; SHA-256 b39a4e04aa046af432fdd8a10fd7bd40cff41ed700f000e131c61e6db81b06ea
.V12-G1 fixture: 67/67 county-scoped Census ZIP samples with seed 33498; 33498 Palm Beach; USPS denominator unverified.
Gate 1 / V12-G1 pinned geography: 34141 straddle, 32302 historical facility, 32816 institutional context, unknown locality fallback; crosswalk SHA-256 b1f4b8ac9b53cf9ca07ba82295a6fa66e23f07bf848196d4a5a340688e953ab2.
.V12-G3 fixture: Pub 28 unit conflict defeats shared authority; unknown unit, differing designator/building and move do not corroborate.
....Gate 3 / V12-G6 mock timeout: 1 keyless-equivalent replays; 1 mock sends; 6.156s; SHA-256 6ecf26196f84cfa430b6713a0b25ad5733f979febda868b61d79c60614d1ddf3
.Gate 3 / V12-G6 mock refusal: 10 keyless-equivalent replays; 10 mock sends; 1.719s; SHA-256 6ecf26196f84cfa430b6713a0b25ad5733f979febda868b61d79c60614d1ddf3
.Gate 3 / V12-G6 mock missing key: 10 keyless-equivalent replays; 0 mock sends; 0.000s; SHA-256 6ecf26196f84cfa430b6713a0b25ad5733f979febda868b61d79c60614d1ddf3
.Gate 3 / V12-G6 mock invalid ordinal: 10 keyless-equivalent replays; 10 mock sends; 1.532s; SHA-256 6ecf26196f84cfa430b6713a0b25ad5733f979febda868b61d79c60614d1ddf3
.Gate 3 / V12-G6 mock wrong tokenizer: 10 keyless-equivalent replays; 0 mock sends; 1.453s; SHA-256 6ecf26196f84cfa430b6713a0b25ad5733f979febda868b61d79c60614d1ddf3
.Gate 2 / V12-G3,G8 synthetic holdout: 30/30 top-five; 15/15 abstentions; 15 collision controls; 0 false merges; monotonic across 101 scores; diagnostic Brier=0.1779; SHA-256 28e6f1ecfb327d0c7135b458d300f7cfc9a3ff1a2f306af75669033e80f90ac6
.Gate 4 / V12-G7: hard writer exit rolled back orphan run, removed .part, preserved terminal epoch, denied stale/non-owner Stop, and preserved FTS and dossier citations.
.V6-G1 key unset: offline strategist, 0 model calls ($0), no automatic Ollama
V6-G4 SQLite stores canonical atomic briefing lines; withdrawn source fields drop from reloaded claims
V6-G4 stored briefing snapshot unchanged by withdrawal, SHA-256 ca808171217fec65362f6e5573232d3955515d46990bcd0778c0ee5626d9abf9; policy-filtered reads omit withdrawn citations
.V12-G6 mocked opt-in gpt-6.1-terra: one anonymous briefing call; model ID verified; no automatic Ollama
V6-G4 SQLite stores canonical atomic briefing lines; withdrawn source fields drop from reloaded claims
V6-G4 stored briefing snapshot unchanged by withdrawal, SHA-256 67d745a7eb1390f334ac10544588e18d970a5417d05f283a06008763b69e403a; policy-filtered reads omit withdrawn citations
15 passed, 1 warning in 24.73s
.................V6-G2/G6 30 mock 403/429/503 runs across GitHub and shared SEC origins, 30 healthy controls, 0 forbidden/excess sends, <=1 retry/task, durable 60s breaker/one probe, 429 hold and rollback passed
86 passed, 1 warning in 22.67s
```

### Structured Terra connectivity

```text
Gate 3 / V12-G6 live preflight 2026-12-13T22:30:54.325679+00:00: HTTP 200, gpt-6.1-terra, strict structured value verified, schema SHA-256 1183a762f01d0dc22c59c788d9057c9accb7faa0f8945e119952d58434ff1f6d.
```

### SQLite FTS5 pilot

```text
warm pass 1 p50=0.221 ms p95=3.382 ms p99=6.636 ms max=14.945 ms
warm pass 2 p50=0.229 ms p95=2.187 ms p99=12.476 ms max=30.970 ms
warm pass 3 p50=0.194 ms p95=1.616 ms p99=4.486 ms max=6.309 ms
V12-G4/G8 pilot: 10 seeded query orders produced identical result digests.
V12-G4/G8 pilot: 60000 warm timings, 500/query, nearest-rank p95=1.248 ms
SQLite 3.49.1 | admitted rows=152803 | queries=120 | fresh connection p50=1.607 ms p95=3.380 ms p99=5.519 ms max=7.520 ms | socket events=0 | result sha256=acb830617339772573a8a48798525db43b2b6cee2de4c41abc080ddb14fac623
```

### Chromium, both viewports and restart

```text
V12-G2/G7 Chromium 320x800: Quick-Pin hub attestation, no third-party requests, 8px clearance, solid 14.15:1.
V12-G2/G7 Chromium 1440x900: Quick-Pin hub attestation, no third-party requests, 8px clearance, solid 14.15:1.
V12-G7 Chromium: one-use transfer, replaced owner denied, destination owner stopped and received terminal snapshot.
V6-G5 Chromium two tabs, owner reconnect, observer Stop 403, idempotent owner Stop, 1 terminal, cancellation 43ms
V6-G5 Chromium passive disconnect preserved active run; owner disconnect sealed cancelled snapshot after 2940ms (2s lease)
V6-G4 fixture Executive Briefing 8 atomic lines, exact field/publisher ID/URL/UTC in SQLite snapshot, Chromium drawer, Markdown and JSON; canonical JSON SHA-256 00e5cb8206f1a3f4faae10aceadff385e77ee997f1cf5c5926e1e5a5df65e8e7
Gate 4 / V12-G7 Chromium: worker restart retired owner access and unsealed staging; terminal, FTS and dossier citations replayed unchanged.
PS3 Chromium AI rationale and pivot cards match JSON citations with exact URLs and UTC; Markdown retains pivot record and field
  35 passed (28.4s)
```
