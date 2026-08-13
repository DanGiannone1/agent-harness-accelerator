// Same-origin, proxied to the backend via next.config.ts's rewrites() —
// the browser only ever talks to localhost:3000, never directly to :8000.
// See next.config.ts for why.
const API_BASE = "/api";

export async function createSession(): Promise<{ session_id: string; thread_id: string }> {
  const res = await fetch(`${API_BASE}/sessions`, { method: "POST" });
  if (!res.ok) throw new Error(`Failed to create session: HTTP ${res.status}`);
  return res.json();
}

export async function deleteSession(sessionId: string): Promise<void> {
  await fetch(`${API_BASE}/sessions/${sessionId}`, { method: "DELETE" });
}

export { API_BASE };
