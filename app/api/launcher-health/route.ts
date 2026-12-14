export const runtime = "nodejs";

export async function GET() {
  const build = process.env.PUBLICSCOPE_BUILD;
  const instance = process.env.PUBLICSCOPE_INSTANCE;
  const token = process.env.PUBLICSCOPE_WORKER_TOKEN;
  const headers = { "Cache-Control": "no-store" };
  if (build && instance && token) {
    try {
      const response = await fetch("http://127.0.0.1:4320/health", {
        headers: { "X-PublicScope-Internal": token }, cache: "no-store", redirect: "error",
        signal: AbortSignal.timeout(1500),
      });
      if (response.ok) {
        const worker = await response.json();
        if (worker.service === "PublicScope-OSINT" && worker.ready && worker.build === build && worker.instance === instance) {
          return Response.json({ service: worker.service, build, instance }, { headers });
        }
      }
    } catch { /* Report readiness without exposing the worker response or credential. */ }
  }
  return Response.json({ service: "PublicScope-OSINT", ready: false }, { status: 503, headers });
}
