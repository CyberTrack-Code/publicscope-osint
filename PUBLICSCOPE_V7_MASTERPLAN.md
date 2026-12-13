# PublicScope-OSINT v7.0 | Florida everyday-person research

Design baseline v6.0 `6d8c027`. Single-operator lawful Florida research. Implementation requires separate receipts.

## V7-G1 Everyday-person planning

Reject malformed UTF-8, empty requests and bodies >4096 bytes before dispatch. Reject Cc/Cf and >280 scalars after NFKC and space collapse. Typed filters win. Resolve aliases/FIPS against the pinned 67-county crosswalk. Postal hints are separate from jurisdiction. Rank Boca Raton before Boca Grande. Ambiguous, missing or unknown FIPS blocks county dispatch. Unknown terms stay literal. Hide GitHub, ORCID and DEV in default previews, calls, cache and pivots. An explicit @handle reveals eligible handle providers. Exact provider intent reveals only that provider. Independent GitHub, ORCID and DEV opt-in flags require explicit selection and typed input. ORCID takes an entered iD. No handle fan-out.

Separate leads, pins and official facts. Rank with exposed weights for exact terms, locality, role and IDs, then canonical source key and record ID in UTF-8 byte order. Test accents, fullwidth FIPS, empty/missing FIPS, stable rankings, each provider flag alone and both intent paths. Inject cached developer hits and a 403 trap. Require literal fallback and zero default developer output/egress.

## V7-G2 Mainstream social nodes and verified URL pins

Connect the Dots and Evidence Board offer graph and keyboard nodes for all seven platforms below. Preview destination and quoted name with city, @handle or public affiliation using fixed site domains. Open externally on explicit click with noopener/noreferrer. Strip query operators and quotes from terms and encode them as data. Test quote/site injection. School pivots require publicly listed adult alumni/professional affiliations. Workplace and neighborhood use public organizations or coarse city context. Label shortcuts, operator observations and cited comparisons. Shortcuts confer zero evidence.

Pin Verified Public Social URL accepts HTTPS only. Exact host/path allowlist (h matches [A-Za-z0-9_.-]{1,64}):

| Host | Profile path |
| --- | --- |
| www.instagram.com | /h |
| www.tiktok.com | /@h |
| www.facebook.com | /h |
| www.linkedin.com | /in/h |
| x.com | /h |
| www.youtube.com | /@h or /channel/UC[A-Za-z0-9_-]{22} |
| www.reddit.com | /user/h |

Reject case-insensitive reserved slugs (login, accounts, explore, p, reel, reels, watch, groups, search, i, home, settings, share, help), IDN/punycode, posts, shorteners, userinfo, ports, encoded separators and traversal before normalization. Pin grammar and slugs to policy digest. Strip query/fragment, preserve path case and require signed-out observation at that exact canonical URL. Require public profile attestation even on HTTP 200. Shells/snippets fail without fetch. No embeds, unfurls, avatars, sessions or checks. Accept typed public profile observation with URL-derived locator only. Reject arbitrary values, streets, minor or sensitive identifiers. Cite exact URL, observation ID, operator source, UTC and policy version in graph, observation-time timeline and export.

Expire at UTC +168h. Refresh/revoke by immutable revision. Suppress stale dependents from display, FTS and exports. Dedup exact platform URL. No pin or handle identity authority. Per host test profile, mixed-case reserved paths, posts (including /video, /recent-activity and /shorts), profile.php, bad UC alphabet, 200 login shell, homoglyph/punycode and zero egress.

## V7-G3 Florida public records and dispatch

Manifest key is FIPS/publisher/family. Cover 67 Property Appraisers and 67 Clerks by official manual links. Only approved routes automate DOR/county searches and only for the selected county. Deed, mortgage, marriage-index and public civil/traffic docket records retain roles and date precision. Keep parcel/instrument IDs and coarse city/county situs, filing or mailing role fields. Drop street addresses. These fields confer no residence, kinship or name-change inference. Sunbiz entity/officer/agent, DBPR real estate/contractor/cosmetology/trade, FDACS Chapter 493 security.

Pin URL/params, schema/IDs, agent/robots, terms evidence/expiry, field/use rights, retention and byte/page/time caps. Unapproved routes offer official manual access only where public. Apply deny rules to live and manual input before writes. Refuse sealed/redacted fields, restricted tiers, protected persons, minors, streets and sensitive IDs. Never reconstruct suppressed fields. Research requires an operator-confirmed adult subject and lawful purpose. Keyless browser site: search only. No SERP scraping or social automation. Future index API needs separate written purpose, display/privacy, retention, cost and robots approval. Transient leads stay outside storage, dossiers, joins and models.

