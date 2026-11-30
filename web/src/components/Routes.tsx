"use client";

import { useEffect, useMemo, useState } from "react";
import { HexGlyph } from "./TilePanel";
import { fetchRoute, fetchRoutes } from "@/lib/api";
import type { RouteEntry, RouteKind, RouteNode } from "@/lib/types";

export const ROUTES_WIDTH = 360;

const GROUPS: { kind: RouteKind; title: string; note: string }[] = [
  { kind: "command", title: "Commands", note: "what runs when you start the program" },
  { kind: "web", title: "Web routes", note: "what runs when a page or the API is called" },
  { kind: "tool", title: "Agent tools", note: "what an AI agent can call" },
  { kind: "root", title: "Other starting points", note: "nothing in the repo calls these directly" },
];

type Props = {
  open: boolean;
  selectedId: string | null;
  /** bumps when fog changes, so counts and glyphs stay current */
  version: string;
  onClose: () => void;
  onSelect: (id: string) => void;
  onHighlight: (ids: Set<string>) => void;
  /** the route now open (null when none), so tile panels can follow it */
  onEntry: (id: string | null) => void;
};

/** "12 of 30 fogged", or "clear" once nothing on the route is under fog. */
function FogCount({ fogged, reach }: { fogged: number; reach: number }) {
  if (!fogged) {
    return (
      <span className="flex shrink-0 items-center gap-1.5 text-[11.5px] text-amber">
        <HexGlyph lit size={9} /> clear
      </span>
    );
  }
  return (
    <span className="shrink-0 text-[11.5px] text-dim" title={`${fogged} of ${reach} functions on this route are under fog`}>
      <span className="font-mono text-[12.5px] tabular-nums text-paper">{fogged}</span>
      {fogged < reach ? <span className="font-mono tabular-nums">/{reach}</span> : null} fogged
    </span>
  );
}

/** Indices of the rows that have children (the next row is one level deeper). */
function parents(tree: RouteNode[]): Set<number> {
  const s = new Set<number>();
  tree.forEach((n, i) => {
    if (!n.seen && tree[i + 1] && tree[i + 1].depth > n.depth) s.add(i);
  });
  return s;
}

/** Rows to expand so row `i` is visible: every ancestor above it. */
function ancestors(tree: RouteNode[], i: number): number[] {
  const out: number[] = [];
  let d = tree[i].depth;
  for (let j = i - 1; j >= 0 && d > 0; j--) {
    if (tree[j].depth < d) {
      out.push(j);
      d = tree[j].depth;
    }
  }
  return out;
}

