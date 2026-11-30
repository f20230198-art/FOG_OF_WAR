// Map layout: folders -> files -> functions packed with d3-hierarchy, then each
// function snapped to its own cell on a pointy-top hex grid. Folders end up as
// contiguous regions ("countries"), files as provinces inside them.

import { hierarchy, pack } from "d3-hierarchy";
import type { Tile } from "./types";

export const HEX = 14; // world units, centre to corner
const SQRT3 = Math.sqrt(3);

export type Cell = {
  q: number;
  r: number;
  x: number;
  y: number;
  tile: Tile;
  region: string; // folder path ("" = repo root)
};

export type RegionLabel = { region: string; label: string; x: number; y: number; size: number; cells: number };
export type FileLabel = { file: string; label: string; x: number; y: number };

export type Layout = {
  cells: Cell[];
  byId: Map<string, Cell>;
  byKey: Map<string, Cell>;
  labels: RegionLabel[];
  fileLabels: FileLabel[];
  bounds: { x: number; y: number; w: number; h: number };
};

type Node = { name: string; path: string; kind: "root" | "dir" | "file" | "tile"; children?: Node[]; tile?: Tile };

export const key = (q: number, r: number) => `${q},${r}`;

export function axialToPixel(q: number, r: number): [number, number] {
  return [HEX * SQRT3 * (q + r / 2), HEX * 1.5 * r];
}

export function pixelToAxial(x: number, y: number): [number, number] {
  const qf = ((SQRT3 / 3) * x - y / 3) / HEX;
  const rf = ((2 / 3) * y) / HEX;
  const sf = -qf - rf;
  let q = Math.round(qf);
  let r = Math.round(rf);
  const s = Math.round(sf);
  const dq = Math.abs(q - qf);
  const dr = Math.abs(r - rf);
  const ds = Math.abs(s - sf);
  if (dq > dr && dq > ds) q = -r - s;
  else if (dr > ds) r = -q - s;
  return [q, r];
}

/** Corners of a pointy-top hex, as a flat [x0, y0, x1, y1, ...] list. Corner i sits at 60i - 30 degrees. */
export function hexCorners(x: number, y: number, size: number): number[] {
  const pts: number[] = [];
  for (let i = 0; i < 6; i++) {
    const a = ((60 * i - 30) * Math.PI) / 180;
    pts.push(x + size * Math.cos(a), y + size * Math.sin(a));
  }
  return pts;
}

/** Neighbour across edge i (between corners i and i+1). */
export const NEIGHBOURS: [number, number][] = [
  [1, 0],
  [0, 1],
  [-1, 1],
  [-1, 0],
  [0, -1],
  [1, -1],
];

function buildTree(tiles: Tile[], repoName: string): Node {
  const root: Node = { name: repoName, path: "", kind: "root", children: [] };
  const dirs = new Map<string, Node>([["", root]]);
  const files = new Map<string, Node>();
  for (const t of tiles) {
    const parts = t.file.split("/");
    let parent = root;
    let path = "";
    for (const d of parts.slice(0, -1)) {
      path = path ? `${path}/${d}` : d;
      let n = dirs.get(path);
      if (!n) {
        n = { name: d, path, kind: "dir", children: [] };
        dirs.set(path, n);
        parent.children!.push(n);
      }
      parent = n;
    }
    let f = files.get(t.file);
    if (!f) {
      f = { name: parts[parts.length - 1], path: t.file, kind: "file", children: [] };
      files.set(t.file, f);
      parent.children!.push(f);
    }
    f.children!.push({ name: t.qualname, path: t.id, kind: "tile", tile: t });
  }
  return root;
}

function ring(radius: number): [number, number][] {
  if (radius === 0) return [[0, 0]];
  const out: [number, number][] = [];
  for (let dq = -radius; dq <= radius; dq++) {
    for (let dr = Math.max(-radius, -dq - radius); dr <= Math.min(radius, -dq + radius); dr++) {
      if (Math.max(Math.abs(dq), Math.abs(dr), Math.abs(-dq - dr)) === radius) out.push([dq, dr]);
    }
  }
  return out;
}

