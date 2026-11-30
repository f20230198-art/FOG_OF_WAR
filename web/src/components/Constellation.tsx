"use client";

import { useEffect, useMemo, useState } from "react";
import { fetchProfile } from "@/lib/api";
import type { ProfileResponse } from "@/lib/types";

type Concept = ProfileResponse["concepts"][number];
type Label = { x: number; y: number; anchor: "start" | "end" | "middle" };
type Star = Concept & { x: number; y: number; r: number; at?: Label | null };

const W = 1600;
const H = 900;
const AMBER = "#F2B84B";

// One constellation per area, placed by hand so the big ones have room.
const AREAS: Record<string, { x: number; y: number }> = {
  Python: { x: 380, y: 430 },
  Quality: { x: 830, y: 120 },
  Data: { x: 930, y: 420 },
  Security: { x: 1380, y: 170 },
  Web: { x: 790, y: 760 },
  System: { x: 1300, y: 560 },
  Concurrency: { x: 120, y: 820 },
  "Data science": { x: 1460, y: 830 },
};

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return ((h >>> 0) % 10000) / 10000;
}

function mix(a: number[], b: number[], t: number): string {
  return `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * t)).join(",")})`;
}

/** Stars spiral out from their area's centre, most-used concepts in the middle. */
function layout(concepts: Concept[]): { stars: Star[]; lines: [Star, Star][]; labels: { area: string; x: number; y: number }[] } {
  const byArea = new Map<string, Concept[]>();
  for (const c of concepts) byArea.set(c.area, [...(byArea.get(c.area) ?? []), c]);
  const stars: Star[] = [];
  const lines: [Star, Star][] = [];
  const labels: { area: string; x: number; y: number }[] = [];
  for (const [area, list] of byArea) {
    const centre = AREAS[area] ?? { x: W / 2, y: H / 2 };
    const sorted = [...list].sort((a, b) => b.in_repo - a.in_repo || a.id.localeCompare(b.id));
    const group: Star[] = sorted.map((c, k) => {
      const ang = k * 2.39996 + hash(c.id) * 0.9;
      const rad = k === 0 ? 0 : 41 * Math.sqrt(k + 0.4) + hash(c.id + "r") * 12;
      return {
        ...c,
        x: centre.x + Math.cos(ang) * rad * 1.25,
        y: centre.y + Math.sin(ang) * rad * 0.9,
        r: c.in_repo > 0 ? 2.6 + 2.1 * Math.log2(1 + c.in_repo) : 1.7,
      };
    });
    // constellation lines: a minimum spanning tree over the area's stars
    const inTree = new Set([0]);
    while (inTree.size < group.length) {
      let best: [number, number, number] | null = null;
      for (const i of inTree)
        for (let j = 0; j < group.length; j++) {
          if (inTree.has(j)) continue;
          const d = Math.hypot(group[i].x - group[j].x, group[i].y - group[j].y);
          if (!best || d < best[2]) best = [i, j, d];
        }
      if (!best) break;
      inTree.add(best[1]);
      lines.push([group[best[0]], group[best[1]]]);
    }
    const top = Math.min(...group.map((s) => s.y));
    labels.push({ area, x: centre.x, y: top - 30 });
    stars.push(...group);
  }
  placeLabels(stars, labels);
  return { stars, lines, labels };
}

type Box = { x0: number; y0: number; x1: number; y1: number };
const hit = (a: Box, b: Box) => a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;

/** Greedy label placement: the most important stars first; right, left, above or below their star,
 * never over another label or star and never off the canvas. A label with no free spot shows on hover. */
