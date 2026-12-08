const ROSTER = [
  { alias: "sonnet", model: "anthropic/claude-sonnet-5.5", persona: "Review as the principal security prosecutor and design director. Examine the local boundary, evidence handling, accessible layouts and trust claims." },
  { alias: "neon", model: "google/gemini-4-neon", persona: "Review as a quantitative entity-resolution specialist. Examine false merges, uncertainty, reproducibility, coverage and evaluation limits." },
  { alias: "deepseek", model: "deepseek/deepseek-v4.1-flash", persona: "Review as a chaos and edge-case engineer. Examine faults, conflicting data, retries, unavailable sources and operating limits." },
];
const RUBRIC = "Independently grade the actual PublicScope-OSINT v1.0 candidate against the user's declared architecture, source coverage, provenance, resolution, UX and verification requirements. Require grounded evidence. Call out incomplete gates, distinguish synthetic tests from live evidence and avoid assuming that missing results imply no records. Give 10.0 only if the supplied evidence supports every mandatory gate. Keep feedback under 500 words and end with exactly one plain line Score: X.X / 10.";

export function roundPlan(round) {
  if (!Number.isInteger(round) || round < 1 || round > 6) throw new RangeError("The council is limited to rounds 1 through 6.");
  return ROSTER[(round - 1) % ROSTER.length];
}

export function packet(alias, body) {
  const reviewer = ROSTER.find(entry => entry.alias === alias);
  if (!reviewer || !body.trim()) throw new Error("Select a reviewer and provide a nonempty review packet.");
  const content = reviewer.persona + "\n\n" + body.trim();
  if ((RUBRIC.length + content.length) >= 10_999 || Buffer.byteLength(RUBRIC + content, "utf8") >= 10_999) {
    throw new Error("Council content including persona and rubric must be under 10,999 characters and UTF-8 bytes.");
  }
  return [{ role: "system", content: RUBRIC }, { role: "user", content }];
}

export function scoreOf(content) {
  const last = content.trim().split(/\r?\n/).at(-1);
  return /^\s*(?:\*\*)?Score:\s*(10\.0|[0-9]\.\d)\s*\/\s*10(?:\.0)?(?:\*\*)?\.?\s*$/.exec(last)?.[1] ?? null;
}
