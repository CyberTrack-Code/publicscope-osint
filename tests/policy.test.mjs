import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import test from "node:test";
import { declaredGates, lastAuthorizedRound, lifetimeCap, packet, qualificationOf, releaseRoundPlan, roundPlan,
  scoreOf, v6Council, v6Packet, v6QualificationOf, v6RoundPlan, v122Council, v122Request, v122Round,
  v12ImplementationVerdict, v133Council, v133Request, v133Round, v133Verdict } from "../scripts/council-policy.mjs";
import { discoveryVectors, handleVariants, hubTargets, indexShortcuts, publicTags, socialLinks, socialPlatforms } from "../components/social-links.mjs";
import { formatQueryField, titleCaseQuery } from "../components/query-format.mjs";
import { readSearchStream } from "../components/search-stream.mjs";

test("V13.3 council admits four bounded independent reviews in order", () => {
  const constitution = readFileSync(new URL("../AGENTS.md", import.meta.url), "utf8");
  const rounds = [103, 104, 105, 106];
  assert.deepEqual(rounds.map(round => v133Round(round).alias), ["opus", "grok", "neon", "deepseek"]);
  for (const invalid of [102, 104.5, 107]) assert.throws(() => v133Round(invalid), RangeError);
  for (const round of rounds) {
    const encoded = v133Request(round, v133Council.commit, constitution);
    const body = JSON.parse(encoded);
    assert.ok(Buffer.byteLength(encoded) < 10_000);
    assert.equal(body.max_tokens, 4200);
    assert.deepEqual(body.reasoning, { effort: round === 106 ? "none" : "low" });
    assert.match(body.messages[0].content, /Mandatory blockers: <none or list>\nScore: <X.X> \/ 10/);
  }
  assert.deepEqual(v133Verdict("Audit.\nMandatory blockers: Stale response\nScore: 8.1 / 10"),
    { score: "8.1", blockers: "Stale response" });
});

test("V12.2 council has exactly four new slots and uses the catalog-supported Neon effort", () => {
  const constitution = readFileSync(new URL("../AGENTS.md", import.meta.url), "utf8");
  const gates = Array.from({ length: 8 }, (_, index) => `V12-G${index + 1}`).join("\n");
  const rounds = [87, 88, 89, 90];
  assert.deepEqual(rounds.map(round => v122Round(round).alias), ["opus", "grok", "neon", "deepseek"]);
  for (const rejected of [13, 86, 87.5, 91]) assert.throws(() => v122Round(rejected), RangeError);
  for (const round of rounds) {
    const request = v122Request(round, gates, constitution);
    assert.ok(Buffer.byteLength(request) < v122Council.byteLimit);
    const body = JSON.parse(request);
    assert.equal(body.max_tokens, 4200);
    assert.equal(body.provider.allow_fallbacks, false);
    assert.deepEqual(body.reasoning, round === 89 ? { effort: "low" } : undefined);
    assert.ok(body.messages[1].content.startsWith("CRITICAL FORMAT RULE: Keep your audit sharp and under 240 words total"));
  }
  assert.throws(() => v122Request(87, gates + "é".repeat(5100), constitution), /UTF-8 byte limit/);
  assert.deepEqual(v12ImplementationVerdict("Audit.\nMandatory blockers: V12-G1\nScore: 7.0 / 10"),
    { score: "7.0", blockers: ["V12-G1"] });
});

test("V12 social routes keep generated years local and bio-link previews validate direct URLs", () => {
  const context = { name: "Alex Terri Example", city: "West Boca", neighborhood: "West Boca", zip: "33498",
    county: "Palm Beach", keyword: "Example LLC", from: "2025-01-01", to: "2025-02-01", year: "1989", areaCode: "561" };
  assert.equal(socialPlatforms.length, 18);
  for (const platform of socialPlatforms) {
    const { vectors, direct } = discoveryVectors(context, platform);
    assert.equal(vectors.length, 8);
    assert.ok(vectors.every(row => !row.url.includes("1989")));
    assert.ok(direct.every(row => !row.url.includes("1989")));
  }
  assert.ok(handleVariants(context, "Instagram").localYear.includes("alexexample1989"));
  const links = hubTargets("https://sample.carrd.co/",
    "https://x.com/sample\nhttps://x.com/SAMPLE\nhttps://bit.ly/short\nhttps://x.com/a/../bad");
  assert.equal(links.items.length, 1);
  assert.equal(links.rejected, 2);
  console.log("V12-G2 fixtures: 18 route families × 8 vectors; year egress excluded; hub dedupe and unsafe URL refusal.");
});

