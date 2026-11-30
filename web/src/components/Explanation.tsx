"use client";

import { useEffect, useState } from "react";
import { explain, fetchExplanation, fetchLlm } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import type { ExplanationResult } from "@/lib/types";

type Props = {
  tileId: string;
  hasRun: boolean;
  /** highlight these lines in the code (null clears) */
  onLines: (lines: number[] | null, scroll?: boolean) => void;
  /** open the replay of `call` at `event` */
  onEvent: (call: number, event: number) => void;
};

/** `code` spans in model text, rendered in the code face. */
function Rich({ text }: { text: string }) {
  const parts = text.split("`");
  return (
    <>
      {parts.map((p, i) =>
        i % 2 ? (
          <code key={i} className="bg-ink-3 px-1 py-px font-mono text-[12.5px] text-paper">
            {p}
          </code>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </>
  );
}

function ranges(lines: number[]): string {
  const xs = [...new Set(lines)].sort((a, b) => a - b);
  const out: string[] = [];
  for (let i = 0; i < xs.length; i++) {
    let j = i;
    while (j + 1 < xs.length && xs[j + 1] === xs[j] + 1) j++;
    out.push(i === j ? `${xs[i]}` : `${xs[i]}–${xs[j]}`);
    i = j;
  }
  return out.join(", ");
}

function Chip({ children, onClick, title }: { children: React.ReactNode; onClick?: () => void; title?: string }) {
  return (
    <button
      onClick={onClick}
      title={title}
      className="border border-line px-1.5 py-0.5 font-mono text-[11px] text-fog hover:border-fog/60 hover:text-paper"
    >
      {children}
    </button>
  );
}

export function Explanation({ tileId, hasRun, onLines, onEvent }: Props) {
  const [data, setData] = useState<ExplanationResult | null>(null);
  const [state, setState] = useState<"checking" | "idle" | "loading" | "ready" | "error">("checking");
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [via, setVia] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    fetchLlm()
      .then((l) => setVia(l.available[0]?.label ?? null))
      .catch(() => setVia(null));
  }, []);

  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    setState("checking");
    fetchExplanation(tileId)
      .then((d) => {
        if (!live) return;
        setData(d);
        setState(d ? "ready" : "idle");
      })
      .catch(() => live && setState("idle"));
    return () => {
      live = false;
    };
  }, [tileId]);

  useEffect(() => {
    if (state !== "loading") return;
    const t0 = Date.now();
    const iv = setInterval(() => setElapsed(Math.round((Date.now() - t0) / 1000)), 500);
    return () => clearInterval(iv);
  }, [state]);

  const run = (refresh: boolean) => {
    setState("loading");
    setElapsed(0);
    setError(null);
    explain(tileId, refresh)
      .then((d) => {
        setData(d);
        setState("ready");
      })
      .catch((e: Error) => {
        setError(e.message);
        setState("error");
      });
  };

  if (state === "checking") return null;

  if (state === "idle" || state === "error" || state === "loading") {
    return (
      <div className="mt-5 border border-line bg-ink px-4 py-4">
        <p className="text-[13px] leading-relaxed text-fog">
          An LLM reads this function{hasRun ? " and its recorded run" : ""}, then a checker confirms every line number,
          code fragment and value it cites before you see it.
          {via ? ` It runs on ${via}, so there is no extra cost.` : ""}
          {via === null && " No LLM is set up: log in to Claude Code (no API key needed), or put GEMINI_API_KEY in .env."}
          {!hasRun && " No recorded run covers this function, so the explanation can only cite the code."}
        </p>
        {state === "loading" ? (
          <div className="mt-3">
            <p className="text-[13px] text-paper">
              Reading the code{hasRun ? " and the recorded run" : ""}… <span className="font-mono text-fog">{elapsed}s</span>
            </p>
            <div className="mt-2 h-px w-full overflow-hidden bg-line">
              <div className="h-px w-1/4 animate-[slide_1.6s_ease-in-out_infinite] bg-amber" />
            </div>
          </div>
        ) : (
          <button onClick={() => run(false)} className="mt-3 bg-amber px-4 py-2 text-[13px] font-medium text-ink hover:brightness-110">
            Explain this function
          </button>
        )}
        {error && <p className="mt-3 text-[12.5px] text-paper">{error}</p>}
      </div>
    );
  }

  if (!data) return null;
  const e = data.explanation;
  const v = data.verification;
  const call = data.call_event;

  return (
    <div className="mt-5">
      <p className="font-serif text-[21px] italic leading-snug text-paper">
        <Rich text={e.summary} />
      </p>
      <ol className="mt-5 space-y-5">
        {e.steps.map((st, k) => (
          <li
            key={k}
            className="grid grid-cols-[22px_1fr] gap-2"
            onMouseEnter={() => onLines(st.lines)}
            onMouseLeave={() => onLines(null)}
          >
            <span className="pt-px font-mono text-[12px] text-dim">{k + 1}</span>
            <div>
              <div className="text-[14px] font-medium text-paper">{st.title}</div>
              <p className="mt-1 text-[13.5px] leading-relaxed text-paper/80">
                <Rich text={st.text} />
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                {st.lines.length > 0 && (
                  <Chip onClick={() => onLines(st.lines, true)} title="Show in the code">
                    {st.lines.length > 1 ? "lines" : "line"} {ranges(st.lines)}
                  </Chip>
                )}
                {call !== null &&
                  st.events.map((ev) => (
                    <Chip key={ev} onClick={() => onEvent(call, ev)} title="Open the replay at this moment">
                      event {ev}
                    </Chip>
                  ))}
                {st.values.map((val, i) => (
                  <span key={i} className="font-mono text-[11px] text-amber" title={`quoted from event ${val.event}`}>
                    {val.value}
                  </span>
                ))}
              </div>
            </div>
          </li>
        ))}
      </ol>

      {e.example.text && (
        <div className="mt-6 border-l-2 border-amber/50 pl-4">
          <div className="font-serif text-[16px] italic text-paper">In the recorded run</div>
          <p className="mt-1 text-[13.5px] leading-relaxed text-paper/80">
            <Rich text={e.example.text} />
          </p>
          {call !== null && e.example.events.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {e.example.events.map((ev) => (
                <Chip key={ev} onClick={() => onEvent(call, ev)} title="Open the replay at this moment">
                  event {ev}
                </Chip>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="mt-5 border-t border-line pt-3 text-[11.5px] leading-relaxed text-dim">
        <p>
          <span className="text-fog">
            {v.checked} citation{v.checked === 1 ? "" : "s"} checked against the code
            {data.trace ? ` and recorded run ${data.trace}` : ""}.
          </span>{" "}
          {v.attempts > 1
            ? `The first draft had ${v.first_try_problems.length} that did not match, so it was sent back and regenerated (${v.attempts} attempts).`
            : "All matched on the first attempt."}
        </p>
        {v.dropped.length > 0 && (
          <p className="mt-1 text-paper/80">
            Dropped because they still did not match: {v.dropped.join(" · ")}
          </p>
        )}
        <p className="mt-1">
          {data.model}
          {data.backend_label ? ` via ${data.backend_label}` : ""} · {data.seconds}s · {data.usage.input_tokens.toLocaleString()} in /{" "}
          {data.usage.output_tokens.toLocaleString()} out tokens · {timeAgo(data.created_at)} ·{" "}
          <button onClick={() => run(true)} className="underline decoration-line underline-offset-2 hover:text-paper">
            regenerate
          </button>
        </p>
      </div>
    </div>
  );
}
