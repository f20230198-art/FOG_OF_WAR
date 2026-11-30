import type { MapData, Replay, Stats, TileDetail } from "./types";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = body.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const fetchMap = () => fetch("/api/map", { cache: "no-store" }).then((r) => json<MapData>(r));

export const fetchTile = (id: string) =>
  fetch(`/api/tile?id=${encodeURIComponent(id)}`, { cache: "no-store" }).then((r) => json<TileDetail>(r));

export const fetchCommitTiles = (sha: string) =>
  fetch(`/api/commit?sha=${encodeURIComponent(sha)}`, { cache: "no-store" }).then((r) =>
    json<{ tiles: string[] }>(r),
  );

export const markUnderstood = (id: string) =>
  fetch("/api/understood", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ id }),
  }).then((r) => json<{ stats: Stats }>(r));

export const restoreFog = (id: string) =>
  fetch(`/api/understood?id=${encodeURIComponent(id)}`, { method: "DELETE" }).then((r) =>
    json<{ stats: Stats }>(r),
  );

export const fetchReplay = (id: string, call?: number) =>
  fetch(`/api/replay?id=${encodeURIComponent(id)}${call !== undefined ? `&call=${call}` : ""}`, {
    cache: "no-store",
  }).then((r) => json<Replay>(r));
