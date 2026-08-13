import { NavigationEntry } from "@/lib/types";

// Display-only — the route catalog is a mock (/work-area/WA003), not real
// pages, so there's no real router to navigate yet. This just reflects
// whatever the navigate tool returned. See README.md, Known limitations.
export function NavigationPanel({ navigation }: { navigation: NavigationEntry[] }) {
  const current = navigation[navigation.length - 1];

  return (
    <div className="w-72 shrink-0 border-r border-slate-200 p-4 dark:border-slate-700">
      <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-400">Current route</h2>
      <p className="mt-1 font-mono text-sm text-slate-700 dark:text-slate-200">
        {current ? current.route : "—"}
      </p>

      <h2 className="mt-6 text-xs font-semibold uppercase tracking-wide text-slate-400">
        Route history
      </h2>
      <ol className="mt-1 space-y-1">
        {navigation.length === 0 && <li className="text-sm text-slate-400">No navigation yet</li>}
        {navigation.map((entry, i) => (
          <li key={i} className="font-mono text-sm text-slate-600 dark:text-slate-300">
            {i + 1}. {entry.route} {entry.resolved ? "✓" : ""}
          </li>
        ))}
      </ol>
    </div>
  );
}
