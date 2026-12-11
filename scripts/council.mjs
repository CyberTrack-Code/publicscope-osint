import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";

import { declaredGates, packet, qualificationOf, releaseRoundPlan } from "./council-policy.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const history = path.join(root, "DEBATE_LOG.md");
const journal = path.join(root, ".runtime", "council-v3.1");
const responseTokenLimit = 4200;

function receiptPath(round) {
  return path.join(journal, `round-${round}`, "receipt.json");
}

async function run() {
  const [roundArg, alias, promptFile, ...extra] = process.argv.slice(2);
  if (!/^3[1-4]$/.test(roundArg || "") || !promptFile || extra.length) {
    throw new Error("Usage: node scripts/council.mjs <31-34> <opus|grok|neon|deepseek> <packet-file>");
  }
  const round = Number(roundArg);
  const planned = releaseRoundPlan(round);
  if (alias !== planned.alias) throw new Error(`Round ${round} requires ${planned.alias}.`);
  const archived = fs.existsSync(history) ? fs.readFileSync(history, "utf8") : "";
  const lastArchived = Math.max(0, ...[...archived.matchAll(/^## Round (\d+)\b/gm)].map(match => Number(match[1])));
  if (round <= lastArchived) throw new Error("This round is already archived in DEBATE_LOG.md.");
  if (round - 1 > lastArchived && !fs.existsSync(receiptPath(round - 1))) {
    throw new Error("The preceding round must have a recorded outcome.");
  }
  const gates = declaredGates(
    fs.readFileSync(path.join(root, "PUBLICSCOPE_V3_MASTERPLAN.md"), "utf8"),
    fs.readFileSync(path.join(root, "AGENTS.md"), "utf8"),
  );
  const messages = packet(alias, fs.readFileSync(promptFile, "utf8"), gates, { conciseVerdict: true });
  const combined = messages.map(message => message.content).join("");
  const key = process.env.OPENROUTER_API_KEY;
  if (!key) throw new Error("Missing OPENROUTER_API_KEY.");

  fs.mkdirSync(journal, { recursive: true });
  const directory = path.join(journal, `round-${round}`);
  // The atomic reservation is the call ledger. Timeout, crash and provider rejection still consume a round.
  fs.mkdirSync(directory);
  const started = new Date().toISOString();
  fs.writeFileSync(path.join(directory, "submission.json"), JSON.stringify({ round, alias, started, model: planned.model, messages }), { flag: "wx" });
  const receipt = { round, alias, started, requestedModel: planned.model, score: null, blockers: null,
    characters: combined.length, bytes: Buffer.byteLength(combined), responseTokenLimit,
    submissionSha256: createHash("sha256").update(JSON.stringify(messages)).digest("hex") };
  try {
    const response = await fetch("https://openrouter.ai/api/v1/chat/completions", {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(115_000),
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        model: planned.model, max_tokens: responseTokenLimit,
        reasoning: alias === "deepseek" ? { enabled: false } : { effort: "low" },
        provider: { allow_fallbacks: false, max_price: { prompt: 10, completion: 30 } },
        messages,
      }),
    });
    receipt.status = response.status;
    const data = await response.json();
    receipt.id = data.id ?? null;
    receipt.model = data.model ?? null;
    receipt.cost = Number.isFinite(data.usage?.cost) ? data.usage.cost : null;
    const review = data.choices?.at(0);
    receipt.finishReason = review?.finish_reason ?? null;
    receipt.content = typeof review?.message?.content === "string" ? review.message.content : null;
    if (!response.ok) {
      receipt.error = `OpenRouter returned HTTP ${response.status}.`;
      const message = data.error?.message;
      if (typeof message === "string" && !message.includes(key) && !/\b(?:sk-or-|Bearer )/i.test(message)) {
        receipt.serviceMessage = message;
      }
    } else if (data.model !== planned.model && !data.model?.startsWith(planned.model + "-")) {
      receipt.error = "OpenRouter returned an unexpected model.";
    } else if (receipt.finishReason !== "stop" || !receipt.content?.trim()) {
      receipt.error = "The review did not complete.";
    } else {
      const verdict = qualificationOf(receipt.content);
      if (!verdict) receipt.error = "The response did not satisfy the mandatory-blocker scoring contract.";
      else {
        receipt.score = verdict.score;
        receipt.blockers = verdict.blockers;
      }
    }
  } catch (error) {
    receipt.error = `Council request failed (${error.name}).`;
  } finally {
    receipt.finished = new Date().toISOString();
    fs.writeFileSync(receiptPath(round), JSON.stringify(receipt, null, 2) + "\n", { flag: "wx" });
  }
  const sha = createHash("sha256").update(receipt.content || "").digest("hex");
  const fence = "~".repeat(Math.max(3, ...[...(receipt.content || "").matchAll(/~{3,}/g)].map(match => match[0].length + 1)));
  const verdict = receipt.score === null ? "No accepted verdict." :
    `Score ${receipt.score} / 10. Mandatory blockers ${receipt.blockers.join(", ") || "none"}.`;
  const response = receipt.content === null ? "" :
    `\nVerbatim response (UTF-8 SHA-256 ${sha}, ${Buffer.byteLength(receipt.content)} bytes).\n\n` +
    `${fence}text\n${receipt.content}\n${fence}\n`;
  fs.appendFileSync(history, `\n\n## Round ${round} - ${alias}\n\n` +
    `Reserved ${receipt.started} for ${planned.model}. Submission ${receipt.characters} characters, ` +
    `${receipt.bytes} UTF-8 bytes. Message SHA-256 ${receipt.submissionSha256}. Output budget ${responseTokenLimit}.\n\n` +
    `Received ${receipt.finished}. HTTP ${receipt.status ?? "unavailable"}. Response ID ${receipt.id ?? "unavailable"}. ` +
    `Returned model ${receipt.model ?? "unavailable"}. Finish ${receipt.finishReason ?? "unavailable"}. ` +
    `Cost USD ${receipt.cost ?? "unreported"}. ${verdict}\n` +
    (receipt.error ? `\n${receipt.error}${receipt.serviceMessage ? " " + receipt.serviceMessage : ""}\n` : "") + response, "utf8");
  if (receipt.content) process.stdout.write(receipt.content + "\n");
  if (receipt.error) throw new Error(receipt.error);
  process.stderr.write(`Round ${round} recorded, score ${receipt.score} / 10. Cost: ${receipt.cost ?? "unreported"} USD.\n`);
}

run().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