Pin public IP with hostname TLS. No redirects, cookies or challenge bypass. Recheck robots/policy at send. Share publisher/account and origin quota keys across routes and apply stricter limits. 1 run, 6 live/2 per key, queue 12/key and 48 total, 40 attempts incl. robots/retry, 500 rows, 35s (H1/H2/H3 at 14/10/8s + 3s closure). Precharge, persist cooldowns, deny rollback. 403 durably blocks the route until documented reapproval. 429 never retries in-run and holds max(Retry-After,60s). 500/502/503/504, timeouts and resets count as transient. Only 503 permits one seeded retry within budget. 3 transients/30s open a 60s UTC breaker with one shared probe. Other failures are unavailable. Distinguish blocked, deferred, capped, unavailable, cached, fixture, manual and genuine zero. [Florida records](https://flsenate.gov/Laws/Statutes/2026/Chapter28/All) and [FDACS](https://www.fdacs.gov/Business-Services/Private-Security).

## V7-G4 Bounded strategy and citation lock

Default $0 deterministic, zero automatic Ollama calls. Optional OpenAI key and explicit opt-in select gpt-6.1-terra. Pin expected model IDs and JSON schema digest in policy. Send fixed categories and local ordinals only. Names/queries/IDs/URLs/bodies/photos stay local. Reject wrong model ID, extra keys or repeated/out-of-range ordinals. Invalid, refused or >=6s output falls back locally. Log approved order for replay. H1 seeds, H2 corroborates, H3 expands, max two pivots each in H2/H3. Catalog operator-entered or cited prior surnames, crosswalk variants, cited business/license overlaps and G2 searches. Dedup typed keys and intersect derivation rights. Model only reorders.

Resolve only canonical subject-bound IDs or published same-subject references. Known ID/type/middle/suffix/birth year conflicts veto equal IDs. Normalize middle by NFKC/casefold/punctuation removal/space collapse and compare exactly. Collapse copy lineage first. Use an undirected simple authority graph. Join only complete cliques with degree n-1 per vertex. Otherwise output singletons ordered by UTF-8 record ID. Hash sorted IDs for stable component IDs. Social, role and similarity only compare. Atomic lines/events/edges cite field/version, publisher record ID, exact URL and UTC. Human observations cite operator source and observation ID. Cite every premise, omit invalid dependents and re-resolve on correction. Assert citation parity in SQLite, UI, Markdown and JSON.

## V7-G5 Local command center

Query, locality, preview, ranked evidence, compact source statuses, collapsed links and graph with keyboard list. Label pin/revoke/stop. Modal traps and returns focus. Glass rgba(255,255,255,0.82), navy, sky blue, visible focus, solid toggle and reduced transparency. WCAG 1.4.6 >=7:1 on actual states with glass composited over darkest/lightest backdrops and solid mode. >=8 CSS px and zero overflow at 320x800/1440x900.

Require literal Host on every route. Browser POST only to http://127.0.0.1:4319. Next strips Origin and forwarding headers and authenticates its call to 127.0.0.1:4320 with per-launch secret. Worker rejects browser Origin, preflight and forwarded authority. Owner SSE uses streaming fetch POST with 256-bit tab token in body. Persist run/epoch-bound hash only. Non-owner Stop 403 with unchanged epoch. Observer drop starts no lease. Latest owner drop expires at 2s unless valid reconnect. Epoch fences sends/commits, one terminal, bounded SSE snapshot+cursor. WAL transaction for records/FTS/results/outbox. Revoke/expire/purge atomically and recheck on read/restart/atomic export. Invalidate managed copies and clear orphan staging. Generated-ID Markdown/JSON in .runtime/dossiers. V6 local sanitized photos and manual comparison.

## V7-G6 Qualification

Freeze synthetic truth, clock, input permutations for seeds 71/99/103/222 plus reversed order, and Windows build/CPU/cores/RAM/SQLite version/page size in a hashed manifest. Each permutation yields >=9/10 top-five per cohort (trades, service, professionals, retirees), 20/20 negative/ambiguous abstentions, zero false joins and <=1/10 labeled same-subject groups entirely split. Time mixed/collision 500-row dedup and ordered output after 10 warmups, 100 runs/set. Max <250ms. Report p50/p95/max. Reject row 501. Compare component IDs and canonical export hashes across permutations. Exercise bridge, directed-star, copy/role and separate initial-vs-full veto controls.

Replay directories, at least one case per record class and every pin case. Cross every G3 denial with live mock/replay/manual. Assert pre-write exclusion and no denied data in SQLite, FTS, outbox or either export, including role text and cross-references. 30 mock 403/429/503 storms plus healthy control, 500x3/one 60s probe, 429 Retry-After 0/120, robots expiry after queueing, rollback and zero excess sends. Race 8 SSE clients, 7 forbidden Stops (403, invariant epoch/lease), owner expiry/reconnect, Stop/send/commit and export/revoke/expiry with digest recheck. Require zero late sends or stale outputs, one terminal, close p95 <=500ms, snapshot <=1s.

Reject wrong/missing worker secret, Origin, OPTIONS, forged Host/Forwarded/X-Forwarded, localhost/[::1]/lookalikes and token in URL/header. Assert 400/403, zero mutations and no SSE. Test both Chromium sizes, composited light/dark and solid contrast at every interactive state, modal focus return and malformed images. Test malformed/duplicate/extra model replies at 5.9s, timeout at 6.1s and wrong model. Test empty/non-UTF-8/100KB, valid 4096 vs 4097, U+0001/U+200B and 281 scalars, zero sends. Prove site:flsenate.gov zero automated fetch. Log command/tree/UTC/exit and SHA-256 incl. robots. Distinguish live/mock/replay/manual. Live labels require permitted live receipts.
