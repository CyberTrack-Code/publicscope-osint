import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { createServer } from "node:net";
import { fileURLToPath } from "node:url";

import { v133Council, v133Request, v133Round, v133Verdict } from "./council-policy.mjs";

const root = fs.realpathSync(fileURLToPath(new URL("../", import.meta.url)));
const history = path.join(root, "DEBATE_LOG.md");
const plan = path.join(root, "PUBLICSCOPE_V133_VERIFICATION.md");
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
  return `<!-- publicscope-v13.3-audit ${kind} ${JSON.stringify(data)} -->`;
}

function ledger(log, kind) {
  const entries = [...log.matchAll(new RegExp(`^<!-- publicscope-v13[.]3-audit ${kind} (.+) -->\\r?$`, "gm"))]
    .map(match => JSON.parse(match[1]));
  for (const entry of entries) {
    const reviewer = v133Round(entry.round);
    if (kind === "reservation" && (entry.alias !== reviewer.alias || entry.requestedModel !== reviewer.model)) {
      throw new Error(`Unexpected V13 reservation for Round ${entry.round}.`);
    }
  }
  const byRound = new Map(entries.map(entry => [entry.round, entry]));
  if (byRound.size !== entries.length) throw new Error(`Duplicate V13 ${kind} in the ledger.`);
  return byRound;
}

function fenced(content) {
  // JSON encoding preserves exact bytes when literal text would break Markdown or diff checks.
  if (/\r|[ \t]+(?:\n|$)|<!-- publicscope-v(?:12|13)|^## Round \d+/im.test(content)) {
    return `~~~json\n${JSON.stringify(content)}\n~~~\n`;
  }
  const length = Math.max(3, ...[...content.matchAll(/~{3,}/g)].map(match => match[0].length + 1));
  const fence = "~".repeat(length);
  return `${fence}text\n${content}\n${fence}\n`;
}

function archivedReceipts(log, hash) {
  const heading = new RegExp(`^Frozen verification receipts for Rounds 103–106 \\(UTF-8 SHA-256 ${hash}, (\\d+) bytes\\)[.]\n\n`, "m");
  const start = heading.exec(log);
  const block = start && /^(~{3,})(text|json)\n([\s\S]*?)\n\1\n/.exec(log.slice(start.index + start[0].length));
  const content = block && (block[2] === "json" ? JSON.parse(block[3]) : block[3]);
  if (typeof content !== "string" || Buffer.byteLength(content) !== Number(start[1]) || sha256(content) !== hash) {
    throw new Error("The frozen V13.3 receipts failed their archive integrity check.");
  }
  return content;
}

async function acquireLock() {
  // The Windows named pipe serializes reads, durable reservations and outcomes without a sidecar file.
  const server = createServer(socket => socket.destroy());
  const name = `\\\\.\\pipe\\publicscope-v12-implementation-${sha256(root.toLowerCase()).slice(0, 16)}`;
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(name, resolve);
  });
  return server;
}

