# PublicScope-OSINT v3.1 verification

Implementation commit `e2faa75135a3c82199772507c69491942e77a8c0`, tested tree `62bd0fce2d3b5a72fa24296ba5f12b13b470f3d0`. Baseline v2.0 is `b632406`.
Independent v3.1 review uses exactly Rounds 31–34. Published verdicts are in DEBATE_LOG.md. Incoming reviews are evidence of independent qualification after implementation testing.

## PS1–PS4 executable receipts

~~~text
PS4 top-five recall 40/40, abstention 20/20, 0 false merges
.PS3 duplicate lineage: exact URL/UTC in raw SQLite, snapshot, JSON and Markdown; shared practice has both citations
.PS1/PS2/PS4 offline smart first_name: pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart last_name: pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart full_name: pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart handle: pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart keyword: pre-result SSE, authenticated POST, ranked grounded citations
.PS2 streaming receipt delivered while second provider pending; Stop committed partial snapshot
.PS1/PS4 model inputs are anonymous ordinals/categories; invented IDs fall back; accepted output preserves vetoes and scores
.PS1 mocked analyst transport: loopback Ollama; opt-in OpenRouter HTTPS, zero model price, no collection and no redirects
.PS2 mock receipts: 67 DOR codes; two typed parcels, one DBPR license, one Schedule A row without street; key only in header
~~~

~~~text
PS2 SSE UTF-8 framing, pre-result hit receipt and missing-terminal rejection passed
~~~

Coverage exercised in the full suites includes worker Host and secret, browser Origin, body/format/generated-ID guards, test-only cookie rejection and allowlist, stop-before-start, H2/H3 cancel and deadline, replay cache/purge/expired edge parity, Schedule A redaction and transient Brave mocking. OpenRouter model provider defaults to off. Valid model output selects local evidence by ordinal and breaks ties only inside fixed tiers. Mock transport tests both optional modes.

The original 60-case fixture SHA-256 is `b39a4e04aa046af432fdd8a10fd7bd40cff41ed700f000e131c61e6db81b06ea`. Its assertions require the unique positive T00 → Filing-A10 → instrument-A10 replay and reject H3 for every other case, plus canonical reverse permutations. The independent named nickname, shared-office, duplex and duplicate truth labels were committed before v3 tuning in `01eebc24c5e2804334c785876d251926bc0c6de5` (fixture SHA-256 `1f9bb84827a3efa4e5738713a0e30cb9179e9e6a3cabb29640a3c348a1cc0a4b`). Existing resolver tests cover same-handle isolation, dependent copies, authority namespace and A–B–C bridge rejection. The candidate score has zero material effect on identity union and stays uncalibrated.

## PS2 bounded live probe stdout

~~~text
Live probe UTC 2026-12-11T01:31:15.984438+00:00
SEC UpstreamBlocked Set a monitored SEC contact address to enable EDGAR automation.
CourtListener UpstreamBlocked The provider's robots policy could not be checked (HTTP 403).
ORCID UpstreamBlocked The provider disallows automated access to this path in robots.txt.
Florida DOR UpstreamBlocked The provider's robots policy could not be checked (HTTP 403).
Wikidata UpstreamBlocked The provider disallows automated access to this path in robots.txt.
Wikipedia UpstreamBlocked The provider disallows automated access to this path in robots.txt.
OpenFEC UpstreamBlocked The provider disallows automated access to this path in robots.txt.
GitHub ('ok', 1)
DEV ('ok', 1)
DBPR Broward regional license extract ('capped', 50)
Orange County Property Appraiser ('capped', 25)
~~~

These are independent provider probes. No live three-hop chain or full legal deed history is claimed. Orange supplies parcel number and situs, not signers. The statewide route covers 67 codes when accessible. SEC uses a monitored contact in production, verified with a fixture contact in HTTP mocks. Brave requires affirmative authorization for the stated purpose and a configured key, and was tested with mocks only. Operators open social and index links manually.

## PS3 and PS5 browser receipts