test("v3.1 authorizes four exact models and preserves the lifetime cap", () => {
  assert.deepEqual([31, 32, 33, 34].map(round => releaseRoundPlan(round).alias), ["opus", "grok", "neon", "deepseek"]);
  assert.equal(lifetimeCap, 38);
  assert.equal(lastAuthorizedRound, 34);
  for (const round of [13, 30, 31.5, 35, 36, 37, 38, 39]) assert.throws(() => releaseRoundPlan(round), RangeError);
});

test("SSE parser admits a fragmented UTF-8 coverage event before the terminal result", async () => {
  const encoder = new TextEncoder();
  const chunk = encoder.encode('event: coverage\ndata: {"provider":"Parcel · Roll","count":4}\n\n');
  const split = chunk.indexOf(0xc2) + 1;
  const events = [];
  let stream;
  let first;
  const reported = new Promise(resolve => { first = resolve; });
  const body = new ReadableStream({ start(controller) { stream = controller; } });
  const result = readSearchStream(new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
    (name, data) => { events.push([name, data]); if (name === "coverage") first(); });
  stream.enqueue(chunk.slice(0, split));
  stream.enqueue(chunk.slice(split));
  await reported;
  assert.deepEqual(events, [["coverage", { provider: "Parcel · Roll", count: 4 }]]);
  stream.enqueue(encoder.encode('event: result\ndata: {"id":"done"}\n\n'));
  await result;
  assert.deepEqual(events.at(-1), ["result", { id: "done" }]);
  await assert.rejects(() => readSearchStream(new Response("event: progress\ndata: {}\n\n", {
    headers: { "Content-Type": "text/event-stream" },
  }), () => {}), /closed before reporting/);
  console.log("PS2 SSE UTF-8 framing, pre-result hit receipt and missing-terminal rejection passed");
});

test("exactly six implementation council slots retain order and stop at 25", () => {
  assert.deepEqual([20, 21, 22, 23, 24, 25].map(round => roundPlan(round).alias),
    ["sonnet", "neon", "deepseek", "sonnet", "neon", "deepseek"]);
  for (const value of [0, 12, 13, 14, 19, 26, 20.1, NaN, Infinity]) assert.throws(() => roundPlan(value), RangeError);
});

test("the V6 implementation council consumes only its four exact rounds", () => {
  assert.deepEqual(v6Council, { firstRound: 43, lifetimeCap: 46, maxTokens: 4200, packetLimit: 10_999 });
  assert.deepEqual([43, 44, 45, 46].map(round => v6RoundPlan(round).alias), ["opus", "grok", "neon", "deepseek"]);
  for (const round of [13, 35, 42, 43.5, 47]) assert.throws(() => v6RoundPlan(round), RangeError);
  const masterplan = readFileSync(new URL("../PUBLICSCOPE_V6_MASTERPLAN.md", import.meta.url), "utf8");
  const agents = readFileSync(new URL("../AGENTS.md", import.meta.url), "utf8");
  const evidence = Array.from({ length: 6 }, (_, i) => `V6-G${i + 1}`).join(" ");
  assert.match(v6Packet(43, masterplan, agents, evidence)[1].content, /Ruthless Security/);
  assert.throws(() => v6Packet(43, masterplan, agents, evidence + "界".repeat(4000)));
  assert.equal(v6QualificationOf("Mandatory blockers: V6-G2\nScore: 10.0 / 10"), null);
  assert.deepEqual(v6QualificationOf("Mandatory blockers: none\nScore: 10.0 / 10"), { score: "10.0", blockers: [] });
});

