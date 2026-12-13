import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { createServer } from "node:net";
import { fileURLToPath } from "node:url";

import { v11Council, v11Packet, v11QualificationOf, v11RoundPlan } from "./council-policy.mjs";

const root = fs.realpathSync(fileURLToPath(new URL("../", import.meta.url)));
const history = path.join(root, "DEBATE_LOG.md");
const plan = path.join(root, "PUBLICSCOPE_V11_MASTERPLAN.md");
const sha256 = value => createHash("sha256").update(value).digest("hex");

function appendLog(value) {
  const fd = fs.openSync(history, "a");
  try {
    fs.writeFileSync(fd, value, "utf8");
    fs.fsyncSync(fd);
  } finally {
    fs.closeSync(fd);
  }
}

function marker(kind, data) {
  return `<!-- publicscope-v11 ${kind} ${JSON.stringify(data)} -->`;
}

function ledger(log, kind) {
  const entries = [...log.matchAll(new RegExp(`^<!-- publicscope-v11 ${kind} (.+) -->\\r?$`, "gm"))]
    .map(match => JSON.parse(match[1]));
  for (const entry of entries) v11RoundPlan(entry.round);
  const byRound = new Map(entries.map(entry => [entry.round, entry]));
  if (byRound.size !== entries.length) throw new Error(`Duplicate V11 ${kind} in the ledger.`);
  return byRound;
}

function fenced(content) {
  // JSON encoding preserves exact bytes when literal text would break Markdown or diff checks.
  if (/\r|[ \t]+(?:\n|$)|<!-- publicscope-v11/i.test(content)) {
    return `~~~json\n${JSON.stringify(content)}\n~~~\n`;
  }
  const length = Math.max(3, ...[...content.matchAll(/~{3,}/g)].map(match => match[0].length + 1));
  const fence = "~".repeat(length);
  return `${fence}text\n${content}\n${fence}\n`;
}

async function acquireLock() {
  // The Windows named pipe serializes reads, durable reservations and outcomes without a sidecar file.
  const server = createServer(socket => socket.destroy());
  const name = `\\\\.\\pipe\\publicscope-v11-council-${sha256(root.toLowerCase()).slice(0, 16)}`;
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(name, resolve);
  });
  return server;
}

async function run() {
  const [roundArg, alias, check, ...extra] = process.argv.slice(2);
  if (!/^\d{2}$/.test(roundArg || "") || (check && check !== "--check") || extra.length) {
    throw new Error("Usage: node scripts/council.mjs <63-70> <opus|grok|neon|deepseek> [--check]");
  }
  const round = Number(roundArg);
  const reviewer = v11RoundPlan(round);
  if (alias !== reviewer.alias) throw new Error(`Round ${round} requires ${reviewer.alias}.`);
  const dryRun = check === "--check";
  const lock = dryRun ? null : await acquireLock();
  try {
    const log = fs.readFileSync(history, "utf8");
    const reservations = ledger(log, "reservation");
    const outcomes = ledger(log, "outcome");
    if (!/^## Round 62 - deepseek\r?$/m.test(log)) throw new Error("Historical Round 62 is missing.");
    if (!dryRun && reservations.has(round)) throw new Error(`Round ${round} already has a durable reservation.`);
    const body = fs.readFileSync(plan, "utf8").replace(/\r\n/g, "\n");
    const planHash = sha256(body);
    for (let previous = v11Council.firstRound; previous < round; previous++) {
      const reserved = reservations.get(previous);
      const outcome = outcomes.get(previous);
      if (!reserved || !outcome || reserved.submission !== outcome.submission) {
        if (dryRun) continue;
        throw new Error(`Round ${previous} requires a matching reserved outcome before Round ${round}.`);
      }
      if (!dryRun && (reserved.planHash === planHash) !== (reserved.pass === reviewer.pass)) {
        throw new Error("The plan must be identical within a pass and revised between passes.");
      }
    }
    const messages = v11Packet(round, body, fs.readFileSync(path.join(root, "AGENTS.md"), "utf8"));
    const request = JSON.stringify({
      model: reviewer.model, max_tokens: v11Council.maxTokens,
      reasoning: alias === "deepseek" ? { enabled: false } : { effort: "low" },
      provider: { allow_fallbacks: false, max_price: { prompt: 10, completion: 30 } }, messages,
    });
    const characters = request.length;
    const bytes = Buffer.byteLength(request);
    if (characters >= v11Council.packetLimit || bytes >= v11Council.packetLimit) {
      throw new Error("The complete serialized council request exceeds the packet limit.");
    }
    const submission = sha256(request);
    console.log(`Round ${round} ${reviewer.model}, ${characters} characters, ${bytes} UTF-8 bytes, ${v11Council.maxTokens} output tokens.`);
    if (dryRun) return;

    const key = process.env.OPENROUTER_API_KEY?.trim();
    if (!key) throw new Error("Missing OPENROUTER_API_KEY.");
    const reservation = { round, alias, pass: reviewer.pass, planHash, submission, started: new Date().toISOString(),
      requestedModel: reviewer.model, characters, bytes, maxTokens: v11Council.maxTokens };
    // A crash or failed outbound attempt cannot reuse this round.
    appendLog(`\n\n${marker("reservation", reservation)}\n`);
    let status, model, id, finish, cost, error, content;
    try {
      const response = await fetch("https://openrouter.ai/api/v1/chat/completions", {
        method: "POST", redirect: "error", signal: AbortSignal.timeout(255_000),
        headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" }, body: request,
      });
      status = response.status;
      const raw = await response.text();
      content = raw;
      const data = JSON.parse(raw);
      const review = data.choices?.at(0);
      model = data.model;
      id = data.id;
      finish = review?.finish_reason;
      cost = Number.isFinite(data.usage?.cost) ? data.usage.cost : null;
      const reviewText = typeof review?.message?.content === "string" ? review.message.content : undefined;
      if (!response.ok) {
        error = `OpenRouter returned HTTP ${status}.`;
        content = raw;
      } else if (model !== reviewer.model) {
        error = "OpenRouter returned an unexpected model.";
      } else if (finish !== "stop" || !reviewText?.trim()) {
        error = "The review did not complete.";
      }
      if (response.ok && reviewText !== undefined) content = reviewText;
    } catch (failure) {
      error = `Council request failed (${failure.name}).`;
    }
    if (content?.includes(key) || /\bsk-or-v1-[a-z0-9]{20,}/i.test(content ?? "")) {
      error = "Response included credential-shaped data and was withheld.";
      content = undefined;
    }
    const verdict = error ? null : v11QualificationOf(content);
    const outcome = { round, submission, finished: new Date().toISOString(), status, model, id, finish, cost, error, verdict };
    const response = content === undefined ? "No publishable response body was received.\n" :
      `Verbatim ${status >= 400 ? "provider error" : "model response"} (UTF-8 SHA-256 ${sha256(content)}, ${Buffer.byteLength(content)} bytes).\n\n` +
        fenced(content);
    appendLog(`\n## Round ${round} - ${alias}\n\n${marker("outcome", outcome)}\n\n` +
      `Reserved ${reservation.started}. Received ${outcome.finished}. HTTP ${status ?? "unavailable"}. ` +
      `Finish ${finish ?? "unavailable"}. Cost USD ${cost ?? "unreported"}.\n\n` + (error ? `${error}\n\n` : "") + response);
    if (error) throw new Error(error);
    console.log(`Round ${round} archived verbatim in DEBATE_LOG.md.`);
  } finally {
    lock?.close();
  }
}

run().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
