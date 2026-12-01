# Fog of War, explained

A plain-English tour of the whole project: what it is, what every feature does, how each part works underneath, and what to say about it. For the demo video and the pitch, see [pitch/DEMO.md](pitch/DEMO.md). For setup, see the [README](README.md).

## The idea in one minute

AI tools like Claude Code write code faster than people can understand it. The code works, so it ships. Months later nobody can fix it, because nobody ever understood it. This gap has a name, **comprehension debt**, and until now nothing measured it.

Fog of War turns your repo into a map, like a strategy game:

- Every **function is a hexagon tile**.
- Tiles an **AI wrote** and that **you have not shown you understand** sit **under fog** (grey).
- Tiles you understand are **lit** (amber).
- The share of code under fog is your **comprehension debt**, shown top right.

To clear fog from a tile, you **watch a replay** of what it really did in a recorded run and **answer 2 to 4 questions** about it (more for harder code). Right answers lift the fog. Meanwhile a **learner model** keeps track of which programming concepts you know, so explanations skip what you know and focus on what you don't.

The one-line pitch: *AI tools tell you what they think your code does. Fog of War shows you what it actually did, then checks you understood.*

## How it fits together

```
your repo ──► fog init ──► the map (which code exists, who wrote it, what concepts it uses)
           └─► fog trace ─► a recorded run (what the code actually did, with real values)
                                  │
     web app (fog open) ◄─────────┴──► replay, questions, explanations, what-if
     Claude Code plugin ──► fogs Claude's edits live, /fog clears fog in the terminal
     MCP server ──► the same for Cursor, Codex, OpenCode
     learner model (~/.fogofwar) ──► your concept scores, used everywhere
```

Everything runs on your own laptop. The only thing that ever calls an AI model is writing explanations (and checking unsure concept tags). That goes through your **Claude Code login**, so there is no API key and no extra bill.

## Every feature, one by one

### 1. The map and the fog

**What you see.** Hexagons grouped into regions (folders) and files. Grey fog drifts over AI-written tiles. The debt meter is top right, and the "Recent AI changes" strip runs along the bottom.

**How it works.**
- `fog init` reads every Python file and builds a **call graph** (which function calls which) using Python's own parser (`ast`). Code: `fogofwar/scanner.py`.
- It runs **git blame** on every line to find the commit that wrote it.
- A line counts as **AI-written** if its commit has an agent's co-author trailer (for example `Co-Authored-By: Claude …`), or comes from a known bot account (Copilot, Codex, Devin, Cursor). Code: `fogofwar/authorship.py`.
- A tile is fogged when **more than 30%** of its lines are AI-written and you have not cleared it.
- Clearing is tied to the exact code: if the function changes later, the fog comes back.

**Start here.** The **Start here** drawer in the top bar lists where the program starts: commands (console scripts and `__main__` files), web routes, MCP tools, and functions nothing calls. Pick one and it shows the call tree underneath, with how many functions on that route are still fogged, so you know which one to read first. Each tile's **Where it fits** shows the path from that starting point and the commit that first wrote it. Code: `fogofwar/routes.py`, `web/src/components/Routes.tsx`.

### 2. Recorded runs and the replay

**What you see.** In a tile's panel, **Replay the run** shows a glowing dot travelling between functions in the order they really ran, carrying the real arguments and return values. You can scrub it like a video.

**How it works.** `fog trace . -- pytest -q` runs your tests under Python's `sys.settrace`, which reports every function call and return. We save each call with short text versions of its values (`.fog/traces/`). Each file is also fingerprinted, so a recording never describes code that has since changed. Code: `fogofwar/tracer.py`, `fogofwar/replay.py`, `web/src/components/Replay.tsx`.

### 3. Explanations you can trust

**What you see.** **Explain this function** gives a short summary and numbered steps. Each step shows the line numbers and the moments in the run it is based on. It is pitched at your level and style.

**How it works.** We give the AI the function's code, its recorded run and your profile, and require a structured answer in which every claim cites a line, the exact code, a trace event and a value. A **checker** then verifies every citation against the real code and the real run. A draft with mistakes is sent back for a fix (up to 3 tries), and anything still unverifiable is dropped. Code: `fogofwar/explainer.py`, `fogofwar/llm.py`.

**Tested:** 12 explanations, 342 citations checked. 10 of 12 first drafts were already correct, the other 2 were fixed on retry, and **0 unverified claims** reached the reader (`results/test_explainer.json`).

### 4. Clearing fog: 2 to 4 questions

**What you see.** **Check my understanding** shows how hard the code is ("Simple code · 2 checks to clear", up to 4 for complex code), then questions such as "What does detect_agent give back here?", one at a time. Right answers lift the fog with a ring of light. A wrong answer shows the evidence and the fog stays.

**How it works.** The questions come **straight from the recorded run, with no AI involved**: what a call returned, which branch its arguments took, how many times it called something. The wrong options are real values from other calls. That is why grading is exact. Code: `fogofwar/questions.py`.

### 5. The learner model (it learns you)

**What you see.** First time: a one-minute onboarding (your level, which concepts you know, how you like explanations, six real questions). During checks, bars show your score for each concept the code uses.

**How it works.** **Bayesian Knowledge Tracing (BKT)**, the model adaptive-learning apps use. For each of about 60 concepts it keeps one number: the chance you know it. Each answer updates that number, and the model accounts for lucky guesses and careless slips. A tile clears only if both answers are right **and** every concept it uses is above **0.7**. Your scores live in `~/.fogofwar`, so they follow you across projects. Code: `fogofwar/learner.py`.

