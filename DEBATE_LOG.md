# PublicScope-OSINT v1.0 council record

The council completed exactly six reviews on December 7, 2026 Eastern time. **Unanimous 10.0 / 10 sign-off was not achieved.** Public source publication records a tested local workstation with partial live registry coverage. Total OpenRouter review charges reported by the provider were USD 0.1084637. The workstation has no paid registry dependencies.

| Round | Reviewer | Model | Score | Submission characters | UTF-8 bytes |
| --- | --- | --- | --- | ---: | ---: |
| 1 | sonnet | `anthropic/claude-sonnet-5.5` | 4.8 / 10 | 5847 | 5847 |
| 2 | neon | `google/gemini-4-neon` | 6.8 / 10 | 5837 | 5837 |
| 3 | deepseek | `deepseek/deepseek-v4.1-flash` | 6.0 / 10 | 5825 | 5825 |
| 4 | sonnet | `anthropic/claude-sonnet-5.5` | 5.4 / 10 | 6388 | 6394 |
| 5 | neon | `google/gemini-4-neon` | 6.2 / 10 | 6378 | 6384 |
| 6 | deepseek | `deepseek/deepseek-v4.1-flash` | 6.8 / 10 | 6366 | 6372 |

## Qualification evidence

- The local verification commands ran on Windows. TypeScript, ESLint, four Node tests, 28 pytest tests, the production build and five Chromium Playwright tests exited 0. Playwright verified the tested control groups at 320x800 and 1440x900, keyboard search and modal focus, reduced transparency and both downloads. The exercised results and drawer passed axe WCAG 2/2.1 A/AA checks. The palette tests measured at least 7:1 on the tested backgrounds.
- The Windows PowerShell launcher started both loopback services and returned three candidates for the synthetic sample. A second launch reported the occupied port, and Ctrl+C left both ports free. The workspace runtime ACL granted the owner, Administrators and SYSTEM access. The npm production audit found zero reported vulnerabilities and pip check found no broken dependencies.
- Live probes returned 12 NPI records, two GitHub profiles, one DBPR auctioneer record and 12 DBPR electrical contractor records. Live Florida county roll requests on December 8 UTC returned 12 cited rows each for Palm Beach, Orange, Hillsborough and Duval, and zero rows for Broward and Miami-Dade in the bounded probe. No returned rows were outside the requested county.
- Sunbiz returned an interactive browser challenge. SEC EDGAR returned HTTP 403. The Florida Elections contribution query returned HTTP 502. OpenFEC disallowed the API path in robots.txt. FAA, FCC, ORCID and CourtListener are available by manual links and synthetic fixtures. The workstation surfaces those source limits and preserves exact fetched URLs, UTC timestamps and response digests for successful requests.
- Pass-one changes required more corroboration for address and co-officer merges, added generation suffix vetoes, limited scoring bonuses to distinct publishers, and measured clustering permutation stability. The labeled synthetic check recorded two correct links, zero false links and three missed links over 28 pairs. It provides no external accuracy benchmark.
- Pass-one changes also added a cache/SQLite/export provenance invariant, keyboard and accessibility tests, fixed-size worker secret comparison, controlled storage-lock and provider cooldown responses, and pinned runtime dependency versions. Full WCAG AAA conformance, screen-reader behavior, abrupt power-loss recovery and superiority to TruePeopleSearch were outside the verified evidence.

The responses below preserve the provider's returned text verbatim.

## Round 1 - sonnet

Pass 1. OpenRouter response `gen-1796692030-zycW74Mup4zULuZYRuJt`, received 2026-12-08T01:07:22.255Z. Score 4.8 / 10.

**Verdict: strong local-boundary design with sound honesty, but mandatory gates are incomplete, so it cannot approach 10.**

**Supported by evidence**
- The loopback, secret, Host, Origin, body-bound and CSP design is well specified, and Playwright probes forged origin, missing secret and oversized body.
- Source outages are separated from zero-hit and skipped results, and OpenFEC robots denial is honored. Both are good trust behavior.
- Resolution is deterministic, uses veto rules, and makes no calibrated-probability claim.
- Live evidence is real for three families only: DOR parcels (12 rows), NPI (12 records) and GitHub (2 profiles), from one bounded smoke run.

**Incomplete mandatory gates**
1. **Source coverage fails the "five live + fixture adapter families" requirement.**
   - Sunbiz was blocked by a browser challenge, EDGAR returned 403, Florida Elections returned 502, and OpenFEC was denied by robots.
   - FAA, FCC, ORCID and CourtListener are manual lookups with synthetic fixtures only, so there is no automation.
   - DBPR has only format verification and no stated live search result.
   - The named source set is therefore mostly unproven live. The six-county claim comes from a single DOR roll, with no per-county evidence. Do not read a missing result as an absence of records.
2. **Provenance is only partly evidenced.** The live smoke shows parsing, but I see no demonstration that every live fact stores its exact detail URL plus a UTC timestamp. The detail/retrieval URL split is a new ambiguity, and the cache "preserving original UTC metadata" needs a test.
3. **Resolution is unvalidated.**
   - There is no benchmark, and no tests are listed for the audited false-merge scenarios (shared business or mailing address, ordering uncertainty).
   - The weights are arbitrary. Adding +4 per linked record risks circular reinforcement.
   - Complete-link with a veto is sensible, but it has not been shown against adversarial common names.
4. **UX/accessibility is under-proven.**
   - The ≥7:1 Node ratio check is explicitly not an AAA audit.
   - The clearance tests cover named groups only, not every interactive control.
   - There is no evidence of keyboard-only flow, screen-reader checks, zoom or reflow, reduced transparency, or contrast over real blurred backgrounds, which is the glass UI's weak point.
