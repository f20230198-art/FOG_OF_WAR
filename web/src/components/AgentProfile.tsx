"use client";

import { useEffect, useState } from "react";
import { fetchAgentProfile, removeAgentProfile, writeAgentProfile, type AgentProfile as Data } from "@/lib/api";

/** What Claude Code will be told about you, and the switch that puts it in CLAUDE.md. */
export function AgentProfile({ onClose, onSetup }: { onClose: () => void; onSetup: () => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchAgentProfile()
      .then(setData)
      .catch((e: Error) => setError(e.message));
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const run = async (f: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await f();
      setData(await fetchAgentProfile());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-ink">
      <div className="mx-auto max-w-3xl px-8 py-14">
        <div className="flex items-baseline justify-between">
          <span className="font-map text-[16px] font-semibold lowercase tracking-[0.26em] text-paper">Fog of War</span>
          <button onClick={onClose} className="text-[13px] text-dim hover:text-paper">
            Back to the map
          </button>
        </div>
        <h1 className="mt-10 text-[34px] font-semibold leading-[1.15] tracking-[-0.01em] text-paper">
          Teach Claude Code what you know
        </h1>
        <p className="mt-3 max-w-[62ch] text-[16px] leading-relaxed text-fog">
          Claude Code reads <span className="font-mono text-[14px] text-paper">CLAUDE.md</span> at the start of every session. This block
          tells it which concepts to explain as it writes, where to leave a small piece for you to write yourself, and what to skip. It
          is rewritten after every answer you give, so it follows what you actually know.
        </p>

        {error && <p className="mt-6 text-[14px] text-paper">{error}</p>}
        {!data && !error && <p className="mt-8 text-[14px] text-fog">Reading your scores…</p>}

        {data && !data.available && (
          <div className="mt-8">
            <p className="text-[15px] text-paper">There is nothing to tell Claude yet: set up your profile first.</p>
            <button onClick={onSetup} className="mt-5 bg-amber px-5 py-2.5 text-[14px] font-medium text-ink">
              Set up your profile
            </button>
          </div>
        )}

        {data?.available && data.markdown && (
          <>
            <div className="mt-8 flex flex-wrap items-center gap-x-5 gap-y-3">
              {data.present ? (
                <>
                  <span className="text-[14px] text-amber">In {data.file}, kept up to date</span>
                  <button
                    disabled={busy}
                    onClick={() => run(removeAgentProfile)}
                    className="border border-line px-4 py-2 text-[14px] text-fog hover:border-fog/60 hover:text-paper disabled:opacity-50"
                  >
                    Remove it
                  </button>
                </>
              ) : (
                <>
                  <button
                    disabled={busy}
                    onClick={() => run(writeAgentProfile)}
                    className="bg-amber px-5 py-2.5 text-[14px] font-medium text-ink disabled:cursor-not-allowed disabled:bg-ink-3 disabled:text-dim"
                  >
                    Write it to {data.file}
                  </button>
                  <span className="text-[13px] text-dim">Only the marked block is ever changed. The rest of the file stays as it is.</span>
                </>
              )}
            </div>
            <pre className="journal-scroll mt-6 max-h-[60vh] overflow-auto whitespace-pre-wrap border border-line bg-ink-2 px-5 py-4 font-mono [font-variant-ligatures:none] text-[12.5px] leading-relaxed text-paper/85">
              {data.markdown}
            </pre>
            <p className="mt-3 text-[12.5px] text-dim">
              {data.file} is usually committed, so teammates see this too. Remove it before pushing if you would rather keep it to
              yourself.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
