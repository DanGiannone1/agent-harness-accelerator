import { AGUIEvent } from "./types";
import { API_BASE } from "./api";

/** Streams one turn's SSE events. Parses "data: {...}\n\n" frames.
 * Simplified: no strict AG-UI state-machine validation here — this app
 * trusts its own backend's event shape rather than defensively re-validating
 * it, which a production frontend consuming an external contract should do. */
export async function* streamMessage(
  sessionId: string,
  prompt: string,
  signal: AbortSignal,
): AsyncGenerator<AGUIEvent> {
  const res = await fetch(`${API_BASE}/sessions/${sessionId}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt }),
    signal,
  });

  if (!res.ok || !res.body) {
    yield { type: "RUN_ERROR", message: `HTTP ${res.status}: ${res.statusText}` };
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sepIndex: number;
    while ((sepIndex = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, sepIndex);
      buffer = buffer.slice(sepIndex + 2);
      const line = frame.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      const payload = line.slice("data:".length).trim();
      if (!payload) continue;
      try {
        yield JSON.parse(payload) as AGUIEvent;
      } catch {
        yield { type: "RUN_ERROR", message: "Malformed event from backend" };
      }
    }
  }
}