5. **Security gaps in the evidence.**
   - There is no evidence of a launcher test (secret generation, hidden children, shutdown ownership, dependency install integrity).
   - There is no dependency pinning or lockfile audit, and no SSRF/DNS-rebinding analysis of the Host whitelist, since redirects are blocked but resolved IPs are not mentioned.
   - Local files and SQLite hold sensitive person-linked data with no stated ACLs, retention or deletion path.
   - A secret passed to child processes via environment or command line can leak on Windows, and the launcher design does not say which is used.
   - Markdown export escaping is claimed but not fuzzed against injected scraped content.
6. **Process gaps.** The "two 3-model passes" requirement is only at pass 1, and the review is unreproducible without the code or logs. All test data is synthetic, so the tests prove parser logic but not live-site behavior.

**Fixes before Pass 2**
- Run a per-source live matrix recording status (success, zero-hit, blocked, error) with a timestamp for every named source and county, and retain the redacted logs.
- Add an automated provenance invariant: no fact is persisted or exported without a URL and a UTC timestamp, including on cache hits.
- Build a labeled synthetic adversarial set (common names, shared addresses, nickname collisions) and publish its false-merge rates.
- Run axe plus manual keyboard and screen-reader passes, and add a per-control clearance sweep and a forced-colors/reduced-transparency mode.
- Test the launcher (secret handling, orphan processes, port conflicts) and add a lockfile and dependency audit.
- Set restrictive ACLs on the data directory and add a purge function.
- Fuzz the Markdown and JSON exports with hostile strings.
- Re-resolve the IP at connection time to block private ranges.

Score: 4.8 / 10

## Round 2 - neon

Pass 1. OpenRouter response `gen-1796692043-NDmHGa5XMwcwo31kMDwo`, received 2026-12-08T01:07:44.210Z. Score 6.8 / 10.

PublicScope-OSINT v1.0 demonstrates strong local workstation engineering, disciplined security boundaries, and transparent provenance. Separating source outages, robots-disallowed states, and skipped adapters from zero-hit results is methodologically sound, and refusing to present heuristic scores as calibrated probabilities avoids a common OSINT failure mode. However, from a quantitative entity-resolution and source-coverage standpoint, several mandatory gates remain incomplete.

### Entity Resolution: False Merges, Uncertainty, and Reproducibility
* **False-Merge Vectors**: Permitting merges on matching `street + locality` (alongside name similarity) creates a high false-merge risk for same-name individuals sharing a business suite, registered agent, commercial mail receiving agency (CMRA), or multi-generational household (e.g., Jr./Sr. when DOB or middle name is absent in one source). Complete-link clustering limits transitive chaining, but it does not prevent direct pairwise false merges at shared non-residential addresses.
* **Clustering Reproducibility**: Complete-link clustering is order-dependent when candidate pairs have tied or competing scores near the merge threshold. Without an explicit canonical tie-breaking rule (e.g., sorting pairs by descending score, then lexicographical record IDs) and permutation-invariance tests, cluster assignments may drift across runs or query orders.
* **Evaluation Limits**: No quantitative resolution metrics (precision, recall, pairwise F1, or false-merge rate) are reported. While external ground-truth benchmarks are unavailable, the current 26-test pytest suite does not establish empirical error bounds for the `.79`/`.86` similarity floors or the signed penalty weights.

### Coverage and Verification Gaps
* **Live Source Coverage**: Only 3 named sources (FL DOR parcel roll, CMS NPI, GitHub) produced live smoke records. Four required sources (FAA, FCC, ORCID, CourtListener) are unautomated (manual lookup + synthetic fixtures only). Sunbiz (bot challenge), EDGAR (403), FL Elections (502), and OpenFEC (robots disallow) yielded no live data, and DBPR CSV adapters lack live smoke evidence.
* **UX/Accessibility**: Core contrast ratios (≥7:1) and viewport clearance (≥8px at 320×800 and 1440×900) are verified, but the audit notes this is not a full AAA conformance check across all interactive states.

### Concrete Fixes Before Pass 2
1. **Enforce Deterministic Clustering**: Implement canonical tie-breaking in complete-link clustering and add pytest permutation tests (shuffling input record order) asserting identical cluster outputs.
2. **Harden Address-Based Merges**: Restrict `street + locality` merges when the semantic label is `mailing` or `practice`, or when an address matches a PO Box/CMRA/high-density pattern, requiring an additional corroborating attribute (middle name, age, or stable ID).
3. **Add a Synthetic Adversarial ER Benchmark**: Create a labeled fixture dataset with hard negatives (homonyms, shared business addresses, Jr./Sr., missing middle/age) and report precision, recall, and false-merge rate in CI.
4. **Close Live-Source Gaps**: Investigate EDGAR’s 403 (verify compliant `User-Agent` header), run a live smoke for DBPR CSVs, and implement automated public API/bulk adapters for FAA, FCC, ORCID, and CourtListener where permitted by robots/ToS—or formally descope them.
5. **Expand Contrast Verification**: Extend automated contrast checks to focus, hover, disabled, and error states.

Score: 6.8 / 10

## Round 3 - deepseek

Pass 1. OpenRouter response `gen-1796692065-jwlqfQcyPYZlpCsyUeNv`, received 2026-12-08T01:07:46.357Z. Score 6.0 / 10.

# Chaos/Edge-Case Review — PublicScope-OSINT v1.0 (Pass 1)

**Live vs synthetic.** Only 3 families have live evidence (DOR parcels, CMS NPI, GitHub). EDGAR (403), Sunbiz (challenge), FL Elections (502), OpenFEC (robots-denied) are grounded outages — correctly separated from zero-hits. FAA/FCC/ORCID/CourtListener have **no automation**, only manual fixtures. "Five live adapter families" is not met; call it 2 live (DOR, NPI) + 1 partial (GitHub) + 1 denied + 2 blocked + 4 fixture-only.

