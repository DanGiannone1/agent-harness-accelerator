import { ChatMessage } from "@/lib/types";
import { ToolTrace } from "./ToolTrace";
import { TurnStats } from "./TurnStats";

export function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === "user";

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[80%] rounded-lg px-4 py-2 ${
          isUser
            ? "bg-blue-600 text-white"
            : "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-slate-100"
        }`}
      >
        <div className="whitespace-pre-wrap text-sm">
          {message.content}
          {message.isStreaming && !message.content && (
            <span className="text-slate-400">Working…</span>
          )}
        </div>
        {message.error && (
          <div className="mt-1 text-sm text-red-500">{message.error}</div>
        )}
        {!isUser && message.toolCalls && <ToolTrace toolCalls={message.toolCalls} />}
        {!isUser && message.stats && <TurnStats stats={message.stats} />}
      </div>
    </div>
  );
}