test("public-index shortcuts use native publisher destinations and an optional exact phrase", () => {
  const links = indexShortcuts('Taylor O\'River" site:unsafe.invalid', "Boca Raton");
  assert.deepEqual(links.slice(0, 8).map(link => link.label), ["Google Search", "Exact phrase", "WUSF", "WLRN", "Sun Sentinel",
    "Palm Beach Post", "Miami Herald", "Tampa Bay Times"]);
  for (const link of links) {
    const url = new URL(link.url);
    assert.equal(link.terms.includes('"'), link.label === "Exact phrase");
    assert.ok(!link.terms.includes("unsafe.invalid"));
    assert.ok(![...url.searchParams.values()].some(value => /\bsite:/i.test(value)));
  }
  assert.equal(links[0].terms, "Taylor O'River Boca Raton");
  assert.equal(new URL(links[0].url).origin, "https://www.google.com");
  assert.equal(new URL(links[2].url).origin, "https://www.wusf.org");
  assert.equal(indexShortcuts("@example", "")[0].terms, "@example");
});

test("Palm Beach command launchers keep clerk and social searches operator-opened", () => {
  const links = indexShortcuts("Alex", "Boynton Beach", "Palm Beach");
  assert.equal(new URL(links.find(link => link.label === "County recorded documents").url).origin, "https://www.mypalmbeachclerk.com");
  assert.equal(links.find(link => link.label === "Sunbiz business search").terms,
    "Alex");
  assert.equal(links.find(link => link.label === "Instagram").terms,
    "Alex Boynton Beach");
  assert.equal(new URL(links.find(link => link.label === "Palm Beach Property Appraiser").url).origin, "https://pbcpao.gov");
  assert.equal(indexShortcuts("", "Boynton Beach", "Palm Beach")[0].terms, "Boynton Beach");
});

test("official social matrix URLs preserve the search and reject path injection", () => {
  const rows = socialLinks("@exact.handle", "Taylor O'River", "Boca Raton", "FL", "Maker Videos");
  assert.equal(rows.length, 7);
  assert.equal(rows[0].profile, "https://www.instagram.com/exact.handle");
  assert.equal(rows[1].profile, "https://www.tiktok.com/@exact.handle");
  assert.equal(rows[2].profile, "https://x.com/exact.handle");
  assert.equal(rows[3].profile, "https://www.linkedin.com/in/exact.handle");
  assert.equal(rows[4].profile, "https://www.facebook.com/exact.handle");
  assert.equal(rows[5].profile, "https://www.youtube.com/@exact.handle");
  assert.equal(rows[6].profile, "https://www.reddit.com/user/exact.handle");
  for (const entry of rows) {
    assert.ok([...new URL(entry.byHandle).searchParams.values()].includes("@exact.handle"));
    assert.ok([...new URL(entry.byName).searchParams.values()].includes(entry.platform === "TikTok" ?
      "Taylor O'River" : "Taylor O'River Boca Raton"));
  }
  assert.equal(new URL(rows[1].byName).pathname, "/search/user");
  assert.equal(new URL(rows[2].byName).searchParams.get("f"), "user");
  assert.equal(new URL(rows[3].byName).pathname, "/search/results/people/");
  assert.equal(new URL(rows[4].byName).pathname, "/search/people/");
  assert.equal(new URL(rows[5].byName).searchParams.get("sp"), "EgIQAg==");
  assert.equal(new URL(rows[5].topic).searchParams.get("search_query"), "Taylor O'River Boca Raton Maker Videos");
  assert.equal(new URL(rows[6].byName).searchParams.get("type"), "user");
  assert.equal(new URL(rows[6].topic).searchParams.get("type"), "link");
  assert.ok(socialLinks("../elsewhere", "", "", "").every(row => !(row.profile || row.byHandle || row.byName)));
});