**Gates not closed:**
- Source coverage: 4/11 named families non-live.
- Provenance: URL+UTC asserted, but no re-fetch/idempotency check that stored observation bytes match the cited timestamp on retry.
- Resolution: no false-merge rate measured; 4 pts/linked-record cap +9:/−30 middle asymmetry unvalidated against even a small labeled set.
- AAA: only 4-token ratio test, not full audit.
- No benchmark, so accuracy claims unverifiable.

**Chaos/edge faults to fix pre-Pass 2:**
1. **Retry storm:** 1 s/1 host + bounded deadline but no jittered exponential backoff or circuit-per-host state persisted across searches → a flapping host will burn the 32 s worker deadline silently.
2. **Cache poisoning window:** 15-min cache keyed by source only — define key including query+params+adapter version, else stale zero-hits mask later success.
3. **Atomic rename:** assert same-volume temp dir + fsync on file and directory; otherwise partial dossier on crash.
4. **Secret compare:** `compare_digest` on ASCII is fine — also confirm length-hiding (pad) and reject empty secret before compare.
5. **Host whitelist:** exact-Host middleware must normalize trailing dot, case, and IDN/punycode; also reject `X-Forwarded-Host`.
6. **Concurrency:** WAL + one transaction/search — define writer lock timeout and busy-retry, else 5 concurrent searches → SQLITE_BUSY surfaced as 500.
7. **Deadline math:** 32 s worker vs per-source crawl delays x 6 counties + NPI + GitHub — show worst-case budget; sources will be skipped, so surface "skipped-by-budget" distinctly from timeout.
8. **fixtures vs live:** tag every persisted observation with `mode=live|fixture` and never let a fixture row satisfy a provenance replay assertion.
9. **Veto false-positives:** known-middle veto can merge nothing when middle missing → add explicit "unknown" state, don't treat absent as conflict.
10. **Clock:** timestamp from `time.time_ns()` UTC monotonic ordering even if system clock steps back.

**Verdict:** Architecture/security posture credible; coverage, resolution accuracy, and resilience-under-chaos gates are **not** evidenced. Score reflects partial mandatory-gate completion.

Score: 6.0 / 10

## Round 4 - sonnet

Pass 2. OpenRouter response `gen-1796692394-88eZVRSNgjq9hOVIbSzS`, received 2026-12-08T01:13:25.223Z. Score 5.4 / 10.

**Verdict: a well-hardened local candidate with honest disclosures, but it does not meet the mandatory gates. Several are explicitly unmet.**

**Unmet mandatory gates**
- **Live coverage.** The requirement is five fully live+fixture families. The evidence shows:
  - Live and cited: six county DOR probes (Broward and Miami-Dade returned 0, which does not mean no records), NPI, GitHub, and two DBPR extracts.
  - Blocked live: Sunbiz (browser challenge), EDGAR (403), Florida Elections (502 or challenge), and OpenFEC (robots disallow, correctly respected).
  - Manual links plus fixtures only: FAA, FCC, ORCID, CourtListener.
  - So corporate, campaign-finance and court/identity families are not live, and at most one or two families are substantially live. Fixtures cannot substitute for live evidence.
- **Accessibility.** AAA 7:1 is verified only as palette arithmetic at controlled backgrounds. Glass over arbitrary content, focus indicators, and states beyond those exercised are not proven. The axe scan covers only WCAG A/AA. No screen reader testing was done. The user's "AAA" claim is unsupported beyond contrast.
- **Layout and controls.** Playwright covers Chromium only, at two viewports, and the 8 px clearance checks apply to "tested groups", not to all controls.
- **Launcher.** One real PowerShell run succeeded, with a port-conflict case and Ctrl+C cleanup. There is no evidence on a clean machine, on non-default PowerShell policy, after a crash, or for the ACL behavior under failure.
- **Exceed TruePeopleSearch.** There is no measured comparison, so this objective is unmet. Coverage of person-oriented data is also narrower, since registries are not residence data.

**Security and evidence strengths, and their limits**
- The local boundary is well designed: exact Host and internal header, Origin rejection, hashed constant-time secret compare, env-only token, restricted ACL, nonce CSP, no redirects, fixed HTTPS allowlist, robots and rate handling.
- Provenance includes URL, UTC time and SHA256, with pytest checks across cache, SQLite and exports. Only the live families that actually ran can claim this against real responses.
- Gaps:
  - No formal DNS pinning, so a rebinding or resolution race remains theoretical.
  - Export and SQLite are not atomic under power loss, and no crash audit was done.
  - The 28 pytest tests are largely synthetic, and no live-response replay fixtures from the blocked sources are shown.

**Entity resolution**
- The post-Pass-1 fix is sensible: veto rules, deterministic ordering, and ambiguous clusters kept separate.
- The evidence is weak. There are 8 synthetic records and 2 true-positive pairs, so precision of 100% has a tiny denominator. Recall is 40% with 3 false negatives, and there is no calibration or external benchmark. The confidence ranking is explicitly heuristic. Permutation invariance across 20 shuffles is a good property, but it is not accuracy.
- Over-splitting is the safer failure, but 40% recall is a usability weakness.

**Trust claims**
- The disclosures are candid: zero hits are not treated as absence, NPI is not license verification, and mailing address is not residence. This is a real strength.
- The UI must present these caveats consistently. That is not demonstrated beyond the tested states.

**Verification**
- Passing items: build, tsc, lint, 4 npm tests, 28 pytest, 5 Playwright, zero npm audit findings, and a clean pip check.
- Test counts are modest relative to the scope.

**Net:** The security posture and honesty are strong, but live coverage across the required families, AAA, cross-browser and screen-reader evidence, and the comparative objective are open. A 10 is unsupported.

Score: 5.4 / 10

## Round 5 - neon

Pass 2. OpenRouter response `gen-1796692405-J9zuDW7f6llKKd8DQmbY`, received 2026-12-08T01:13:44.394Z. Score 6.2 / 10.

