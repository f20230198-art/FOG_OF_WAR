---
name: fog
description: Clear Fog of War from the terminal. Use when the user types /fog, asks what code they have not understood yet, or wants to check their understanding of code Claude wrote. Asks questions whose answers come from a real recorded run of the code, grades them exactly, and lifts the fog only when the user gets them right.
argument-hint: "[function id, function name or file]"
allowed-tools: Bash(fog status:*), Bash(fog check:*), Bash(fog answer:*), Bash(fog clear:*), Read, AskUserQuestion
---

# /fog: clear the fog over code you have not understood yet

Fog of War marks every function an AI wrote as fogged until the developer shows they understand it. You run a short check here in the terminal. The questions and their answers come from a real recorded run of the code, and grading is done by the `fog` command, not by you.

## The one rule

The point is for the **user** to understand the code. So:

- Never answer a question for the user. Never pick an option, and never hint at which one is right, before they have answered.
- Do not explain the function before the questions. Predicting first is the exercise. Showing the code is fine.
- Pass the user's choice to `fog answer` exactly as they gave it, even if you think it is wrong.
- Every runtime value you mention must come from `fog` output (`why`, `answer`, evidence). Never invent values from a run.

## Steps

Run every command from the repository root.

1. **Find the fog.** Run `fog status --json`.
   - `fog: command not found`: tell the user to install Fog of War (`pip install -e <fog-of-war checkout>`), then stop.
   - `no map` error: suggest `fog init .` and `fog trace . -- pytest -q`, then stop.
   - Pick the function. If the user named one in `$ARGUMENTS`, use the matching `id` (match on id, qualname or file). Otherwise take the first entry with `"just_written": true` (code Claude just wrote), or else the first entry. Say in one line which function it is and why (for example "you have not cleared it, and Claude wrote it a minute ago").

2. **Show the code.** Read the function's lines from its file (`file` and `line` from status) and show them in a code block. Do not explain them yet.

3. **Get the questions.** Run `fog check <id>`. The output is JSON.
   - If `available` is false, tell the user the `reason`. Offer to explain the function instead (read it and explain it plainly), and mention `fog open` for the replay. Stop the check.
   - `concepts` lists the user's current score per concept (0 to 1, cleared at `threshold`). Mention the weakest one or two in one line.
   - `tier` says how hard the code is and how many checks clear it (`tier.checks`: 1 for trivial code, up to 4 for complex code; `tier.slips` wrong answers are allowed). Say it in one line, for example "Moderate code: 3 checks". If `partial` is true, also give `partial_reason`: the recorded run supports fewer checks than the tier needs.

4. **Predict first** (only if `predict` is not null). Ask the `prompt`, show `code` if present, and offer the `options` labelled A, B, C, D. Use AskUserQuestion with one option per answer when you have it; otherwise list them and wait for the user's reply. Then run `fog answer <id> <qid> <letter>`. Report whether the prediction matched what the code really did, and give `why`. This answer counts toward the user's scores but not toward clearing.

5. **The checks.** There are as many as `questions` holds (1 to 4). For each entry, in order: ask it the same way, wait for the answer, then run `fog answer <id> <qid> <letter>`. After each one, say right or not and give `why`. If it was wrong, now explain the relevant part of the code, pointing at `why.line`. Keep each letter the user chose.

6. **Try to lift the fog.** Run `fog clear <id> <qid1>=<letter1> <qid2>=<letter2> ...` with every check answer, one `<qid>=<letter>` per question.
   - `"cleared": true`: say the fog is lifted and give the new comprehension debt (`stats.debt` as a percentage).
   - `"reason": "concepts"`: the answers were right, but some concepts are still below the threshold (`below`). Say which, and offer another round: repeat steps 3 to 6 with `--round 1` (then 2, and so on) on `check`, `answer` and `clear`.
   - `"reason": "answers"`: the fog stays. Offer to go through the code together, then try a new round with `--round 1`.

7. Mention that `fog open` shows the map, where the fog updates live, and that `fog status` lists what is still fogged.

Keep your messages short: one question at a time, no long preambles.
