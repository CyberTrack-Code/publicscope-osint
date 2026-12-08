const ROSTER = [
  { alias: "sonnet", model: "anthropic/claude-sonnet-5.5", persona: "Review as the principal security prosecutor and design director. Examine the local boundary, evidence handling, accessible layouts and trust claims." },
  { alias: "neon", model: "google/gemini-4-neon", persona: "Review as a quantitative entity-resolution specialist. Examine false merges, uncertainty, reproducibility, coverage and evaluation limits." },
  { alias: "deepseek", model: "deepseek/deepseek-v4.1-flash", persona: "Review as a chaos and edge-case engineer. Examine faults, conflicting data, retries, unavailable sources and operating limits." },
];
const RUBRIC = "Independently grade PublicScope-OSINT v1.1 strictly against the mandatory gates from PUBLICSCOPE_MASTERPLAN.md and AGENTS.md below. If all declared gates pass with zero mandatory blockers, you MUST award 10.0 / 10. A lower score requires at least one named PS1–PS6 gate and concrete failing or missing required evidence. Respect the declared distinction between live, replay, and direct lookup. Do not invent gates, assume zero hits mean absence, or count permitted upstream fallback as failed coverage if PS2 is met. Optional improvements cannot reduce the score. Keep feedback under 500 words. End with these two plain lines, replacing the values: Mandatory blockers: none (or a comma-separated list of blocked gate IDs); Score: X.X / 10.";

export function roundPlan(round) {
  if (!Number.isInteger(round) || round < 7 || round > 12) throw new RangeError("PublicScope v1.1 is limited to rounds 7 through 12.");
  return ROSTER[(round - 1) % ROSTER.length];
}

export function declaredGates(masterplan, constitution) {
  const match = /^## Mandatory release gates\r?\n([\s\S]*?)(?=^## |(?![\s\S]))/m.exec(masterplan);
  const gates = match?.[1].trim();
  const authority = constitution.split(/\r?\n/).find(line => line.includes("the reviewer MUST award 10.0 / 10."));
  if (!gates || !authority || ![1, 2, 3, 4, 5, 6].every(gate => gates.includes(`**PS${gate} `))) {
    throw new Error("Mandatory gate declarations are missing or malformed.");
  }
  return `${authority}\n\n${gates}`;
}

export function packet(alias, body, gates = "") {
  const reviewer = ROSTER.find(entry => entry.alias === alias);
  if (!reviewer || !body.trim()) throw new Error("Select a reviewer and provide a nonempty review packet.");
  const content = reviewer.persona + "\n\n" + body.trim();
  const system = gates ? `${RUBRIC}\n\n${gates}` : RUBRIC;
  if ((system.length + content.length) >= 10_999 || Buffer.byteLength(system + content, "utf8") >= 10_999) {
    throw new Error("Council content including persona and rubric must be under 10,999 characters and UTF-8 bytes.");
  }
  return [{ role: "system", content: system }, { role: "user", content }];
}

export function scoreOf(content) {
  const last = content.trim().split(/\r?\n/).at(-1);
  return /^\s*(?:\*\*)?Score:\s*(10\.0|[0-9]\.\d)\s*\/\s*10(?:\.0)?(?:\*\*)?\.?\s*$/.exec(last)?.[1] ?? null;
}

export function qualificationOf(content) {
  const score = scoreOf(content);
  const line = content.trim().split(/\r?\n/).at(-2)?.trim() || "";
  const entry = /^(?:\*\*)?Mandatory blockers:\s*(none|PS[1-6](?:\s*,\s*PS[1-6])*)(?:\*\*)?\.?$/i.exec(line);
  if (!score || !entry) return null;
  const blockers = entry[1].toLowerCase() === "none" ? [] : entry[1].toUpperCase().split(/\s*,\s*/);
  return (score === "10.0") === (blockers.length === 0) ? { score, blockers: [...new Set(blockers)] } : null;
}
