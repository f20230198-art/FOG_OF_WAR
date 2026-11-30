"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FogMap, type FogMapHandle } from "@/components/FogMap";
import { PANEL_WIDTH, TilePanel } from "@/components/TilePanel";
import { ReplayStage } from "@/components/Replay";
import { Onboarding } from "@/components/Onboarding";
import { AgentProfile } from "@/components/AgentProfile";
import { Constellation } from "@/components/Constellation";
import { Legend, RecentChanges, TopBar } from "@/components/Chrome";
import { ROUTES_WIDTH, Routes } from "@/components/Routes";
import { fetchCommitTiles, fetchMap, fetchProfile, fetchPulse, fetchTile, markUnderstood, restoreFog } from "@/lib/api";
import { layoutMap } from "@/lib/hexLayout";
import type { MapData, Stats, TileDetail } from "@/lib/types";

export default function Home() {
  const [map, setMap] = useState<MapData | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [fogged, setFogged] = useState<Set<string>>(new Set());
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<TileDetail | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [highlight, setHighlight] = useState<Set<string>>(new Set());
  const [replay, setReplay] = useState<{ id: string; call?: number; startEvent?: number } | null>(null);
  const [replayLine, setReplayLine] = useState<{ fn: string; line: number | null; marks?: number[] } | null>(null);
  const mapRef = useRef<FogMapHandle>(null);
  const [onboarding, setOnboarding] = useState(false);
  const [agent, setAgent] = useState(false);
  const [you, setYou] = useState(false);
  const [routesOpen, setRoutesOpen] = useState(false);
  const routeEntry = useRef<string | null>(null); // the open route, if any
  const followRoute = useCallback((id: string | null) => {
    routeEntry.current = id;
  }, []);

  // First visit: onboarding, unless there is a profile or it was skipped this session.
  useEffect(() => {
    if (sessionStorage.getItem("fog-skip-onboarding")) return;
    fetchProfile()
      .then((p) => !p.profile && setOnboarding(true))
      .catch(() => {});
  }, []);

  const reloadTile = useCallback(() => {
    if (selected) fetchTile(selected, routeEntry.current).then(setDetail).catch(() => {});
  }, [selected]);

  useEffect(() => {
    fetchMap()
      .then((m) => {
        setMap(m);
        setStats(m.stats);
        setFogged(new Set(m.tiles.filter((t) => t.fogged).map((t) => t.id)));
      })
      .catch((e: Error) => setLoadError(e.message));
  }, []);

  // Deep links: /?tile=<id> opens that tile; add &replay=1 to start its replay.
  useEffect(() => {
    if (!map) return;
    const q = new URLSearchParams(window.location.search);
    const id = q.get("tile");
    if (id && map.tiles.some((t) => t.id === id)) {
      select(id);
      if (q.get("replay")) setReplay({ id });
    } else if (map.tiles.length) {
      setRoutesOpen(true); // no tile asked for: begin where the code begins
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map]);

  const layout = useMemo(() => (map ? layoutMap(map.tiles, map.repo.name) : null), [map]);

  // Live map: when the graph is rebuilt (the Claude Code hook after an edit) or fog is cleared elsewhere
  // (/fog in the terminal), fog rolls in over new AI code and lifts from cleared tiles, without a reload.
  const mapNow = useRef<MapData | null>(null);
  const foggedNow = useRef<Set<string>>(new Set());
  useEffect(() => {
    mapNow.current = map;
    foggedNow.current = fogged;
  }, [map, fogged]);
  useEffect(() => {
    let last: string | null = null;
    let busyPoll = false;
    const shape = (m: MapData) => m.tiles.map((t) => `${t.id}:${t.file}:${t.lines}`).join("|");
    const tick = async () => {
      if (busyPoll || document.hidden || !mapNow.current) return;
      busyPoll = true;
      try {
        const p = await fetchPulse();
        const sig = `${p.graph}:${p.state}`;
        if (last === null) last = sig;
        if (sig === last) return;
        last = sig;
        const m = await fetchMap();
        const next = new Set(m.tiles.filter((t) => t.fogged).map((t) => t.id));
        setStats(m.stats);
        if (shape(m) !== shape(mapNow.current)) {
          setMap(m); // new or changed functions: rebuild the layout; new fog rolls in
          setFogged(next);
          return;
        }
        const lifted = [...foggedNow.current].filter((id) => !next.has(id));
        setFogged((prev) => new Set([...next, ...lifted.filter((id) => prev.has(id))]));
        for (const id of lifted) await mapRef.current?.reveal(id);
        setFogged(next);
      } catch {
        // the server may be restarting; try again on the next tick
      } finally {
        busyPoll = false;
      }
    };
    const timer = setInterval(tick, 2500);
    return () => clearInterval(timer);
  }, []);

  const select = useCallback((id: string | null) => {
    setSelected(id);
    setDetailError(null);
    if (!id) return;
    setLoading(true);
    fetchTile(id, routeEntry.current)
      .then((d) => setDetail(d))
      .catch((e: Error) => setDetailError(e.message))
      .finally(() => setLoading(false));
    mapRef.current?.focus(id, PANEL_WIDTH);
  }, []);

  // Esc / close: the replay first, then the panel.
  const close = useCallback(() => {
    if (replay) setReplay(null);
    else setSelected(null);
  }, [replay]);

  const onReplayStep = useCallback(
    (s: { fn: string; line: number | null; marks?: number[] } | null) => setReplayLine(s),
    [],
  );

  const onMarkUnderstood = useCallback(async () => {
    if (!detail) return;
    const id = detail.id;
    setBusy(true);
    try {
      const res = await markUnderstood(id);
      setStats(res.stats); // debt meter ticks down alongside the reveal
      await mapRef.current?.reveal(id);
      setFogged((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
      setDetail((d) => (d && d.id === id ? { ...d, fogged: false, understood: true } : d));
    } catch (e) {
      setDetailError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [detail]);

  // A passed check: the server already recorded it; run the reveal and update local state.
  const onCheckCleared = useCallback(
    async (s: Stats) => {
      if (!detail) return;
      const id = detail.id;
      setReplay(null); // the reveal happens on the map, so make sure it is visible
      mapRef.current?.focus(id, PANEL_WIDTH);
      await new Promise((r) => setTimeout(r, 450));
      setStats(s);
      await mapRef.current?.reveal(id);
      setFogged((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
      setDetail((d) => (d && d.id === id ? { ...d, fogged: false, understood: true } : d));
    },
    [detail],
  );

  const onRestoreFog = useCallback(async () => {
    if (!detail) return;
    const id = detail.id;
    setBusy(true);
    try {
      const res = await restoreFog(id);
      setStats(res.stats);
      setFogged((prev) => new Set(prev).add(id));
      setDetail((d) => (d && d.id === id ? { ...d, fogged: true, understood: false } : d));
    } finally {
      setBusy(false);
    }
  }, [detail]);

  const pickCommit = useCallback(
    (sha: string) => {
      fetchCommitTiles(sha).then(({ tiles }) => {
        setHighlight((prev) => {
          const same = prev.size === tiles.length && tiles.every((t) => prev.has(t));
          return same ? new Set() : new Set(tiles);
        });
        if (tiles[0]) select(tiles[0]);
      });
    },
    [select],
  );

  const open = selected !== null;

  return (
    <div className="flex h-full flex-col bg-ink">
      <TopBar
        map={map}
        stats={stats}
        onRoutes={() => setRoutesOpen((v) => !v)}
        routesOpen={routesOpen}
        onProfile={() => setYou(true)}
        onAgent={() => setAgent(true)}
      />
      {you && (
        <Constellation
          onClose={() => setYou(false)}
          onSetup={() => {
            setYou(false);
            setOnboarding(true);
          }}
        />
      )}
      {agent && (
        <AgentProfile
          onClose={() => setAgent(false)}
          onSetup={() => {
            setAgent(false);
            setOnboarding(true);
          }}
        />
      )}
      {onboarding && (
        <Onboarding
          onDone={() => {
            setOnboarding(false);
            reloadTile();
          }}
          onSkip={() => {
            sessionStorage.setItem("fog-skip-onboarding", "1");
            setOnboarding(false);
          }}
        />
      )}
      <main className="relative flex-1 overflow-hidden">
        {layout && map && (
          <FogMap ref={mapRef} layout={layout} fogged={fogged} selectedId={selected} highlight={highlight} onSelect={select} />
        )}

        {map && stats && (
          <div
            className="pointer-events-none absolute bottom-5 z-10 flex items-end gap-4"
            style={{ left: routesOpen ? ROUTES_WIDTH + 20 : 20, right: open ? PANEL_WIDTH + 20 : 20 }}
          >
            <Legend stats={stats} authorship={map.authorship} />
            {/* with a route and a tile both open, the strip would be squeezed to nothing: the route is the focus */}
            {!(routesOpen && open) && (
              <div className="min-w-0 flex-1">
                <RecentChanges map={map} onPick={pickCommit} />
              </div>
            )}
          </div>
        )}

        {map && map.tiles.length === 0 && (
          <div className="absolute inset-0 flex items-center justify-center">
            <p className="text-[22px] font-semibold text-fog">No Python functions found in {map.repo.name}.</p>
          </div>
        )}

        {loadError && (
          <div className="absolute inset-0 flex items-center justify-center p-10">
            <div className="max-w-lg text-center">
              <p className="text-[26px] font-semibold text-paper">No map to show yet.</p>
              <p className="mt-3 text-sm leading-relaxed text-fog">{loadError}</p>
              <p className="mt-4 font-mono text-[13px] text-dim">fog init &lt;repo&gt; &amp;&amp; fog open &lt;repo&gt;</p>
            </div>
          </div>
        )}

        {map && map.tiles.length > 0 && (
          <Routes
            open={routesOpen}
            selectedId={selected}
            version={`${map.scanned_at}:${fogged.size}`}
            onClose={() => setRoutesOpen(false)}
            onSelect={select}
            onHighlight={setHighlight}
            onEntry={followRoute}
          />
        )}

        <TilePanel
          open={open}
          detail={selected && detail?.id === selected ? detail : null}
          loading={loading}
          error={detailError}
          busy={busy}
          onClose={close}
          onNavigate={select}
          onMarkUnderstood={onMarkUnderstood}
          onRestoreFog={onRestoreFog}
          onReplay={(call, startEvent) => detail && setReplay({ id: detail.id, call, startEvent })}
          onCheckCleared={onCheckCleared}
          activeLine={replay && replayLine && detail && replayLine.fn === detail.id ? replayLine.line : null}
          whatifLines={replay && replayLine && detail && replayLine.fn === detail.id ? (replayLine.marks ?? null) : null}
        />

        {replay && open && (
          <ReplayStage
            tileId={replay.id}
            call={replay.call}
            startEvent={replay.startEvent}
            rightInset={PANEL_WIDTH}
            onClose={() => setReplay(null)}
            onPickCall={(call) => setReplay({ id: replay.id, call })}
            onStep={onReplayStep}
            onOpenTile={select}
          />
        )}
      </main>
    </div>
  );
}
