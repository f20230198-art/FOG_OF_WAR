"use client";

import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { Cell, Layout } from "@/lib/hexLayout";
import { MapEngine } from "@/lib/mapEngine";
import { pct, primaryAgent } from "@/lib/format";

export type FogMapHandle = {
  reveal: (id: string) => Promise<void>;
  focus: (id: string, insetRight: number) => void;
};

type Props = {
  layout: Layout;
  fogged: Set<string>;
  selectedId: string | null;
  highlight: Set<string>;
  onSelect: (id: string | null) => void;
};

export const FogMap = forwardRef<FogMapHandle, Props>(function FogMap({ layout, fogged, selectedId, highlight, onSelect }, ref) {
  const hostRef = useRef<HTMLDivElement>(null);
  const labelsRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<MapEngine | null>(null);
  const onSelectRef = useRef(onSelect);
  const [hover, setHover] = useState<{ cell: Cell; x: number; y: number } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const engine = new MapEngine();
    engineRef.current = engine;
    engine
      .init(hostRef.current!, labelsRef.current!, {
        onSelect: (id) => onSelectRef.current(id),
        onHover: (cell, x, y) => setHover(cell ? { cell, x, y } : null),
      })
      .catch((e: unknown) => setFailed(e instanceof Error ? e.message : String(e)));
    return () => {
      engine.destroy();
      engineRef.current = null;
    };
  }, []);

  useEffect(() => {
    engineRef.current?.setLayout(layout, fogged);
    // fog changes are pushed separately below; layout only changes on load
  }, [layout]);

  useEffect(() => {
    engineRef.current?.setFog(fogged);
  }, [fogged]);

  useEffect(() => {
    engineRef.current?.setSelected(selectedId);
  }, [selectedId]);

  useEffect(() => {
    engineRef.current?.setHighlight(highlight);
  }, [highlight]);

  useImperativeHandle(ref, () => ({
    reveal: (id) => engineRef.current?.reveal(id) ?? Promise.resolve(),
    focus: (id, inset) => engineRef.current?.focus(id, inset),
  }));

  const hostRect = hostRef.current?.getBoundingClientRect();

  return (
    <div className="absolute inset-0 overflow-hidden">
      <div ref={hostRef} className="absolute inset-0" />
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        <div ref={labelsRef} className="absolute left-0 top-0 origin-top-left" data-zoom="far">
          {layout.fileLabels.map((l) => (
            <div
              key={l.file}
              className="file-label absolute whitespace-nowrap font-mono text-fog"
              style={{ left: l.x, top: l.y, fontSize: 5.5, transform: "translate(-50%, -50%)" }}
            >
              {l.label}
            </div>
          ))}
          {layout.labels.map((l) => (
            <div
              key={l.region}
              className="map-label absolute text-paper"
              style={{
                left: l.x,
                top: l.y,
                fontSize: l.size,
                opacity: l.region ? 0.82 : 0.65,
                transform: "translate(-50%, -50%)",
              }}
            >
              {l.label}
            </div>
          ))}
        </div>
      </div>
      {hover && hostRect && (
        <div
          className="pointer-events-none absolute z-10 max-w-80 border border-line bg-ink-2 px-3 py-2 text-[12px] leading-snug"
          style={{ left: hover.x - hostRect.left + 14, top: hover.y - hostRect.top + 14 }}
        >
          <div className="font-mono text-paper">{hover.cell.tile.qualname}</div>
          <div className="mt-0.5 text-fog">
            {hover.cell.tile.file}:{hover.cell.tile.lineno}
          </div>
          <div className="mt-1 text-fog">
            {hover.cell.tile.ai_fraction > 0
              ? `${pct(hover.cell.tile.ai_fraction)} written by ${primaryAgent(hover.cell.tile.agents)}`
              : "written by a human"}
            {fogged.has(hover.cell.tile.id) ? " · under fog" : ""}
          </div>
        </div>
      )}
      {failed && (
        <div className="absolute inset-0 flex items-center justify-center p-10 text-center">
          <div>
            <p className="font-serif text-2xl italic text-paper">The map needs WebGL to draw the fog.</p>
            <p className="mt-2 text-sm text-fog">{failed}</p>
          </div>
        </div>
      )}
    </div>
  );
});
