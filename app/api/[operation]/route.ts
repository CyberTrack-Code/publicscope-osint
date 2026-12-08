export const runtime = "nodejs";

const ORIGIN = "http://127.0.0.1:4319";
const MAX_BODY = 4096;
const HEADERS = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };

function error(detail: string, status: number) {
  return Response.json({ detail }, { status, headers: HEADERS });
}

async function boundedBody(request: Request) {
  const reader = request.body?.getReader();
  if (!reader) return new Uint8Array(0);
  const bytes = new Uint8Array(MAX_BODY);
  let length = 0;
  try {
    for (;;) {
      const chunk = await reader.read();
      if (chunk.done) return bytes.slice(0, length);
      if (length + chunk.value.length > MAX_BODY) {
        await reader.cancel();
        return null;
      }
      bytes.set(chunk.value, length);
      length += chunk.value.length;
    }
  } finally {
    reader.releaseLock();
  }
}

export async function POST(request: Request, context: { params: Promise<{ operation: string }> }) {
  const { operation } = await context.params;
  if (operation !== "search" && operation !== "dossier") return error("Route unavailable.", 404);
  if (request.headers.get("host") !== "127.0.0.1:4319" || request.headers.get("origin") !== ORIGIN) {
    return error("PublicScope requires a same-origin loopback request.", 403);
  }
  if (request.headers.get("content-type")?.split(";")[0]?.trim().toLowerCase() !== "application/json") {
    return error("Submit JSON.", 415);
  }
  const token = process.env.PUBLICSCOPE_WORKER_TOKEN;
  if (!token || token.length < 32) return error("Start the workstation with launch-publicscope.ps1.", 503);
  try {
    const body = await boundedBody(request);
    if (!body) return error("Request is too large.", 413);
    const upstream = await fetch(`http://127.0.0.1:4320/${operation}`, {
      method: "POST",
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(32_000),
      headers: { "Content-Type": "application/json", "X-PublicScope-Internal": token },
    });
    const headers = new Headers(HEADERS);
    for (const name of ["Content-Type", "Content-Disposition"]) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return error("The local engine timed out or could not be reached.", 503);
  }
}
