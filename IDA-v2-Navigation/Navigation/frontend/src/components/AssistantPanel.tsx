import { ChatMessage } from "@/lib/types";
import { MessageList } from "./MessageList";
import { InputBar } from "./InputBar";

export function AssistantPanel({
  messages,
  isStreaming,
  onSend,
  onStop,
}: {
  messages: ChatMessage[];
  isStreaming: boolean;
  onSend: (prompt: string) => void;
  onStop: () => void;
}) {
  return (
    <div className="flex flex-1 flex-col">
      <MessageList messages={messages} />
      <InputBar onSend={onSend} onStop={onStop} disabled={isStreaming} />
    </div>
  );
}
