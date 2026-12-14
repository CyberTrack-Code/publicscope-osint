/** Read the local worker's JSON event frames without buffering the whole response. */
export async function readSearchStream(response, onEvent, { idleTimeoutMs = 16_000 } = {}) {
  if (!response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw new Error("The engine did not open a search stream.");
  }
  const reader = response.body.pipeThrough(new TextDecoderStream("utf-8", { fatal: true })).getReader();
  let buffer = "";
  try {
    for (;;) {
      let timer;
      const chunk = await Promise.race([
        reader.read(),
        new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error("The search stream stopped responding.")), idleTimeoutMs);
        }),
      ]).finally(() => clearTimeout(timer));
      if (chunk.done) break;
      buffer += chunk.value;
      for (let end = buffer.indexOf("\n\n"); end >= 0; end = buffer.indexOf("\n\n")) {
        if (end > 64_000_000) throw new Error("Search event exceeded its size limit.");
        const frame = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        const lines = frame.split("\n");
        const cursor = lines[0]?.match(/^id: (\d+)$/)?.[1];
        if (cursor !== undefined) lines.shift();
        const name = lines[0]?.match(/^event: (progress|coverage|snapshot|result|error|chrome_status|chrome_needs_human)$/)?.[1];
        if (!name || lines.length !== 2 || !lines[1].startsWith("data: ")) throw new Error("Invalid search event.");
        onEvent(name, JSON.parse(lines[1].slice(6)), cursor === undefined ? undefined : Number(cursor));
        if (name === "result") return;
      }
      if (buffer.length > 64_000_000) throw new Error("Search event exceeded its size limit.");
    }
    throw new Error("The search stream closed before reporting a result.");
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