test("query formatting and public hashtags preserve local input boundaries", () => {
  assert.equal(titleCaseQuery("alex in boynton beach FL llc inc DBPR zip @Mixed.Handle"),
    "Alex In Boynton Beach FL LLC INC DBPR ZIP @mixed.handle");
  assert.equal(formatQueryField("full_name", "élise o'neil-smith"), "Élise O'Neil-Smith");
  assert.equal(formatQueryField("zip_code", "33435"), "33435");
  const items = publicTags("Boynton Beach", "@Mixed.Handle", "#Maker Videos");
  assert.deepEqual(items.map(item => item.tag), ["boyntonbeach", "mixedhandle", "makervideos"]);
  assert.deepEqual(items[0].links.map(([name]) => name), ["TikTok", "Instagram", "YouTube", "X", "Threads", "Bluesky"]);
  assert.equal(items[0].links[4][1], "https://www.threads.net/search?q=%23boyntonbeach");
  assert.equal(items[0].links[5][1], "https://bsky.app/search?q=%23boyntonbeach");
  assert.deepEqual(publicTags("", "", "123 Fable Street"), []);
  const matrix = discoveryVectors({ name: "Taylor Example", city: "Boynton Beach" }, "X");
  const city = new URL(matrix.vectors.find(row => row.label === "City").url);
  assert.equal(city.origin, "https://x.com");
  assert.equal(city.searchParams.get("f"), "user");
  assert.equal(city.searchParams.get("q"), "Taylor Example Boynton Beach");
});

test("Windows launcher clears secrets and opens Chrome after the paired release is ready", () => {
  const script = readFileSync(new URL("../launch-publicscope.ps1", import.meta.url), "utf8");
  assert.match(script, /Get-Command -Name chrome\.exe, chrome -CommandType Application/);
  assert.match(script, /Google\\Chrome\\Application\\chrome\.exe/);
  assert.match(script, /Start-Process \$Url/);
  assert.match(script, /\$workstationUrl = 'http:\/\/127\.0\.0\.1:4319\/'/);
  assert.match(script, /SetEnvironmentVariable\('PUBLICSCOPE_WORKER_TOKEN', \$null, 'Process'\)[\s\S]*?Open-PublicScopeBrowser \$workstationUrl/);
  assert.match(script, /\$modelSettings = @\([^\r\n]*'TAVILY_API_KEY'/);
  assert.match(script, /Get-SourceFingerprint[\s\S]*?\$buildStamp[\s\S]*?Invoke-Required \$npm @\('run', 'build'\)/);
  assert.match(script, /Wait-PublicScope \$uiProcess \$launcherHealth[\s\S]*?Open-PublicScopeBrowser \$workstationUrl/);
});

test("Windows launcher passes User OpenAI settings only to the worker without printing them", {
  skip: process.platform !== "win32",
}, () => {
  const script = readFileSync(new URL("../launch-publicscope.ps1", import.meta.url), "utf8");
  const worker = script.match(/ {4}try \{\r?\n(?= {8}foreach \(\$setting in \$modelSettings\))[\s\S]*?(?= {4}\$uiProcess = Start-Process)/)?.[0];
  assert.ok(worker);
  let simulatedWorker = worker;
  for (const setting of ["OPENAI_API_KEY", "PUBLICSCOPE_OPENAI_MODEL", "TAVILY_API_KEY"]) {
    const userLookup = `[System.Environment]::GetEnvironmentVariable('${setting}', 'User')`;
    assert.ok(worker.includes(userLookup));
    simulatedWorker = simulatedWorker.replace(userLookup, `$userSettings['${setting}']`);
  }
  const harness = `
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'
    $modelSettings = @('OPENAI_API_KEY', 'PUBLICSCOPE_OPENAI_MODEL', 'OPENROUTER_API_KEY', 'TAVILY_API_KEY')
    $root = $runtimeDir = (Get-Location).Path
    $python = 'test-worker.exe'
    function Start-Process {
      param($FilePath, $ArgumentList, $WorkingDirectory, $WindowStyle, [switch]$PassThru,
        $RedirectStandardOutput, $RedirectStandardError)
      if ($env:OPENAI_API_KEY -ne $expectedKey -or $env:PUBLICSCOPE_OPENAI_MODEL -ne $expectedModel -or
          $env:TAVILY_API_KEY -ne $expectedTavily) {
        throw 'Unexpected provider environment at worker start.'
      }
      if ($ArgumentList -match 'fixture-secret') { throw 'Worker arguments contain a key.' }
      return 'worker-started'
    }
    $userSettings = @{OPENAI_API_KEY = 'user-fixture-secret'; PUBLICSCOPE_OPENAI_MODEL = 'user-fixture-model';
        TAVILY_API_KEY = 'tavily-fixture-secret'}
    $worker = {
      ${simulatedWorker}
      if ($engineProcess -ne 'worker-started') { throw 'Worker did not start.' }
      foreach ($setting in $modelSettings) {
        if (Test-Path "Env:$setting") { throw 'Worker settings were not cleared before UI launch.' }
      }
    }
    $priorModelSettings = @{}
    $expectedKey = 'user-fixture-secret'
    $expectedModel = 'user-fixture-model'
    $expectedTavily = 'tavily-fixture-secret'
    & $worker
    $userSettings.Remove('PUBLICSCOPE_OPENAI_MODEL')
    $expectedModel = 'gpt-6.1-terra'
    & $worker
    $priorModelSettings = @{OPENAI_API_KEY = 'process-fixture-secret'; PUBLICSCOPE_OPENAI_MODEL = 'process-fixture-model';
        TAVILY_API_KEY = 'tavily-process-fixture-secret'}
    $expectedTavily = 'tavily-process-fixture-secret'
    $expectedKey = 'process-fixture-secret'
    $expectedModel = 'process-fixture-model'
    & $worker
  `;
  const run = spawnSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-EncodedCommand",
    Buffer.from(harness, "utf16le").toString("base64")], { encoding: "utf8", timeout: 15_000, windowsHide: true });
  assert.ifError(run.error);
  const output = run.stdout + run.stderr;
  assert.doesNotMatch(output, /fixture-secret/);
  assert.equal(run.status, 0, output);
  assert.equal(output.trim(), "");
});

