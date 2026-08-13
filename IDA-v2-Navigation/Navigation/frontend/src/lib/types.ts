// Mirrors the SSE event shapes emitted by backend/sse_stream.py.
// Deliberate simplifications from a full production AG-UI contract:
// a simplified status enum, no NAVIGATION_RESOLVED, and TURN_STATS as an
// addition beyond the standard event set. See backend/sse_stream.py's
// module docstring for the reasoning.

export type AGUIEvent =
  | { type: "RUN_STARTED"; run_id: string; thread_id: string }
  | { type: "TEXT_MESSAGE_START"; message_id: string; role: "assistant" }
  | { type: "TEXT_MESSAGE_CONTENT"; message_id: string; delta: string }
  | { type: "TEXT_MESSAGE_END"; message_id: string }
  | { type: "TOOL_CALL_START"; tool_call_id: string; tool_call_name: string }
  | { type: "TOOL_CALL_ARGS"; tool_call_id: string; delta: string }
  | { type: "TOOL_CALL_RESULT"; tool_call_id: string; result: { status: "resolved" | "error"; result: string } }
  | { type: "TOOL_CALL_END"; tool_call_id: string }
  | { type: "TURN_STATS"; prompt_tokens: number; completion_tokens: number; total_tokens: number; latency_ms: number; model: string; llm_calls: number }
  | { type: "RUN_FINISHED"; run_id: string; thread_id: string }
  | { type: "RUN_ERROR"; message: string };

export interface ToolCall {
  id: string;
  name: string;
  args?: string;
  status: "running" | "resolved" | "error";
  result?: string;
}

export interface TurnStats {
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  latencyMs: number;
  model: string;
  llmCalls: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  toolCalls?: ToolCall[];
  stats?: TurnStats;
  isStreaming?: boolean;
  error?: string;
}

export interface NavigationEntry {
  route: string;
  resolved: boolean;
}