export function Routes({ open, selectedId, version, onClose, onSelect, onHighlight, onEntry }: Props) {
  const [entries, setEntries] = useState<RouteEntry[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [entry, setEntry] = useState<RouteEntry | null>(null);
  const [tree, setTree] = useState<RouteNode[] | null>(null);
  const [expanded, setExpanded] = useState<Set<number>>(new Set());

  useEffect(() => {
    if (!open) return;
    fetchRoutes()
      .then((r) => {
        setEntries(r.entries);
        setError(null);
      })
      .catch((e: Error) => setError(e.message));
  }, [open, version]);

  const entryId = entry?.id;
  useEffect(() => {
    if (!entryId) return;
    fetchRoute(entryId)
      .then((r) => {
        setTree(r.tree);
        // a fresh route (pick() emptied the set): a short one opens fully, a long one shows two levels.
        // A refresh after fog changes keeps whatever the reader has open.
        setExpanded((prev) =>
          prev.size ? prev : new Set([...parents(r.tree)].filter((i) => r.tree.length <= 40 || r.tree[i].depth < 1)),
        );
      })
      .catch((e: Error) => setError(e.message));
  }, [entryId, version]);

  // The whole route glows on the map while it is open.
  useEffect(() => {
    onHighlight(open && tree ? new Set(tree.map((n) => n.id)) : new Set());
  }, [open, tree, onHighlight]);

  // A closed drawer or the list view means no route is being followed.
  useEffect(() => {
    onEntry(open && entryId ? entryId : null);
  }, [open, entryId, onEntry]);

  const hasKids = useMemo(() => (tree ? parents(tree) : new Set<number>()), [tree]);

  const visible = useMemo(() => {
    if (!tree) return [];
    const rows: number[] = [];
    let hideBelow = Infinity;
    tree.forEach((n, i) => {
      if (n.depth > hideBelow) return;
      hideBelow = Infinity;
      rows.push(i);
      if (hasKids.has(i) && !expanded.has(i)) hideBelow = n.depth;
    });
    return rows;
  }, [tree, expanded, hasKids]);

  const pick = (e: RouteEntry) => {
    setTree(null);
    setExpanded(new Set());
    setEntry(e);
    onEntry(e.id); // before selecting, so the first panel already follows this route
    onSelect(e.id);
  };

  const toggle = (i: number) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });

  // Next fogged function on this route, after the selected one (reading order).
  const nextFog = () => {
    if (!tree) return;
    const at = selectedId ? tree.findIndex((n) => n.id === selectedId && !n.seen) : -1;
    const order = [...tree.keys()].slice(at + 1).concat([...tree.keys()].slice(0, at + 1));
    const i = order.find((k) => tree[k].fogged && !tree[k].seen);
    if (i === undefined) return;
    setExpanded((prev) => new Set([...prev, ...ancestors(tree, i)]));
    onSelect(tree[i].id);
  };

  const fogLeft = tree ? tree.filter((n) => n.fogged && !n.seen).length : 0;

  return (
    <aside
      className="absolute bottom-0 left-0 top-0 z-20 flex flex-col border-r border-line bg-ink-2 transition-transform duration-300 ease-out"
      style={{ width: ROUTES_WIDTH, transform: open ? "translateX(0)" : "translateX(-100%)" }}
      aria-hidden={!open}
    >
      <header className="border-b border-line px-5 pb-4 pt-4">
        <div className="flex items-center justify-between gap-3">
          {entry ? (
            <button
              onClick={() => {
                setEntry(null);
                setTree(null);
              }}
              className="text-[12.5px] text-fog hover:text-paper"
            >
              ← All starting points
            </button>
          ) : (
            <h2 className="text-[17px] font-semibold text-paper">Start here</h2>
          )}
          <button onClick={onClose} aria-label="Close" className="-mr-2 p-2 text-fog hover:text-paper">
            <svg width="12" height="12" viewBox="0 0 14 14" aria-hidden>
              <path d="M2 2l10 10M12 2L2 12" stroke="currentColor" strokeWidth="1.4" />
            </svg>
          </button>
        </div>
        {entry ? (
          <>
            <div className="mt-2.5 break-words font-mono text-[16px] font-medium leading-snug text-paper">{entry.label}</div>
            <div className="mt-0.5 truncate text-[12px] text-dim">
              {entry.file}:{entry.line}
            </div>
            {entry.doc && <p className="mt-2 text-[13px] leading-snug text-fog">{entry.doc}</p>}
          </>
        ) : (
          <p className="mt-1.5 text-[13px] leading-snug text-fog">
            Every program starts somewhere. Pick a starting point and read down its route: each function, then what it calls, in the
            order it calls them.
          </p>
        )}
      </header>

      <div className="journal-scroll flex-1 overflow-y-auto">
        {error && <p className="p-5 text-[13px] text-fog">{error}</p>}
        {!entry && entries && entries.length === 0 && (
          <p className="p-5 text-[13px] text-dim">No starting points found: nothing here looks like a main function, a command or a route.</p>
        )}
        {!entry &&
          entries &&
          GROUPS.map((grp) => {
            const items = entries.filter((e) => e.kind === grp.kind);
            if (!items.length) return null;
            return (
              <section key={grp.kind} className="pb-2">
                <div className="flex items-baseline justify-between gap-3 px-5 pb-1.5 pt-4">
                  <h3 className="text-[13px] font-semibold text-paper">{grp.title}</h3>
                  <span className="truncate text-[11.5px] text-dim">{grp.note}</span>
                </div>
                <ul className="divide-y divide-line border-y border-line">
                  {items.map((e) => (
                    <li key={e.id}>
                      <button onClick={() => pick(e)} className="flex w-full items-center gap-3 px-5 py-2 text-left hover:bg-ink-3">
                        <span className="min-w-0 flex-1">
                          <span className="block truncate font-mono text-[12.5px] text-paper">{e.label}</span>
                          <span className="block truncate text-[11.5px] text-dim">
                            {e.file}:{e.line}
                          </span>
                        </span>
                        <FogCount fogged={e.fogged} reach={e.reach} />
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}

        {entry && !tree && <p className="p-5 text-[13px] text-fog">Tracing the route…</p>}
        {entry && tree && (
          <ul className="py-2">
            {visible.map((i) => {
              const n = tree[i];
              const kids = hasKids.has(i);
              const isOpen = expanded.has(i);
              const sel = n.id === selectedId && !n.seen;
              return (
                <li key={i} className="relative">
                  {/* guide lines: one per level above this row, under each ancestor's caret */}
                  {Array.from({ length: n.depth }, (_, k) => (
                    <span key={k} aria-hidden className="absolute inset-y-0 w-px bg-line" style={{ left: 12 + k * 14 + 7.5 }} />
                  ))}
                  <div
                    className={`relative flex items-center gap-1.5 pr-4 text-[12.5px] ${sel ? "bg-ink-3" : "hover:bg-ink-3/60"}`}
                    style={{ paddingLeft: 12 + n.depth * 14 }}
                  >
                    <button
                      onClick={() => kids && toggle(i)}
                      aria-label={kids ? (isOpen ? "Collapse" : "Expand") : undefined}
                      tabIndex={kids ? 0 : -1}
                      className={`flex h-6 w-4 shrink-0 items-center justify-center text-dim ${kids ? "hover:text-paper" : "cursor-default"}`}
                    >
                      {kids && (
                        <svg width="8" height="8" viewBox="0 0 8 8" aria-hidden style={{ transform: isOpen ? "rotate(90deg)" : undefined }}>
                          <path d="M2 1l4 3-4 3z" fill="currentColor" />
                        </svg>
                      )}
                    </button>
                    <button
                      onClick={() => onSelect(n.id)}
                      className="flex min-w-0 flex-1 items-center gap-2 py-1 text-left"
                      title={`${n.file}${n.line ? ` · called on line ${n.line}` : ""}`}
                    >
                      <HexGlyph lit={!n.fogged} />
                      <span className={`min-w-0 flex-1 truncate font-mono ${n.seen ? "text-dim" : sel ? "text-amber" : "text-paper"}`}>
                        {n.name}
                      </span>
                      <span className="shrink-0 text-[11px] text-dim">{n.seen ? "shown above" : n.line ? `line ${n.line}` : ""}</span>
                    </button>
                  </div>
                </li>
              );
            })}
            {tree.length >= 160 && (
              <li className="px-5 pt-2 text-[11.5px] text-dim">Route cut at 160 rows. Open a deeper function as its own route from the map.</li>
            )}
          </ul>
        )}
      </div>

      {entry && tree && (
        <footer className="flex items-center justify-between gap-3 border-t border-line px-5 py-3">
          <span className="text-[12px] text-fog">
            {fogLeft ? `${fogLeft} function${fogLeft === 1 ? "" : "s"} on this route under fog` : "No fog left on this route"}
          </span>
          <button
            onClick={nextFog}
            disabled={!fogLeft}
            className="shrink-0 bg-amber px-3 py-1.5 text-[12.5px] font-medium text-ink hover:brightness-110 disabled:opacity-40"
          >
            Next under fog
          </button>
        </footer>
      )}
    </aside>
  );
}
