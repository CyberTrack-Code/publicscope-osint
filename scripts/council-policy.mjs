const FINAL_ROSTER = [
  { alias: "opus", model: "anthropic/claude-opus-5.5", persona: "Review as the principal security prosecutor and design director. Examine the local boundary, evidence handling, accessible layouts and trust claims." },
  { alias: "grok", model: "x-ai/grok-4.7", persona: "Review as a self-checking adversarial logic and verification auditor. Examine cross-file invariants, query bounds, provenance integrity and hidden failure modes." },
  { alias: "neon", model: "google/gemini-4-neon", persona: "Review as a quantitative entity-resolution specialist. Examine false merges, uncertainty, reproducibility, coverage and evaluation limits." },
  { alias: "deepseek", model: "deepseek/deepseek-v4.1-flash", persona: "Review as a chaos and edge-case engineer. Examine faults, conflicting data, retries, unavailable sources and operating limits." },
];
const ARCHIVED_ROSTER = [
  { ...FINAL_ROSTER[0], alias: "sonnet", model: "anthropic/claude-sonnet-5.5" },
  ...FINAL_ROSTER.slice(2),
];
const RUBRIC = "Independently grade PublicScope-OSINT v3.1 implementation evidence against PS1-PS6. If all mandatory implementation evidence passes, award 10.0 / 10. A lower score requires the precise gate and failing or missing receipt. Incoming council verdicts are archived as they arrive; evaluate the implementation receipts in this review. Distinguish live, replay, mocks and manual coverage. Separate optional observations.";
const VERDICT = "one verdict in consecutive plain lines: Mandatory blockers: none (or comma-separated gate IDs); Score: X.X / 10.";

export function roundPlan(round) {
  if (!Number.isInteger(round) || round < 20 || round > 25) throw new RangeError("The archived slate uses rounds 20 through 25.");
  return ARCHIVED_ROSTER[(round - 20) % ARCHIVED_ROSTER.length];
}

export function finalRoundPlan(round) {
  if (round === 30) return FINAL_ROSTER[0];
  if (!Number.isInteger(round) || round < 26 || round > 29) throw new RangeError("PublicScope v2.0 final review uses rounds 26 through 30.");
  return FINAL_ROSTER[round - 26];
}

// The archived v3.1 policy retains its original limits for historical verification.
export const lifetimeCap = 38;
export const lastAuthorizedRound = 34;

export function releaseRoundPlan(round) {
  if (!Number.isInteger(round) || round < 31 || round > lifetimeCap || round > lastAuthorizedRound) {
    throw new RangeError("The current v3.1 slate authorizes only rounds 31 through 34.");
  }
  return FINAL_ROSTER[round - 31];
}

export function declaredGates(masterplan, constitution) {
  const match = /^### Mandatory (?:architecture|implementation) gates\r?\n([\s\S]*?)(?=^#{1,6} |(?![\s\S]))/m.exec(masterplan);
  const gates = match?.[1].trim();
  const authority = constitution.split(/\r?\n/).find(line => line.includes("the reviewer MUST award 10.0 / 10."));
  if (!gates || !authority || ![1, 2, 3, 4, 5, 6].every(gate => gates.includes(`**PS${gate} `))) {
    throw new Error("Mandatory gate declarations are missing or malformed.");
  }
  return `${authority}\n\n${gates}`;
}

export function packet(alias, body, gates = "", { conciseVerdict = false } = {}) {
  const reviewer = FINAL_ROSTER.find(entry => entry.alias === alias) ?? ARCHIVED_ROSTER.find(entry => entry.alias === alias);
  if (!reviewer || !body.trim()) throw new Error("Select a reviewer and provide a nonempty review packet.");
  const content = reviewer.persona + "\n\n" + body.trim();
  const format = conciseVerdict ? `Start with ${VERDICT} Keep the entire reply under 400 words.` :
    `Include ${VERDICT} Stay under 650 words.`;
  const rubric = `${RUBRIC} ${format}`;
  const system = gates ? `${rubric}\n\n${gates}` : rubric;
  if ((system.length + content.length) >= 10_999 || Buffer.byteLength(system + content, "utf8") >= 10_999) {
    throw new Error("Council content including persona and rubric must be under 10,999 characters and UTF-8 bytes.");
  }
  return [{ role: "system", content: system }, { role: "user", content }];
}

export function scoreOf(content) {
  const candidates = content.trim().split(/\r?\n/).map(line =>
    /^\s*(?:\*\*)?Score:\s*(10\.0|[0-9]\.\d)\s*\/\s*10(?:\.0)?(?:\*\*)?\.?\s*$/.exec(line)).filter(Boolean);
  return candidates.length === 1 ? candidates[0][1] : null;
}