test("packet includes rubric, persona and body within byte and character bounds", () => {
  const base = Buffer.byteLength(packet("sonnet", "x").map(message => message.content).join(""), "utf8") - 1;
  assert.ok(packet("sonnet", "x".repeat(10_998 - base)));
  assert.throws(() => packet("sonnet", "x".repeat(10_999 - base)));
  assert.throws(() => packet("sonnet", "界".repeat(4000)));
  assert.throws(() => packet("sonnet", " "));
});

test("verdict parsing preserves the reported score", () => {
  assert.equal(scoreOf("The code is incomplete.\nScore: 6.4 / 10"), "6.4");
  assert.equal(scoreOf("Score: 10.0 / 10"), "10.0");
  assert.equal(scoreOf("Score: 9.99 / 10"), null);
  assert.equal(scoreOf("Score: 10.0 / 10\nScore: 9.9 / 10"), null);
});

test("council includes both governing files and enforces the blocker contract", () => {
  const masterplan = readFileSync(new URL("../PUBLICSCOPE_V2_MASTERPLAN.md", import.meta.url), "utf8");
  const agents = readFileSync(new URL("../AGENTS.md", import.meta.url), "utf8");
  const gates = declaredGates(masterplan, agents);
  assert.match(gates, /\*\*PS1 Boundary\./);
  assert.match(gates, /\*\*PS6 Verification\./);
  assert.match(gates, /the reviewer MUST award 10\.0 \/ 10/);
  assert.equal(qualificationOf("Mandatory blockers: none\nScore: 9.9 / 10"), null);
  assert.equal(qualificationOf("Mandatory blockers: PS2\nScore: 10.0 / 10"), null);
  assert.equal(qualificationOf("Mandatory blockers: PS7\nScore: 9.0 / 10"), null);
  assert.deepEqual(qualificationOf("Mandatory blockers: PS2, PS3\nScore: 8.9 / 10"), { score: "8.9", blockers: ["PS2", "PS3"] });
  assert.deepEqual(qualificationOf("Mandatory blockers: none\nScore: 10.0 / 10"), { score: "10.0", blockers: [] });
  assert.deepEqual(qualificationOf("Mandatory blockers: none\nScore: 10.0 / 10\nReviewed all gates."), { score: "10.0", blockers: [] });
  assert.match(packet("sonnet", "Evidence", gates)[0].content, /PS5 Accessibility/);
  assert.throws(() => packet("sonnet", "x".repeat(9000), gates));
});

