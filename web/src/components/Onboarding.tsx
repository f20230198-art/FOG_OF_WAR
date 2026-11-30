"use client";

import { useEffect, useMemo, useState } from "react";
import { fetchCalibration, fetchProfile, saveProfile, submitCalibration } from "@/lib/api";
import type { CalibrationQuestion, Graded, Profile, ProfileResponse } from "@/lib/types";

type Props = { onDone: () => void; onSkip: () => void };

const LEVELS: { id: Profile["experience"]; label: string; note: string }[] = [
  { id: "student", label: "Student", note: "Learning to program; most of this is new." },
  { id: "junior", label: "Junior", note: "A year or two of shipping code." },
  { id: "mid", label: "Mid-level", note: "Comfortable in most of a codebase." },
  { id: "senior", label: "Senior", note: "You review other people's architecture." },
];

const STYLES: { id: Profile["style"]; label: string; note: string }[] = [
  { id: "visual-first", label: "Visual first", note: "Show me the flow, then the code." },
  { id: "analogy-first", label: "Analogy first", note: "Compare it to something I know." },
  { id: "code-first", label: "Code first", note: "Point at the lines. Keep words short." },
];

type Mark = "strong" | "weak" | "new";
const CYCLE: (Mark | undefined)[] = [undefined, "strong", "weak", "new"];
const MARK_STYLE: Record<Mark, string> = {
  strong: "border-amber bg-amber/10 text-paper",
  weak: "border-paper/50 text-paper",
  new: "border-dashed border-fog/70 text-fog",
};
const MARK_NOTE: Record<Mark, string> = { strong: "know well", weak: "shaky", new: "new to me" };

function Choice({ active, onClick, label, note }: { active: boolean; onClick: () => void; label: string; note: string }) {
  return (
    <button
      onClick={onClick}
      className={`border px-4 py-3 text-left ${active ? "border-amber bg-amber/5" : "border-line hover:border-fog/60"}`}
    >
      <div className="text-[15px] text-paper">{label}</div>
      <div className="mt-0.5 text-[12.5px] text-fog">{note}</div>
    </button>
  );
}