### Quantitative Entity-Resolution Assessment
Pass 2 meaningfully reduces false-merge risk. Requiring exact canonical given/surname (post-nickname normalization), locality, and either matching full middle name or birth year—backed by hard vetoes on generation suffix, middle name, location, and age/DOB—addresses prior shared-address conflation. Complete-link clustering with canonical tie-breaking and separation of ambiguous clusters is sound, and 20/20 permutation invariance demonstrates deterministic reproducibility. Separating conflicting residences, refusing to equate business/mailing addresses with residence, and requiring explicit evidence for household links are appropriate uncertainty controls.

However, quantitative validation remains severely underpowered:
* **Evaluation Limits:** The adversarial suite is only 8 synthetic records (28 pairs: 2 TP, 0 FP, 3 FN). Reporting 100% precision on two linked pairs alongside 40% recall provides minimal statistical power and highlights a steep precision–recall tradeoff.
* **Calibration & Generalization:** Confidence scoring (capped at +12 for distinct publishers) is explicitly heuristic with no population calibration, no external benchmark, and no precision/recall measurement on live registry records.

### Live Source Coverage & Unmet Gates
The declared gate requires 5 fully live+fixture registry families. Live automation falls well short:
* **Corporate (0% live):** Sunbiz (browser challenge) and EDGAR (403, including bulk archive) are blocked.
* **Elections (0% live):** Florida Elections (502/challenge) and OpenFEC (`robots.txt` disallow) return no automated live data.
* **Licensing & Public Profiles (partial):** CMS NPI, GitHub, and two DBPR extracts are live, but FAA, FCC, ORCID, and CourtListener remain manual links with fixtures only.
* **Florida Counties (partial):** Four counties returned bounded samples (12 rows each); Broward and Miami-Dade returned 0 rows. As correctly noted, zero hits do not imply no records, but live extraction for those two counties remains unverified.
* **Comparative Objective:** The explicit goal to exceed TruePeopleSearch has no measured comparison.

### Architecture, Provenance & UX Verification
Engineering hygiene and local verification are strong. Per-attribute canonical URL, fetch URL, UTC timestamp, and SHA256 digest preservation are tested across cache, SQLite, and Markdown/JSON exports. Security controls (strict HTTPS allowlist, rate limits, robots compliance, constant-time token auth, CSP, WAL busy handling, atomic staged exports with honest power-loss caveats) are well evidenced.

Windows 11 verification is substantially improved: the PowerShell launcher provisions dependencies, runs both loopback services, detects port conflicts, and cleans up on Ctrl+C. Build/test suites (`tsc`, `lint`, 4/4 Node, 28/28 pytest, 5/5 Playwright at 320×800 and 1440×900 with ≥8 px clearance and native dialog Escape/focus) pass. Remaining minor UX/ops gaps include the lack of a full WCAG AAA or screen-reader audit (only A/AA axe scans and controlled-background 7:1 palette checks exist), no DNS pinning, and no abrupt crash/power-loss verification.

Overall, PublicScope-OSINT v1.0 is a disciplined local prototype with solid provenance and conservative ER guardrails, but it fails core live-coverage gates and lacks statistically meaningful ER benchmarking.

Score: 6.2 / 10

## Round 6 - deepseek

Pass 2. OpenRouter response `gen-1796692425-8VUpw12k9X6HuQqVkk7i`, received 2026-12-08T01:13:46.774Z. Score 6.8 / 10.

As chaos/edge-case reviewer, the candidate is materially stronger than Pass 1, but several mandatory gates remain unproven or partially scoped.

**Fault/retry/limits**
- 429/5xx cooldown and bounded connection/body/deadline behavior are specified but not demonstrated under injected slow, truncated, malformed, redirect, TLS-failure, DNS-failure or partial-body conditions.
- Cache key includes provider+normalized query, but no evidence of collision, stale-eviction, corrupted-cache or clock-skew handling. SHA256 storage is tested for preservation, not tamper/detection.
- SQLite WAL + 503/Retry-After is described; no concurrent-writer, lock-storm, disk-full, corrupted-WAL or recovery test shown.
- Atomic file export is tested only for ordinary exceptions; power-loss/interleaving across SQLite+filesystem is explicitly not guaranteed. That is an accepted residual risk, not a passed gate.

**Conflicting/unavailable data**
- Live gaps are honest: Sunbiz/EDGAR corporate blocked, Florida Elections unavailable, OpenFEC robots-disallowed, FAA/FCC/ORCID/CourtListener fixtures-only. Requirement says “5 fully live+fixture registry families”; only partial live coverage is evidenced. This is an unresolved mandatory gate.
- Zero-hit disclaimers exist, but no evidence that UI/export surfaces “source unavailable” distinctly from “no match” across every provider.

**Resolution edge cases**
- Synthetic adversarial data is 2 TP, 0 FP, 3 FN, 40% recall on 28 pairs. This shows strong precision under one small synthetic set, but no population calibration, no external benchmark, no measured TruePeopleSearch comparison. Nickname/middle/birth-year vetoes are plausible but unvalidated on real conflicting records.
- “Distinct publishers” bonus capped at 12 is heuristic; no evidence of publisher-identity collision or syndication false diversity. Same-source stable ID as evidence is reasonable but could still cluster non-identical persons if registry IDs are reused or mis-keyed.
- Conflicting residence display is correct; co-owner/officer role preservation is stated but not adversarially verified.

**UX/verification**
- Playwright 5/5 at 320×800 and 1440×900, axe zero violations, ≥7:1 contrast, native drawer focus/Escape, Windows PowerShell launcher with port-conflict and Ctrl+C cleanup are good scoped evidence.
- Still missing: screen-reader audit, full AAA across all states, crash/power-loss audit, DNS pinning. Requirements explicitly mention AAA 7:1 and native provenance drawer; contrast met, but “full AAA” is not.

