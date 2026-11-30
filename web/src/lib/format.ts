export function timeAgo(unixSeconds: number | null | undefined): string {
  if (!unixSeconds) return "";
  const s = Math.max(0, Date.now() / 1000 - unixSeconds);
  if (s < 60) return "just now";
  const units: [number, string][] = [
    [60, "min"],
    [3600, "h"],
    [86400, "d"],
    [86400 * 30, "mo"],
    [86400 * 365, "y"],
  ];
  let label = "";
  for (let i = units.length - 1; i >= 0; i--) {
    const [size, name] = units[i];
    if (s >= size) {
      label = `${Math.floor(s / size)}${name === "min" ? " min" : name}`;
      break;
    }
  }
  return `${label} ago`;
}

export function pct(x: number): string {
  return `${Math.round(x * 100)}%`;
}

/** Largest agent by AI lines, e.g. "Claude Code". */
export function primaryAgent(agents: Record<string, number>): string | null {
  let best: string | null = null;
  let n = 0;
  for (const [a, c] of Object.entries(agents)) {
    if (c > n) {
      best = a;
      n = c;
    }
  }
  return best;
}
