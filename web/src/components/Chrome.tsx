"use client";

import { useEffect, useRef, useState } from "react";
import { HexGlyph } from "./TilePanel";
import { timeAgo } from "@/lib/format";
import type { MapData, Stats } from "@/lib/types";

/** Animates toward `value` so the debt number ticks down as fog clears. */
function useTicking(value: number, ms = 800): number {
  const [shown, setShown] = useState(value);
  const from = useRef(value);
  useEffect(() => {
    const start = performance.now();
    const a = from.current;
    let raf = 0;
    const step = (now: number) => {
      const p = Math.min(1, (now - start) / ms);
      const e = 1 - Math.pow(1 - p, 3);
      const v = a + (value - a) * e;
      setShown(v);
      from.current = v;
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, ms]);
  return shown;
}

/** The program a recorded run started: `python -m pytest -q` -> "pytest", `python app.py` -> "app.py". */
function runName(cmd: string[]): string {
  const base = (s: string) => s.split(/[\\/]/).pop() ?? s;
  const head = base(cmd[0] ?? "").replace(/\.exe$/i, "");
  if (/^python(\d(\.\d+)?)?$|^py$/i.test(head)) {
    if (cmd[1] === "-m" && cmd[2]) return cmd[2];
    if (cmd[1] && !cmd[1].startsWith("-")) return base(cmd[1]);
  }
  return head || cmd.join(" ");
}

export function TopBar({
  map,
  stats,
  onRoutes,
  routesOpen,
  onProfile,
  onAgent,
}: {
  map: MapData | null;
  stats: Stats | null;
  onRoutes: () => void;
  routesOpen: boolean;
  onProfile: () => void;
  onAgent: () => void;
}) {
  const debt = useTicking(stats?.debt ?? 0);
  return (
    <header className="relative z-30 flex h-14 shrink-0 items-center justify-between gap-4 whitespace-nowrap border-b border-line bg-ink px-4 sm:gap-6 sm:px-6">
      <div className="flex shrink-0 items-baseline gap-6">
        <h1 className="font-map text-[16px] font-semibold lowercase leading-none tracking-[0.26em] text-paper">Fog of War</h1>
        <button
          onClick={onRoutes}
          aria-pressed={routesOpen}
          className={`relative text-[13px] after:absolute after:inset-x-0 after:-bottom-[19px] after:h-[2px] after:transition-colors ${
            routesOpen ? "text-paper after:bg-amber" : "text-fog after:bg-transparent hover:text-paper"
          }`}
        >
          Start here
        </button>
        <button onClick={onProfile} className="text-[13px] text-fog hover:text-paper">
          Your profile
        </button>
        <button onClick={onAgent} className="hidden text-[13px] text-fog hover:text-paper sm:inline">
          For Claude Code
        </button>
      </div>
      {map && stats && (
        <div className="flex min-w-0 items-center gap-6 text-[13px]">
          <span
            className="hidden min-w-0 truncate text-dim xl:inline"
            title={map.trace ? map.trace.command.join(" ") : undefined}
          >
            {map.trace ? (
              <>
                recorded run <span className="text-fog">{runName(map.trace.command)}</span> ·{" "}
                <span className="tabular-nums">{map.trace.event_count.toLocaleString()}</span> events
              </>
            ) : (
              "no recorded run yet"
            )}
          </span>
          <span className="hidden text-fog lg:inline">
            {map.repo.name}
            {map.repo.branch ? <span className="text-dim"> · {map.repo.branch}</span> : null}
          </span>
          <div className="flex shrink-0 items-center gap-3 border-l border-line pl-6">
            <span className="hidden text-fog sm:inline">comprehension debt</span>
            <span className="w-[4.5rem] text-right font-mono text-[20px] font-medium tabular-nums leading-none text-paper">
              {(debt * 100).toFixed(1)}%
            </span>
            <span className="relative hidden h-2 w-28 bg-ink-3 sm:inline-block" aria-hidden>
              <span className="absolute inset-y-0 left-0 bg-fog/80" style={{ width: `${debt * 100}%` }} />
              {[25, 50, 75].map((t) => (
                <span key={t} className="absolute inset-y-0 w-px bg-ink" style={{ left: `${t}%` }} />
              ))}
            </span>
          </div>
        </div>
      )}
    </header>
  );
}

export function Legend({ stats, authorship }: { stats: Stats; authorship: MapData["authorship"] }) {
  return (
    <div className="pointer-events-auto border border-line bg-ink-2/95 px-4 py-3 text-[12.5px]">
      <div className="flex items-center gap-2 text-paper">
        <HexGlyph lit size={11} /> understood
      </div>
      <div className="mt-1.5 flex items-center gap-2 text-paper">
        <HexGlyph lit={false} size={11} /> fog: AI code you haven&apos;t cleared
      </div>
      <div className="mt-2.5 border-t border-line pt-2 text-fog">
        {stats.fogged_tiles} of {stats.tiles} functions under fog
        <br />
        {stats.fog_lines.toLocaleString()} of {stats.total_lines.toLocaleString()} lines
      </div>
      {authorship === "unavailable" && (
        <div className="mt-2 max-w-56 text-dim">Not a git repo with commits, so no code can be attributed to AI yet.</div>
      )}
    </div>
  );
}

export function RecentChanges({ map, onPick }: { map: MapData; onPick: (sha: string) => void }) {
  if (!map.recent_ai_commits.length) return null;
  return (
    <div className="pointer-events-auto flex max-w-full items-stretch gap-0 overflow-x-auto border border-line bg-ink-2/95 text-[12.5px] journal-scroll">
      <div className="flex shrink-0 items-center px-4 text-[13px] font-semibold text-paper">Recent AI changes</div>
      {map.recent_ai_commits.map((c) => (
        <button
          key={c.sha}
          onClick={() => onPick(c.sha)}
          className="w-60 shrink-0 border-l border-line px-4 py-2.5 text-left hover:bg-ink-3"
          title={c.summary}
        >
          <div className="truncate text-paper">{c.summary}</div>
          <div className="mt-0.5 truncate text-fog">
            {c.agent} · {timeAgo(c.time)} · {c.tiles} function{c.tiles === 1 ? "" : "s"}
          </div>
        </button>
      ))}
    </div>
  );
}
