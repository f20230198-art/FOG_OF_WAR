"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CodeBlock } from "./CodeBlock";
import { Explanation } from "./Explanation";
import { CheckFlow } from "./CheckFlow";
import { pct, primaryAgent, timeAgo } from "@/lib/format";
import type { NodeRef, Stats, TileDetail } from "@/lib/types";

type Props = {
  open: boolean;
  detail: TileDetail | null;
  loading: boolean;
  error: string | null;
  busy: boolean;
  onClose: () => void;
  onNavigate: (id: string) => void;
  onMarkUnderstood: () => void;
  onRestoreFog: () => void;
  onReplay: (call?: number, startEvent?: number) => void;
  activeLine: number | null;
  /** lines that ran only in the what-if run (marked in the code) */
  whatifLines?: number[] | null;
  onCheckCleared: (stats: Stats) => Promise<void>;
};

export const PANEL_WIDTH = 580;

export function HexGlyph({ lit, size = 10 }: { lit: boolean; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 10 10" aria-hidden className="shrink-0">
      <polygon points="5,0.4 9.2,2.7 9.2,7.3 5,9.6 0.8,7.3 0.8,2.7" fill={lit ? "#F2B84B" : "#8A97A8"} opacity={lit ? 1 : 0.7} />
    </svg>
  );
}

function SectionTitle({ children, note }: { children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="mb-2 mt-7 flex items-baseline justify-between gap-4">
      <h3 className="text-[15px] font-semibold text-paper">{children}</h3>
      {note && <span className="text-[11.5px] text-dim">{note}</span>}
    </div>
  );
}