**Tested (Test A):** on a public dataset of real student answers (ASSISTments), predicting whether 711 unseen students get the next question right: **AUC 0.822**. A baseline using each student's own average scored 0.769. (AUC means how well it separates right from wrong: 0.5 is a coin flip, 1.0 is perfect.)

### 6. The concept tagger (what does this code use?)

**What you see.** Concept chips on each tile (for example "regular expressions 0.30"). Click one to jump to the line that shows it.

**How it works.** Three layers. Code: `fogofwar/concepts.py`, `fogofwar/tagger.py`.

1. **Rules:** imports, calls and syntax. If it calls `re.search`, it uses regular expressions.
2. **A small AI model on your laptop (MiniLM)** suggests concepts the rules missed. These are suggestions only.
3. **`fog tag`** asks a small LLM (Haiku) to confirm the suggestions. It must cite the exact line, or the claim is rejected.

**Tested:** on 99 functions coding agents wrote in real pull requests (AIDev): **precision 0.94, recall 0.85**. Precision means 94% of its tags are right; recall means it finds 85% of the real ones. The labels came from Claude, not hand-labelled yet.

### 7. What-if replay

**What you see.** In a replay, **What if…** lists the call's arguments. Change one, press **Run it**, and you see the new result and the lines that ran differently, highlighted in the code.

**How it works.** It actually runs the function again, twice and in a separate process: once with the recorded values (to prove the re-run is faithful) and once with your change. For safety it refuses functions that touch files, the network, databases or other programs, and it only accepts plain values. Code: `fogofwar/whatif.py`.

### 8. You: the constellation

**What you see.** **Your profile** shows a night sky. Each concept is a star: brightness is how likely you are to know it, size is how much this repo uses it, and amber means known. Concepts are grouped by area. The side panel shows what to learn next. Code: `web/src/components/Constellation.tsx`.

### 9. Teaching your AI about you (CLAUDE.md)

**What you see.** **For Claude Code** shows a block of instructions and a button to write it into the repo's `CLAUDE.md`.

**How it works.** Claude Code reads `CLAUDE.md` at the start of every session. The block lists:
- concepts you are still learning, so Claude explains them where it uses them;
- one small `TODO(human)` piece left for you to write yourself;
- what you already know, so Claude skips it;
- where the fog is.

It rewrites itself after every answer you give. Code: `fogofwar/agent_profile.py`.

### 10. The Claude Code plugin

**What it does.**
- A **hook** runs after every edit Claude makes. It records the lines Claude wrote, so they are fogged right away, even before commit.
- **`/fog`** runs a check right in the terminal.

Code: `plugin/`, `fogofwar/hook.py`. Try it with `claude --plugin-dir ./plugin`.

### 11. Other AI tools (MCP)

`fog mcp` lets Cursor, Codex and OpenCode report the code they write (so it fogs too) and read your profile. Code: `fogofwar/mcp_server.py`.

### 12. Understanding Receipt on pull requests

`fog receipt --post` adds a comment to a GitHub PR. For each person it shows how much of the AI code they cleared with a check, how much they only marked as understood ("rubber stamp"), and which risky functions (auth, secrets, SQL) are still fogged. Code: `fogofwar/receipt.py`.

## Commands cheat sheet

```powershell
.venv\Scripts\activate
fog init .                                  # build the map
fog trace . -- python -m pytest -q          # record a real run
fog open .                                  # the web app, http://localhost:4242
fog tag .                                   # confirm unsure concept tags (uses your Claude login)
fog status                                  # debt and fogged functions in the terminal
fog profile . --write                       # put your profile into CLAUDE.md
fog receipt                                 # PR receipt preview (gh needed)
claude --plugin-dir ./plugin                # Claude Code with the plugin, then /fog
fog mcp                                     # MCP server for other agents
python -m pytest -q                         # our own tests (78)
```

## Words you'll hear

| Word | Meaning |
|---|---|
| **Tile** | One function on the map. |
| **Fog** | AI-written code you have not shown you understand. |
| **Comprehension debt** | The share of code lines under fog. |
| **Trace / recorded run** | What the code actually did when your tests ran, with real values. |
| **BKT** | Bayesian Knowledge Tracing: one "chance you know it" number per concept, updated by every answer. |
| **AUC** | How well a model separates right from wrong answers (0.5 is random, 1.0 is perfect). |
| **Precision / recall** | How many of the tagger's tags are right / how many of the real tags it finds. |
| **MiniLM** | A small AI text model that runs on your laptop, used to suggest concepts. |
| **MCP** | Model Context Protocol, the standard way AI coding tools plug in extra tools. |
| **Hook** | A command Claude Code runs automatically after it edits a file. |

## Where things are

```
fogofwar/        the Python core: scanner, tracer, learner, explainer, tagger, server, plugin hook, MCP
web/             the web app (Next.js): map, replay, checks, constellation
plugin/          the Claude Code plugin (hook + /fog skill)
tests/           78 automated tests
scripts/         the three test scripts behind our numbers
results/         the measured numbers (JSON)
pitch/           the deck (PDF), the demo script, the roll-in fallback
docs/            screenshots used in the README
FOG_OF_WAR_PRD.md  the original spec
```

## Honest limits (say these if asked)

- Python projects only for now.
- AI code is detected from git co-author trailers and bot accounts, so code pasted in from a chat window looks human-written.
- The user study (does it help real people?) is not run yet: it needs participants.
- The tagger's test labels came from Claude, not from humans.