export function layoutMap(tiles: Tile[], repoName: string): Layout {
  const root = hierarchy(buildTree(tiles, repoName), (n) => n.children)
    .sum((n) => (n.kind === "tile" ? 1 : 0))
    .sort((a, b) => {
      // keep functions in source order; bigger folders/files first
      if (a.data.kind === "tile" && b.data.kind === "tile") return 0;
      return (b.value ?? 0) - (a.value ?? 0);
    });

  const packed = pack<Node>()
    .radius(() => 1)
    .padding((n) => (n.data.kind === "file" ? 0.12 : n.data.kind === "tile" ? 0 : 1.4))(root);

  const k = (SQRT3 * HEX) / 2; // leaf diameter 2 -> one hex step
  const cells: Cell[] = [];
  const byKey = new Map<string, Cell>();
  const byId = new Map<string, Cell>();

  for (const leaf of packed.leaves()) {
    const t = leaf.data.tile;
    if (!t) continue;
    const px = leaf.x * k;
    const py = leaf.y * k;
    const [q0, r0] = pixelToAxial(px, py);
    let placed: [number, number] | null = null;
    for (let rad = 0; !placed; rad++) {
      let best = Infinity;
      for (const [dq, dr] of ring(rad)) {
        const q = q0 + dq;
        const r = r0 + dr;
        if (byKey.has(key(q, r))) continue;
        const [x, y] = axialToPixel(q, r);
        const d = (x - px) ** 2 + (y - py) ** 2;
        if (d < best) {
          best = d;
          placed = [q, r];
        }
      }
    }
    const [q, r] = placed;
    const [x, y] = axialToPixel(q, r);
    const slash = t.file.lastIndexOf("/");
    const cell: Cell = { q, r, x, y, tile: t, region: slash >= 0 ? t.file.slice(0, slash) : "" };
    cells.push(cell);
    byKey.set(key(q, r), cell);
    byId.set(t.id, cell);
  }

  // One label per folder, at the centre of the cells it directly owns.
  const groups = new Map<string, Cell[]>();
  for (const c of cells) {
    const g = groups.get(c.region);
    if (g) g.push(c);
    else groups.set(c.region, [c]);
  }
  const labels: RegionLabel[] = [];
  for (const [region, cs] of groups) {
    const x = cs.reduce((s, c) => s + c.x, 0) / cs.length;
    const y = cs.reduce((s, c) => s + c.y, 0) / cs.length;
    labels.push({
      region,
      label: region || repoName,
      x,
      y,
      cells: cs.length,
      size: Math.min(40, Math.max(13, 11 + Math.sqrt(cs.length) * 2.1)),
    });
  }

  // Smaller labels per file, shown when zoomed in.
  const files = new Map<string, Cell[]>();
  for (const c of cells) {
    const g = files.get(c.tile.file);
    if (g) g.push(c);
    else files.set(c.tile.file, [c]);
  }
  const fileLabels: FileLabel[] = [];
  for (const [file, cs] of files) {
    const top = cs.reduce((a, c) => (c.y < a.y ? c : a), cs[0]);
    fileLabels.push({
      file,
      label: file.slice(file.lastIndexOf("/") + 1),
      x: cs.reduce((s, c) => s + c.x, 0) / cs.length,
      y: top.y - HEX * 1.15,
    });
  }

  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const c of cells) {
    minX = Math.min(minX, c.x);
    minY = Math.min(minY, c.y);
    maxX = Math.max(maxX, c.x);
    maxY = Math.max(maxY, c.y);
  }
  if (!cells.length) minX = minY = maxX = maxY = 0;
  const pad = HEX * 4;
  return {
    cells,
    byId,
    byKey,
    labels,
    fileLabels,
    bounds: { x: minX - pad, y: minY - pad, w: maxX - minX + pad * 2, h: maxY - minY + pad * 2 },
  };
}