~~~text
PS4/PS5 Chromium AI rank, cited co-filer pivot posts immediately; normal/hover/focus/active text min 11.23:1
PS2/PS3 Chromium surname + city, full name + city, and exact cited duplicate lineage passed
PS5 320×800 no overflow; ≥8 px search, aliases, actions, summary, cards and pivot groups; keyboard drawer return; 0 third-party browser requests
PS5 1440×900 no overflow; ≥8 px search, aliases, actions, summary, cards and pivot groups; keyboard drawer return; 0 third-party browser requests
PS1/PS2 Chromium SSE: consent preview, 2 hits before terminal event, exact queued URL and Stop partial
  ok  7 tests\e2e\workstation.spec.ts:214:3 › search, source drawer and layout at 320×800 (387ms)
  ok  8 tests\e2e\workstation.spec.ts:214:3 › search, source drawer and layout at 1440×900 (444ms)
  ok  9 tests\e2e\workstation.spec.ts:255:1 › exports Markdown and JSON and reports unavailable sources (535ms)
  ok 10 tests\e2e\workstation.spec.ts:286:1 › solid surfaces, live disclosure and loopback request validation (189ms)
  ok 11 tests\e2e\workstation.spec.ts:307:1 › keyboard search, accessibility scans, and reduced transparency (1.0s)
  ok 12 tests\e2e\workstation.spec.ts:331:1 › blocked APIs and official portal links are distinct from an empty live result (386ms)
  ok 13 tests\e2e\workstation.spec.ts:359:1 › handle-only search shows distinct public accounts and manual social links (282ms)
  ok 14 tests\e2e\workstation.spec.ts:382:3 › graph provenance and local photo export at 320px (574ms)
  ok 15 tests\e2e\workstation.spec.ts:382:3 › graph provenance and local photo export at 1440px (715ms)
~~~

~~~text
PS5 WCAG 1.4.6 min 7.03:1 across glass 0.82 over #ffffff, #38bdf8, #0284c7, #102640, #c4e6ff and solid/hover/selected palettes
~~~

Browser assertions also cover disabled analyst text, visible focus, modal focus return, OS reduced-transparency plus the manual solid toggle, axe A/AA, and local photo re-encode. Duplicate lineage includes exact primary and duplicate URLs, UTC, hash and hop/parent. The UI presents cited facts and both citations on shared practice edges. Replay and model mocks use synthetic evidence.

## PS6 fresh command receipts

~~~text
EXIT 0 | npx tsc --noEmit
EXIT 0 | npx tsc --noEmit
EXIT 0 | npm run lint
ℹ tests 9
ℹ pass 9
ℹ fail 0
EXIT 0 | npm test
93 passed, 1 warning in 13.57s
EXIT 0 | .venv\Scripts\python.exe -m pytest -q
▲ Next.js 16.5.1 (Turbopack)
✓ Compiled successfully in 221ms
EXIT 0 | npm run build
  15 passed (10.6s)
EXIT 0 | npm run test:e2e
EXIT 0 | git diff --check HEAD^ HEAD; if (0 -ne 0) { exit 0 }; git diff --check
EXIT 0 | git diff --check HEAD^ HEAD; if (0 -ne 0) { exit 0 }; git diff --check
~~~

The single pytest warning is Starlette's legacy TestClient HTTPX deprecation. The test command outputs above were recorded on the tested tree. SHA-256 of complete local command logs:
- tsc `0c54b66d10de16e4c296d1a2fce6d35a62be2bb13b3a2bdc72ccafce079218fb`
- lint `738ca480f01e7191b5f2879d118bda4100afbda39b0dcd23d2b8bd0de5596aee`
- node `f5f9deeb6b0efcd69d98798723352e1821585a88f154456348b4d4eda71feec7`
- python `a49346095e9950189cf30946f9792a9a4a6f9a45c2892a46560191fe1da6036d`
- gate-py `24bc48b6b63297c6ddcdfe7a237ab0a7f72031c4a21d7b682916c102ed34eb74`
- build `79d0bc9a57659dbf855477ba57127df20358447634fb8cff3640829eb9ff78bf`
- chromium `cbf3962642e33ca48d3ab30ff8f9b6d640452fd117eb602c018794b6740e21a4`
- diff `c967b5616e7d33f71bdd2e2c211c53d10e2ad826d078e5e4deb247892756af8b`
- live `3b199304043268996fe8e5b0cadfdcddd2d0aad45b76fdbdc06596af2decb712`

## Follow-up receipts

This section was appended after the council submitted its verdicts. It records the fresh verification of the follow-up implementation.