function RefList({ items, empty, onNavigate }: { items: NodeRef[]; empty: string; onNavigate: (id: string) => void }) {
  if (!items.length) return <p className="text-[13px] text-dim">{empty}</p>;
  return (
    <ul className="divide-y divide-line border-y border-line">
      {items.map((r) => (
        <li key={r.id}>
          <button
            disabled={!r.on_map}
            onClick={() => onNavigate(r.id)}
            className="flex w-full items-center gap-3 py-2 text-left text-[13px] enabled:hover:bg-ink-3 disabled:cursor-default"
          >
            <HexGlyph lit={!r.fogged} />
            <span className="min-w-0 flex-1 truncate font-mono text-paper">{r.name}</span>
            <span className="max-w-44 shrink-0 truncate text-[12px] text-dim">{r.file}</span>
            <span className="w-20 shrink-0 text-right text-[11.5px] text-fog">
              {r.traced ? `ran ${r.traced}x` : r.static ? "in code" : ""}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** How the program reaches this function, and the commit it was built in. */
function WhereItFits({ d, onNavigate }: { d: TileDetail; onNavigate: (id: string) => void }) {
  if (d.route === undefined && d.origin === undefined) return null; // an older server
  const route = d.route ?? [];
  const o = d.origin;
  return (
    <>
      <SectionTitle>Where it fits</SectionTitle>
      <div className="space-y-3 text-[13px]">
        <div>
          <div className="mb-1.5 text-[12px] text-dim">How the program gets here</div>
          {route.length > 1 ? (
            <ol className="relative">
              {/* the route: one line from the starting point down to this function */}
              <span aria-hidden className="absolute bottom-3.5 left-[4.5px] top-3.5 w-px bg-fog/35" />
              {route.map((r, i) => {
                const here = i === route.length - 1;
                return (
                  <li key={r.id} className="relative">
                    <button
                      onClick={() => !here && r.on_map && onNavigate(r.id)}
                      disabled={here || !r.on_map}
                      title={here ? undefined : `Open ${r.name}`}
                      className="group flex w-full items-center gap-3 py-[5px] text-left enabled:cursor-pointer disabled:cursor-default"
                    >
                      <span className="relative z-10 bg-ink-2 py-0.5">
                        <HexGlyph lit={!r.fogged} size={10} />
                      </span>
                      <span
                        className={`min-w-0 truncate font-mono text-[12.5px] ${
                          here ? "text-amber" : "text-paper group-enabled:group-hover:underline group-enabled:group-hover:underline-offset-4"
                        }`}
                      >
                        {r.name.replace(/\.<locals>\./g, " › ")}
                      </span>
                      <span className="ml-auto shrink-0 text-[11.5px] text-dim">
                        {here ? "you are here" : i === 0 ? "starts here" : r.file.split("/").pop()}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ol>
          ) : route.length === 1 ? (
            <p className="text-fog">This is a starting point: the program begins here, and nothing in the repo calls it.</p>
          ) : (
            <p className="text-fog">
              No starting point reaches it in the code. It is called indirectly (an override, a callback, a lookup table) or only by tests.
            </p>
          )}
        </div>
        {o && (
          <div>
            <div className="mb-1 text-[12px] text-dim">Why it was built</div>
            <p className="text-paper">{o.summary}</p>
            <p className="mt-0.5 text-[12px] text-fog">
              <span className="font-mono">{o.short}</span> · {o.ai && o.agent ? `${o.agent} with ${o.author}` : o.author}
              {o.time ? ` · ${timeAgo(o.time)}` : ""} · first wrote {o.lines} of its {d.total_lines} lines
            </p>
          </div>
        )}
      </div>
    </>
  );
}

function Byline({ d }: { d: TileDetail }) {
  const agent = primaryAgent(d.agents);
  const human = d.authors[0]?.name;
  const who = d.ai_fraction > 0.3 && agent ? agent : human ?? (d.uncommitted_lines ? "you (uncommitted)" : "unknown");
  return (
    <span>
      written by <span className="text-paper">{who}</span>
      {d.last_time ? ` · ${timeAgo(d.last_time)}` : ""}
    </span>
  );
}

export function TilePanel({ open, detail: d, loading, error, busy, onClose, onNavigate, onMarkUnderstood, onRestoreFog, onReplay, activeLine, whatifLines, onCheckCleared }: Props) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const [marked, setMarked] = useState<{ lines: number[]; scroll: boolean } | null>(null);
  const wiMarked = useMemo(() => (whatifLines?.length ? { lines: whatifLines, scroll: true } : null), [whatifLines]);
  const [checking, setChecking] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setMarked(null);
    setChecking(false);
  }, [d?.id]);
  const lines = (ls: number[] | null, scroll?: boolean) => setMarked(ls ? { lines: ls, scroll: !!scroll } : null);

  const commits = d ? Object.values(d.commits).sort((a, b) => (b.time ?? 0) - (a.time ?? 0)) : [];
  const verb = { return: "returned", yield: "yielded", raise: "raised" } as const;

  return (
    <aside
      className="absolute bottom-0 right-0 top-0 z-20 flex flex-col border-l border-line bg-ink-2 transition-transform duration-300 ease-out"
      style={{ width: PANEL_WIDTH, transform: open ? "translateX(0)" : "translateX(100%)" }}
      aria-hidden={!open}
    >
      {loading && !d && <p className="p-8 text-sm text-fog">Reading the map…</p>}
      {error && <p className="p-8 text-sm text-fog">{error}</p>}
      {d && (
        <>
          <header className="border-b border-line px-7 pb-5 pt-6">
            <div className="flex items-start justify-between gap-4">
              <h2 className="min-w-0 break-words text-[26px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">
                {d.qualname.replace(/\.<locals>\./g, " › ")}
              </h2>
              <button onClick={onClose} aria-label="Close" className="-mr-2 -mt-1 shrink-0 p-2 text-fog hover:text-paper">
                <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden>
                  <path d="M2 2l10 10M12 2L2 12" stroke="currentColor" strokeWidth="1.4" />
                </svg>
              </button>
            </div>
            <div className="mt-1.5 truncate font-mono text-[12px] text-dim" title={`${d.file}:${d.lineno}`}>
              {d.file}:{d.lineno}
            </div>
            <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-fog">
              <Byline d={d} />
              <span className="text-line">|</span>
              {d.fogged ? (
                <span className="flex items-center gap-1.5">
                  <HexGlyph lit={false} /> under fog · {pct(d.ai_fraction)} AI-written
                </span>
              ) : d.understood ? (
                <span className="flex items-center gap-1.5 text-amber">
                  <HexGlyph lit /> cleared by you
                </span>
              ) : (
                <span className="flex items-center gap-1.5">
                  <HexGlyph lit /> lit{d.ai_fraction > 0 ? ` · ${pct(d.ai_fraction)} AI-written` : ""}
                </span>
              )}
            </div>
          </header>

          <div ref={bodyRef} className="journal-scroll flex-1 overflow-y-auto px-7 pb-8">
            {d.concept_scores && d.concept_scores.length > 0 && (
              <div className="mt-4 flex flex-wrap gap-1.5">
                {d.concept_scores.map((c) => (
                  <button
                    key={c.id}
                    onClick={() => c.line && lines([c.line], true)}
                    title={
                      `Your score: ${c.p.toFixed(2)} from ${c.answers} answer${c.answers === 1 ? "" : "s"}.` +
                      (c.line ? ` ${c.source === "llm" ? "Confirmed by the LLM" : "Found by static analysis"} on line ${c.line}.` : "")
                    }
                    className="flex items-center gap-1.5 border border-line px-2 py-0.5 text-[11.5px] text-fog hover:border-fog/60 hover:text-paper"
                  >
                    {c.label}
                    {c.source === "llm" && <span className="text-dim">llm</span>}
                    <span className={`font-mono ${c.p >= 0.7 ? "text-amber" : "text-dim"}`}>{c.p.toFixed(2)}</span>
                  </button>
                ))}
              </div>
            )}
            {checking && (
              <>
                <SectionTitle>Clear the fog</SectionTitle>
                <CheckFlow
                  key={d.id}
                  tileId={d.id}
                  onReplay={(call, ev) => onReplay(call, ev)}
                  onLines={lines}
                  onCleared={onCheckCleared}
                  onManualClear={onMarkUnderstood}
                  onClose={() => setChecking(false)}
                />
              </>
            )}
            {d.doc && <p className="mt-5 max-w-[68ch] text-[15px] leading-relaxed text-paper/85">{d.doc}</p>}
            <WhereItFits d={d} onNavigate={onNavigate} />
            <SectionTitle>Explanation</SectionTitle>
            <Explanation
              key={d.id}
              tileId={d.id}
              hasRun={!!d.trace && d.trace.calls > 0}
              onLines={lines}
              onEvent={(call, ev) => onReplay(call, ev)}
            />
            <SectionTitle>Code</SectionTitle>
            <div>
              <CodeBlock source={d.source} startLine={d.start} blame={d.blame} commits={d.commits} activeLine={activeLine} marked={marked ?? wiMarked} />
              <p className="mt-2 flex items-center gap-2 text-[11.5px] text-dim">
                <span className="inline-block h-3 w-[3px] bg-fog/60" /> AI-written line · hover the bar for its commit
              </p>
            </div>

            <SectionTitle note={d.trace ? `latest run: ${d.trace.command.join(" ")}` : undefined}>Recorded calls</SectionTitle>
            {!d.trace ? (
              <p className="text-[13px] text-dim">
                {d.trace_stale
                  ? "This file changed after the last recorded run, so its old values would be wrong. Record a new run: "
                  : "No recorded run yet. Record one: "}
                <code className="font-mono text-fog">fog trace -- pytest</code>
              </p>
            ) : d.trace.samples.length === 0 ? (
              <p className="text-[13px] text-dim">Not called in the latest recorded run.</p>
            ) : (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-4">
                  <p className="text-[12.5px] text-fog">
                    Ran {d.trace.calls} time{d.trace.calls === 1 ? "" : "s"}. First {d.trace.samples.length}, with the real values:
                  </p>
                  <button
                    onClick={() => onReplay()}
                    className="flex shrink-0 items-center gap-2 border border-amber/60 px-3 py-1.5 text-[12.5px] text-amber hover:bg-amber hover:text-ink"
                  >
                    <svg width="9" height="10" viewBox="0 0 9 10" aria-hidden>
                      <path d="M1 0.5v9l7.5-4.5z" fill="currentColor" />
                    </svg>
                    Replay the run
                  </button>
                </div>
                {d.trace.samples.map((s) => (
                  <div key={s.event} className="group relative border border-line bg-ink px-3 py-2 font-mono text-[12px] leading-relaxed">
                    <button
                      onClick={() => onReplay(s.event)}
                      className="absolute right-2 top-2 font-sans text-[11.5px] text-dim opacity-0 hover:text-amber group-hover:opacity-100"
                    >
                      replay this call
                    </button>
                    <div className="break-all text-paper">
                      {d.name}(
                      {Object.entries(s.args).map(([k, v], i) => (
                        <span key={k}>
                          {i > 0 && ", "}
                          <span className="text-fog">{k}=</span>
                          {v}
                        </span>
                      ))}
                      )
                    </div>
                    <div className="mt-0.5 break-all text-fog">
                      {s.exit ? (
                        <>
                          {verb[s.exit]} <span className={s.exit === "raise" ? "text-paper" : "text-amber"}>{s.value}</span>
                        </>
                      ) : (
                        "exit not recorded (event cap reached)"
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}

            <SectionTitle>Calls</SectionTitle>
            <RefList items={d.callees} empty="Calls nothing else in this repo." onNavigate={onNavigate} />

            <SectionTitle>Called by</SectionTitle>
            <RefList items={d.callers} empty="Nothing in this repo calls it (an entry point, a test, or called dynamically)." onNavigate={onNavigate} />

            <SectionTitle>History</SectionTitle>
            <ul className="space-y-2.5">
              {commits.map((c) => (
                <li key={c.sha} className="flex gap-3 text-[13px]">
                  <span className="w-20 shrink-0 font-mono text-[12px] text-dim">{c.short}</span>
                  <span className="min-w-0 flex-1">
                    <span className="text-paper">{c.summary}</span>
                    <span className="block text-[12px] text-fog">
                      {c.ai ? `${c.agent} with ${c.author}` : c.author}
                      {c.time ? ` · ${timeAgo(c.time)}` : ""}
                    </span>
                  </span>
                </li>
              ))}
              {!commits.length && <li className="text-[13px] text-dim">No git history for this code.</li>}
            </ul>
          </div>

          <footer className="border-t border-line px-7 py-4">
            {d.fogged ? (
              <div className="flex items-center justify-between gap-4">
                <p className="text-[12px] leading-snug text-dim">
                  Answer questions about what it really did in the recorded run: 2 for simple code, up to 4 for complex code. Right answers lift the fog.
                </p>
                {checking ? (
                  <button onClick={() => setChecking(false)} className="shrink-0 border border-line px-4 py-2 text-[13px] text-fog hover:text-paper">
                    Close check
                  </button>
                ) : (
                  <button
                    onClick={() => {
                      setChecking(true);
                      bodyRef.current?.scrollTo({ top: 0, behavior: "smooth" });
                    }}
                    disabled={busy}
                    className="shrink-0 bg-amber px-4 py-2 text-[13px] font-medium text-ink hover:brightness-110 disabled:opacity-50"
                  >
                    Check my understanding
                  </button>
                )}
              </div>
            ) : d.understood ? (
              <div className="flex items-center justify-between gap-4">
                <p className="text-[12px] text-fog">You cleared this tile. It fogs again if the code changes.</p>
                <button onClick={onRestoreFog} disabled={busy} className="shrink-0 border border-line px-4 py-2 text-[13px] text-fog hover:text-paper">
                  Restore fog
                </button>
              </div>
            ) : (
              <p className="text-[12px] text-fog">
                {d.ai_fraction > 0
                  ? `${pct(d.ai_fraction)} AI-written, under the 30% fog line, so it starts lit.`
                  : "Written by a human, so it starts lit. Nothing to clear."}
              </p>
            )}
          </footer>
        </>
      )}
    </aside>
  );
}
