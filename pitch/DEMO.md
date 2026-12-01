# Demo: the 2-minute video and the 5-minute pitch

The pitch plays a 2-minute demo video at slide 5. This file covers how to record that video (part A), the pitch itself (part B), and the questions judges are likely to ask (part C). Commands are for PowerShell on Windows, run from the repo root. For what each feature is and how it works, read [GUIDE.md](../GUIDE.md).

## A. Record the 2-minute video

### Set up once (about 15 minutes)

1. `.venv\Scripts\activate`. Run `claude` once to check you are logged in, then close it.
2. Make the recorded run current: `fog init .`, then `fog trace . --max-events 60000 -- python -m pytest -q -p no:cacheprovider` (about a minute).
3. `fog open .` opens http://localhost:4242. The first time on your machine, the onboarding appears. Do it for real: your level, tap the concepts you know (for example comprehensions, exceptions, classes and methods), pick how you like things explained, then answer the six questions.
4. Warm the explanations so the video never waits on the LLM. Open each link below, press **Explain this function**, and wait 20 to 50 seconds:
   - http://localhost:4242/?tile=fogofwar/authorship.py::detect_agent
   - http://localhost:4242/?tile=fogofwar/learner.py::bkt_step
5. Put the browser in full screen (F11) at 100% zoom. Keep a PowerShell window ready with `claude --plugin-dir ./plugin --model haiku` already running in the repo.
6. Recorder: **Snipping Tool, then Record** (Win+Shift+R) captures the whole screen, so switching between the browser and the terminal is recorded too. Record your voice at the same time, or record silently and add the voice over afterwards.

### Shot list (about 2:00)

| Time | Show | Do | Say (voice over) |
|---|---|---|---|
| 0:00 to 0:12 | The map | Nothing. Let the fog drift. | "This is our own repo. Claude Code wrote almost all of it, so almost all of it is fog: code nobody has shown they understand. Top right is our comprehension debt." |
| 0:12 to 0:35 | Terminal, then map | In Claude, type: *"In fogofwar/graph.py add a small function debt_percent(stats) that returns the debt as a percentage string. Only edit that file."* Switch to the map once Claude has made the edit. | "Every AI change rolls fog in. Claude writes a function, our plugin sees it, and a few seconds later the new tile is under fog, before anything is committed." |
| 0:35 to 1:15 | `detect_agent` tile | Click the tile, then **Check my understanding**. Watch the replay. Answer the two checks (simple code gets 2, complex code up to 4). The fog lifts. | "To clear it, it replays what the code really did in a recorded run, with the real values. Then it asks me questions graded from that same run, so no AI is grading me: two for simple code like this, up to four for complex code. Right answers, and the fog lifts. The debt ticks down." |
| 1:15 to 1:32 | `bkt_step` replay | **Replay the run**, then **What if…**. Set `correct=False` and press **Run it**. | "I can change one value and run it again. Different branch: line 90 instead of 88, and a different result." |
| 1:32 to 1:50 | **Your profile**, then **For Claude Code** | Hover a bright star, then open the Claude Code panel. | "It keeps a learner model of me. Every star is a concept, and bright means I know it. And it writes that into CLAUDE.md, so Claude explains what I'm still learning." |
| 1:50 to 2:00 | Back to the map | Close the panels. | "Fog of War. See which parts of your code you actually understand." |

If Claude is slow at 0:12, run `python pitch/demo_rollin.py` in a second terminal. It makes the same edit and sends it through the real hook, so the map reacts exactly the same way. In the voice over, say "here's an AI edit" rather than "Claude just wrote this".

### Reset between takes

- `python pitch/demo_rollin.py --undo`, or `git checkout -- fogofwar/graph.py` if Claude made the edit.
- Open `detect_agent` and press **Restore fog**.
- Your concept scores go up with every take. That is fine: it is what the product does.

## B. The 5-minute pitch

| Time | Slide | Say |
|---|---|---|
| 0:00 | 1: cold open | (Pause before speaking.) "Yesterday, at this hackathon, the two of us shipped 4,486 lines of code in 14 hours. AI wrote every one of them. We approved every one of them." |
| 0:15 | 2: the reveal | "So we asked: how much of it do we actually understand? We pointed our own tool at our own repo." (Beat.) "Its answer: none. Every function is under fog." |
| 0:30 | 3: title | "This is Fog of War. It shows you which parts of your codebase you actually understand. Code you get is lit. AI code you never understood is under fog." |
| 0:45 | 4: problem | "And it's not just us. In Anthropic's own trial, engineers who learned with AI understood 17% less. Developers ship it, reviewers approve it, new joiners inherit it. That's comprehension debt: code that works, but nobody understands, and it stays invisible until it breaks." |
| 1:10 | 5: demo | Play the video (2:00). |
| 3:10 | 6: what the AI does | "Under the hood: git history tells us which lines an AI wrote. A tagger finds the concepts in each function. A learner model tracks what you know. And the questions come from a real recorded run of your code, so no AI grades you. The answer is what your code really did." |
| 3:40 | 7: tested | "Every model is tested on real data. The learner model predicts your next answer at 0.82 AUC on 711 real students. Every fact the explainer shows is checked against the code first: 342 checked. And the tagger is right 94% of the time on code AI agents wrote in real pull requests." |
| 4:15 | 8: impact | "Code review asks: does it work? We ask: does anyone understand it? You see your own blind spots, your team sees who really understood each PR, and your AI explains at your level." |
| 4:40 | 9: close | "It's open source and runs on your machine. So: how much fog is in your repo? Thank you." |

If the video will not play, show the screenshot on slide 5 and do the demo live with `fog open .`.

## C. Likely questions

- **"Isn't this Claude's Explanatory mode?"** That explains during one session and forgets you. Fog of War remembers what you know, measures it with a tested model, grounds everything in real runs and maps it across the whole repo.
- **"Can't people guess the answers?"** The questions come from this code's recorded run, and the learner model accounts for lucky guesses (one in four on a four-option question).
- **"How do you know what is AI-written?"** Agent co-author trailers and bot accounts in git blame, plus the Claude Code hook for code that is not committed yet. Code pasted from a chat window looks human-written, and the README says so.
- **"Is the tagger number real?"** Yes. It covers 99 functions that coding agents wrote in real pull requests (the AIDev dataset). The labels are Claude's, not hand labels yet, and we say so.
- **"Privacy?"** Everything runs locally. Code only goes to the LLM you already use, through your Claude Code login.
- **"What didn't you finish?"** The user study needs real participants. Every answer is already logged for it.
