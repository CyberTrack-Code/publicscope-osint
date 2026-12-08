# PublicScope-OSINT V2 architecture

## 1. Sparse queries and nicknames

Add First Name + City beside existing modes. Use a versioned local Florida municipality/alias, county FIPS and ZIP5 crosswalk. Explain ambiguous place choices (ZIPs can span jurisdictions) and require state, county or ZIP to disambiguate. Match locality by role (parcel situs, owner mailing, practice). Never widen on zero hits.

Fold NFKC, case and whitespace. Retain raw text, accents and suffixes. Version one-edge aliases (`Alex` → `Alexander`, `Alexandra`; `Bob` → `Robert`). Use literal then up to two operator-deselectable aliases. Show the matched variant. Block by given token and locality. Rank origin-deduped seeds after fetching admitted pages by evidence tier, literal before alias, municipality/ZIP specificity, then stable provider/record/pivot keys. Ties crossing the branch cap block tied pivots. Show competing leads and ask for surname, ZIP or employer.

## 2. Three-hop triangulation

`Validate → Seed → Select → Corroborate → Expand → Resolve → Commit`. Freeze policy, as-of UTC and frontiers at hop barriers. Branches exit independently. At cancel/deadline close dispatch, discard late writes, record skipped work and atomically commit admitted results as partial. If validation fails, dispatch zero and return the field error. Resolve only the run's admitted evidence.

| Hop | Eligibility, work and exit |
| --- | --- |
| H1 Seed | Authorized Florida county parcels need indexed given/locality fields or bounded official extracts indexed in SQLite. DBPR streams selected official license CSVs. OpenFEC Schedule A uses documented name/state/ZIP filters on `api.open.fec.gov`; use `DEMO_KEY` only for permitted evaluation. Otherwise offer official manual lookup. Extract publisher-reported full names and typed streets where present. FEC city/ZIP alone yields no street. |
| H2 Corroborate | One branch per natural-person seed with complete name, matching locality and no conflict. Use documented name/locality routes for EDGAR ownership, GitHub, ORCID and civil CourtListener where permitted. Compare typed street/unit locally. DEV needs a published handle. Index leads follow §3. |
| H3 Expand | Require independent H2 direct subject corroboration under §4. Look up one explicitly linked GitHub/DEV/ORCID account/ID and one shared instrument by explicit ID when available. Display documented associates separately, with zero further pivots. Resolve, commit and stop. |

One run, 3 tokens, 200 observations, 5 H2 and 2 H3 branches, 50 rows/page, 2 pages/provider/hop, 30 s monotonic deadline. Reserve 12/8/4 dispatches for H1/H2/H3, counting robots, failures and cancels. Limit concurrency to 2 globally and 1 per provider. Round-robin queues. Dedup by provider/route/encoded params and retain all variant tags. No retries or background jobs. Report skipped pages and caps. Manual shortcuts consume zero slots.

Carry field permissions through pivots. Preview permitted recipients/fields at live start and exact secret-free queries as queued, with Stop. Send minimum name/locality/public ID. Keep mailing/residential street local. Never reconstruct suppressed fields. FEC forbids sale, solicitation and commercial use of contributor data. Disable derived egress/export unless explicitly permitted. SEC declares product/version and monitored contact. Pace per host and aggregate SEC; use the tighter limit. Missing permissions or an API that requires unavailable credentials fall back to direct links. A docket caption, self-reported profile or parcel ID alone cannot corroborate a person.

## 3. Public web index and social presence

Offer `"<Name>" "<City>"` with fixed `site:` templates for local news/directories, LinkedIn, Instagram, X, Facebook, YouTube and GitHub. Preview terms before DuckDuckGo or destination opens. TikTok and Reddit stay manual. Prohibit automated SERP HTML, social fetch/prefetch, login, cookies, bypass and proxy rotation.

Manual/replay is keyless. Optional-key Brave or another API requires an eligible $0 plan and explicit permission for person queries, use and lifecycle. Brave standard terms restrict storage/use. Version provider/host/path, purpose, terms/robots, quota, retention and export rules. Fail closed on stale permissions, challenges and denied/unreadable robots (actual UA). For all adapters use fixed HTTPS routes, typed/encoded query values, public addresses only, no redirects and bounded body/time. Persist quota/cooldown across runs and restarts; honor reset and `Retry-After`. Distinguish terms unreviewed, policy disabled, blocked, rate-limited, unavailable, empty, capped, cached, replay and manual.

An allowed result is a lead node with exact secret-free retrieval URL, UTC and exact target URL. Zero merge weight or pivot eligibility. Transient-only data stays in memory until run close. Prohibited display disables the adapter. Shortcuts are UI metadata. Only authorized publisher fields supply facts. Validate URLs, render text and open on action without referrer/opener.