function rgb(hex) {
  return hex.match(/[a-f\d]{2}/gi).map(value => parseInt(value, 16));
}
function luminance(channels) {
  return channels.map(value => value / 255).map(channel =>
    channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4)
    .reduce((value, channel, index) => value + channel * [0.2126, 0.7152, 0.0722][index], 0);
}
function contrast(left, right) {
  const [low, high] = [luminance(left), luminance(right)].sort((a, b) => a - b);
  return (high + 0.05) / (low + 0.05);
}

test("text palettes clear 7:1 against glass, accents and solid surfaces", () => {
  const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
  const token = name => css.match(new RegExp(`--${name}:\\s*(#[a-f\\d]{6})`, "i"))?.[1];
  assert.match(css, /--glass:\s*rgba\(255,255,255,0\.82\)/);
  assert.match(css, /prefers-reduced-transparency: reduce/);
  for (const color of ["#cbeafe", "#bae6fd", "#7dd3fc"]) {
    assert.ok(css.includes(color));
    assert.ok(contrast(rgb(token("ink")), rgb(color)) >= 7);
    assert.ok(contrast(rgb(token("muted")), rgb(color)) >= 7);
  }
  const glassBases = ["#ffffff", "#38bdf8", "#0284c7", token("ink"), "#c4e6ff", "#000000"];
  assert.equal(token("sky"), glassBases[1]);
  assert.equal(token("accent"), glassBases[2]);
  const composites = glassBases.map(surface =>
    rgb(surface).map(channel => 255 * 0.82 + channel * 0.18));
  const ratios = [];
  for (const ink of [token("ink"), token("muted"), "#1e405b", "#243d54", "#073e65", "#103b5a"]) {
    for (const backdrop of [...composites, ...["#ffffff", "#d4efff", "#f4faff", "#c4e6ff", "#e4f4ff", "#e0f3ff"].map(rgb)]) {
      const ratio = contrast(rgb(ink), backdrop);
      ratios.push(ratio);
      assert.ok(ratio >= 7, ink);
    }
  }
  for (const background of [token("night"), "#143d61"]) {
    assert.ok(contrast(rgb("#ffffff"), rgb(background)) >= 7);
  }
  for (const badge of ["#e9f6ff", "#fff0db", "#edf0f7", "#e3f3fe", "#f4faff"]) {
    assert.ok(contrast(rgb(token("ink")), rgb(badge)) >= 7, badge);
  }
  console.log(`PS5 WCAG 1.4.6 min ${Math.min(...ratios).toFixed(2)}:1 across glass 0.82 over ${glassBases.join(", ")} and solid/hover/selected palettes`);
});

test("evidence board text clears 7:1 and all thread colors have distinct labels", () => {
  const css = readFileSync(new URL("../app/globals.css", import.meta.url), "utf8");
  const view = readFileSync(new URL("../components/evidence-board.tsx", import.meta.url), "utf8");
  const styles = [...css.matchAll(/\.evidence-board \[data-thread=(\w+)\] \{ --thread: (#[0-9a-f]{6}); \}/g)];
  assert.equal(styles.length, 5);
  assert.equal(new Set(styles.map(match => match[2])).size, 5);
  for (const [, kind] of styles) assert.match(view, new RegExp(`\\b${kind}: "[^"]+"`));
  for (const fg of ["#102640", "#20394f", "#073e65"]) {
    for (const bg of ["#ffffff", "#eef7ff", "#d4efff", "#f4faff"]) {
      assert.ok(contrast(rgb(fg), rgb(bg)) >= 7);
    }
  }
});