function placeLabels(stars: Star[], areaLabels: { area: string; x: number; y: number }[]) {
  const taken: Box[] = areaLabels.map((l) => ({ x0: l.x - l.area.length * 7, y0: l.y - 14, x1: l.x + l.area.length * 7, y1: l.y + 4 }));
  const discs = stars.map((s) => ({ id: s.id, b: { x0: s.x - s.r - 2, y0: s.y - s.r - 2, x1: s.x + s.r + 2, y1: s.y + s.r + 2 } }));
  const order = stars.filter((s) => s.in_repo > 0).sort((a, b) => b.p - a.p || b.in_repo - a.in_repo);
  for (const s of order) {
    const w = s.label.length * 6.7;
    const tries: [Label, Box][] = [
      [{ x: s.x + s.r + 6, y: s.y + 4, anchor: "start" }, { x0: s.x + s.r + 5, y0: s.y - 9, x1: s.x + s.r + 7 + w, y1: s.y + 6 }],
      [{ x: s.x - s.r - 6, y: s.y + 4, anchor: "end" }, { x0: s.x - s.r - 7 - w, y0: s.y - 9, x1: s.x - s.r - 5, y1: s.y + 6 }],
      [{ x: s.x, y: s.y - s.r - 7, anchor: "middle" }, { x0: s.x - w / 2, y0: s.y - s.r - 20, x1: s.x + w / 2, y1: s.y - s.r - 4 }],
      [{ x: s.x, y: s.y + s.r + 16, anchor: "middle" }, { x0: s.x - w / 2, y0: s.y + s.r + 3, x1: s.x + w / 2, y1: s.y + s.r + 19 }],
    ];
    s.at = null;
    for (const [lab, box] of tries) {
      if (box.x0 < 4 || box.x1 > W - 4 || box.y0 < 4 || box.y1 > H - 4) continue;
      if (taken.some((t) => hit(t, box))) continue;
      if (discs.some((d) => d.id !== s.id && hit(d.b, box))) continue;
      s.at = lab;
      taken.push(box);
      break;
    }
  }
}

