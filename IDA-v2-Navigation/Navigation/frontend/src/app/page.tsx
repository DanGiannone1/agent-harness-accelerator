"use client";

import { useAgentSession } from "@/hooks/useAgentSession";
import { NavigationPanel } from "@/components/NavigationPanel";
import { AssistantPanel } from "@/components/AssistantPanel";

export default function Home() {
  const { messages, navigation, isStreaming, sendMessage, stop, newConversation } = useAgentSession();

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-700">
        <h1 className="text-sm font-semibold">IDA Navigation Agent</h1>
        <button
          onClick={() => void newConversation()}
          className="rounded border border-slate-300 px-3 py-1 text-xs hover:bg-slate-200 dark:border-slate-600 dark:hover:bg-slate-800"
        >
          New conversation
        </button>
      </header>
      <div className="flex flex-1 overflow-hidden">
        <NavigationPanel navigation={navigation} />
        <AssistantPanel
          messages={messages}
          isStreaming={isStreaming}
          onSend={(prompt) => void sendMessage(prompt)}
          onStop={stop}
        />
      </div>
    </div>
  );
}