References [DBPR extracts](https://www2.myfloridalicense.com/public-records-read-medisclaimer/), [SEC fair access](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data), [FEC use](https://www.fec.gov/updates/sale-or-use-contributor-information/), [API quotas](https://api.data.gov/docs/rate-limits/), [Brave terms](https://api-dashboard.search.brave.com/documentation/resources/terms-of-service), [DuckDuckGo syntax](https://duckduckgo.com/duckduckgo-help-pages/results/syntax).

## 4. Person Cards and provenance

Separate person/record, account, instrument, parcel and typed place nodes. Co-deed/co-filer/co-officer edges cite the shared instrument. Shared practice cites both dated, typed address fields. Co-roles, addresses and equal handles have zero union weight. Never infer kinship, occupancy, residence or account ownership.

Connected components of eligible identity edges define blocks. Sort by pair score then stable keys. Merge only if each cross-pair independently shares a namespaced authoritative person ID or explicit subject cross-reference. Unknown pairs fail. Conflicting IDs within one namespace, disagreeing published suffixes/middles or incompatible birth facts veto. A compatible middle initial adds zero. Missing or historical addresses cannot veto. Copied claims, intermediaries and document IDs cannot qualify. Dedup assertion lineage; unknown origin adds no independence.

Exact factors (cap 100) are given 20 or alias 12, surname 25, middle/suffix 10, city/state 15, ZIP 5, direct ID/link 25. Missing adds zero and never shifts weight. Inherited weight = floor(base × hop multiplier 1/0.8/0.6). Direct evidence stays full weight. Max per factor, never sum paths. Cap sparse-only at 40 pending independent direct corroboration. Scores never authorize promotion. Distinguish corroborated, provisional, abstained ambiguous and abstained no-match. Show 0–100 uncalibrated as secondary to the status, with factors/conflicts. Corroboration describes the specific records linked; first name + city alone cannot establish the operator's intended identity.

Each node/edge cites publisher, record/field, exact HTTPS source/retrieval URLs, UTC retrieval, observed dates, policy, lineage, hop parent, hash and live/replay/cache. Hypotheses cite member evidence. Reapply current policy/expiry at cache read, display and JSON/Markdown export; explain withheld fields. Keep 30-day retention or shorter provider TTL, with local purge of snapshots/cache/dossiers. Keep original cache UTC/lineage and isolate replay. Loopback `127.0.0.1:4319/4320`, same-origin POST, launch secret, local photos, `.runtime/publicscope.db` and `.runtime/dossiers/`.

## 5. Implementation and qualification

1. Contracts/connectors in `engine/models.py`, `engine/registries.py`, `engine/transport.py` and new `engine/geography.py`.
2. Add `engine/discovery.py` from `engine/main.py`. Extend `engine/resolve.py` and `engine/storage.py` with additive migration preserving old rows/modes. Freeze policy/time in `tests/fixtures/discovery.json` and `tests/test_discovery.py`.
3. Extend `components/workstation.tsx`, `components/types.ts`, `components/social-links.mjs`, `components/dossier-tools.tsx` and `app/globals.css`. Show competing cards, hop trail and coverage via text labels plus icons. Preserve photos. Reuse `app/api/[operation]/route.ts` and update its schema only as needed.
4. Extend `tests/e2e/workstation.spec.ts` and `tests/policy.test.mjs`. Sparse live stays off pending verification.

### Mandatory architecture gates

- **PS1 Boundary.** Verify loopback/auth/POST, photo/export guards, preview/stop, allowlisted egress and zero app-initiated network in replay or to manual social hosts.
- **PS2 Discovery.** Replay unsupported filters, robots, cooldown, timeouts, zero hits, saturation and H2/H3 cancel. Replay parcel/DBPR → filing → linked account/co-filer and FEC without street. Probe permitted routes separately.
- **PS3 Provenance.** Verify citation and raw/SQLite/UI/export parity, lead typing, duplicate lineage, cache policy expiry, purge and redaction.
- **PS4 Resolution.** Freeze 40 discoverable + 20 ambiguous/negative sparse cases and truth labels before tuning. Count all 40, including cap misses, and require ≥36/40 true seeds in the first five displayed. Require the explicit positive H3 chain, zero false merges/weak H3, abstention on all 20 and stable canonical decisions on permutations. Include nicknames, shared offices, duplex units, same handles, copies and A–B–C bridges.
- **PS5 Accessibility.** Verify 320×800 and 1440×900, zero page overflow, ≥8 px groups, keyboard focus/return, text graph, alias controls and photo regressions. WCAG 1.4.6 requires 7:1 audited text. Test navy over rgba(255,255,255,0.82) glass composited on white, #38BDF8, #0284C7 and navy, and white solid via OS/manual modes; audit all interactive text states.
- **PS6 Verification.** Log TypeScript, ESLint, Node, pytest, build, Chromium and diff checks. Distinguish live/replay/manual. Archive six verbatim reviews. Grade the PS1–PS6 design; implementation requires receipts.
