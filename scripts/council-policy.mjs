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