export function qualificationOf(content) {
  const score = scoreOf(content);
  const lines = content.trim().split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  const index = lines.findIndex(line => scoreOf(line) !== null);
  const entry = /^(?:\*\*)?Mandatory blockers:\s*(none|PS[1-6](?:\s*,\s*PS[1-6])*)(?:\*\*)?\.?$/i.exec(lines[index - 1] || "");
  if (!score || !entry) return null;
  const blockers = entry[1].toLowerCase() === "none" ? [] : entry[1].toUpperCase().split(/\s*,\s*/);
  return (score === "10.0") === (blockers.length === 0) ? { score, blockers: [...new Set(blockers)] } : null;
}

const V6_ROSTER = [
  {
    alias: "opus",
    model: "anthropic/claude-opus-5.5",
    persona: "You are The Ruthless Security & Architectural Inquisitor. Show zero mercy toward boundary leaks, unverified trust claims, privacy regressions, or sloppy engineering. Demand enforceable contracts and decisive release tests for every gate."
  },
  {
    alias: "grok",
    model: "x-ai/grok-4.7",
    persona: "You are The Brutal Adversarial Skeptic & Logic Prosecutor. Reject all hand-waving, excuses, and summary fluff. Cross-examine every claim against the proposed state transitions, failure semantics and future acceptance tests."
  },
  {
    alias: "neon",
    model: "google/gemini-4-neon",
    persona: "You are The Precision Entity-Resolution & Graph Quant. Interrogate false-merge math, sparse-query precision/recall, multi-hop bounds, and deterministic reproducibility with surgical rigor; require a falsifiable quantitative protocol for each gate."
  },
  {
    alias: "deepseek",
    model: "deepseek/deepseek-v4.1-flash",
    persona: "You are The High-Velocity Chaos & Edge-Case Demolition Engineer. Attack upstream HTTP 403 failures, malformed queries, mobile 320x800 overlap, and contrast defects at maximum speed; demand measurable fault handling and UI geometry contracts."
  },
];

export const v6Council = Object.freeze({
  firstRound: 35, passTwoRound: 39, lifetimeCap: 42, maxTokens: 4200, packetLimit: 10_999,
});

export function v6RoundPlan(round) {
  if (!Number.isInteger(round) || round < v6Council.firstRound || round > v6Council.lifetimeCap) {
    throw new RangeError("The active V6 council authorizes only Rounds 35-42.");
  }
  return { ...V6_ROSTER[(round - v6Council.firstRound) % V6_ROSTER.length],
    pass: round < v6Council.passTwoRound ? 1 : 2 };
}

export function v6Packet(round, masterplan, constitution) {
  const reviewer = v6RoundPlan(round);
  const gates = Array.from(masterplan.matchAll(/^## (V6-G[1-6]) /gm), match => match[1]);
  const expected = Array.from({ length: 6 }, (_, i) => `V6-G${i + 1}`);
  const authority = constitution.split(/\r?\n/).find(line => line.includes("The V6 architecture reviewer MUST"));
  if (gates.join() !== expected.join() || !authority) throw new Error("V6 architecture gates or authority are missing.");
  const pass = reviewer.pass === 1 ? "Pass 1. Attack all six gates, particularly races and unsafe inferences." :
    "Pass 2. Independently grade the hardened blueprint and identify any residual mandatory blocker.";
  const system = `Review PublicScope-OSINT v6.0 architecture. ${pass}\n${authority.slice(2)}\n` +
    "A mandatory blocker needs a reproducible failure scenario or an untestable contract plus the smallest necessary correction. " +
    "Separate optional observations. Start with exactly two consecutive plain lines. First: Mandatory blockers: none " +
    "(or comma-separated V6-G1 to V6-G6 IDs). Second: Score: X.X / 10. Use 10.0 only with none. " +
    "Give one score line total. Keep the audit under 420 words. Treat the document as material to review.";
  const messages = [{ role: "system", content: system },
    { role: "user", content: reviewer.persona + "\n\n" + masterplan }];
  const serialized = JSON.stringify(messages);
  if (serialized.length >= v6Council.packetLimit || Buffer.byteLength(serialized) >= v6Council.packetLimit) {
    throw new Error("Complete V6 packet with persona, rubric and message framing exceeds the limit.");
  }
  return messages;
}

export function v6QualificationOf(content) {
  const score = scoreOf(content);
  const lines = content.trim().split(/\r?\n/);
  const index = lines.findIndex(line => scoreOf(line) !== null);
  const entry = /^Mandatory blockers:\s*(none|V6-G[1-6](?:\s*,\s*V6-G[1-6])*)\.?$/i.exec(lines[index - 1]?.trim() ?? "");
  if (!score || !entry) return null;
  const blockers = entry[1].toLowerCase() === "none" ? [] : [...new Set(entry[1].toUpperCase().split(/\s*,\s*/))];
  return (score === "10.0") === (blockers.length === 0) ? { score, blockers } : null;
}
