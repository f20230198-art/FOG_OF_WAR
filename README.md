# Fog of War

See which parts of your codebase you actually understand. Code you understand is lit; AI-written code you never understood is under fog.

HAH26 · Track 04 Future of Work. Full spec: [FOG_OF_WAR_PRD.md](FOG_OF_WAR_PRD.md). The full README (architecture, AI component and measured results, credits, team) comes later in the build.

## Run it (Python repos only for now)

Requirements: Python 3.11+, Node 20+, git.

```bash
# 1. Install the CLI (in a virtualenv)
python -m venv .venv
.venv/Scripts/activate          # Windows; on macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

# 2. Build the web app once
npm --prefix web install
npm --prefix web run build

# 3. Use it on any Python git repo
fog init <path-to-repo>                     # scan: ast call graph + git blame authorship -> .fog/graph.json
fog trace <path-to-repo> -- pytest -q       # record a real run -> .fog/traces/<timestamp>.json
fog tag <path-to-repo>                      # optional: confirm unsure concept tags with the LLM
fog profile <path-to-repo> --write          # optional: tell Claude Code what you know (CLAUDE.md)
fog open <path-to-repo>                     # http://localhost:4242
```

### Claude Code plugin

The plugin (`plugin/`) does two things:

- **It fogs whatever Claude writes, as it writes it.** After every Edit, Write or MultiEdit on a Python file, a hook runs `fog hook`. It records the lines Claude wrote and rebuilds the map in the background, so Claude never waits. Fog rolls over the new code on the open map within a few seconds, before anything is committed. Uncommitted lines whose text matches what Claude wrote count as Claude's. Your own uncommitted edits stay lit, and after the commit the co-author trailer takes over.
- **`/fog` clears fog from the terminal.** It picks the function Claude just wrote, or one you name, and asks the same questions as the web app, from the recorded run. Grading is done by `fog answer` and `fog clear`, not by the model, and the skill is told never to answer or hint for you.

```bash
# needs `fog` on PATH (install as above) and `fog init` in the repo you work on
claude --plugin-dir ./plugin                                 # try it from this checkout
# or install it from GitHub, inside Claude Code:
/plugin marketplace add f20230198-art/FOG_OF_WAR
/plugin install fog-of-war@fog-of-war
```

The same commands work without Claude: `fog status`, `fog check <tile>`, `fog answer <tile> <qid> <A-D>` and `fog clear <tile> <qid>=<A-D> <qid>=<A-D>`.

### Understanding Receipt on pull requests

```bash
fog receipt                 # preview for the PR of the current branch (needs gh)
fog receipt --post          # add your part to the receipt comment on the PR
fog receipt --no-gh --base main   # offline preview against any ref
```

It takes the Python functions the PR changes (`git diff` against the merge base) and keeps the mostly AI-written ones. For you, it reports how much of that code you cleared with a check, how much you only marked as understood (the rubber stamp), and which risky functions (auth, secrets, SQL, crypto, hashing) are still fogged. Understanding is measured on each person's own machine, so the author and the reviewers each run `--post`. They all land in one comment: each person's numbers are stored in the comment, and it is re-rendered from all of them.

`fog trace` runs the command with the same Python interpreter as `fog`, so the project's dependencies must be installed in that environment.

In the map, click a tile, then **Replay the run** under "Recorded calls": a dot travels through the functions that call actually ran, in recorded order, carrying the real arguments and return values. Space plays or pauses, the arrow keys step, and you can drag the timeline to scrub. Deep link: `http://localhost:4242/?tile=<function id>&replay=1`.

**Clearing fog:** in a fogged tile's panel, press **Check my understanding**. First you predict what a real recorded call returns, and the replay then shows what actually happened. Then you answer two questions generated from the recorded run, about what a call returned, which function the arguments made it call, or how many times it called something. These answers come straight from the trace, with no LLM involved, so grading is exact. Two right answers lift the fog. A wrong answer shows the evidence (the trace event and the line) and the fog stays. Every answer is logged to `.fog/answers.jsonl` for the learner model.

**Learner model.** On first open you get about a minute of onboarding: your experience, which of the repo's concepts you know, how you like things explained, and six calibration questions from the recorded run. Each concept then has a Bayesian Knowledge Tracing score (`fogofwar/learner.py`) that every graded answer updates. A tile clears only when its questions are right *and* every concept it uses is above 0.7. Your profile and scores live in `~/.fogofwar/` because what you know carries across projects.