async function run() {
  const [roundArg, alias, check, ...extra] = process.argv.slice(2);
  if (!/^\d{2,3}$/.test(roundArg || "") || (check && check !== "--check") || extra.length) {
    throw new Error("Usage: node scripts/council.mjs <103-106> <opus|grok|neon|deepseek> [--check]");
  }
  const round = Number(roundArg);
  const reviewer = v133Round(round);
  if (alias !== reviewer.alias) throw new Error(`Round ${round} requires ${reviewer.alias}.`);
  const dryRun = check === "--check";
  const lock = dryRun ? null : await acquireLock();
  try {
    const log = fs.readFileSync(history, "utf8");
    const reservations = ledger(log, "reservation");
    const outcomes = ledger(log, "outcome");
    if (!/^## Round 102 - deepseek\r?$/m.test(log)) throw new Error("Historical Round 102 is missing.");
    if (!dryRun && (reservations.has(round) || log.includes(`\n## Round ${round} - `))) {
      throw new Error(`Round ${round} is already reserved or archived.`);
    }
    const recorded = reservations.get(round);
    const body = dryRun && recorded ? archivedReceipts(log, recorded.planHash) :
      fs.readFileSync(plan, "utf8").replace(/\r\n/g, "\n");
    const planHash = sha256(body);
    for (let previous = v133Council.firstRound; previous < round; previous++) {
      const reserved = reservations.get(previous);
      const outcome = outcomes.get(previous);
      if (!reserved || !outcome || reserved.submission !== outcome.submission) {
        if (dryRun) continue;
        throw new Error(`Round ${previous} requires a matching reserved outcome before Round ${round}.`);
      }
      if (!dryRun && reserved.planHash !== planHash) {
        throw new Error("The receipts differ from the frozen V13.3 submission.");
      }
    }
    const request = v133Request(round, body, fs.readFileSync(path.join(root, "AGENTS.md"), "utf8"));
    const secrets = [process.env.OPENAI_API_KEY?.trim(), process.env.OPENROUTER_API_KEY?.trim(), process.env.TAVILY_API_KEY?.trim()].filter(Boolean);
    const containsCredential = data => secrets.some(secret => data.includes(secret))
      || /\b(?:sk-(?:proj-|svcacct-|or-v1-)?|tvly-)[a-z0-9_-]{20,}/i.test(data);
    if (containsCredential(request)) throw new Error("Council packet contains credential-shaped data.");
    const characters = request.length;
    const bytes = Buffer.byteLength(request);
    const submission = sha256(request);
    if (dryRun && recorded && submission !== recorded.submission) {
      throw new Error(`The reconstructed V13 request differs from the Round ${round} reservation.`);
    }
    console.log(`Round ${round} ${reviewer.model}, ${characters} characters, ${bytes} UTF-8 bytes, ${v133Council.maxTokens} output tokens.`);
    if (dryRun) return;

    const key = process.env.OPENROUTER_API_KEY?.trim();
    if (!key) throw new Error("Missing OPENROUTER_API_KEY.");
    const reservation = { round, alias, auditedCommit: v133Council.commit, planHash, submission, started: new Date().toISOString(),
      requestedModel: reviewer.model, characters, bytes, maxTokens: v133Council.maxTokens };
    const opener = round === v133Council.firstRound ? "\n\n# V13.3 Implementation Council\n\n" +
      `Frozen verification receipts for Rounds 103–106 (UTF-8 SHA-256 ${planHash}, ${Buffer.byteLength(body)} bytes).\n\n` +
      fenced(body) : "\n";
    // A crash or failed outbound attempt cannot reuse this round.
    appendLog(`${opener}\n${marker("reservation", reservation)}\n`);
    let status, model, id, finish, cost, error, content, completionTokens, reasoningTokens;
    try {
      const response = await fetch("https://openrouter.ai/api/v1/chat/completions", {
        method: "POST", redirect: "error", signal: AbortSignal.timeout(255_000),
        headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" }, body: request,
      });
      status = response.status;
      const raw = await response.text();
      if (!response.ok) content = raw;
      const data = JSON.parse(raw);
      const review = data.choices?.at(0);
      model = data.model;
      id = data.id;
      finish = review?.finish_reason;
      cost = Number.isFinite(data.usage?.cost) ? data.usage.cost : null;
      completionTokens = Number.isInteger(data.usage?.completion_tokens) ? data.usage.completion_tokens : undefined;
      reasoningTokens = Number.isInteger(data.usage?.completion_tokens_details?.reasoning_tokens) ?
        data.usage.completion_tokens_details.reasoning_tokens : undefined;
      const reviewText = typeof review?.message?.content === "string" ? review.message.content : undefined;
      if (!response.ok) {
        error = `OpenRouter returned HTTP ${status}.`;
      } else if (model !== reviewer.model) {
        error = "OpenRouter returned an unexpected model.";
      } else if (finish !== "stop" || !reviewText?.trim()) {
        error = "The review did not complete.";
      }
      if (response.ok && reviewText !== undefined) content = reviewText;
    } catch (failure) {
      error = `Council request failed (${failure.name}).`;
    }
    if (containsCredential(JSON.stringify([content, model, id, finish]))) {
      error = "Response included credential-shaped data and was withheld.";
      content = model = id = finish = undefined;
    }
    const verdict = error ? null : v133Verdict(content);
    const words = status === 200 && content?.trim() ? content.trim().split(/\s+/u).length : null;
    const outcome = { round, submission, finished: new Date().toISOString(), status, model, id, finish, cost, error,
      completionTokens, reasoningTokens,
      words, wordLimitMet: words === null ? null : words <= v133Council.wordLimit,
      tokenLimitMet: completionTokens === undefined ? null : completionTokens <= v133Council.maxTokens, verdict };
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