**Score rationale**
Mandatory gates not fully evidenced: all five families live, corporate/EDGAR/elections/FEC live paths, formal DNS pinning/full AAA/screen-reader/crash audit, measured resolution calibration. Synthetic precision cannot substitute for live coverage.

Score: 6.8 / 10


# PublicScope-OSINT v1.1 council record

**Unanimous sign-off on the first pass.** Sonnet, Neon and DeepSeek each awarded 10.0 / 10 with zero mandatory blockers under PS1-PS6. The council closed at Round 9 and used three of the six authorized v1.1 slots. The reviewed source tree was `9935658a4c62295c0924caf09f4a52d48207f022` from baseline `b45dc7d`. The reported review charges were USD 0.05319823.

| Round | Reviewer | Model | Score | Submission characters | UTF-8 bytes |
| --- | --- | --- | --- | ---: | ---: |
| 7 | sonnet | `anthropic/claude-sonnet-5.5` | 10.0 / 10 | 10253 | 10261 |
| 8 | neon | `google/gemini-4-neon` | 10.0 / 10 | 10243 | 10251 |
| 9 | deepseek | `deepseek/deepseek-v4.1-flash` | 10.0 / 10 | 10231 | 10239 |

## v1.1 qualification evidence

- TypeScript, ESLint, five Node tests using the built-in test runner, 46 pytest tests, the production build and six Chromium Playwright tests all exited zero. The tested 320x800 and 1440x900 control groups retained at least 8 px clearance and the tested text palettes reached 7:1. Browser checks covered provenance focus and Escape, keyboard search, reduced transparency, distinct coverage badges, and both dossier downloads.
- The Windows launcher brought up both services on 127.0.0.1. A fixture search returned three candidates, a competing launch correctly rejected its occupied port, and Ctrl+C released both listeners.
- Live requests returned two cited SEC ownership forms using the declared contact User-Agent, 12 cited records each in the tested Palm Beach, Broward, Orange, Hillsborough and Duval searches, and zero in the tested Miami-Dade search. CMS NPI returned 12 cited records. DBPR returned one auctioneer and 12 electrical contractor records. GitHub returned two public profile leads. County counts came from bounded sample searches.
- OpenFEC and ORCID robots policies disallowed their requested API paths. CourtListener's robots check returned HTTP 403 and the client failed closed. All three requested API clients passed deterministic request and parser replay. The workstation distinguishes those outcomes from successful zero-hit searches and links to the official lookup. Sunbiz, Florida Elections, FAA and FCC are official direct-lookup links with offline fixtures.
- EDGAR ownership details cite the reporting XML, while filing date, form and accession cite the SEC submissions response. Cache and export tests preserve exact URLs and UTC retrieval metadata, reject changed payloads and recover cleanly from injected write failures. The added labeled 96-record synthetic evaluation found 36 correct links, zero false links and 24 missed links across 336 pairs. The match percentages remain heuristic estimates.

The review responses below are the verbatim returned text.

## Round 7 - sonnet

Pass 1. OpenRouter response `gen-1796693996-ilS9f3JgRHQFdoSP6XyI`, received 2026-12-08T01:40:03.351Z. Score 10.0 / 10. Mandatory blockers: none.

Review against declared gates only (baseline b45dc7d; tree 9935658a).

**PS1 Local operation: pass.** The launcher binds IPv4 loopback only (ports 4319 and 4320), and a second launch is rejected cleanly. The per-launch token uses fixed-size HMAC comparison, with same-origin, exact-Host, 4096-byte and nonce-CSP controls. The fixture path asserts zero HTTP calls. Live code enforces an HTTPS host allowlist, trust_env=False, no redirects, robots preflight, spacing, bounds and deadlines. Failure injections (redirect, challenge, timeout, truncation, malformed JSON, 429, 503) are tested. Runtime data and environment files are ignored. The absence of DNS pinning and a crash audit is outside the gate.

**PS2 Declared connectors: pass.** All eight adapters have replay-tested requests and parsers. Credentials appear only in headers, and robots requests carry none. The live probe outcomes are recorded: SEC, county rolls, NPI, DBPR and GitHub succeeded with cited matches. Miami-Dade returned a successful 0, which is a valid outcome. OpenFEC and ORCID were blocked by robots, and CourtListener's robots.txt returned 403 and failed closed. These three satisfy only the fallback check, which is what PS2 requires of them. Browser coverage tests show distinct states for Direct lookup, Blocked, Service unavailable and No matches. Sunbiz, Florida Elections, FAA and FCC are direct-lookup only, with links and fixtures and no automated requests.

**PS3 Provenance: pass.** Facts carry provider, exact URL, UTC time, match evidence and a SHA256 for live responses. Metadata is preserved across SQLite and both exports. Fixtures are labeled synthetic, open indexes are distinguished from government observations, and address semantics are kept. Cache validation and the rollback tests are present.

**PS4 Match estimates: pass.** The scoring is deterministic and explainable, clamped to 0–100, with veto and separation behavior and order-stability checks on labeled fixtures. The 0 FP / FN counts are fixture results, and the claims are properly scoped as uncalibrated.

**PS5 Workstation UX: pass.** Both viewports are overflow-free with at least 8 px clearance in the tested groups. Contrast is at least 7:1 on the tested palettes. Keyboard search, dialog focus and Escape, reduced transparency and truthful badges are verified. The axe run is additional evidence, and the scope is correctly limited.

**PS6 Verification: pass.** tsc, lint, Node tests (5/5), pytest (46 passed), the build and Playwright (6 passed) all succeeded. Dossier export is exercised, and the coverage and verification record is truthful and distinguishes live, replay and direct lookup.

