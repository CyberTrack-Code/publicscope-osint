import { POST as forward, OPTIONS } from "../../[operation]/route";

export { OPTIONS };
export const runtime = "nodejs";

export async function POST(request: Request, context: { params: Promise<{ action: string }> }) {
  const { action } = await context.params;
  return forward(request, { params: Promise.resolve({ operation: `chrome-copilot/${action}` }) });
}
