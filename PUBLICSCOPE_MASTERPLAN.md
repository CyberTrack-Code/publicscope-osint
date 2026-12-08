# PublicScope-OSINT v1.3 master plan

## Workstation and evidence

Next.js receives search and dossier requests at http://127.0.0.1:4319 and calls a Python 3.12 FastAPI service at http://127.0.0.1:4320. Both listen on IPv4 loopback. The Windows launcher owns the child processes and generates the internal shared secret. Search defaults to the offline fixture mode. Live mode transmits the normalized search terms needed by each enabled provider directly to that provider. Cached results, evidence and dossiers stay on disk locally. No advertising, tracking, hosted workspace or paid registry integration.

Every fact, including a reported subject name and each relationship edge, cites the exact HTTPS source and UTC retrieval time. Relative or co-resident labels require an explicit source statement. Mere co-ownership or co-filing is rendered with its documented role. Current address means an address is explicitly reported as current, with its source semantics preserved. A mailing, parcel or practice address alone establishes no residence. Verified evidence describes traceability to a registry record. Identity linkage remains probabilistic. Synthetic fixtures are labeled and never appear as live findings.

## Public source coverage

The five families are corporations, parcel records, professional identifiers and licenses, election finance, and open indexes.

| Access model | Sources |
| --- | --- |
| Automated live lookup and synthetic fixtures | SEC EDGAR, Florida DOR's county-supplied parcel layer for Palm Beach, Broward, Miami-Dade, Orange, Hillsborough and Duval, CMS NPI, Florida DBPR, OpenFEC Schedule A, CourtListener civil RECAP, GitHub, ORCID, Gravatar, Wikipedia, Wikidata and DEV Community |
| Official direct-lookup links and synthetic fixtures | Florida Sunbiz, Florida Division of Elections, FAA Airmen Certification, and FCC ULS |

EDGAR sends PublicScope-OSINT/1.3 (local-research@localhost) to both SEC hosts. OpenFEC sends the public DEMO_KEY or optional OPENFEC_API_KEY through X-Api-Key. Public profile APIs and CourtListener use anonymous requests. Robots, provider limits and access rules still apply. The coverage panel distinguishes blocked automation, unavailable service, successful zero hits, cache and official direct lookup.

## Public presence and relationships

Search by full name, public handle, or both. Exact publisher-reported handles are account evidence. GitHub, DEV and Gravatar look up exact public identifiers. Wikimedia queries exact user accounts or exact name titles/items. ORCID can look up a supplied ORCID iD or run a name search where permitted. Bio, declared location, avatar URL and websites are publisher observations. Keep independent accounts separate when a string matches without an explicit link. Open Instagram, TikTok, X, LinkedIn, Facebook, YouTube and Reddit links manually. Never scrape or prefetch those platforms, use login/session data, or automate biometric crawling.

Connect the Dots clusters edges by their documented role. Co-ownership, co-officer and co-filer edges cite the shared reporting record. Practice sites, published license addresses and published public links cite the fields that establish them. Shared-address comparisons require separate published facts and preserve each citation. Surname similarity and an address can help a user investigate a household lead. Only an explicit record supports a kinship or co-resident edge. SVG edges open provenance and the equivalent buttons expose each supporting citation.

Reference photos are bounded single-frame JPEG, PNG or WebP. Decode locally, inspect EXIF without exposing its values, respect orientation and write fresh PNG pixels under .runtime/photos/. Keep audit metadata in SQLite. Public avatars are fetched only on request from an eligible GitHub or Gravatar record over a fixed host and path. They are shown side by side for manual comparison. Exports include graph citations, handle evidence and sanitized image metadata without image bytes.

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
| reference_photos | Candidate-scoped sanitized PNG identifier and audit metadata |
| registry_cache | Bounded positive provider response reuse with original retrieval metadata |

A search snapshot is written atomically. Export reconstructs an already persisted candidate by ID and writes the resulting Markdown or JSON to SQLite and the local dossiers directory. Export paths derive from generated IDs. Registry data is always text, and Markdown content is escaped. Browser-origin checks, exact loopback Host checks, request size limits and an internal secret protect local state. The live transport enforces HTTPS host allowlisting, robots policy, deadlines, byte limits, throttling and no redirects.

## Interface and qualification

Use rgba(255,255,255,0.82) porcelain glass, #38BDF8 and #0284C7 accents and dark navy readable text. Verify the 7:1 enhanced contrast target on the tested text palettes and surfaces. Provide a prefers-reduced-transparency fallback and keyboard-accessible modal provenance. Include live, empty, blocked, direct lookup, unavailable, skipped, cached and offline fixture coverage states. Archive verbatim council responses in DEBATE_LOG.md.

## Mandatory release gates

- **PS1 Local operation.** Loopback and worker authentication protect local SQLite, photo and dossier operations. Fixture mode has no network. Live requests honor fixed HTTPS hosts, robots, transport bounds and provider access rules. Social platforms are manual links only. Reference photo bytes stay local.
- **PS2 Declared connectors.** Support name and exact handle lookup through the declared public APIs. Check response parsing under deterministic replay and probe reachable providers. Keep official portals, robots/authentication blocks, unavailable service and zero matches distinct. External denials satisfy fallback tests only.
- **PS3 Provenance and graph.** Every fact and graph edge has cited reporting evidence with exact source URL and UTC time. Verify co-owner/co-filer and professional/public-link evidence and ensure no unstated kinship or ownership inference. Preserve citations and source types across SQLite and exports.
- **PS4 Match evidence.** Keep explainable 0–100 estimates, false-merge vetoes, deterministic ordering and same-handle separation across publishers. Test all three entry modes. Scores are heuristic.
- **PS5 Workstation and photo.** Test the presence matrix, keyboard-accessible SVG provenance, local image EXIF stripping, manual side-by-side comparison and metadata export. Verify 7:1 on tested palettes and at least 8 px clearance without horizontal overflow in tested controls at 320×800 and 1440×900.
- **PS6 Verification.** TypeScript, ESLint, Node tests, pytest, production build and Chromium Playwright pass. Publish truthful live coverage and verbatim council receipts.