No mandatory blockers were found. Everything in the cross-browser, full AAA, benchmark, DNS pinning and power-loss lists is optional and cannot lower the score.

Mandatory blockers: none
Score: 10.0 / 10

## Round 8 - neon

Pass 1. OpenRouter response `gen-1796694004-ocs9kuP3lZmmetAqHy0P`, received 2026-12-08T01:40:21.460Z. Score 10.0 / 10. Mandatory blockers: none.

PublicScope-OSINT v1.1 satisfies all six mandatory gates (PS1–PS6) within the declared scope. From a quantitative entity-resolution perspective, the candidate demonstrates disciplined conservatism against false merges, clear epistemic boundaries, and reproducible verification.

**Entity Resolution, False Merges, and Uncertainty (PS4):**
The matching engine is deterministic, bounded to 0–100%, and explainable at the per-fact level using Jaro-Winkler similarity alongside nickname, middle-name, ZIP/geography, and age-bracket signals. Graph linkage appropriately favors precision over recall via complete-link clustering, corroboration requirements, and explicit vetoes on contradictory middle names, geography, age, and generational suffixes. In the labeled fixture suites—28 pairs (2 TP, 0 FP, 3 FN across 20 permutations) and 336 pairs (36 TP, 0 FP, 24 FN under order reversal)—the zero false-positive rate and permutation/order stability directly satisfy the false-merge veto and reproducibility requirements. Crucially, the documentation accurately frames these scores as uncalibrated heuristics evaluated on deterministic fixtures rather than population-calibrated probabilities.

**Coverage, Provenance, and Evaluation Limits (PS2, PS3):**
Coverage reporting is transparent and avoids conflating upstream access constraints with entity absence. All eight automated connectors are verified under deterministic replay, while live probes accurately distinguish successful matches (SEC EDGAR, five FL DOR counties, CMS NPI, FL DBPR, GitHub), zero-hit bounded searches (Miami-Dade), and robots-enforced fail-closed fallbacks (OpenFEC, ORCID, CourtListener). The four direct-lookup portals (Sunbiz, FL Elections, FAA, FCC) remain strictly non-automated. Provenance is preserved end-to-end across SQLite caching and JSON/Markdown exports, retaining raw surname-first text, address semantics, UTC timestamps, exact reporting/retrieval URLs, live response SHA-256 digests, and clear separation between synthetic fixtures, open indexes, and government records.

**Local Operation, UX, and Verification (PS1, PS5, PS6):**
Loopback-only binding (`127.0.0.1`), per-launch HMAC-validated tokens, strict HTTPS host allowlists, robots preflight, and zero-network fixture isolation meet PS1. Chromium testing at 320×800 and 1440×900 confirms >=7:1 contrast on tested palettes, >=8 px control clearance, zero horizontal overflow, keyboard navigation, modal focus management, and reduced-transparency support (PS5). All required automated checks pass (`tsc`, `eslint`, Node tests, 46 `pytest` cases, production Next.js build, and 6 Playwright E2E tests) alongside dossier export and SQLite integrity tests (PS6).

*Non-blocking observation:* Future releases beyond v1.1 could optionally add calibration curves (e.g., Brier score or ECE) on an external benchmark if probabilistic calibration is ever commissioned, but this is explicitly outside PS4.

No mandatory blockers were found across PS1–PS6.

Mandatory blockers: none
Score: 10.0 / 10

## Round 9 - deepseek

Pass 1. OpenRouter response `gen-1796694022-Ma3WiQaQCOOIWxXNC7f1`, received 2026-12-08T01:40:25.430Z. Score 10.0 / 10. Mandatory blockers: none.

Independent grading pass, chaos/edge-case lens, within the v1.1 declared boundary:

**PS1 — pass.** Loopback-only binding (4319/4320), per-launch HMAC secret, same-origin worker POST with body cap, nonce CSP, no external transport in fixture mode, port-occupancy rejection, clean Ctrl+C release, and injection tests for redirect/challenge/timeout/truncation/malformed-JSON/429/503-with-Retry-After with no immediate retry and no error caching. Secret/runtime ignored. DNS pinning not a declared v1.1 gate, so its absence is not a blocker.

**PS2 — pass.** Eight adapters with deterministic replay; four portal-only providers (Sunbiz, FL Elections, FAA, FCC) supply direct links + fixtures and make no live calls. Live successes cited (SEC both hosts, multiple FL county rolls, NPI, DBPR, GitHub). OpenFEC/ORCID/CourtListener live-blocked by robots (Disallow, 403 fail-closed) — these correctly map to the "Blocked" UI state and do not fail coverage, since authorized-client behavior is replay-tested and no live rows are claimed. Zero live matches is allowed. Fallback states are distinct. No fabricated live observations.

**PS3 — pass.** HTTPS+UTC enforced; provider/reporting URL/retrieval URL/SHA256 and weighted evidence persisted; fixtures vs open-index vs government distinguished; raw surname-first preserved; cache source URL/hash/TTL verified across SQLite and both exports; rollback + locked-DB 503 verified.

**PS4 — pass.** Deterministic, explainable 0–100 with vetoes, tie-order, order reversal, shared-office 2TP/0FP/3FN and expanded 36TP/0FP/24FN suites. Heuristic, uncalibrated — comparative performance correctly out of scope.

**PS5 — pass.** Both viewports overflow-free, ≥8 px clearance, ≥7:1 on tested palettes incl. badge palettes, native dialog focus/Escape, reduced transparency, truthful badges, no axe A/AA on tested surfaces.

**PS6 — pass.** tsc 0, lint 0, jest 5/5, pytest 46, build OK, Playwright 6/6, downloads + SQLite parity, staged-diff check 0.

No named PS1–PS6 gate has concrete missing required evidence; unresolved priors (DNS pinning, superiority benchmark, full AAA) are out of v1.1 scope. Edge-case/fault injections were exercised, not asserted.

