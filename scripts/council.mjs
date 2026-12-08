import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { packet, roundPlan, scoreOf } from "./council-policy.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const history = path.join(root, "DEBATE_LOG.md");
const journal = path.join(root, ".runtime", "council-v1");

async function run() {
  const [roundArg, alias, promptFile, ...extra] = process.argv.slice(2);
  if (!/^[1-6]$/.test(roundArg || "") || !promptFile || extra.length) {
    throw new Error("Usage: node scripts/council.mjs <round 1–6> <sonnet|neon|deepseek> <packet-file>");
  }
  const round = Number(roundArg);
  const planned = roundPlan(round);
  if (alias !== planned.alias) throw new Error(`Round ${round} requires ${planned.alias}.`);
  const archived = fs.existsSync(history) ? fs.readFileSync(history, "utf8") : "";
  const lastArchived = Math.max(0, ...[...archived.matchAll(/^## Round ([1-6])\b/gm)].map(match => Number(match[1])));
  if (round <= lastArchived) throw new Error("This round is already archived in DEBATE_LOG.md.");
  const messages = packet(alias, fs.readFileSync(promptFile, "utf8"));
  const key = process.env.OPENROUTER_API_KEY;
  if (!key) throw new Error("Missing OPENROUTER_API_KEY.");

  fs.mkdirSync(journal, { recursive: true });
  if (round > 1 && round - 1 > lastArchived && !fs.existsSync(path.join(journal, `round-${round - 1}`, "receipt.json"))) {
    throw new Error("The preceding round must have a recorded outcome.");
  }
  const directory = path.join(journal, `round-${round}`);
  // The atomic reservation is the call ledger. Timeout, crash and provider rejection still consume a round.
  fs.mkdirSync(directory);
  const started = new Date().toISOString();
  fs.writeFileSync(path.join(directory, "submission.json"), JSON.stringify({ round, alias, started, model: planned.model, messages }), { flag: "wx" });
  const receipt = { round, alias, started, requestedModel: planned.model, score: null };
  try {
    const response = await fetch("https://openrouter.ai/api/v1/chat/completions", {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(115_000),
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        model: planned.model, max_tokens: 2400,
        reasoning: alias === "deepseek" ? { enabled: false } : { effort: "low" },
        provider: { max_price: { prompt: 10, completion: 30 } },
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
    } else if (data.model !== planned.model && !data.model?.startsWith(planned.model + "-")) {
      receipt.error = "OpenRouter returned an unexpected model.";
    } else if (receipt.finishReason !== "stop" || !receipt.content?.trim()) {
      receipt.error = "The review did not complete.";
    } else {
      receipt.score = scoreOf(receipt.content);
      if (receipt.score === null) receipt.error = "The review did not end with a recognized score.";
    }
  } catch (error) {
    receipt.error = `Council request failed (${error.name}).`;
  } finally {
    receipt.finished = new Date().toISOString();
    fs.writeFileSync(path.join(directory, "receipt.json"), JSON.stringify(receipt, null, 2) + "\n", { flag: "wx" });
  }
  if (receipt.content) process.stdout.write(receipt.content + "\n");
  if (receipt.error) throw new Error(receipt.error);
  process.stderr.write(`Round ${round} recorded, score ${receipt.score} / 10. Cost: ${receipt.cost ?? "unreported"} USD.\n`);
}

run().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
