"use client";

import { FormEvent, useState } from "react";

export function InputBar({
  onSend,
  onStop,
  disabled,
}: {
  onSend: (prompt: string) => void;
  onStop: () => void;
  disabled: boolean;
}) {
  const [value, setValue] = useState("");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || disabled) return;
    onSend(trimmed);
    setValue("");
  };

  return (
    <form onSubmit={submit} className="flex gap-2 border-t border-slate-200 p-3 dark:border-slate-700">
      <input
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Type a navigation query…"
        disabled={disabled}
        className="flex-1 rounded border border-slate-300 px-3 py-2 text-sm disabled:opacity-50 dark:border-slate-600 dark:bg-slate-800"
      />
      {disabled ? (
        <button
          type="button"
          onClick={onStop}
          className="rounded bg-red-500 px-4 py-2 text-sm font-medium text-white hover:bg-red-600"
        >
          Stop
        </button>
      ) : (
        <button
          type="submit"
          disabled={!value.trim()}
          className="rounded bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          Send
        </button>
      )}
    </form>
  );
}
