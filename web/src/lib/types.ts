// Shapes returned by the local API (fogofwar/server.py).

export type Stats = {
  total_lines: number;
  ai_lines: number;
  fog_lines: number;
  debt: number;
  tiles: number;
  ai_tiles: number;
  fogged_tiles: number;
  cleared_tiles: number;
};

export type Tile = {
  id: string;
  name: string;
  qualname: string;
  file: string;
  kind: "function" | "method" | "nested";
  lineno: number;
  lines: number;
  ai_fraction: number;
  agents: Record<string, number>;
  last_time: number | null;
  fogged: boolean;
  understood: boolean;
  traced_calls: number;
};

export type RecentCommit = {
  sha: string;
  short: string;
  summary: string;
  agent: string | null;
  time: number;
  author: string;
  tiles: number;
};

export type MapData = {
  repo: { name: string; root: string; is_git: boolean; head?: string | null; branch?: string };
  scanned_at: number;
  authorship: "git" | "unavailable";
  fog_threshold: number;
  stats: Stats;
  tiles: Tile[];
  recent_ai_commits: RecentCommit[];
  trace: { id: string; command: string[]; started_at: string; event_count: number; exit_code: number } | null;
  errors: { file: string; error: string }[];
};

export type Commit = {
  sha: string;
  short: string;
  author: string;
  email: string;
  time: number | null;
  summary: string;
  coauthors: string[];
  ai: boolean;
  agent: string | null;
  via: string | null;
};

export type NodeRef = {
  id: string;
  name: string;
  file: string;
  on_map: boolean;
  fogged: boolean;
  static: boolean;
  lines: number[];
  traced: number;
};

export type CallSample = {
  event: number;
  args: Record<string, string>;
  exit: "return" | "yield" | "raise" | null;
  value: string | null;
};

export type TileDetail = {
  id: string;
  file: string;
  module: string;
  qualname: string;
  name: string;
  kind: string;
  async: boolean;
  lineno: number;
  start: number;
  end: number;
  decorators: string[];
  params: string[];
  doc: string | null;
  source: string;
  total_lines: number;
  ai_lines: number;
  ai_fraction: number;
  agents: Record<string, number>;
  authors: { name: string; lines: number }[];
  last_time: number | null;
  uncommitted_lines: number;
  blame: [number, number, string][];
  unresolved_calls: string[];
  fogged: boolean;
  understood: boolean;
  commits: Record<string, Commit>;
  callers: NodeRef[];
  callees: NodeRef[];
  trace: { id: string; calls: number; samples: CallSample[]; command: string[] } | null;
  concept_scores?: ConceptScore[];
  concepts_checked?: boolean;
  trace_stale?: boolean;
  /** shortest call path from an entry point down to this function (entry first); [] when nothing reaches it */
  route?: { id: string; name: string; file: string; on_map: boolean; fogged: boolean }[];
  /** the commit that first wrote any line still in this function */
  origin?: {
    sha: string;
    short: string;
    summary: string;
    author: string;
    time: number | null;
    ai: boolean;
    agent: string | null;
    lines: number;
  } | null;
};

export type RouteKind = "command" | "web" | "tool" | "root";

/** A place the code starts (fogofwar/routes.py). */
export type RouteEntry = {
  id: string;
  kind: RouteKind;
  label: string;
  file: string;
  line: number;
  doc: string | null;
  reach: number;
  fogged: number;
};

/** One row of a route outline, depth-first in call order. `seen` rows repeat a function shown above. */
export type RouteNode = {
  id: string;
  name: string;
  file: string;
  depth: number;
  line: number | null;
  parent: string | null;
  fogged: boolean;
  seen: boolean;
};

export type ReplayStep = {
  i: number;
  kind: "call" | "return" | "yield" | "raise";
  fn: string;
  from: string | null;
  to: string | null;
  args?: Record<string, string>;
  value?: string | null;
  depth: number;
  t: number;
  root_line: number | null;
};

export type ReplayNode = {
  id: string;
  depth: number;
  name: string;
  file: string;
  line: number | null;
  on_map: boolean;
  fogged: boolean;
};

export type ReplayCall = {
  event: number;
  args: Record<string, string>;
  events: number;
  complete: boolean;
  exit: "return" | "yield" | "raise" | null;
  value: string | null;
};

export type Replay = {
  trace: { id: string; command: string[]; started_at: string };
  calls: ReplayCall[];
  root: { event: number; fn: string; args: Record<string, string>; exit: string | null; value: string | null };
  entry: string | null;
  truncated: boolean;
  nodes: ReplayNode[];
  edges: { from: string; to: string; count: number }[];
  steps: ReplayStep[];
};

export type WhatIfOptions = {
  eligible: boolean;
  reason: string | null;
  args: { name: string; value: string; editable: boolean }[];
};

export type WhatIfRun = {
  replay: Omit<Replay, "trace" | "calls">;
  value: string | null;
  exit: string | null;
  lines: number[];
  events: number;
};

export type WhatIfResult = {
  changed: Record<string, { from: string; to: string }>;
  recorded: { value: string | null; exit: string | null };
  reproduced: boolean;
  baseline: WhatIfRun;
  whatif: WhatIfRun;
  only_whatif_lines: number[];
  only_baseline_lines: number[];
};

export type Cited = { lines: number[]; code: string; events: number[]; values: { event: number; value: string }[] };

export type ExplanationResult = {
  fn: string;
  trace: string | null;
  call_event: number | null;
  model: string;
  backend?: string;
  backend_label?: string;
  effort: string;
  created_at: number;
  seconds: number;
  explanation: {
    summary: string;
    steps: ({ title: string; text: string } & Cited)[];
    example: { text: string; events: number[]; values: { event: number; value: string }[] };
  };
  verification: { checked: number; attempts: number; first_try_problems: string[]; dropped: string[] };
  usage: { input_tokens: number; output_tokens: number };
};

export type Question = {
  qid: string;
  kind: "return" | "branch" | "count" | "calls" | "value";
  call: number | null;
  prompt: string;
  code: string | null;
  options: string[];
};

export type Check = {
  available: boolean;
  reason: string | null;
  trace: string | null;
  round: number | null;
  pool: number | null;
  predict: Question | null;
  questions: Question[];
  concepts?: ConceptScore[];
  threshold?: number;
  /** how hard the code is, and so how many checks clear it */
  tier?: { tier: string; label: string; checks: number; slips: number; score: number | null };
  needed?: number;
  /** the recorded run supports fewer questions than the tier needs */
  partial?: boolean;
  partial_reason?: string | null;
};

export type Graded = {
  qid: string;
  kind: string;
  correct: boolean;
  answer: string;
  answer_index: number;
  chosen: string | null;
  why: { text: string; events: number[]; line: number | null };
  call: number | null;
  predict: boolean;
  concepts?: { id: string; before: number; after: number }[];
};

export type ConceptScore = {
  id: string;
  label: string;
  risky: boolean;
  p: number;
  if_correct: number;
  if_wrong: number;
  answers: number;
  line?: number | null; // evidence line, on tile detail only
  source?: "ast" | "llm" | null;
};

export type Profile = {
  experience: "student" | "junior" | "mid" | "senior";
  strong: string[];
  weak: string[];
  new: string[];
  style: "visual-first" | "analogy-first" | "code-first";
  depth: "gist" | "full";
  calibrated: boolean;
};

export type ProfileResponse = {
  profile: Profile | null;
  threshold: number;
  concepts: { id: string; label: string; area: string; desc: string; risky: boolean; p: number; answers: number; in_repo: number }[];
};

export type CalibrationQuestion = Question & { fn: string; file: string; concepts: string[] };
