# PublicScope-OSINT v1.0 master plan

## Workstation and evidence

Next.js receives search and dossier requests at http://127.0.0.1:4319 and calls a Python 3.12 FastAPI service at http://127.0.0.1:4320. Both listen on IPv4 loopback. The Windows launcher owns the child processes and generates the internal shared secret. Search defaults to the offline fixture mode. Live mode transmits the normalized search terms needed by each enabled provider directly to that provider. Cached results, evidence and dossiers stay on disk locally. No advertising, tracking, hosted workspace or paid registry integration.

Every fact, including a reported subject name and each relationship edge, cites the exact HTTPS source and UTC retrieval time. Relative or co-resident labels require an explicit source statement. Mere co-ownership or co-filing is rendered with its documented role. Current address means an address is explicitly reported as current, with its source semantics preserved. A mailing, parcel or practice address alone establishes no residence. Verified evidence describes traceability to a registry record. Identity linkage remains probabilistic. Synthetic fixtures are labeled and never appear as live findings.

## Public source coverage

The five adapter families are corporations (Sunbiz, EDGAR), property (Florida Department of Revenue's county-supplied parcel layer, including Palm Beach, Broward, Miami-Dade, Orange, Hillsborough and Duval), professional identifiers/licenses (DBPR, CMS NPI, FAA, FCC), campaign finance (FEC, Florida Division of Elections) and open indexes (GitHub, ORCID, CourtListener). Provider-specific limitations appear alongside search results. Refer to the README coverage matrix for active transports, prerequisites and source-specific limitations. Where public automated access is unavailable, provide the official lookup and report the missing coverage. Do not substitute data from an aggregator. Live lookups are bounded and never imply comprehensive coverage.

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

Use rgba(255,255,255,0.82) porcelain glass, #38BDF8 and #0284C7 accents and dark navy readable text at WCAG AAA 7:1 color contrast. Provide a prefers-reduced-transparency fallback and keyboard-accessible modal provenance. Verify at 320×800 and 1440×900 with no horizontal overflow and at least 8 px between sibling controls. Include partial, empty, offline and error states. Verify search, provenance, export and launcher behavior, then archive the two three-review council passes in DEBATE_LOG.md. A comparative accuracy or performance claim requires a measured benchmark and known ground truth.
