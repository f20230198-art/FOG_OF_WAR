"use client";

import "@xyflow/react/dist/base.css";
import {
  BaseEdge,
  Handle,
  Position,
  ReactFlow,
  ViewportPortal,
  getStraightPath,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { motion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { HexGlyph } from "./TilePanel";
import { fetchReplay, fetchWhatIf, runWhatIf } from "@/lib/api";
import type { Replay, ReplayStep, WhatIfOptions, WhatIfResult } from "@/lib/types";

const NODE_W = 230;
const NODE_H = 54;
const COL = 310;
const ROW = 78;
const STEP_MS = 1300; // one step at 1x: travel, then a pause on the caption
const SPEEDS = [1, 2, 4];

type NodeState = "active" | "visited" | "idle";
type FnData = { name: string; file: string; fogged: boolean; state: NodeState; last: string | null; lastKind: string | null };
type FnNode = Node<FnData, "fn">;
type EdgeData = { state: "active" | "done" | "idle"; count: number };
type TraceEdge = Edge<EdgeData, "trace">;

const VERB: Record<string, string> = { return: "returned", yield: "yielded", raise: "raised" };

function short(s: string | null | undefined, n = 46): string {
  if (!s) return "";
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

function argText(args: Record<string, string> | undefined, n = 60): string {
  if (!args) return "";
  const parts = Object.entries(args).filter(([k]) => k !== "self" && k !== "cls");
  return short(parts.map(([k, v]) => `${k}=${v}`).join(", "), n);
}

function FnNodeView({ data }: NodeProps<FnNode>) {
  const border =
    data.state === "active" ? "border-amber" : data.state === "visited" ? "border-paper/30" : "border-line";
  return (
    <div
      className={`flex flex-col justify-center gap-0.5 border px-3 transition-[border-color,background-color] duration-300 ${border} ${data.state === "active" ? "bg-ink-3" : "bg-ink-2"}`}
      style={{
        width: NODE_W,
        height: NODE_H,
        opacity: data.state === "idle" ? 0.55 : 1,
      }}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} style={{ opacity: 0 }} />
      <div className="flex items-center gap-2">
        <HexGlyph lit={!data.fogged} />
        <span className="truncate font-mono text-[12.5px] text-paper">{data.name}</span>
      </div>
      <div className="truncate pl-[18px] font-mono text-[11px] text-fog">
        {data.last !== null ? (
          <>
            {VERB[data.lastKind ?? "return"]} <span className={data.lastKind === "raise" ? "text-paper" : "text-amber"}>{short(data.last, 30)}</span>
          </>
        ) : (
          <span className="text-dim">{data.file}</span>
        )}
      </div>
      <Handle type="source" position={Position.Right} isConnectable={false} style={{ opacity: 0 }} />
    </div>
  );
}

function TraceEdgeView({ id, sourceX, sourceY, targetX, targetY, data }: EdgeProps<TraceEdge>) {
  const [path, lx, ly] = getStraightPath({ sourceX, sourceY, targetX, targetY });
  const state = data?.state ?? "idle";
  const stroke = state === "active" ? "#F2B84B" : state === "done" ? "rgba(231,226,216,0.32)" : "#232B36";
  return (
    <BaseEdge
      id={id}
      path={path}
      style={{ stroke, strokeWidth: state === "active" ? 2 : 1.25, transition: "stroke 300ms" }}
      label={data && data.count > 1 ? `×${data.count}` : undefined}
      labelX={lx}
      labelY={ly - 8}
      labelStyle={{ fill: "#8A97A8", fontSize: 10, fontFamily: "var(--font-geist-mono)" }}
      labelShowBg={false}
    />
  );
}

/** Fit the whole run on screen once the stage has its final size. */
function FitOnLoad({ k }: { k: number }) {
  const rf = useReactFlow();
  useEffect(() => {
    let raf = requestAnimationFrame(() => {
      raf = requestAnimationFrame(() => void rf.fitView({ padding: 0.12, maxZoom: 1.1 }));
    });
    return () => cancelAnimationFrame(raf);
  }, [k, rf]);
  return null;
}

const nodeTypes = { fn: FnNodeView };
const edgeTypes = { trace: TraceEdgeView };

function caption(s: ReplayStep, name: (id: string | null) => string): React.ReactNode {
  const v = (x: React.ReactNode, raise = false) => (
    <span className={`font-mono ${raise ? "text-paper" : "text-amber"}`}>{x}</span>
  );
  if (s.kind === "call") {
    const call = (
      <span className="font-mono text-paper">
        {name(s.fn)}({v(argText(s.args, 90))})
      </span>
    );
    return s.from ? (
      <>
        <span className="font-mono">{name(s.from)}</span> calls {call}
      </>
    ) : (
      <>The recorded run calls {call}</>
    );
  }
  const what = s.kind === "raise" ? v(short(s.value, 90), true) : v(short(s.value, 90));
  return (
    <>
      <span className="font-mono text-paper">{name(s.fn)}</span> {VERB[s.kind]} {what}
      {s.to ? (
        <>
          {" "}to <span className="font-mono">{name(s.to)}</span>
        </>
      ) : null}
    </>
  );
}

type Props = {
  tileId: string;
  call?: number;
  /** open paused at this trace event instead of playing from the start */
  startEvent?: number;
  rightInset: number;
  onClose: () => void;
  onPickCall: (call: number) => void;
  onStep: (s: { fn: string; line: number | null; marks?: number[] } | null) => void;
  onOpenTile: (id: string) => void;
};

export function ReplayStage({ tileId, call, startEvent, rightInset, onClose, onPickCall, onStep, onOpenTile }: Props) {
  const [data, setData] = useState<Replay | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const jumped = useRef(false);
  const trackRef = useRef<HTMLDivElement>(null);
  // what-if: change one value of this recorded call and run it again
  const [recorded, setRecorded] = useState<Replay | null>(null); // the recorded run, while a what-if is shown
  const [wiOpen, setWiOpen] = useState(false);
  const [wiOpts, setWiOpts] = useState<WhatIfOptions | null>(null);
  const [wiVals, setWiVals] = useState<Record<string, string>>({});
  const [wiBusy, setWiBusy] = useState(false);
  const [wiErr, setWiErr] = useState<string | null>(null);
  const [wiRes, setWiRes] = useState<WhatIfResult | null>(null);

  useEffect(() => {
    let live = true;
    setError(null);
    setRecorded(null);
    setWiOpen(false);
    setWiOpts(null);
    setWiRes(null);
    setWiErr(null);
    fetchReplay(tileId, call)
      .then((r) => {
        if (!live) return;
        setData(r);
        const at = startEvent !== undefined ? r.steps.findIndex((s) => s.i === startEvent) : -1;
        jumped.current = at >= 0;
        setStep(Math.max(0, at));
        setPlaying(at < 0);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [tileId, call, startEvent]);

  const n = data?.steps.length ?? 0;

  // playback clock
  useEffect(() => {
    if (!playing || !data) return;
    if (step >= n - 1) {
      setPlaying(false);
      return;
    }
    const t = setTimeout(() => {
      jumped.current = false;
      setStep((s) => Math.min(n - 1, s + 1));
    }, STEP_MS / speed);
    return () => clearTimeout(t);
  }, [playing, step, speed, data, n]);

  useEffect(() => {
    onStep(
      data
        ? { fn: data.root.fn, line: data.steps[step]?.root_line ?? null, marks: wiRes?.only_whatif_lines }
        : null,
    );
  }, [data, step, onStep, wiRes]);
  useEffect(() => () => onStep(null), [onStep]);

  const jump = useCallback(
    (k: number) => {
      jumped.current = true;
      setStep(Math.max(0, Math.min(n - 1, k)));
    },
    [n],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "SELECT" || tag === "INPUT") return;
      if (e.key === " ") {
        e.preventDefault();
        if (step >= n - 1) jump(0);
        setPlaying((p) => !p);
      } else if (e.key === "ArrowRight") {
        setPlaying(false);
        jump(step + 1);
      } else if (e.key === "ArrowLeft") {
        setPlaying(false);
        jump(step - 1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [step, n, jump]);

  // layout: one column per call depth, one row per function in first-seen order
  const pos = useMemo(() => {
    const m = new Map<string, { x: number; y: number }>();
    data?.nodes.forEach((nd, k) => m.set(nd.id, { x: nd.depth * COL, y: k * ROW }));
    return m;
  }, [data]);

  const nameOf = useCallback(
    (id: string | null) => {
      if (!id || !data) return "";
      const nd = data.nodes.find((x) => x.id === id);
      const q = nd ? nd.name : id.split("::").pop() ?? id;
      return q.replace(/\.<locals>\./g, ".");
    },
    [data],
  );

  // everything that has happened up to (and including) the current step
  const view = useMemo(() => {
    if (!data || !n) return null;
    const cur = data.steps[step];
    const visited = new Set<string>();
    const last = new Map<string, { v: string | null; k: string }>();
    const done = new Set<string>();
    for (let k = 0; k <= step; k++) {
      const s = data.steps[k];
      if (s.kind === "call") {
        visited.add(s.fn);
        if (s.from) done.add(`${s.from}->${s.fn}`);
      } else last.set(s.fn, { v: s.value ?? null, k: s.kind });
    }
    if (data.entry) visited.add(data.entry);
    const at = cur.kind === "call" ? cur.fn : cur.to ?? cur.fn;
    const activeEdge = cur.kind === "call" ? (cur.from ? `${cur.from}->${cur.fn}` : null) : cur.to ? `${cur.to}->${cur.fn}` : null;

    const nodes: FnNode[] = data.nodes.map((nd) => ({
      id: nd.id,
      type: "fn",
      position: pos.get(nd.id)!,
      width: NODE_W,
      height: NODE_H,
      data: {
        name: nd.name.replace(/\.<locals>\./g, "."),
        file: nd.file,
        fogged: nd.fogged,
        state: nd.id === at ? "active" : visited.has(nd.id) ? "visited" : "idle",
        last: last.get(nd.id)?.v ?? null,
        lastKind: last.get(nd.id)?.k ?? null,
      },
    }));
    const edges: TraceEdge[] = data.edges.map((e) => {
      const key = `${e.from}->${e.to}`;
      return {
        id: key,
        source: e.from,
        target: e.to,
        type: "trace",
        data: { count: e.count, state: key === activeEdge ? "active" : done.has(key) ? "done" : "idle" },
      };
    });

    // the dot travels along the edge it is following, carrying the real value
    const left = (id: string) => ({ x: pos.get(id)!.x, y: pos.get(id)!.y + NODE_H / 2 });
    const right = (id: string) => ({ x: pos.get(id)!.x + NODE_W, y: pos.get(id)!.y + NODE_H / 2 });
    let a: { x: number; y: number };
    let b: { x: number; y: number };
    if (cur.kind === "call") {
      b = left(cur.fn);
      a = cur.from ? right(cur.from) : { x: b.x - 70, y: b.y };
    } else {
      a = left(cur.fn);
      b = cur.to ? right(cur.to) : { x: right(cur.fn).x + 70, y: a.y };
    }
    const carry = cur.kind === "call" ? argText(cur.args, 44) || "()" : short(cur.value, 44);
    return { cur, nodes, edges, a, b, carry };
  }, [data, n, step, pos]);

  const t0 = data?.steps[0]?.t ?? 0;
  const travel = jumped.current ? 0.15 : Math.min(0.7, (STEP_MS / speed / 1000) * 0.55);

  const onTrack = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = trackRef.current;
    if (!el || !n) return;
    const r = el.getBoundingClientRect();
    setPlaying(false);
    jump(Math.floor(((e.clientX - r.left) / r.width) * n));
  };

  const rootName = data ? nameOf(data.root.fn) : "";
  const base = recorded ?? data; // the recorded call the what-if starts from

  const openWhatIf = async () => {
    if (!base) return;
    setWiOpen(true);
    setWiErr(null);
    try {
      const o = await fetchWhatIf(tileId, base.root.event);
      setWiOpts(o);
      setWiVals(Object.fromEntries(o.args.map((a) => [a.name, a.value])));
    } catch (e) {
      setWiErr(e instanceof Error ? e.message : String(e));
    }
  };

  const doWhatIf = async () => {
    if (!base || !wiOpts) return;
    const changes = Object.fromEntries(
      wiOpts.args.filter((a) => a.editable && wiVals[a.name].trim() !== a.value).map((a) => [a.name, wiVals[a.name].trim()]),
    );
    if (!Object.keys(changes).length) {
      setWiErr("Change at least one value first.");
      return;
    }
    setWiBusy(true);
    setWiErr(null);
    try {
      const res = await runWhatIf(tileId, base.root.event, changes);
      setRecorded(base);
      setWiRes(res);
      setData({ ...res.whatif.replay, trace: base.trace, calls: base.calls });
      jumped.current = false;
      setStep(0);
      setPlaying(true);
    } catch (e) {
      setWiErr(e instanceof Error ? e.message : String(e));
    } finally {
      setWiBusy(false);
    }
  };

  const backToRecorded = () => {
    if (!recorded) return;
    setData(recorded);
    setRecorded(null);
    setWiRes(null);
    setStep(0);
    setPlaying(true);
  };

  return (
    <motion.section
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.25 }}
      className="absolute bottom-0 left-0 top-0 z-20 flex flex-col border-r border-line bg-ink"
      style={{ right: rightInset }}
    >
      <header className="flex items-start justify-between gap-6 border-b border-line px-7 py-4">
        <div className="min-w-0">
          <div className="flex items-baseline gap-3">
            <h2 className="text-[22px] font-semibold leading-none text-paper">Replay</h2>
            {data && (
              <span className="truncate font-mono text-[13px] text-fog">
                {rootName}({argText(data.root.args, 70)})
              </span>
            )}
          </div>
          {data && !wiRes && (
            <p className="mt-1.5 text-[12.5px] text-dim">
              Recorded by <span className="font-mono text-fog">{data.trace.command.join(" ")}</span> on{" "}
              {new Date(data.trace.started_at).toLocaleString()}.
            </p>
          )}
          {wiRes && (
            <p className="mt-1.5 text-[12.5px] text-amber">
              What-if run, not part of the recording:{" "}
              <span className="font-mono">
                {Object.entries(wiRes.changed)
                  .map(([k, v]) => `${k}=${v.to}`)
                  .join(", ")}
              </span>
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-3">
          {data && !wiOpen && (
            <button
              onClick={openWhatIf}
              className="border border-line px-3 py-1.5 text-[13px] text-paper hover:border-fog/60"
              title="Change a value in this call and run it again"
            >
              What if…
            </button>
          )}
          {data && !wiRes && data.calls.length > 1 && (
            <select
              value={data.root.event}
              onChange={(e) => onPickCall(Number(e.target.value))}
              className="max-w-80 border border-line bg-ink-2 px-2 py-1.5 font-mono text-[12px] text-paper outline-none"
              aria-label="Which recorded call to replay"
            >
              {data.calls.map((c, k) => (
                <option key={c.event} value={c.event}>
                  call {k + 1}: ({argText(c.args, 34)}) {c.exit ? `${VERB[c.exit]} ${short(c.value, 20)}` : ""} · {c.events} events
                </option>
              ))}
            </select>
          )}
          <button onClick={onClose} aria-label="Close replay" className="p-2 text-fog hover:text-paper">
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden>
              <path d="M2 2l10 10M12 2L2 12" stroke="currentColor" strokeWidth="1.4" />
            </svg>
          </button>
        </div>
      </header>

      {wiOpen && (
        <div className="border-b border-line bg-ink-2 px-7 py-4">
          {!wiOpts && !wiErr && <p className="text-[13px] text-fog">Checking whether this call can be run again…</p>}
          {wiOpts && !wiOpts.eligible && (
            <p className="text-[13.5px] leading-relaxed text-fog">
              <span className="text-paper">This call cannot be re-run here.</span> {wiOpts.reason}
            </p>
          )}
          {wiOpts?.eligible && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
              <span className="text-[14px] font-semibold text-paper">What if</span>
              {wiOpts.args.map((a) => (
                <label key={a.name} className="flex items-center gap-1.5 font-mono text-[13px] text-fog">
                  {a.name}=
                  <input
                    value={wiVals[a.name] ?? ""}
                    disabled={!a.editable || wiBusy}
                    onChange={(e) => setWiVals((v) => ({ ...v, [a.name]: e.target.value }))}
                    onKeyDown={(e) => e.key === "Enter" && doWhatIf()}
                    size={Math.min(28, Math.max(4, (wiVals[a.name] ?? "").length + 1))}
                    className={`border bg-ink px-1.5 py-1 text-paper outline-none focus:border-amber ${
                      wiVals[a.name] !== a.value ? "border-amber/70" : "border-line"
                    }`}
                  />
                </label>
              ))}
              <button
                onClick={doWhatIf}
                disabled={wiBusy}
                className="bg-amber px-3.5 py-1.5 text-[13px] font-medium text-ink disabled:bg-ink-3 disabled:text-dim"
              >
                {wiBusy ? "Running…" : "Run it"}
              </button>
            </div>
          )}
          {wiErr && <p className="mt-2 text-[13px] text-paper">{wiErr}</p>}
          {wiRes && (
            <div className="mt-3 text-[14px] leading-relaxed text-paper/90">
              <p>
                {rootName} {wiRes.whatif.exit === "raise" ? "raised" : "returned"}{" "}
                <span className="font-mono text-amber">{short(wiRes.whatif.value, 60)}</span> instead of{" "}
                <span className="font-mono">{short(wiRes.recorded.value, 60)}</span>
                {wiRes.only_whatif_lines.length > 0 && (
                  <>
                    {" "}and ran line{wiRes.only_whatif_lines.length > 1 ? "s" : ""} {wiRes.only_whatif_lines.join(", ")}
                    {wiRes.only_baseline_lines.length > 0 && <> instead of {wiRes.only_baseline_lines.join(", ")}</>}
                  </>
                )}
                .
              </p>
              <p className="mt-1 text-[12.5px] text-dim">
                {wiRes.reproduced
                  ? "Running it again with the recorded values gave the recorded result, so the comparison is fair."
                  : "Careful: running it again with the recorded values did not give the recorded result, so this function depends on state the replay cannot restore."}
              </p>
            </div>
          )}
          <div className="mt-3 flex gap-4 text-[12.5px]">
            {wiRes && (
              <button onClick={backToRecorded} className="text-amber underline decoration-amber/40 underline-offset-2">
                Back to the recorded run
              </button>
            )}
            <button
              onClick={() => {
                backToRecorded();
                setWiOpen(false);
                setWiErr(null);
              }}
              className="text-dim hover:text-paper"
            >
              Close what-if
            </button>
          </div>
        </div>
      )}

      <div className="relative min-h-0 flex-1">
        {error && <p className="p-8 text-sm text-fog">{error}</p>}
        {view && data && (
          <ReactFlow<FnNode, TraceEdge>
            key={`${wiRes ? "w" : "r"}${data.root.event}`}
            nodes={view.nodes}
            edges={view.edges}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            fitView
            fitViewOptions={{ padding: 0.2, maxZoom: 1.2 }}
            minZoom={0.15}
            nodesConnectable={false}
            elementsSelectable={false}
            nodesDraggable={false}
            onNodeClick={(_, nd) => {
              const meta = data.nodes.find((x) => x.id === nd.id);
              if (meta?.on_map) onOpenTile(nd.id);
            }}
            style={{ background: "#0E1116" }}
          >
            <FitOnLoad k={wiRes ? -1 - data.root.event : data.root.event} />
            <ViewportPortal>
              <motion.div
                className="pointer-events-none absolute left-0 top-0"
                initial={false}
                animate={{ x: [view.a.x, view.b.x], y: [view.a.y, view.b.y] }}
                transition={{ duration: travel, ease: "easeInOut" }}
                style={{ zIndex: 1000 }}
              >
                <div className="-translate-x-1/2 -translate-y-1/2">
                  <div
                    className="h-3 w-3 rounded-full bg-amber"
                    style={{ boxShadow: "0 0 10px 3px rgba(242,184,75,0.55), 0 0 28px rgba(242,184,75,0.35)" }}
                  />
                </div>
                <div className="absolute bottom-3 left-1/2 -translate-x-1/2 whitespace-nowrap border border-amber/40 bg-ink-2 px-2 py-0.5 font-mono text-[11px] text-paper">
                  {view.carry}
                </div>
              </motion.div>
            </ViewportPortal>
          </ReactFlow>
        )}
      </div>

      {view && data && (
        <footer className="border-t border-line px-7 pb-5 pt-4">
          <p className="min-h-[24px] truncate text-[15px] text-fog">{caption(view.cur, nameOf)}</p>
          {data.truncated && (
            <p className="mt-1 text-[11.5px] text-dim">
              This call ran longer than the replay window or the recorder&apos;s event cap, so the replay ends early.
            </p>
          )}
          <div className="mt-3 flex items-center gap-4">
            <button
              onClick={() => {
                if (step >= n - 1) jump(0);
                setPlaying((p) => !p);
              }}
              aria-label={playing ? "Pause" : "Play"}
              className="flex h-9 w-9 shrink-0 items-center justify-center bg-amber text-ink hover:brightness-110"
            >
              {playing ? (
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden>
                  <rect x="2" y="1" width="3" height="10" fill="currentColor" />
                  <rect x="7" y="1" width="3" height="10" fill="currentColor" />
                </svg>
              ) : (
                <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden>
                  <path d="M2.5 1v10l8.5-5z" fill="currentColor" />
                </svg>
              )}
            </button>
            <div
              ref={trackRef}
              onPointerDown={(e) => {
                e.currentTarget.setPointerCapture(e.pointerId);
                onTrack(e);
              }}
              onPointerMove={(e) => e.buttons === 1 && onTrack(e)}
              className="relative flex h-8 flex-1 cursor-pointer items-end gap-px"
              role="slider"
              aria-label="Replay position"
              aria-valuemin={1}
              aria-valuemax={n}
              aria-valuenow={step + 1}
            >
              {data.steps.map((s, k) => (
                <div
                  key={k}
                  className="flex-1"
                  style={{
                    height: 6 + Math.min(s.depth, 6) * 3.5,
                    background:
                      s.kind === "call"
                        ? k <= step ? "#F2B84B" : "rgba(242,184,75,0.22)"
                        : s.kind === "raise"
                          ? k <= step ? "#E7E2D8" : "rgba(231,226,216,0.22)"
                          : k <= step ? "#8A97A8" : "rgba(138,151,168,0.22)",
                  }}
                />
              ))}
              <div
                className="pointer-events-none absolute -top-1 bottom-0 w-px bg-paper"
                style={{ left: `${((step + 0.5) / n) * 100}%` }}
              />
            </div>
            <span className="w-44 shrink-0 text-right font-mono text-[12px] tabular-nums text-fog">
              step {step + 1}/{n} · {(view.cur.t - t0).toFixed(2)} ms
            </span>
            <div className="flex shrink-0 border border-line">
              {SPEEDS.map((sp) => (
                <button
                  key={sp}
                  onClick={() => setSpeed(sp)}
                  className={`px-2.5 py-1.5 font-mono text-[12px] ${speed === sp ? "bg-ink-3 text-paper" : "text-dim hover:text-fog"}`}
                >
                  {sp}x
                </button>
              ))}
            </div>
          </div>
          <p className="mt-2 text-[11.5px] text-dim">
            Space plays or pauses · arrow keys step · drag the timeline to scrub · bar height is call depth · click a box to open that function
          </p>
        </footer>
      )}
    </motion.section>
  );
}
