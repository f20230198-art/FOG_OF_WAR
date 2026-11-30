import type {
  CalibrationQuestion,
  Check,
  ConceptScore,
  ExplanationResult,
  Graded,
  MapData,
  Profile,
  ProfileResponse,
  Replay,
  RouteEntry,
  RouteNode,
  Stats,
  TileDetail,
  WhatIfOptions,
  WhatIfResult,
} from "./types";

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

/** `entry`: the open route, so the tile's "how the program gets here" follows it. */
export const fetchTile = (id: string, entry?: string | null) =>
  fetch(`/api/tile?id=${encodeURIComponent(id)}${entry ? `&entry=${encodeURIComponent(entry)}` : ""}`, {
    cache: "no-store",
  }).then((r) => json<TileDetail>(r));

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

/** Cached explanation only; resolves to null when there is none (never calls the LLM). */
export const fetchExplanation = async (id: string): Promise<ExplanationResult | null> => {
  const r = await fetch(`/api/explanation?id=${encodeURIComponent(id)}`, { cache: "no-store" });
  if (r.status === 404) return null;
  return json<ExplanationResult>(r);
};

export const fetchLlm = () =>
  fetch("/api/llm", { cache: "no-store" }).then((r) =>
    json<{ available: { name: string; label: string }[]; default: string | null }>(r),
  );

export const explain = (id: string, refresh = false) =>
  fetch("/api/explain", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ id, refresh }),
  }).then((r) => json<ExplanationResult>(r));

export const fetchCheck = (id: string, round = 0) =>
  fetch(`/api/check?id=${encodeURIComponent(id)}&round=${round}`, { cache: "no-store" }).then((r) => json<Check>(r));

const post = <T>(url: string, body: unknown) =>
  fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }).then((r) =>
    json<T>(r),
  );

export const answer = (id: string, qid: string, choice: number, round: number) =>
  post<Graded>("/api/answer", { id, qid, choice, round });

export const clearTile = (id: string, answers: Record<string, number>, round: number) =>
  post<{ cleared: boolean; stats: Stats; reason?: "answers" | "concepts"; below?: ConceptScore[]; threshold?: number; partial?: boolean; wrong?: number; allowed?: number }>(
    "/api/clear",
    { id, answers, round },
  );

export const fetchProfile = () => fetch("/api/profile", { cache: "no-store" }).then((r) => json<ProfileResponse>(r));

export const saveProfile = (p: Omit<Profile, "calibrated">) => post<Profile>("/api/profile", p);

export const fetchCalibration = () =>
  fetch("/api/calibration", { cache: "no-store" }).then((r) => json<{ questions: CalibrationQuestion[] }>(r));

export const submitCalibration = (answers: { id: string; qid: string; choice: number }[]) =>
  post<{ results: (Graded & { fn: string })[] }>("/api/calibration", { answers });

export type AgentProfile = { available: boolean; present: boolean; file: string; markdown: string | null };

export const fetchAgentProfile = () =>
  fetch("/api/agent-profile", { cache: "no-store" }).then((r) => json<AgentProfile>(r));

export const writeAgentProfile = () => fetch("/api/agent-profile", { method: "POST" }).then((r) => json<AgentProfile>(r));

export const removeAgentProfile = () =>
  fetch("/api/agent-profile", { method: "DELETE" }).then((r) => json<{ present: boolean }>(r));

export const fetchRoutes = () =>
  fetch("/api/routes", { cache: "no-store" }).then((r) => json<{ entries: RouteEntry[] }>(r));

export const fetchRoute = (id: string) =>
  fetch(`/api/route?id=${encodeURIComponent(id)}`, { cache: "no-store" }).then((r) =>
    json<{ id: string; tree: RouteNode[] }>(r),
  );

export const fetchPulse = () =>
  fetch("/api/pulse", { cache: "no-store" }).then((r) => json<{ graph: number; state: number }>(r));

export const fetchWhatIf = (id: string, call: number) =>
  fetch(`/api/whatif?id=${encodeURIComponent(id)}&call=${call}`, { cache: "no-store" }).then((r) => json<WhatIfOptions>(r));

export const runWhatIf = (id: string, call: number, args: Record<string, string>) =>
  post<WhatIfResult>("/api/whatif", { id, call, args });
