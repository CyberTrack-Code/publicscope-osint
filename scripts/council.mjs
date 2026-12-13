import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";

import { v7Council, v7Packet, v7QualificationOf, v7RoundPlan } from "./council-policy.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const history = path.join(root, "DEBATE_LOG.md");
const journal = path.join(root, ".runtime", "council-v7-architecture");
const blueprint = path.join(root, "PUBLICSCOPE_V7_MASTERPLAN.md");
const responseTokenLimit = v7Council.maxTokens;
const sha256 = value => createHash("sha256").update(value).digest("hex");

function receiptPath(round) {
  return path.join(journal, `round-${round}`, "receipt.json");
}

function fenced(content) {
  const fence = "~".repeat(Math.max(3, ...[...content.matchAll(/~{3,}/g)].map(match => match[0].length + 1)));
  return `${fence}text\n${content}\n${fence}\n`;
}

function archiveReceipt(receipt) {
  const { round, alias, pass, blueprintSha256, requestedModel, content } = receipt;
  const sha = sha256(content ?? "");
  const verdict = receipt.score === null ? "No accepted verdict." :
    `Score ${receipt.score} / 10. Mandatory blockers ${receipt.blockers.join(", ") || "none"}.`;
  const response = typeof content !== "string" ? "" :
    `\nVerbatim response (UTF-8 SHA-256 ${sha}, ${Buffer.byteLength(content)} bytes).\n\n` +
    fenced(content);
  fs.appendFileSync(history, `\n\n## Round ${round} - ${alias}\n\n` +
    `<!-- publicscope-v7 round=${round} submission=${receipt.submissionSha256} -->\n\n` +
    `V7 architecture pass ${pass}. Blueprint SHA-256 ${blueprintSha256}.\n\n` +
    `Reserved ${receipt.started} for ${requestedModel}. Submission ${receipt.characters} characters, ` +
    `${receipt.bytes} UTF-8 bytes. Request SHA-256 ${receipt.submissionSha256}. Output budget ${responseTokenLimit}.\n\n` +
    `Received ${receipt.finished}. HTTP ${receipt.status ?? "unavailable"}. Response ID ${receipt.id ?? "unavailable"}. ` +
    `Returned model ${receipt.model ?? "unavailable"}. Finish ${receipt.finishReason ?? "unavailable"}. ` +
    `Cost USD ${receipt.cost ?? "unreported"}. ${verdict}\n` +
    (receipt.error ? `\n${receipt.error}${receipt.serviceMessage ? " " + receipt.serviceMessage : ""}\n` : "") + (response || "\nNo model response body was received.\n"), "utf8");
}

async function run() {
  const [roundArg, alias, check, ...extra] = process.argv.slice(2);
  if (!/^\d{2}$/.test(roundArg || "") || (check && check !== "--check") || extra.length) {
    throw new Error("Usage: node scripts/council.mjs <47-54> <opus|grok|neon|deepseek> [--check]");
  }
  const round = Number(roundArg);
  const planned = v7RoundPlan(round);
  if (alias !== planned.alias) throw new Error(`Round ${round} requires ${planned.alias}.`);
  const body = fs.readFileSync(blueprint, "utf8");
  const blueprintSha256 = sha256(body);
  const { pass } = planned;
  const messages = v7Packet(round, body, fs.readFileSync(path.join(root, "AGENTS.md"), "utf8"));
  const combined = JSON.stringify({
    model: planned.model, max_tokens: responseTokenLimit,
    reasoning: alias === "deepseek" ? { enabled: false } : { effort: "low" },
    provider: { allow_fallbacks: false, max_price: { prompt: 10, completion: 30 } },
    messages,
  });
  const characters = combined.length;
  const bytes = Buffer.byteLength(combined);
  if (characters >= v7Council.packetLimit || bytes >= v7Council.packetLimit) {
    throw new Error("The complete serialized council request exceeds the packet limit.");
  }
  if (check) {
    console.log(`Pass ${pass}, Round ${round} ${planned.model}, ${characters} chars, ${bytes} B, blueprint ${blueprintSha256}.`);
    return;
  }
  const archived = fs.readFileSync(history, "utf8");
  if (!/^## Round 46\b/m.test(archived) || new RegExp(`^## Round ${round}\\b`, "m").test(archived)) {
    throw new Error("Historical Round 46 is missing or the requested round is already archived.");
  }
  for (let prior = v7Council.firstRound; prior < round; prior++) {
    if (!fs.existsSync(receiptPath(prior))) throw new Error(`Round ${prior} has no recorded outcome.`);
    const receipt = JSON.parse(fs.readFileSync(receiptPath(prior), "utf8"));
    if (!archived.includes(`<!-- publicscope-v7 round=${prior} submission=${receipt.submissionSha256} -->`)) {
      throw new Error(`Round ${prior} has no matching archive entry.`);
    }
    if ((receipt.pass === pass) !== (receipt.blueprintSha256 === blueprintSha256)) {
      throw new Error("A pass requires a single blueprint. Pass 2 requires a revised blueprint.");
    }
  }
  if (fs.existsSync(receiptPath(round))) {
    const receipt = JSON.parse(fs.readFileSync(receiptPath(round), "utf8"));
    if (receipt.round !== round || receipt.alias !== alias || receipt.submissionSha256 !== sha256(combined)) {
      throw new Error("Existing receipt does not match this round and packet.");
    }
    archiveReceipt(receipt);
    console.log(`Archived existing Round ${round} receipt without a new request.`);
    return;
  }
  const key = process.env.OPENROUTER_API_KEY?.trim();
  if (!key) throw new Error("Missing OPENROUTER_API_KEY.");

  const heading = `## V7 architecture Pass ${pass} submission`;
  const bodyMarker = `<!-- publicscope-v7 pass=${pass} blueprint=${blueprintSha256} -->`;
  if (archived.includes(heading) && !archived.includes(bodyMarker)) {
    throw new Error("The archived submission for this pass has a different blueprint.");
  }
  fs.mkdirSync(journal, { recursive: true });
  const directory = path.join(journal, `round-${round}`);
  // The atomic reservation is the call ledger. Timeout, crash and provider rejection still consume a round.
  fs.mkdirSync(directory);
  const started = new Date().toISOString();
  fs.writeFileSync(path.join(directory, "submission.json"), combined, { flag: "wx" });
  if (!archived.includes(heading)) {
    fs.appendFileSync(history, `\n\n${heading}\n\n${bodyMarker}\n\n` + fenced(body), "utf8");
  }
  const receipt = { round, alias, pass, started, requestedModel: planned.model, score: null, blockers: null,
    characters, bytes, responseTokenLimit, blueprintSha256,
    content: null, submissionSha256: sha256(combined) };
  try {
    const response = await fetch("https://openrouter.ai/api/v1/chat/completions", {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(255_000),
      headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
      body: combined,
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
      const verdict = v7QualificationOf(receipt.content);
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
  archiveReceipt(receipt);
  if (receipt.content) process.stdout.write(receipt.content + "\n");
  if (receipt.error) throw new Error(receipt.error);
  process.stderr.write(`Round ${round} recorded, score ${receipt.score} / 10. Cost: ${receipt.cost ?? "unreported"} USD.\n`);
}

run().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
