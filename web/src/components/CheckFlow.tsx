"use client";

import { useEffect, useState } from "react";
import { answer, clearTile, fetchCheck } from "@/lib/api";
import type { Check, ConceptScore, Graded, Question, Stats } from "@/lib/types";

type Props = {
  tileId: string;
  onReplay: (call: number, startEvent?: number) => void;
  onLines: (lines: number[] | null, scroll?: boolean) => void;
  onCleared: (stats: Stats) => Promise<void>;
  onManualClear: () => void;
  onClose: () => void;
};

const KIND_HINT: Record<Question["kind"], string> = {
  return: "",
  branch: "the arguments decide this",
  count: "",
  calls: "from the code, not the run",
  value: "its own variable, as the call returns",
};

function Evidence({ g, onReplay, onLines }: { g: Graded; onReplay: Props["onReplay"]; onLines: Props["onLines"] }) {
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5">
      {g.why.line !== null && (
        <button
          onClick={() => onLines([g.why.line!], true)}
          className="border border-line px-1.5 py-0.5 font-mono text-[11px] text-fog hover:text-paper"
        >
          line {g.why.line}
        </button>
      )}
      {g.call !== null &&
        g.why.events.map((ev) => (
          <button
            key={ev}
            onClick={() => onReplay(g.call!, ev)}
            className="border border-line px-1.5 py-0.5 font-mono text-[11px] text-fog hover:text-paper"
            title="Open the replay at this moment"
          >
            event {ev}
          </button>
        ))}
    </div>
  );
}

function QuestionCard({
  q,
  label,
  graded,
  busy,
  onPick,
  predict,
  onReplay,
  onLines,
}: {
  q: Question;
  label: string;
  graded: Graded | null;
  busy: boolean;
  onPick: (i: number) => void;
  predict: boolean;
  onReplay: Props["onReplay"];
  onLines: Props["onLines"];
}) {
  return (
    <div className="border border-line bg-ink px-4 py-4">
      <div className="flex items-baseline justify-between gap-4">
        <span className="text-[15px] font-semibold text-paper">{label}</span>
        <span className="text-[11px] text-dim">{KIND_HINT[q.kind]}</span>
      </div>
      <p className="mt-2 text-[15px] text-paper">{q.prompt}</p>
      {q.code && (
        <div className="mt-2 break-all border border-line bg-ink-2 px-3 py-2 font-mono text-[12px] leading-relaxed text-paper/90">
          {q.code}
        </div>
      )}
      <div className="mt-3 grid gap-1.5">
        {q.options.map((o, i) => {
          const chosen = graded && graded.chosen === o;
          const right = graded && i === graded.answer_index;
          let cls = "border-line text-paper/85 enabled:hover:border-fog/60 enabled:hover:text-paper";
          if (graded) {
            if (right) cls = "border-amber text-paper";
            else if (chosen) cls = "border-paper/40 text-fog line-through decoration-fog/60";
            else cls = "border-line text-dim";
          }
          return (
            <button
              key={i}
              disabled={!!graded || busy}
              onClick={() => onPick(i)}
              className={`flex items-center gap-3 border px-3 py-2 text-left font-mono text-[12.5px] ${cls}`}
            >
              <span className="w-4 shrink-0 text-dim">{String.fromCharCode(65 + i)}</span>
              <span className="min-w-0 break-all">{o}</span>
              {graded && right && <span className="ml-auto shrink-0 font-sans text-[11px] text-amber">what happened</span>}
            </button>
          );
        })}
      </div>
      {graded && (
        <div className="mt-3 text-[14.5px] leading-relaxed">
          {predict ? (
            <p className="text-paper/85">
              {graded.correct ? "Your prediction matches the recorded run." : "Not what happened."} {graded.why.text}{" "}
              {q.call !== null && (
                <button onClick={() => onReplay(q.call!)} className="text-amber underline decoration-amber/40 underline-offset-2">
                  Watch it happen
                </button>
              )}
            </p>
          ) : graded.correct ? (
            <p className="text-amber">Right. {graded.why.text}</p>
          ) : (
            <p className="text-paper/85">
              <span className="text-paper">Not quite.</span> {graded.why.text}
            </p>
          )}
          <Evidence g={graded} onReplay={onReplay} onLines={onLines} />
        </div>
      )}
    </div>
  );
}