Mandatory blockers: none
Score: 10.0 / 10


# PublicScope-OSINT v1.3 council record

**Two complete 10.0 / 10 verdicts. Unanimity remains unconfirmed.** Sonnet and DeepSeek reported zero mandatory blockers and completed their scores. Neon marked all six gates passed and reported no mandatory blockers. The response hit the 2,400-token output limit and stopped at `Score: 10.`, leaving its score incomplete under the declared contract. The council stopped at Round 12. These were the three remaining slots confirmed by the operator.

The reviewed application source tree was `54190bc5e365c28115aeb7c3a8ed81208e35cebe` from baseline `bea18db`. The reported council charges were USD 0.06351296.

| Round | Reviewer | Model | Score | Finish reason | Characters | UTF-8 bytes |
| --- | --- | --- | --- | --- | ---: | ---: |
| 10 | sonnet | `anthropic/claude-sonnet-5.5` | 10.0 / 10 | stop | 9250 | 9258 |
| 11 | neon | `google/gemini-4-neon` | Incomplete | length | 9240 | 9248 |
| 12 | deepseek | `deepseek/deepseek-v4.1-flash` | 10.0 / 10 | stop | 9228 | 9236 |

## v1.3 verification evidence

- TypeScript, ESLint, six built-in Node tests, 65 pytest tests, the Next.js production build and nine Chromium Playwright tests exited zero. The exercised controls fit at 320x800 and 1440x900, retained the tested 8 px clearances and met the 7:1 palette contrast checks.
- The browser suite exercised handle-only and combined searches, manual social links, keyboard SVG provenance, local photo upload, the absence state and the side-by-side comparison, and dossier downloads. Python tests verified the actual avatar boundary and verified orientation and metadata stripping for JPEG, PNG and WebP. Photo bytes and original EXIF values are absent from exports.
- Bounded live probes returned two cited SEC filings, 12 Broward parcel records, 12 NPI records, one Florida DBPR record, one GitHub account and one DEV Community account. The cited GitHub avatar returned HTTP 200 and was sanitized into a 460x460 PNG. The browser comparison used a deterministic avatar mock distinct from that live probe.
- OpenFEC, ORCID, Gravatar, Wikipedia and Wikidata were blocked by the applicable robots directives. CourtListener's robots request returned HTTP 403 and the engine failed closed. The provider paths are replay-tested and show their fallback states. Major social media platforms use manual links only. Shared properties and professional locations remain source-backed leads. The graph requires explicit evidence to label kinship or co-residence.

The following responses are preserved verbatim, including the truncated final line of Round 11.

## Round 10 - sonnet

OpenRouter response `gen-1796695240-QiFT63xs1UOAPhhjKZrS`, received 2026-12-08T02:00:48.970Z. Recorded score: 10.0 / 10. Finish reason: `stop`.

Grading is against the declared PS1–PS6 gates only. Everything below rests on the receipts you supplied. I have not seen the repository, and I did not re-run any test.

**PS1 Local operation: pass.**
- Both listeners are on loopback, with exact Host/origin checks, allowlists and a nonce CSP on the Next side.
- The worker rejects browser Origin and forwarded Host, authenticates a per-launch secret and repeats input bounds.
- Fixture mode makes zero internet requests.
- Live requests are limited to fixed HTTPS hosts, check robots, use no redirects and are bounded in time and body size.
- A test shows the engine cannot request social hosts and that handle-mode browsers send no third-party request.
- The seven social platforms are ordinary outbound anchors that the operator opens.
- Photo bytes stay local under an ignored `.runtime/photos/` path with generated keys, and uploads never call a public service.
- The public avatar is one operator-selected GitHub or Gravatar URL, validated by provider and host/path before fetch.
- The OpenFEC DEMO_KEY is a documented public default, not a credential or social session.

**PS2 Declared connectors: pass.**
- Live probes: SEC EDGAR returned 2 cited ownership forms, Broward DOR 12/12, CMS NPI 12/12, DBPR 1/1, and GitHub and DEV each 1/1 on exact handle.
- Six providers are disclosed as blocked live: OpenFEC, ORCID, Gravatar, Wikipedia and Wikidata by robots, and CourtListener by a fail-closed 403 on its robots check.
- Replay and mock paths cover only parsing and the intended request path for those six. They are not claimed as live receipts, which is the distinction the gate requires.
- The blocked, empty, unavailable and manual states are kept distinct.
- The portal-only fixtures are Sunbiz, Florida Elections, FAA and FCC.
- External denials satisfy the fallback tests only, as the gate allows.

**PS3 Provenance and graph: pass.**
- Facts and edges carry source URL and UTC time, and every edge has a non-empty evidence list.
- Relationship labels derive from the supporting fact, and the shared-address and professional-site edges explicitly disclaim kinship and ownership inference.
- Citations and source types persist through SQLite, Markdown and JSON.
- A browser test opens an edge by keyboard and checks the exact citation and UTC time.

**PS4 Match evidence: pass.**
- The score is an explainable 0–100 heuristic and is labeled uncalibrated.
- Vetoes, conservative complete-link merging and permutation checks are retained.
- All three entry modes are tested.
- Handle-only replay keeps four same-handle accounts as separate candidates.

**PS5 Workstation and photo: pass.**
- Sanitization is tested for JPEG, PNG and WebP, with EXIF and PNG text chunks removed and orientation corrected.
- Wrong MIME, animated data and oversized uploads are rejected.
- The export test confirms no EXIF values or asset bytes appear in the metadata.
- A Chromium side-by-side comparison runs at 1440, and a 320 absence state is verified.
- 8 px spacing, no horizontal overflow at 320×800 and 1440×900, palette ratios of at least 7:1, keyboard focus and axe A/AA are all reported as covered.
- The live avatar fetch was verified separately from the mocked Chromium comparison, and the receipts keep the two distinct.