export function Constellation({ onClose, onSetup }: { onClose: () => void; onSetup: () => void }) {
  const [data, setData] = useState<ProfileResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hover, setHover] = useState<Star | null>(null);

  useEffect(() => {
    fetchProfile()
      .then(setData)
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const sky = useMemo(() => (data ? layout(data.concepts) : null), [data]);
  const t = data?.threshold ?? 0.7;
  const inRepo = data ? data.concepts.filter((c) => c.in_repo > 0) : [];
  const known = inRepo.filter((c) => c.p >= t);
  const answers = data ? data.concepts.reduce((n, c) => n + c.answers, 0) : 0;
  const learning = [...inRepo].filter((c) => c.p < t).sort((a, b) => a.p - b.p || b.in_repo - a.in_repo).slice(0, 5);
  const strongest = [...inRepo].sort((a, b) => b.p - a.p).filter((c) => c.p >= t).slice(0, 5);
  const level = data?.profile?.experience;

  const color = (c: Concept) =>
    c.p >= t ? AMBER : mix([90, 100, 116], [231, 226, 216], Math.min(1, c.p / t)); // fog grey brightening toward paper

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-ink">
      <header className="flex h-14 shrink-0 items-center justify-between gap-4 whitespace-nowrap border-b border-line px-4 sm:px-6">
        <div className="flex items-baseline gap-6">
          <span className="font-map text-[16px] font-semibold lowercase tracking-[0.26em] text-paper">Fog of War</span>
          <span className="text-[13px] text-fog">You</span>
        </div>
        <div className="flex items-center gap-5 text-[13px]">
          {data?.profile && (
            <button onClick={onSetup} className="hidden text-fog hover:text-paper sm:inline">
              Redo the setup
            </button>
          )}
          <button onClick={onClose} className="text-dim hover:text-paper">
            Back to the map
          </button>
        </div>
      </header>

      {error && <p className="p-10 text-[14px] text-paper">{error}</p>}

      {data && !data.profile && (
        <div className="mx-auto mt-24 max-w-xl px-8">
          <h1 className="text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">Your sky is still dark</h1>
          <p className="mt-3 text-[16px] leading-relaxed text-fog">
            Set up your profile and answer a few questions. Every concept you know becomes a star.
          </p>
          <button onClick={onSetup} className="mt-6 bg-amber px-5 py-2.5 text-[14px] font-medium text-ink">
            Set up your profile
          </button>
        </div>
      )}

      {data?.profile && sky && (
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto md:flex-row md:overflow-hidden">
          <div className="relative min-h-[380px] min-w-0 flex-1">
            <svg viewBox={`0 0 ${W} ${H}`} className="h-full w-full" preserveAspectRatio="xMidYMid meet" role="img"
              aria-label={`Concept map: ${known.length} of ${inRepo.length} concepts this repo uses are above ${t}`}>
              <defs>
                <filter id="star-glow" x="-200%" y="-200%" width="500%" height="500%">
                  <feGaussianBlur stdDeviation="5" result="b" />
                  <feMerge>
                    <feMergeNode in="b" />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
              </defs>
              {sky.lines.map(([a, b], k) => {
                const lit = a.p >= t && b.p >= t;
                return (
                  <line key={k} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={lit ? AMBER : "#8A97A8"}
                    strokeOpacity={lit ? 0.45 : 0.16} strokeWidth={lit ? 1.4 : 1} />
                );
              })}
              {sky.labels.map((l) => (
                <text key={l.area} x={l.x} y={l.y} textAnchor="middle" className="map-label" fill="#E7E2D8" fillOpacity={0.62} fontSize={15}>
                  {l.area}
                </text>
              ))}
              {sky.stars.map((s) => {
                const isKnown = s.p >= t;
                const lab = s.at ?? (hover?.id === s.id ? { x: s.x + s.r + 6, y: s.y + 4, anchor: "start" as const } : null);
                return (
                  <g key={s.id} onMouseEnter={() => setHover(s)} onMouseLeave={() => setHover((h) => (h?.id === s.id ? null : h))}
                    style={{ cursor: "default" }}>
                    <circle cx={s.x} cy={s.y} r={s.r + 9} fill="transparent" />
                    <circle cx={s.x} cy={s.y} r={s.r} fill={color(s)} fillOpacity={s.in_repo > 0 ? 1 : 0.4}
                      filter={isKnown ? "url(#star-glow)" : undefined} />
                    {hover?.id === s.id && <circle cx={s.x} cy={s.y} r={s.r + 6} fill="none" stroke="#E7E2D8" strokeOpacity={0.7} />}
                    {lab && (
                      <text x={lab.x} y={lab.y} textAnchor={lab.anchor} fontSize={12.5} fill={isKnown ? "#E7E2D8" : "#7D8798"}
                        style={{ fontFamily: "var(--font-barlow)" }}>
                        {s.label}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          </div>

          <aside className="journal-scroll w-full shrink-0 border-t border-line px-7 py-7 md:w-[360px] md:overflow-y-auto md:border-l md:border-t-0">
            <h1 className="text-[26px] font-semibold leading-tight text-paper">
              {known.length} of {inRepo.length} concepts
            </h1>
            <p className="mt-2 text-[14.5px] leading-relaxed text-fog">
              that this repo uses are lit for you: the knowledge-tracing model puts them at {t} or above.{" "}
              {answers > 0 ? `From ${answers} graded answer${answers === 1 ? "" : "s"}` : "No graded answers yet; these come from your setup"}
              {level ? `, starting from ${level === "mid" ? "mid-level" : level}` : ""}.
            </p>

            <h2 className="mt-7 text-[14px] font-semibold text-paper">Learning next</h2>
            <ul className="mt-2 space-y-2">
              {learning.map((c) => (
                <ScoreRow key={c.id} c={c} t={t} />
              ))}
            </ul>

            {strongest.length > 0 && (
              <>
                <h2 className="mt-7 text-[14px] font-semibold text-paper">Strongest</h2>
                <ul className="mt-2 space-y-2">
                  {strongest.map((c) => (
                    <ScoreRow key={c.id} c={c} t={t} />
                  ))}
                </ul>
              </>
            )}

            <div className="mt-8 min-h-[150px] border-t border-line pt-5">
              {hover ? (
                <>
                  <div className="text-[15px] font-semibold text-paper">{hover.label}</div>
                  <div className="mt-0.5 text-[12.5px] text-dim">
                    {hover.area}
                    {hover.risky ? " · security-sensitive" : ""}
                  </div>
                  <p className="mt-2 text-[13.5px] leading-relaxed text-fog">{hover.desc}.</p>
                  <p className="mt-2 font-mono text-[12.5px] text-fog">
                    P(known) {hover.p.toFixed(2)} · {hover.answers} answer{hover.answers === 1 ? "" : "s"} · used in {hover.in_repo}{" "}
                    function{hover.in_repo === 1 ? "" : "s"} here
                  </p>
                </>
              ) : (
                <p className="text-[13px] leading-relaxed text-dim">
                  Each star is a concept. Brightness is how likely you are to know it, and size is how much this repo uses it.
                  Amber stars are above {t}. Hover a star for details.
                </p>
              )}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}

function ScoreRow({ c, t }: { c: Concept; t: number }) {
  return (
    <li className="grid grid-cols-[1fr_72px_36px] items-center gap-3 text-[13px]">
      <span className="truncate text-paper/90">{c.label}</span>
      <span className="relative h-1 bg-ink-3">
        <span className="absolute inset-y-0 left-0" style={{ width: `${c.p * 100}%`, background: c.p >= t ? AMBER : "#8A97A8" }} />
      </span>
      <span className="text-right font-mono text-[12px] text-fog">{c.p.toFixed(2)}</span>
    </li>
  );
}
