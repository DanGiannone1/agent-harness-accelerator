"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createSession, deleteSession } from "@/lib/api";
import { streamMessage } from "@/lib/sse";
import { ChatMessage, NavigationEntry, ToolCall } from "@/lib/types";

function parseNavigatedRoute(resultText: string): string | null {
  // The navigate tool returns "[NAVIGATE] -> /path" on success.
  const match = resultText.match(/^\[NAVIGATE\]\s*->\s*(.+)$/);
  return match ? match[1].trim() : null;
}

export function useAgentSession() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [navigation, setNavigation] = useState<NavigationEntry[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const startSession = useCallback(async () => {
    const session = await createSession();
    setSessionId(session.session_id);
  }, []);

  useEffect(() => {
    startSession();
  }, [startSession]);

  const sendMessage = useCallback(
    async (prompt: string) => {
      if (!sessionId || isStreaming) return;

      const userMsg: ChatMessage = { id: crypto.randomUUID(), role: "user", content: prompt };
      const assistantId = crypto.randomUUID();
      const assistantMsg: ChatMessage = {
        id: assistantId, role: "assistant", content: "", toolCalls: [], isStreaming: true,
      };
      setMessages((prev) => [...prev, userMsg, assistantMsg]);
      setIsStreaming(true);

      const controller = new AbortController();
      abortRef.current = controller;

      const toolCallsById = new Map<string, ToolCall>();

      const update = (patch: Partial<ChatMessage>) => {
        setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...m, ...patch } : m)));
      };

      try {
        for await (const event of streamMessage(sessionId, prompt, controller.signal)) {
          switch (event.type) {
            case "TEXT_MESSAGE_CONTENT":
              update({});
              setMessages((prev) =>
                prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + event.delta } : m)),
              );
              break;
            case "TOOL_CALL_START":
              toolCallsById.set(event.tool_call_id, {
                id: event.tool_call_id, name: event.tool_call_name, status: "running",
              });
              update({ toolCalls: [...toolCallsById.values()] });
              break;
            case "TOOL_CALL_ARGS": {
              const tc = toolCallsById.get(event.tool_call_id);
              if (tc) tc.args = (tc.args ?? "") + event.delta;
              update({ toolCalls: [...toolCallsById.values()] });
              break;
            }
            case "TOOL_CALL_RESULT": {
              const tc = toolCallsById.get(event.tool_call_id);
              if (tc) {
                tc.status = event.result.status;
                tc.result = event.result.result;
                if (event.result.status === "resolved") {
                  const route = parseNavigatedRoute(event.result.result);
                  if (route) {
                    setNavigation((prev) => [...prev, { route, resolved: true }]);
                  }
                }
              }
              update({ toolCalls: [...toolCallsById.values()] });
              break;
            }
            case "TURN_STATS":
              update({
                stats: {
                  promptTokens: event.prompt_tokens,
                  completionTokens: event.completion_tokens,
                  totalTokens: event.total_tokens,
                  latencyMs: event.latency_ms,
                  model: event.model,
                  llmCalls: event.llm_calls,
                },
              });
              break;
            case "RUN_ERROR":
              update({ error: event.message, isStreaming: false });
              break;
            case "RUN_FINISHED":
              update({ isStreaming: false });
              break;
          }
        }
      } finally {
        setIsStreaming(false);
        update({ isStreaming: false });
        abortRef.current = null;
      }
    },
    [sessionId, isStreaming],
  );

  const stop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const newConversation = useCallback(async () => {
    stop();
    if (sessionId) void deleteSession(sessionId);
    setMessages([]);
    setNavigation([]);
    setSessionId(null);
    await startSession();
  }, [sessionId, stop, startSession]);

  return { sessionId, messages, navigation, isStreaming, sendMessage, stop, newConversation };
}