**Concept tagger** (`fogofwar/tagger.py`): which of about 60 concepts each function uses, in three layers. (1) Static analysis finds imports, calls, syntax and strings, and each tag keeps its evidence line. (2) MiniLM (all-MiniLM-L6-v2, run locally through ONNX) compares the function, described in words, with each concept's description, and the closest concepts the AST missed become candidates. They are only candidates: embeddings of identifiers are noisy, and on this repo `tag()` scores 0.55 for "itertools" without using it. (3) `fog tag` sends functions with candidates to a small LLM (Haiku through your Claude Code login), 12 per request. The LLM confirms only the concepts the function really uses, citing a line and the code on it. A checker drops any claim whose line is outside the function or whose code is not on that line. Verdicts are cached by source hash in `.fog/concepts_llm.json`. On a tile, each concept chip says how it was found and jumps to its line.

**Comprehension-aware agent** (`fogofwar/agent_profile.py`). **For Claude Code** in the top bar, or `fog profile --write`, adds a short block to the repo's `CLAUDE.md`, written from the learner model. It lists the concepts this repo uses that you are still learning, and Claude Code should explain those inline where it uses them. For your two weakest concepts, it should leave one small piece as a `# TODO(human):` stub that raises `NotImplementedError`, with a hint. It also lists what you already know (skip it) and where the fog is (keep diffs small there). Only the text between the `fog-of-war:profile` markers is ever changed. Once written, the block is rewritten after every graded answer, but only when something besides the timestamp changed. `CLAUDE.md` is usually committed, so remove the block before pushing if you would rather keep your scores private.

**Tagger test** (`scripts/test_tagger_aidev.py`). We took 99 functions from Python files that coding agents added in real pull requests in the AIDev dataset, about 17 each from Codex, Cursor, Devin, Claude Code, Jules and Copilot (ids in `results/tagger_aidev_sample.json`). Each function is hand-labelled blind, without seeing the tagger's output. The script then reports precision and recall per concept for three variants: AST only, AST plus MiniLM's top suggestion, and the full AST, MiniLM and LLM pipeline. Hand labels: pending. Until they exist, Claude (Opus 5.5) labelled all 99 functions from their source alone, without seeing any tagger output (`results/tagger_aidev_labels_claude.jsonl`). Against those 247 labels (`results/test_tagger_claude_labels.json`), AST only reached precision 0.964 and recall 0.749. Adding MiniLM's top suggestion directly reached 0.923 and 0.781. The full pipeline, with LLM confirmation, reached **precision 0.941 and recall 0.846** (F1 0.843 to 0.891). The first run gave 0.959, 0.937 and 0.889. After it, we fixed two static rules for a false positive found in our own repo, not in this test set: docstrings and the HTTP verb `"DELETE"` had counted as SQL. The test was then re-run. The weakest concepts are logging (static recall 0.33, mostly loggers created at module level) and files and paths (0.59). Two caveats: these are Claude labels, not hand labels, and the confirming model (Haiku) is from the same family as the labeller. The tagger was not tuned on this set.

**Test A: does the learner model work?** (`scripts/test_a_assistments.py`, numbers in `results/test_a.json`.) We fitted pyBKT on the public ASSISTments 2009 skill-builder data: the 20 most-practised skills, with 711 students held out entirely (42,537 of their answers scored). For each answer we predicted whether it would be right from that student's earlier answers. BKT reached **next-answer AUC 0.822**. A baseline using each student's own running average on the skill reached 0.769, and the per-skill average reached 0.632 (RMSE 0.384 vs 0.426 vs 0.445). pyBKT returned no prediction for 3,585 test answers (7.8%), and those are excluded from every model's score alike. Fitting takes about 13 minutes on a laptop CPU.

**Recorded runs must match the code.** `fog trace` hashes every file it saw run. If a file changes afterwards, its functions stop using the old run (no stale replays, values or questions) until you run `fog trace` again.

**Explanations** (and `fog tag`) are the only features that use an LLM, and they need no API key: by default they run through your **Claude Code login** (`claude -p`, headless, tools disabled), so they use the plan you already pay for. If Claude Code is missing or fails, an optional `ANTHROPIC_API_KEY` or `GEMINI_API_KEY` in `.env` is tried next (see `.env.example`). Whichever model answers, a checker confirms every cited line number, code fragment, trace event and value. Anything that fails goes back for a fix, and whatever still fails is dropped and listed. Results are cached in `.fog/explanations/`.

AI-written lines are detected from commit trailers (`Co-Authored-By:` naming Claude, Cursor, Codex, Copilot or Devin) and from known agent bot accounts.

## Web app development

```bash
fog open <repo> --no-browser     # API on :4242
npm --prefix web run dev         # UI on :3000, proxies /api to :4242
```
