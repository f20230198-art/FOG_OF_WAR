"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { ThemedToken } from "shiki/core";
import { tokenize } from "@/lib/highlight";
import type { Commit } from "@/lib/types";

type Props = {
  source: string;
  startLine: number;
  /** [first, last, sha] runs from git blame */
  blame: [number, number, string][];
  commits: Record<string, Commit>;
  /** line currently executing in a replay */
  activeLine?: number | null;
  /** lines an explanation step is about */
  marked?: { lines: number[]; scroll: boolean } | null;
};

export function CodeBlock({ source, startLine, blame, commits, activeLine, marked }: Props) {
  const [tokens, setTokens] = useState<ThemedToken[][] | null>(null);
  const activeRef = useRef<HTMLTableRowElement>(null);

  const markedRef = useRef<HTMLTableRowElement>(null);
  const markedSet = useMemo(() => new Set(marked?.lines ?? []), [marked]);
  const firstMarked = marked?.lines.length ? Math.min(...marked.lines) : null;

  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [activeLine]);

  useEffect(() => {
    if (marked?.scroll) markedRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [marked]);

  useEffect(() => {
    let live = true;
    tokenize(source)
      .then((t) => live && setTokens(t))
      .catch(() => live && setTokens(null));
    return () => {
      live = false;
    };
  }, [source]);

  const lineCommit = useMemo(() => {
    const m = new Map<number, Commit>();
    for (const [a, b, sha] of blame) {
      const c = commits[sha];
      if (!c) continue;
      for (let n = a; n <= b; n++) m.set(n, c);
    }
    return m;
  }, [blame, commits]);

  const lines = source.split("\n");

  return (
    <div className="journal-scroll overflow-x-auto border border-line bg-ink font-mono text-[12.5px] leading-[1.6]">
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((text, i) => {
            const n = startLine + i;
            const c = lineCommit.get(n);
            const ai = c?.ai ?? false;
            const active = activeLine === n;
            const mark = markedSet.has(n);
            return (
              <tr
                key={n}
                ref={active ? activeRef : n === firstMarked ? markedRef : undefined}
                className="code-line"
                style={
                  active
                    ? { background: "rgba(242,184,75,0.12)", boxShadow: "inset 2px 0 0 #F2B84B" }
                    : mark
                      ? { background: "rgba(231,226,216,0.06)", boxShadow: "inset 2px 0 0 rgba(231,226,216,0.5)" }
                      : undefined
                }
              >
                <td
                  className="w-[3px] p-0"
                  style={{ background: ai ? "rgba(138,151,168,0.55)" : "transparent" }}
                  title={c ? `${c.short} · ${c.agent ?? c.author} · ${c.summary}` : undefined}
                />
                <td className="w-10 select-none pr-3 pl-2 text-right align-top text-dim">{n}</td>
                <td className="whitespace-pre pr-4 align-top text-[#C9CED6]">
                  {tokens?.[i]
                    ? tokens[i].map((t, j) => (
                        <span key={j} style={{ color: t.color, fontStyle: t.fontStyle === 1 ? "italic" : undefined }}>
                          {t.content}
                        </span>
                      ))
                    : text || " "}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
