import { TurnStats as TurnStatsType } from "@/lib/types";

// Per-turn transparency into cost/latency — developer-facing, not part of
// a typical end-user product surface. See README.md §7.
export function TurnStats({ stats }: { stats: TurnStatsType }) {
  return (
    <div className="mt-1 text-xs text-slate-400">
      {stats.totalTokens} tokens · {stats.latencyMs}ms · {stats.model} · {stats.llmCalls} LLM call
      {stats.llmCalls === 1 ? "" : "s"}
    </div>
  );
}