export function Onboarding({ onDone, onSkip }: Props) {
  const [step, setStep] = useState(0);
  const [data, setData] = useState<ProfileResponse | null>(null);
  const [experience, setExperience] = useState<Profile["experience"] | null>(null);
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [style, setStyle] = useState<Profile["style"]>("code-first");
  const [depth, setDepth] = useState<Profile["depth"]>("full");
  const [showAll, setShowAll] = useState(false);
  const [cal, setCal] = useState<CalibrationQuestion[] | null>(null);
  const [qi, setQi] = useState(0);
  const [answers, setAnswers] = useState<Record<string, number>>({});
  const [results, setResults] = useState<(Graded & { fn: string })[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchProfile()
      .then((d) => {
        setData(d);
        if (d.profile) {
          setExperience(d.profile.experience);
          setStyle(d.profile.style);
          setDepth(d.profile.depth);
          const m: Record<string, Mark> = {};
          d.profile.strong.forEach((c) => (m[c] = "strong"));
          d.profile.weak.forEach((c) => (m[c] = "weak"));
          d.profile.new.forEach((c) => (m[c] = "new"));
          setMarks(m);
        }
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const shown = useMemo(() => {
    if (!data) return [];
    const inRepo = data.concepts.filter((c) => c.in_repo > 0).sort((a, b) => b.in_repo - a.in_repo);
    return showAll ? [...inRepo, ...data.concepts.filter((c) => c.in_repo === 0)] : inRepo;
  }, [data, showAll]);

  const toggle = (id: string) =>
    setMarks((m) => {
      const next = CYCLE[(CYCLE.indexOf(m[id]) + 1) % CYCLE.length];
      const copy = { ...m };
      if (next) copy[id] = next;
      else delete copy[id];
      return copy;
    });

  const startCalibration = async () => {
    if (!experience) return;
    setBusy(true);
    setError(null);
    try {
      const pick = (k: Mark) => Object.keys(marks).filter((c) => marks[c] === k);
      await saveProfile({ experience, strong: pick("strong"), weak: pick("weak"), new: pick("new"), style, depth });
      const c = await fetchCalibration();
      setCal(c.questions);
      setStep(3);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const answerCal = async (choice: number) => {
    if (!cal) return;
    const q = cal[qi];
    const next = { ...answers, [q.qid]: choice };
    setAnswers(next);
    if (qi + 1 < cal.length) {
      setQi(qi + 1);
      return;
    }
    setBusy(true);
    try {
      const r = await submitCalibration(cal.map((x) => ({ id: x.fn, qid: x.qid, choice: next[x.qid] })));
      setResults(r.results);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const steps = ["Experience", "What you know", "How you learn", "Calibration"];

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-ink">
      <div className="mx-auto max-w-3xl px-8 py-14">
        <div className="flex items-baseline justify-between">
          <span className="font-map text-[16px] font-semibold lowercase tracking-[0.26em] text-paper">Fog of War</span>
          <button onClick={onSkip} className="text-[13px] text-dim hover:text-paper">
            Skip for now
          </button>
        </div>
        <div className="mt-8 flex flex-wrap gap-x-6 gap-y-1.5 text-[13px]">
          {steps.map((s, i) => (
            <span
              key={s}
              className={`whitespace-nowrap ${i === step ? "text-amber" : i < step ? "text-fog" : "text-dim"}`}
            >
              {i + 1}. {s}
            </span>
          ))}
        </div>

        {error && <p className="mt-6 text-[13px] text-paper">{error}</p>}

        {step === 0 && (
          <section className="mt-8">
            <h1 className="text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">How much code have you written?</h1>
            <p className="mt-3 max-w-[62ch] text-[16px] leading-relaxed text-fog">
              This is only a first guess. Your answers correct it as you go.
            </p>
            <div className="mt-6 grid grid-cols-2 gap-3">
              {LEVELS.map((l) => (
                <Choice key={l.id} active={experience === l.id} onClick={() => setExperience(l.id)} label={l.label} note={l.note} />
              ))}
            </div>
            <button
              disabled={!experience}
              onClick={() => setStep(1)}
              className="mt-8 bg-amber px-5 py-2.5 text-[14px] font-medium text-ink disabled:cursor-not-allowed disabled:bg-ink-3 disabled:text-dim"
            >
              Next
            </button>
          </section>
        )}

        {step === 1 && data && (
          <section className="mt-8">
            <h1 className="text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">What do you already know?</h1>
            <p className="mt-3 max-w-[62ch] text-[16px] leading-relaxed text-fog">
              These are the concepts this repo actually uses. Tap once if you know it well, twice if you are shaky, three times if
              it is new to you. Leave the rest.
            </p>
            <div className="mt-4 flex gap-4 text-[12px] text-fog">
              {(Object.keys(MARK_NOTE) as Mark[]).map((m) => (
                <span key={m} className="flex items-center gap-2">
                  <span className={`inline-block h-3 w-5 border ${MARK_STYLE[m]}`} /> {MARK_NOTE[m]}
                </span>
              ))}
            </div>
            <div className="mt-5 flex flex-wrap gap-2">
              {shown.map((c) => (
                <button
                  key={c.id}
                  onClick={() => toggle(c.id)}
                  title={c.desc}
                  className={`border px-3 py-1.5 text-[13px] ${marks[c.id] ? MARK_STYLE[marks[c.id]] : "border-line text-paper/80 hover:border-fog/60"}`}
                >
                  {c.label}
                  {c.in_repo > 0 && <span className="ml-2 font-mono text-[11px] text-dim">{c.in_repo}</span>}
                </button>
              ))}
            </div>
            <button onClick={() => setShowAll((v) => !v)} className="mt-4 text-[12.5px] text-fog underline decoration-line underline-offset-2">
              {showAll ? "Only concepts in this repo" : "Show every concept"}
            </button>
            <div className="mt-8 flex gap-3">
              <button onClick={() => setStep(0)} className="border border-line px-5 py-2.5 text-[14px] text-fog">
                Back
              </button>
              <button onClick={() => setStep(2)} className="bg-amber px-5 py-2.5 text-[14px] font-medium text-ink">
                Next
              </button>
            </div>
          </section>
        )}

        {step === 2 && (
          <section className="mt-8">
            <h1 className="text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">How do you like things explained?</h1>
            <div className="mt-6 grid grid-cols-3 gap-3">
              {STYLES.map((s) => (
                <Choice key={s.id} active={style === s.id} onClick={() => setStyle(s.id)} label={s.label} note={s.note} />
              ))}
            </div>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <Choice active={depth === "gist"} onClick={() => setDepth("gist")} label="Quick gist" note="Three steps, then the questions." />
              <Choice active={depth === "full"} onClick={() => setDepth("full")} label="Full walkthrough" note="Every step that matters." />
            </div>
            <div className="mt-8 flex gap-3">
              <button onClick={() => setStep(1)} className="border border-line px-5 py-2.5 text-[14px] text-fog">
                Back
              </button>
              <button
                onClick={startCalibration}
                disabled={busy}
                className="bg-amber px-5 py-2.5 text-[14px] font-medium text-ink disabled:opacity-50"
              >
                Next: six quick questions
              </button>
            </div>
          </section>
        )}

        {step === 3 && cal && !results && (
          <section className="mt-8">
            {cal.length === 0 ? (
              <>
                <h1 className="text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">No calibration questions yet</h1>
                <p className="mt-3 max-w-[62ch] text-[16px] leading-relaxed text-fog">
                  This repo has no recorded run to ask about. Run <code className="font-mono">fog trace -- pytest</code> and calibrate
                  later from Your profile. Your self-report is saved and used as the starting point.
                </p>
                <button onClick={onDone} className="mt-8 bg-amber px-5 py-2.5 text-[14px] font-medium text-ink">
                  Open the map
                </button>
              </>
            ) : (
              <>
                <div className="flex items-baseline justify-between">
                  <h1 className="text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">
                    Question {qi + 1} of {cal.length}
                  </h1>
                  <span className="text-[12px] text-dim">from this repo&apos;s recorded run</span>
                </div>
                <p className="mt-1 text-[13px] text-fog">
                  {cal[qi].file} · uses {cal[qi].concepts.join(", ")}
                </p>
                <p className="mt-5 text-[16px] text-paper">{cal[qi].prompt}</p>
                {cal[qi].code && (
                  <div className="mt-3 break-all border border-line bg-ink-2 px-4 py-3 font-mono text-[13px] text-paper/90">{cal[qi].code}</div>
                )}
                <div className="mt-4 grid gap-2">
                  {cal[qi].options.map((o, i) => (
                    <button
                      key={i}
                      disabled={busy}
                      onClick={() => answerCal(i)}
                      className="flex gap-3 border border-line px-4 py-2.5 text-left font-mono text-[13px] text-paper/90 hover:border-fog/60"
                    >
                      <span className="text-dim">{String.fromCharCode(65 + i)}</span>
                      <span className="break-all">{o}</span>
                    </button>
                  ))}
                </div>
                <p className="mt-4 text-[12px] text-dim">No feedback until the end, so the calibration measures what you know now.</p>
              </>
            )}
          </section>
        )}

        {results && (
          <section className="mt-8">
            <h1 className="text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">
              {results.filter((r) => r.correct).length} of {results.length} matched the recorded run
            </h1>
            <p className="mt-3 max-w-[62ch] text-[16px] leading-relaxed text-fog">Your concept scores moved from your self-report to this:</p>
            <ul className="mt-5 divide-y divide-line border-y border-line">
              {Object.values(
                results
                  .flatMap((r) => r.concepts ?? [])
                  .reduce<Record<string, { id: string; before: number; after: number }>>((acc, c) => {
                    acc[c.id] = acc[c.id] ? { ...acc[c.id], after: c.after } : { ...c };
                    return acc;
                  }, {}),
              ).map((c) => {
                const label = data?.concepts.find((x) => x.id === c.id)?.label ?? c.id;
                return (
                  <li key={c.id} className="flex items-center gap-4 py-2 text-[13.5px]">
                    <span className="w-56 text-paper">{label}</span>
                    <span className="font-mono text-fog">{c.before.toFixed(2)}</span>
                    <span className="text-dim">to</span>
                    <span className={`font-mono ${c.after >= (data?.threshold ?? 0.7) ? "text-amber" : "text-paper"}`}>
                      {c.after.toFixed(2)}
                    </span>
                  </li>
                );
              })}
            </ul>
            <button onClick={onDone} className="mt-8 bg-amber px-5 py-2.5 text-[14px] font-medium text-ink">
              Open the map
            </button>
          </section>
        )}
      </div>
    </div>
  );
}
