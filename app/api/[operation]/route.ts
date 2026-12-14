export const runtime = "nodejs";

const ORIGIN = "http://127.0.0.1:4319";
const MAX_BODY = 4096;
const PHOTO_BODY = 8 * 1024 * 1024;
const OPERATIONS = new Set(["search", "dossier", "photo", "photo-preview", "photo-evidence", "avatar", "discovery-options",
  "discovery-plan", "discovery-run", "discovery-status", "discovery-stop", "discovery-read", "purge", "smart-plan",
  "research-plan", "search-stream", "active-discovery", "local-index", "photo-draft", "pin-social", "snapshot-search",
  "snapshot-inventory", "snapshot-import", "snapshot-roles", "bootstrap-status", "bootstrap-now",
  "nonprofit-lookup", "capture-record", "licensed-provider", "tavily-run", "official-portals", "terra-provider", "workstation-state",
  "discovery-transfer", "discovery-reset", "chrome-copilot/status", "chrome-copilot/resume", "chrome-copilot/pin"]);
const PHOTO_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
const HEADERS = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };

function error(detail: string, status: number) {
  return Response.json({ detail }, { status, headers: HEADERS });
}

async function boundedBody(request: Request, limit: number) {
  const reader = request.body?.getReader();
  if (!reader) return new Uint8Array(0);
  const chunks: Uint8Array[] = [];
  let length = 0;
  try {
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) return Buffer.concat(chunks, length);
      if (length + chunk.value.length > limit) {
        await reader.cancel();
        return null;
      }
      chunks.push(chunk.value);
      length += chunk.value.length;
    }
  } finally {
    reader.releaseLock();
  }
}

export async function POST(request: Request, context: { params: Promise<{ operation: string }> }) {
  const { operation } = await context.params;
  if (!OPERATIONS.has(operation)) return error("Route unavailable.", 404);
  if (new URL(request.url).search || ["authorization", "x-publicscope-owner", "x-publicscope-owner-token"]
    .some(header => request.headers.has(header))) return error("Send operation parameters in the request body.", 403);
  if (request.headers.has("forwarded") || request.headers.get("host") !== "127.0.0.1:4319" || request.headers.get("origin") !== ORIGIN) {
    return error("PublicScope requires a same-origin loopback request.", 403);
  }
  const capability = request.headers.get("x-publicscope-run-capability");
  if (capability && (!(["search-stream", "discovery-stop", "discovery-transfer", "discovery-run", "discovery-reset", "tavily-run"].includes(operation)
      || operation.startsWith("chrome-copilot/"))
      || !/^[a-f0-9]{64}$/.test(capability))) return error("Invalid run capability.", 403);
  const upload = operation === "photo" || operation === "photo-draft";
  const snapshot = operation === "snapshot-import";
  const type = request.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase() || "";
  if (upload ? !PHOTO_TYPES.has(type) : type !== (snapshot ? "application/octet-stream" : "application/json")) {
    return error(upload ? "Choose a JPEG, PNG or WebP file." : "Submit JSON.", 415);
  }
  const entity = request.headers.get("x-publicscope-entity") || "";
  if (operation === "photo" && !/^[a-f0-9]{32}$/.test(entity)) return error("Supply a valid candidate ID.", 422);
  const token = process.env.PUBLICSCOPE_WORKER_TOKEN;
  if (!token || token.length < 32) return error("Start the workstation with launch-publicscope.ps1.", 503);
  try {
    const manifest = snapshot ? request.headers.get("x-publicscope-manifest") || "" : "";
    if (snapshot && !/^[A-Za-z0-9+/=]{1,4096}$/.test(manifest)) return error("Provide a bounded publisher manifest.", 422);
    const body = snapshot ? request.body : await boundedBody(request, upload ? PHOTO_BODY : MAX_BODY);
    if (!body) return error("Request is too large.", 413);
    const options: RequestInit & { duplex?: "half" } = {
      method: "POST",
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(snapshot ? 300_000 : operation === "search-stream" ? 42_000 :
        operation === "discovery-run" ? 40_000 : 32_000)]),
      ...(snapshot ? { duplex: "half" } : {}),
      headers: { "Content-Type": type, "X-PublicScope-Internal": token, ...(upload ? { "X-PublicScope-Entity": entity } : {}),
        ...(capability ? { "X-PublicScope-Run-Capability": capability } : {}),
        ...(snapshot ? { "X-PublicScope-Manifest": manifest } : {}) },
    };
    const upstream = await fetch(`http://127.0.0.1:4320/${operation}`, options);
    const headers = new Headers(HEADERS);
    for (const name of ["Content-Type", "Content-Disposition", "X-PublicScope-Photo-EXIF", "X-Accel-Buffering"]) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return error("The local engine timed out or could not be reached.", 503);
  }
}

export function OPTIONS() {
  return error("PublicScope requires a same-origin loopback request.", 403);
}