export function CheckFlow({ tileId, onReplay, onLines, onCleared, onManualClear, onClose }: Props) {
  const [round, setRound] = useState(0);
  const [check, setCheck] = useState<Check | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [predictResult, setPredictResult] = useState<Graded | null>(null);
  const [results, setResults] = useState<(Graded | null)[]>([]);
  const [choices, setChoices] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<"cleared" | "kept" | "concepts" | null>(null);
  const [scores, setScores] = useState<ConceptScore[]>([]);
  const [below, setBelow] = useState<ConceptScore[]>([]);
  const [answered, setAnswered] = useState(false);

  useEffect(() => {
    let live = true;
    setCheck(null);
    setResults([]);
    setChoices({});
    setOutcome(null);
    fetchCheck(tileId, round)
      .then((c) => {
        if (!live) return;
        setCheck(c);
        setResults(c.questions.map(() => null)); // one slot per check: 1 to 4 depending on the code
        setScores(c.concepts ?? []);
        setAnswered(false);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [tileId, round]);

  if (error) return <p className="mt-4 text-[13px] text-paper">{error}</p>;
  if (!check) return <p className="mt-4 text-[13px] text-fog">Building questions from the recorded run…</p>;

  if (!check.available) {
    return (
      <div className="mt-4 border border-line bg-ink px-4 py-4 text-[13px] leading-relaxed text-fog">
        <p>{check.reason}</p>
        <div className="mt-3 flex gap-4">
          <button onClick={onManualClear} className="border border-line px-3 py-1.5 text-paper hover:border-fog/60">
            Clear without a check
          </button>
          <button onClick={onClose} className="text-dim hover:text-paper">
            Not now
          </button>
        </div>
      </div>
    );
  }

  const needPredict = !!check.predict && round === 0 && !predictResult;
  const threshold = check.threshold ?? 0.7;
  const total = check.questions.length;
  // complex code allows one slip on its long check; a partial check allows none (the server applies the same rule)
  const allowedSlips = check.partial ? 0 : (check.tier?.slips ?? 0);

  function applyScores(g: Graded) {
    setAnswered(true);
    if (!g.concepts) return;
    const after = Object.fromEntries(g.concepts.map((c) => [c.id, c.after]));
    setScores((s) => s.map((c) => (c.id in after ? { ...c, p: after[c.id] } : c)));
  }

  const pickPredict = async (i: number) => {
    if (!check.predict) return;
    setBusy(true);
    try {
      const g = await answer(tileId, check.predict.qid, i, round);
      setPredictResult(g);
      applyScores(g);
      if (check.predict.call !== null) onReplay(check.predict.call); // reveal: watch what really happened
    } finally {
      setBusy(false);
    }
  };

  const pick = async (k: number, i: number) => {
    const q = check.questions[k];
    setBusy(true);
    try {
      const g = await answer(tileId, q.qid, i, round);
      applyScores(g);
      const nextChoices = { ...choices, [q.qid]: i };
      const nextResults = results.map((r, j) => (j === k ? g : r));
      setChoices(nextChoices);
      setResults(nextResults);
      if (nextResults.every(Boolean)) {
        const wrong = nextResults.filter((r) => !r!.correct).length;
        if (wrong <= allowedSlips) {
          const res = await clearTile(tileId, nextChoices, round);
          if (res.cleared) {
            setOutcome("cleared");
            await onCleared(res.stats);
            return;
          }
          if (res.reason === "concepts") {
            setBelow(res.below ?? []);
            setOutcome("concepts");
            return;
          }
        }
        setOutcome("kept");
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const firstOpen = results.findIndex((r) => r === null);
  const currentQ = firstOpen === -1 ? total : firstOpen;

  return (
    <div className="mt-4 space-y-3">
      {check.tier && (
        <div className="border border-line bg-ink px-4 py-3 text-[12.5px] leading-relaxed">
          <div className="flex items-baseline justify-between gap-4">
            <span className="text-paper">
              <span className="font-semibold">{check.tier.label} code</span>
              <span className="text-fog">
                {" "}· {check.tier.checks} check{check.tier.checks === 1 ? "" : "s"} to clear
                {allowedSlips > 0 && `, ${allowedSlips} slip allowed`}
              </span>
            </span>
            {check.tier.score !== null && <span className="font-mono text-[11px] text-dim">difficulty {check.tier.score}</span>}
          </div>
          {check.partial && check.partial_reason && <p className="mt-1.5 text-fog">{check.partial_reason}</p>}
        </div>
      )}
      {scores.length > 0 && (
        <div className="border border-line bg-ink px-4 py-3">
          <div className="flex items-baseline justify-between text-[11.5px] text-dim">
            <span>Your scores on what this code uses</span>
            <span>clears at {threshold.toFixed(1)}</span>
          </div>
          <ul className="mt-2 space-y-1.5">
            {scores.map((c) => (
              <li key={c.id} className="grid grid-cols-[1fr_90px_auto] items-center gap-3 text-[12.5px]">
                <span className="truncate text-paper">{c.label}</span>
                <span className="relative h-1 bg-ink-3">
                  <span
                    className="absolute inset-y-0 left-0 transition-[width] duration-700"
                    style={{ width: `${c.p * 100}%`, background: c.p >= threshold ? "#F2B84B" : "#8A97A8" }}
                  />
                  <span className="absolute -top-0.5 h-2 w-px bg-paper/50" style={{ left: `${threshold * 100}%` }} />
                </span>
                <span className="w-40 whitespace-nowrap text-right font-mono text-[11.5px] text-fog">
                  {c.p.toFixed(2)}
                  {!answered && <span className="text-dim"> → {c.if_correct.toFixed(2)} if right</span>}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {check.predict && (round === 0 || predictResult) && (
        <QuestionCard
          q={check.predict}
          label="Predict first"
          graded={predictResult}
          busy={busy}
          onPick={pickPredict}
          predict
          onReplay={onReplay}
          onLines={onLines}
        />
      )}
      {!needPredict &&
        check.questions.map((q, k) =>
          k <= currentQ || results[k] ? (
            <QuestionCard
              key={q.qid}
              q={q}
              label={`Check ${k + 1} of ${total}`}
              graded={results[k]}
              busy={busy}
              onPick={(i) => pick(k, i)}
              predict={false}
              onReplay={onReplay}
              onLines={onLines}
            />
          ) : null,
        )}
      {outcome === "cleared" && (
        <p className="text-[15px] font-medium text-amber">
          Fog lifted. {total === 1 ? "Your answer matches" : "Your answers match"} what the code did in the recorded run.
          {check.partial && <span className="text-fog"> Cleared on the checks this run supports.</span>}
        </p>
      )}
      {outcome === "concepts" && (
        <div className="text-[15px] leading-relaxed text-paper/85">
          <p>
            {total === 1 ? "The answer was right" : "The answers were right"}, but the fog stays until every concept this code uses is above {threshold.toFixed(1)}:{" "}
            {below.map((c) => `${c.label} is at ${c.p.toFixed(2)}`).join(", ")}.
          </p>
          <button onClick={() => setRound((r) => r + 1)} className="mt-2 text-amber underline decoration-amber/40 underline-offset-2">
            Answer more questions about it
          </button>
        </div>
      )}
      {outcome === "kept" && (
        <div className="text-[15px] leading-relaxed text-paper/85">
          <p>The fog stays. Read the explanation or watch the replay, then try again.</p>
          <button onClick={() => setRound((r) => r + 1)} className="mt-2 text-amber underline decoration-amber/40 underline-offset-2">
            Try again{(check.pool ?? 0) > total ? " with different questions" : ""}
          </button>
          {(check.pool ?? 0) <= total && (
            <p className="mt-1 text-[11.5px] text-dim">This run only supports these questions, so they will repeat.</p>
          )}
        </div>
      )}
    </div>
  );
}