**PS6 Verification: pass.**
- tsc and lint exit 0, Node tests are 6/6, pytest is 65 passed, the production build succeeds and Playwright is 9/9.
- Coverage disclosures are truthful, and the debate log preserves the prior rounds verbatim.

**Residual observations (non-blocking, optional):**
- The pytest run has one Starlette deprecation warning.
- Several providers have no live receipt, and this is disclosed rather than hidden.

All declared gates pass with no mandatory blockers, so a score of 10.0 is required.

Mandatory blockers: none
Score: 10.0 / 10

## Round 11 - neon

OpenRouter response `gen-1796695249-C4ynwwuSXuoxPMyHZ5vT`, received 2026-12-08T02:01:12.373Z. Recorded score: Incomplete. Finish reason: `length`.

### Quantitative Entity-Resolution Review — PublicScope-OSINT v1.3

Evaluated strictly against mandatory gates **PS1–PS6** for staged candidate tree `54190bc5e365c28115aeb7c3a8ed81208e35cebe` (baseline `bea18db`), focusing on false-merge control, uncertainty representation, reproducibility, live vs. replay coverage, and evaluation limits.

---

#### Gate-by-Gate Assessment

* **PS1 — Local Operation (PASS)**
  * The loopback boundary (`127.0.0.1:4319` Next.js, `127.0.0.1:4320` FastAPI worker) with exact Host/Origin checks, per-launch worker secret, nonce CSP, and no remote image origins properly isolates local SQLite, photo, and dossier state.
  * Fixture mode makes zero network requests. Live requests enforce fixed HTTPS allowlists, `robots.txt` compliance, rate/cooldown limits, no redirects, and bounded bodies/timeouts.
  * Reference photo bytes remain local under `.runtime/photos/` with no biometric automation, embeddings, or similarity scoring; operator-selected public avatars (GitHub/Gravatar) are validated before fetch and sanitized in memory. All seven social platforms remain manual outbound links with verified zero third-party browser/engine requests.

* **PS2 — Declared Connectors & Coverage Limits (PASS)**
  * Live coverage is truthfully bounded and separated from deterministic replay: SEC EDGAR (2 cited forms), Broward FL DOR (12/12), CMS NPI (12/12), FL DBPR (1/1), GitHub exact handle (1/1), DEV Community exact handle (1/1), and one operator-selected GitHub avatar (HTTP 200, re-encoded to 460×460 PNG).
  * Six providers blocked live by `robots.txt` or HTTP 403 fail-closed (OpenFEC, ORCID, Gravatar, Wikipedia, Wikidata, CourtListener) are explicitly disclosed as blocked; mock HTTP tests exercise request/parse paths and disallow enforcement without conflating replay with live receipt.
  * Official portal-only fixtures (Sunbiz, FL Elections, FAA, FCC), blocked states, unavailable states, zero matches, and manual social links remain distinct.

* **PS3 — Provenance & Graph Semantics (PASS)**
  * Every fact and graph edge carries a nonempty evidence list with exact source URL, UTC timestamp, evidence weight, and retrieval metadata, preserved across SQLite, JSON, and Markdown exports.
  * Entity-resolution graph semantics avoid false-equivalence and kinship over-inference: co-owners/co-filers and dual-cited exact city/state/ZIP professional site associations are labeled strictly by reported source facts; shared residential address/surname is treated as a lead rather than kinship or concurrent occupancy; shared account text never implies account ownership.

* **PS4 — Match Evidence, False Merges, Uncertainty & Reproducibility (PASS)**
  * **False-merge control:** Retains Jaro-Winkler name scoring, nickname/middle/geography/age checks, explicit conflict vetoes, and conservative complete-link clustering. Exact handle is treated as sourced evidence rather than identity equivalence; handle-only replay properly separates four distinct candidate accounts sharing a common synthetic handle, and combined-mode conflicts apply a signed deduction.
  * **Reproducibility:** Deterministic ordering and labeled false-merge and permutation-invariance checks pass across all three entry modes.
  * **Uncertainty & evaluation limits:** The 0–100 score is explicitly documented as heuristic and uncalibrated rather than a calibrated posterior probability—appropriate given the absence of ground-truth labeled training corpora for calibration.

* **PS5 — Workstation & Photo Handling (PASS)**
  * Verified in Chromium across `320×800` and `1440×900` with no horizontal overflow, ≥8 px spacing on tested controls, ≥7:1 contrast on tested palettes, keyboard-accessible SVG provenance (Enter/Escape focus restoration), and axe A/AA checks.
  * JPEG/PNG/WebP orientation correction and EXIF/text-chunk stripping are verified, with raw asset bytes and EXIF absent from exports. Manual side-by-side comparison and empty/absence states render cleanly.

* **PS6 — Verification (PASS)**
  * All required checks pass cleanly: `tsc --noEmit` (0), `npm run lint` (0), Node tests (6/6), `pytest` (65 passed, 1 Starlette deprecation warning), production Next.js 16.5.1 build, Chromium Playwright E2E (9/9 in 4.8s), `pip check`, `npm audit --omit=dev` (0 vulnerabilities), and `git diff --check`.

---

#### Non-Blocking Methodological Notes (Optional)
* Because the 0–100 match score is heuristic and uncalibrated, future work (if ground-truth adjudication datasets become available) could evaluate empirical false-merge/false-split curves per connector pair to inform weight tuning. This is outside the v1.3 scope and does not affect any mandatory gate.

Mandatory blockers: none
Score: 10.

## Round 12 - deepseek

OpenRouter response `gen-1796695273-wMeauWFbDMmoMITKGBa3`, received 2026-12-08T02:01:13.143Z. Recorded score: 10.0 / 10. Finish reason: `stop`.

Mandatory blockers: none
Score: 10.0 / 10
