"use client";

import { useState } from "react";
import { ToolCall } from "@/lib/types";

export function ToolTrace({ toolCalls }: { toolCalls: ToolCall[] }) {
  const [open, setOpen] = useState(true);
  if (toolCalls.length === 0) return null;

  return (
    <div className="mt-2 rounded border border-slate-200 bg-slate-50 text-sm dark:border-slate-700 dark:bg-slate-800">
      <button
        onClick={() => setOpen((o) => !o)}
        className="w-full px-3 py-1.5 text-left font-medium text-slate-600 dark:text-slate-300"
      >
        {open ? "▼" : "▶"} Tool trace ({toolCalls.length})
      </button>
      {open && (
        <ul className="space-y-1 px-3 pb-2">
          {toolCalls.map((tc) => (
            <li key={tc.id} className="flex items-start gap-2 font-mono text-xs">
              <span>
                {tc.status === "running" ? "⏳" : tc.status === "error" ? "✗" : "✓"}
              </span>
              <span className="text-slate-700 dark:text-slate-200">
                {tc.name}
                {tc.args ? `(${tc.args})` : "()"}
                {tc.result ? ` → ${tc.result}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
