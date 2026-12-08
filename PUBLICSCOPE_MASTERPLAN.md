# PublicScope-OSINT v1.1 master plan

## Workstation and evidence

Next.js receives search and dossier requests at http://127.0.0.1:4319 and calls a Python 3.12 FastAPI service at http://127.0.0.1:4320. Both listen on IPv4 loopback. The Windows launcher owns the child processes and generates the internal shared secret. Search defaults to the offline fixture mode. Live mode transmits the normalized search terms needed by each enabled provider directly to that provider. Cached results, evidence and dossiers stay on disk locally. No advertising, tracking, hosted workspace or paid registry integration.

Every fact, including a reported subject name and each relationship edge, cites the exact HTTPS source and UTC retrieval time. Relative or co-resident labels require an explicit source statement. Mere co-ownership or co-filing is rendered with its documented role. Current address means an address is explicitly reported as current, with its source semantics preserved. A mailing, parcel or practice address alone establishes no residence. Verified evidence describes traceability to a registry record. Identity linkage remains probabilistic. Synthetic fixtures are labeled and never appear as live findings.

## Public source coverage

The five families are corporations, parcel records, professional identifiers and licenses, election finance, and open indexes.

| Access model | Sources |
| --- | --- |
| Automated live lookup and synthetic fixtures | SEC EDGAR, Florida DOR's county-supplied parcel layer for Palm Beach, Broward, Miami-Dade, Orange, Hillsborough and Duval, CMS NPI, Florida DBPR, GitHub, OpenFEC Schedule A, ORCID expanded search, and CourtListener civil RECAP docket search |
| Official direct-lookup links and synthetic fixtures | Florida Sunbiz, Florida Division of Elections, FAA Airmen Certification, and FCC ULS |

EDGAR sends the declared research User-Agent to both SEC hosts. OpenFEC sends the public DEMO_KEY or optional OPENFEC_API_KEY through the documented X-Api-Key header. ORCID and CourtListener accept optional public-read credentials via ORCID_ACCESS_TOKEN and COURTLISTENER_API_TOKEN. Robots rules, authentication, permissions and service availability still govern automated requests. Public-read credentials travel only in the applicable provider header. For a blocked source, the workstation shows the policy or service outcome and the corresponding official lookup. A successful bounded search returning zero candidates has its own status. Open-index names and civil captions are identity leads.

## Resolution

Normalize names and place names while preserving publisher text. Use deterministic Jaro–Winkler with nickname equivalence, middle compatibility, geographic alignment and age or date-of-birth brackets when supported. Combine positive and contradictory evidence into an explainable 0–100 match estimate. This score is a heuristic and has no population calibration. Use complete-link clustering with a deterministic record-key tie break. A shared street or co-officer also requires the same normalized name, locality, and a matching full middle name or birth year. Veto contradictory middle names, generations, ages, birth dates and geography. Keep low-context records separate. Add corroboration points only for distinct publishers. Preserve conflicts and describe the evidence available per candidate.

## Storage

SQLite uses WAL, foreign keys, busy timeout and parameterized statements.

| Table | Responsibility |
| --- | --- |
| queries | Search input, mode, provider outcomes and creation time |
| raw_records | Query-scoped adapter evidence, source URL and retrieval timestamp |
| resolved_entities | Query-scoped candidates with scores and explanations |
| entity_attributes | Attributed, individually cited facts linked to their raw records |
| entity_links | Typed edges supported by a raw record |
| dossiers | Local export format, exact content, entity ID and creation time |
| registry_cache | Bounded positive provider response reuse with original retrieval metadata |

A search snapshot is written atomically. Export reconstructs an already persisted candidate by ID and writes the resulting Markdown or JSON to SQLite and the local dossiers directory. Export paths derive from generated IDs. Registry data is always text, and Markdown content is escaped. Browser-origin checks, exact loopback Host checks, request size limits and an internal secret protect local state. The live transport enforces HTTPS host allowlisting, robots policy, deadlines, byte limits, throttling and no redirects.

## Interface and qualification

Use rgba(255,255,255,0.82) porcelain glass, #38BDF8 and #0284C7 accents and dark navy readable text. Verify the 7:1 enhanced contrast target on the tested text palettes and surfaces. Provide a prefers-reduced-transparency fallback and keyboard-accessible modal provenance. Include live, empty, blocked, direct lookup, unavailable, skipped, cached and offline fixture coverage states. Archive verbatim council responses in DEBATE_LOG.md.

## Mandatory release gates

- **PS1 Local operation.** Windows launcher and workstation use IPv4 loopback, a per-launch worker secret, local SQLite/dossiers, and a network-free fixture path. Live requests use fixed HTTPS hosts, checked robots policies, bounded traffic and credential headers. Runtime data and private credentials stay out of source control.
- **PS2 Declared connectors.** Eight automated adapters issue the specified policy-compliant requests and parse relevant source records under deterministic replay. Verify accessible providers with bounded live probes and record actual outcomes. Validate fallback for robots, authentication, timeouts and service errors through distinct UI coverage states. Sunbiz, Florida Elections, FAA and FCC supply official direct-lookup links plus fixtures and make no automated live requests. Blocked or unsuccessful upstream probes satisfy the corresponding fallback check only. A successful live probe may report zero matches.
- **PS3 Provenance.** Displayed and exported registry facts cite the reporting source, exact source URL, UTC retrieval time and match evidence. Preserve retrieval metadata across caching and exports, keep source semantics and distinguish fixtures and open indexes from government observations.
- **PS4 Match estimates.** Produce deterministic, explainable 0–100% probabilistic match estimates with name and nickname evidence, available middle, age and geographic context, and conservative graph linkage. Verify false-merge vetoes, same-name separation and order stability in labeled fixtures. The estimates are heuristic and uncalibrated. Comparative or population-wide performance is outside the gate.
- **PS5 Workstation UX.** All tested text palettes reach at least 7:1, with no overflow and at least 8 px clearance in tested control groups at 320×800 and 1440×900 Chromium viewports. Verify keyboard search, modal focus and dismissal, reduced transparency and truthful source badges.
- **PS6 Verification.** TypeScript, ESLint, Node tests, pytest, a production build and Chromium Playwright pass. Exercise local dossier export and publish a truthful coverage and verification record.
