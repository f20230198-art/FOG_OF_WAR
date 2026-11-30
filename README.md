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
fog open <path-to-repo>                     # http://localhost:4242
```

`fog trace` runs the command with the same Python interpreter as `fog`, so the project's dependencies must be installed in that environment.

In the map, click a tile, then **Replay the run** under "Recorded calls": a dot travels through the functions that call actually ran, in recorded order, carrying the real arguments and return values. Space plays or pauses, the arrow keys step, and you can drag the timeline to scrub. Deep link: `http://localhost:4242/?tile=<function id>&replay=1`.

**Clearing fog:** in a fogged tile's panel, press **Check my understanding**. First you predict what a real recorded call returns, and the replay then shows what actually happened. Then you answer two questions generated from the recorded run, about what a call returned, which function the arguments made it call, or how many times it called something. These answers come straight from the trace, with no LLM involved, so grading is exact. Two right answers lift the fog. A wrong answer shows the evidence (the trace event and the line) and the fog stays. Every answer is logged to `.fog/answers.jsonl` for the learner model.

**Explanations** need an Anthropic API key. Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY` (`.env` is git-ignored), then press **Explain this function** in a tile's panel. Claude (`claude-opus-5-5`) explains the function from its code, call graph and one real recorded call. A checker then confirms every cited line number, code fragment, trace event and value. Anything that fails goes back to Claude for a fix, and whatever still fails is dropped and listed. Results are cached in `.fog/explanations/`, so each function is paid for once per code version.

AI-written lines are detected from commit trailers (`Co-Authored-By:` naming Claude, Cursor, Codex, Copilot or Devin) and from known agent bot accounts.

## Web app development

```bash
fog open <repo> --no-browser     # API on :4242
npm --prefix web run dev         # UI on :3000, proxies /api to :4242
```