~~~text
f9eada11a5ff3d20ea6b5df5d2e8e83380435afc 961e64b133625db4d26d59418640fdd5d473448d
PS4 top-five recall 40/40, abstention 20/20, 0 false merges
.PS3 duplicate lineage: exact URL/UTC in raw SQLite, snapshot, JSON and Markdown; shared practice has both citations
.PS1/PS2/PS4 offline smart first name + city: expected locality, pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart last name + county FIPS: expected locality, pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart full name + ZIP5: expected locality, pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart exact handle: expected locality, pre-result SSE, authenticated POST, ranked grounded citations
.PS1/PS2/PS4 offline smart parcel keyword: expected locality, pre-result SSE, authenticated POST, ranked grounded citations
.PS2 nickname selection: Bob, Robert preview; deselecting Robert removes the alias lead and reselecting restores it
PS3 AI rationale and pivot record ID, source URL, UTC and field parity: SQLite attributes and entity, SSE, snapshot, JSON and Markdown
.PS2 streaming receipt delivered while second provider pending; Stop committed partial snapshot
.PS1/PS4 model inputs are anonymous ordinals/categories; invented IDs fall back; accepted output preserves vetoes and scores
.PS1 mocked analyst transport: loopback Ollama; opt-in OpenRouter HTTPS, zero model price, no collection and no redirects
.PS2 mock receipts: 67 DOR codes; two typed parcels, one DBPR license, one Schedule A row without street; key only in header
PS4/PS5 Chromium AI rank, cited co-filer pivot posts immediately; normal/hover/focus/active text min 11.23:1
PS2/PS3 Chromium surname + city, full name + city, and exact cited duplicate lineage passed
PS5 320×800 no overflow; ≥8 px search, aliases, actions, summary, cards and pivot groups; keyboard drawer return; 0 third-party browser requests
PS5 1440×900 no overflow; ≥8 px search, aliases, actions, summary, cards and pivot groups; keyboard drawer return; 0 third-party browser requests
PS1/PS2 Chromium SSE: consent preview, 2 hits before terminal event, exact queued URL and Stop partial
PS3 Chromium AI rationale and pivot cards match JSON citations with exact URLs and UTC; Markdown retains pivot record and field
PS2 SSE UTF-8 framing, pre-result hit receipt and missing-terminal rejection passed
PS5 WCAG 1.4.6 min 7.03:1 across glass 0.82 over #ffffff, #38bdf8, #0284c7, #102640, #c4e6ff and solid/hover/selected palettes
ℹ tests 9
ℹ pass 9
ℹ fail 0
94 passed, 1 warning in 13.95s
  15 passed (11.0s)
EXIT 0 | npx tsc --noEmit
EXIT 0 | npm run lint
EXIT 0 | npm test
EXIT 0 | .venv\Scripts\python.exe -m pytest -q
EXIT 0 | .venv\Scripts\python.exe -m pytest -q -s tests/test_discovery.py::test_frozen_40_plus_20_benchmark_and_permutations tests/test_smart_analyst.py
EXIT 0 | npm run build
EXIT 0 | npm run test:e2e
EXIT 0 | git diff --check b632406 HEAD
EXIT 0 | git diff --check
~~~

SHA-256 of complete follow-up command logs:
- tsc `822ee1aac99e7527b2cd005c704c7ff868c73930277e5451773320fd8b869b93`
- lint `738ca480f01e7191b5f2879d118bda4100afbda39b0dcd23d2b8bd0de5596aee`
- node `53ea778c85acb2854530c2ee098982c3983c2e73f7af88a7df7947e6bd6f6743`
- python `d06e6027fef45f3a5eba111dee1a14ffc44af4308364616cef004ba88a23adc6`
- gate-py `6e19ab54708e56f0e243c9069adccb201245471bc5336aed78d589fca8b4a367`
- build `d0ae952cc2a858dc8c14691d0bceb5997d04b4f03d7de98a7cb29f8a2d9cca8f`
- chromium `14e093ae8659b3b8ff27897a8b112533f42225ba083a5dc26dc9b12f7d7574bc`
- diff-range `d3ad5d03083fdaea5021c900ca0734ffe6b41de363ef70557ca8dad73d5e11a2`
- diff-worktree `581612e340ad9776cf39edc8c0178c2834ba2f685b8ad9e27ae0cbe971a559bf`
- tree `061c5084659af7eab3e43ad2a153e408cb27a5330d0c343c0ba87cc39d4baca8`
