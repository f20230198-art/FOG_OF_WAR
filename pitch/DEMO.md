# Demo script (5 minutes + 3 of questions)

Runs on this repo, which Claude Code wrote. Commands are for PowerShell on Windows, from the repo root.

## 30 minutes before

1. `.venv\Scripts\activate`, then `claude` once to confirm you are logged in. Close it.
2. Make the run current: `fog init .` then `fog trace . --max-events 60000 -- python -m pytest -q -p no:cacheprovider`. About 1 minute.
3. `fog open .` (it opens http://localhost:4242). If this is the first time on this machine, the onboarding appears. Do it for real: level, tap the concepts you know (for example comprehensions, exceptions, classes and methods), pick a style, then answer the six questions. This is the profile the explanations use on stage.
4. Warm the two demo tiles, so nothing waits on the LLM live:
   - `http://localhost:4242/?tile=fogofwar/authorship.py::detect_agent`, then press **Explain this function**. It takes about 20 to 50 s.
   - `http://localhost:4242/?tile=fogofwar/learner.py::bkt_step`, then press **Explain this function**.
5. If you cleared `detect_agent` in a rehearsal, open it and press **Restore fog**.
6. Arrange the windows: browser full screen, a terminal ready behind it with `claude --plugin-dir ./plugin --model haiku` already running in the repo.
7. Open `pitch/fog-of-war.pdf` on slide 1.

## On stage

| Time | Beat | Do | Say |
|---|---|---|---|
| 0:00 | Hook | Slide 2 | "Hands up if you've shipped code from Claude or Cursor that you couldn't explain line by line." |
| 0:20 | Problem | Slide 3 | "Anthropic's own trial: 17% lower comprehension with AI, no real speed gain. That gap is comprehension debt, and nothing shows you how deep it is." |
| 1:00 | The map | Switch to the browser: the map | "This is our project. Claude Code wrote it, and almost all of it is fog. We didn't really understand it either. That number top right is our debt." |
| 1:30 | Fog rolls in | Terminal: *"In fogofwar/authorship.py add a function is_bot_account(identity) that returns True when detect_agent finds an agent. Only edit that file."* Switch to the map. | "Every AI change rolls fog in. Watch: Claude writes it, and a few seconds later it's under fog, before anyone commits." |
| 1:50 | Clear it | Click the `detect_agent` tile (authorship region), then **Check my understanding**. Predict, watch the replay, answer the two questions. | "First I predict. Then it replays what the code really did in a recorded run, with the real values. The questions come from that run, so there's no guessing what the right answer is. Two right: the fog lifts, and the debt ticks down." |
| 2:30 | What if | Open `bkt_step`, **Replay the run**, **What if…**, set `correct=False`, **Run it**. | "And I can change one value and run it again: different branch, different result, line 90 instead of 88." |
| 2:45 | It knows you | **Your profile** (the constellation), then **For Claude Code** | "It keeps a learner model of me: every star is a concept. And it writes that into CLAUDE.md, so Claude explains what I'm still learning and leaves me small pieces to write myself." |
| 3:00 | Receipt + AI | Slides 8 and 9 | "Every PR gets a receipt: who actually understood it. And it's not a chatbot: a learner model with AUC 0.82, an explainer that shipped zero unverified claims out of 342 citations, and a tagger at 0.94 precision." |
| 4:00 | Impact | Slide 11 | "It's open source, it installs in one line, it works with Claude Code and over MCP with Cursor and Codex. Install it tonight." |

**If Claude is slow at 1:30:** keep talking, and after about 20 s run `python pitch/demo_rollin.py` in a second terminal. It makes the same edit and sends the same hook event. Say "here's the same edit, prepared", not that Claude just wrote it.

**Afterwards:** `python pitch/demo_rollin.py --undo` (or `git checkout -- fogofwar/authorship.py`) to remove the demo function.

## Likely questions

- **"Isn't this Claude's Explanatory mode?"** That explains during one session and forgets you. This remembers what you know, measures it with a model we tested, grounds it in real runs, and maps it across the repo.
- **"Can't people guess the answers?"** The questions come from this code's recorded run, and BKT models lucky guesses explicitly (guess = 1 / number of options).
- **"How do you know what's AI-written?"** Agent co-author trailers and bot accounts in git blame, plus the Claude Code hook for code that isn't committed yet. Code pasted from a chat window looks human; we say so in the README.
- **"Is the tagger number real?"** Yes, on 99 functions coding agents wrote in real AIDev PRs. The labels are Claude's, not hand labels yet, and we say so.
- **"Privacy?"** Everything runs locally. Code only goes to the LLM you already use, through your Claude Code login.
- **"What didn't you finish?"** The user study (Tests B and C) needs people. Every answer is already logged for it.
