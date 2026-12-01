# Fog of War

**See which parts of your codebase you actually understand.** Your repo becomes a map. Code you understand is lit. AI-written code you never understood is under fog. To clear it, you watch a replay of what it really did in a recorded run, then answer 2 to 4 questions about it (more for harder code) with exact answers. A learner model remembers what you know, so explanations skip it.

HAH26 · **Track 04: Future of Work** · Team 7DS. How humans keep up with AI teammates. Plain-English tour of every feature: [GUIDE.md](GUIDE.md). Pitch deck: [pitch/fog-of-war.pdf](pitch/fog-of-war.pdf). Demo script: [pitch/DEMO.md](pitch/DEMO.md). Full spec: [FOG_OF_WAR_PRD.md](FOG_OF_WAR_PRD.md).

![Our own repo as a fog map: all of it is AI-written code nobody has cleared yet](docs/map.png)

*That is this repo. We built it with Claude Code, and when we took this screenshot all 367 of its functions (4,486 lines) were under fog.*

## The problem

Developers now ship code faster than they can understand it, and nothing measures the gap. Addy Osmani calls it **comprehension debt**: the distance between the code that exists and the code any human genuinely understands. It gives no warning until someone has to change the code.

- In Anthropic's randomized trial ([Shen & Tamkin, 2026](https://www.arxiv.org/pdf/2601.20245)), 52 engineers learned a new library. The AI-assisted group scored 17% lower on comprehension, with no significant speed gain. People who asked conceptual follow-up questions kept their understanding.
- Explanations today are one-size-fits-all. They forget you when the chat ends, they describe what a model *thinks* the code does, and nothing checks that you understood.

## What it does

| | |
|---|---|
| **Fog map** | Every function is a hex tile. Git blame plus agent co-author trailers decide which lines an AI wrote. Tiles that are more than 30% AI-written and that you have not cleared are fogged. The top bar shows your comprehension debt as a share of lines. |
| **Trace replay** | `fog trace -- pytest` records a real run. The replay moves through the functions that call actually ran, with the real arguments and return values. |
| **What-if replay** | In a replay, change an argument of the recorded call and run it again. You see what it returns now, which lines ran differently, and whether a re-run with the recorded values reproduced the recording. It works only for functions with plain-value arguments that reach no files, processes, network or database. |
| **Grounded explanations** | An LLM explains a function from its source and its recorded run. A checker confirms every line number, quoted fragment, trace event and value before you see it. |
| **Check** | You answer questions about a recorded call: 2 for simple code, 3 for medium, 4 for complex. The answers come from the trace, so grading is exact and uses no LLM. Right answers lift the fog. |
| **Start here** | Lists where the program starts (commands, web routes, MCP tools) and the call tree under each, so you know which fogged function to read first. Each tile shows where it fits on that route and the commit that first wrote it. |
| **It learns you** | A Bayesian Knowledge Tracing model scores about 60 concepts per developer, and every graded answer updates it. A tile clears only when every concept it uses is also above 0.7. |
| **You** | **Your profile** draws your concepts as a night sky. Each concept is a star: brightness is how likely you are to know it, size is how much this repo uses it, and the ones above 0.7 glow amber. Concepts are grouped into constellations by area, with what to learn next alongside. |
| **Any agent, over MCP** | `fog mcp` lets Cursor, Codex and OpenCode report the code they write, so it fogs like Claude's, and read your profile to explain things your way. |
| **Claude Code plugin** | A hook fogs each function Claude writes, as it writes it. `/fog` runs the check in the terminal. |
| **Comprehension-aware agent** | Writes your profile into `CLAUDE.md`. Claude Code then explains inline what you are still learning and leaves one small `TODO(human)` for your weakest concept. |
| **Understanding Receipt** | A PR comment that says how much of the AI code the author and each reviewer cleared with a check, how much they only marked as understood, and which risky functions are still fogged. |

<p>
<img src="docs/check.png" width="49%" alt="A check question about a recorded call to detect_agent">
<img src="docs/explain.png" width="49%" alt="An explanation where every step cites the line and the trace event it comes from">
</p>

## Run it (Python repos)

Requirements: Python 3.11+, Node 20+, git. Optional: the `claude` CLI (Claude Code) for explanations and LLM tag checks, and `gh` for PR receipts. No API key is needed.

```bash
python -m venv .venv
.venv/Scripts/activate              # Windows; macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cd web && npm ci && npm run build && cd ..     # run inside web/: `npm --prefix web install` installs nothing on recent npm

fog init <repo>                     # scan: call graph, authorship, concepts -> <repo>/.fog/graph.json
fog trace <repo> -- pytest -q       # record a real run (uses fog's Python: install the repo's deps there)
fog open <repo>                     # the map at http://localhost:4242
```

Optional:

```bash
fog tag <repo>                      # confirm unsure concept tags with a small LLM (cached per function)
fog profile <repo> --write          # tell Claude Code what you know (a marked block in CLAUDE.md)
fog receipt [--post]                # Understanding Receipt for the current branch's PR (gh)
claude --plugin-dir ./plugin        # Claude Code with the Fog of War plugin
```

Install the plugin from GitHub inside Claude Code: `/plugin marketplace add f20230198-art/hah26-7ds`, then `/plugin install fog-of-war@fog-of-war`. `fog` must be on PATH where Claude Code runs.

**Explanations without the `claude` CLI.** Copy `.env.example` to `.env` (in this checkout or in the repo you open) and set `GEMINI_API_KEY` or `ANTHROPIC_API_KEY`. `FOG_LLM=gemini` skips the other backends. Keys are read when `fog open` starts, so restart it after changing `.env`.

### Troubleshooting

- **The map shows a different repo, or `fog open` reports `Errno 10048` / address in use.** Another `fog open` is still running on port 4242. Stop it, or use another port: `fog open <repo> --port 4277`.
- **`ModuleNotFoundError` (for example `mcp`) after `git pull`.** New dependencies were added: run `pip install -e ".[dev]"` again.
- **`pip install` fails with `CERTIFICATE_VERIFY_FAILED`** (corporate proxy, VPN or Cloudflare WARP). Upgrade pip first (`python -m pip install --upgrade pip`); recent pip uses the operating system's certificates.
- **Explain says "Could not reach the Anthropic API" although the network works.** Check `pip list` for `pip_system_certs`: it replaces Python's SSL context at startup and clashes with the Anthropic SDK's own certificate handling. Uninstall it from fog's environment.
- **Explain says "Every LLM backend failed".** The message lists each backend's reason. A Gemini `503` means Google is overloaded; fog already retried, so try again in a minute or set `FOG_GEMINI_MODEL=gemini-2.5-flash-lite`.

**Other agents (MCP).** `fog mcp` is an MCP server with four tools:

- `report_change`: the agent reports the lines it wrote, and they fog like Claude's, attributed to that agent.
- `get_profile`: what you know, as instructions for the agent.
- `explain_for_me`: a verified explanation, or a grounded brief with numbered code and real recorded values for the agent's own model to explain from.
- `fog_status`: your debt and the fogged functions.

Add it to your agent:

```bash
claude mcp add fog-of-war -- fog mcp                       # Claude Code
# Cursor, .cursor/mcp.json:  {"mcpServers": {"fog-of-war": {"command": "fog", "args": ["mcp"]}}}
# Codex, ~/.codex/config.toml:  [mcp_servers.fog-of-war]  command = "fog"  args = ["mcp"]
# OpenCode, opencode.json:  {"mcp": {"fog-of-war": {"type": "local", "command": ["fog", "mcp"]}}}
```

Everything also works from the terminal: `fog status`, `fog check <tile>`, `fog answer <tile> <qid> <A-D>`, `fog clear <tile> <qid>=<A-D> <qid>=<A-D>`.

## Architecture

```mermaid
flowchart LR
  CC["Claude Code<br/>plugin: hook + /fog"] -->|"fog hook (edits)"| CORE
  MCP["Cursor, Codex, OpenCode<br/>MCP: fog mcp"] -->|"report_change"| CORE
  GIT["git history<br/>blame + co-author trailers"] --> CORE
  subgraph CORE["fogofwar (Python, runs locally)"]
    S["Scanner<br/>ast call graph, authorship"] --> T["Concept tagger<br/>AST, MiniLM, LLM check"]
    TR["Tracer<br/>sys.settrace on your tests"] --> Q["Questions<br/>exact answers from the trace"]
    TR --> E["Explainer<br/>citation-checked JSON"]
    T --> L["Learner model<br/>BKT per concept"]
    Q --> L
    L --> E
    L --> P["CLAUDE.md profile"]
  end
  CORE --> API["FastAPI :4242"] --> WEB["Web app<br/>Next.js, PixiJS fog, React Flow replay"]
  CORE --> GH["PR receipt<br/>gh"]
  E <--> LLM["LLM: Claude Code login,<br/>or Anthropic / Gemini key"]
```

| Part | Where | What it does |
|---|---|---|
| Scanner | `fogofwar/scanner.py` | Static call graph from `ast`. Each function is a tile with an id of the form `path::qualname`. |
| Authorship | `fogofwar/authorship.py`, `edits.py` | `git blame --line-porcelain`. A line is AI-written when its commit has an agent co-author trailer (Claude, Cursor, Codex, Copilot, Devin) or comes from a known agent bot account. An uncommitted line counts as AI-written when its text matches what the Claude Code hook recorded. |
| Tracer | `fogofwar/tracer.py` | `sys.settrace` over a command you choose: calls, returns, raises and yields, with short reprs of values. Each file is hashed, so a run never describes code that has since changed. |
| Questions | `fogofwar/questions.py` | Deterministic questions from the trace: what a call returned, which branch the arguments took, how many times it called something. No LLM is involved. |
| Learner | `fogofwar/learner.py` | BKT per concept, with priors from onboarding. The guess rate is 1 over the number of options, and slip and learn rates are re-fitted with pyBKT once there are enough answers. Stored in `~/.fogofwar`. |
| What-if | `fogofwar/whatif.py`, `_whatif_boot.py` | Rebuilds the arguments with `ast.literal_eval` (never `eval`) and refuses functions whose static call graph reaches I/O concepts. Re-runs in a separate process with a 15 s timeout, recording lines, twice: once with the recorded values and once with the change. |
| Explainer | `fogofwar/explainer.py`, `llm.py` | Structured JSON with citations. Up to 3 attempts, then unverifiable claims are dropped. Backends are tried in order: Claude Code login (`claude -p`, tools off), Anthropic API, Gemini. Gemini answers are decoded against the schema; overload and rate-limit errors are retried with backoff, then fall back once to `gemini-2.5-flash-lite`. |
| Tagger | `fogofwar/tagger.py`, `concepts.py` | Three layers, described below. |
| Web | `web/` | Next.js static export served by FastAPI. PixiJS fog shader on a hex map, React Flow replay, live updates while Claude edits. |

## The AI and data, and how we tested each part

All numbers come from scripts in `scripts/`, with raw results in `results/`.

### 1. Learner model: Bayesian Knowledge Tracing (Test A)

**What and why.** One P(known) per concept, updated after every graded answer. BKT models lucky guesses and slips explicitly, trains in seconds and is easy to explain.

**Test** (`scripts/test_a_assistments.py`, `results/test_a.json`). We fitted pyBKT on the public ASSISTments 2009 skill-builder data, using the 20 most-practised skills and holding out 711 students entirely. For each held-out answer (42,537 scored), we predicted whether it would be right from that student's earlier answers.

| Model | Next-answer AUC | RMSE |
|---|---|---|
| **BKT (ours)** | **0.822** | **0.384** |
| Each student's running average on the skill | 0.769 | 0.426 |
| Average correctness per skill | 0.632 | 0.445 |

pyBKT returned no prediction for 3,585 test answers (7.8%). Those are excluded from every model's score alike.

### 2. Grounded explainer: does anything unverifiable reach the reader?

**What and why.** The model must cite the line, the exact code, the trace event and the value behind every claim. The checker confirms each one against the source and the recorded run. A draft with failures is regenerated, and whatever still fails is dropped and listed. Explanations follow your profile (level, style, what you already know).

**Test** (`scripts/test_explainer.py`, `results/test_explainer.json`). We took 12 functions from 12 files that ran in a fresh trace of our test suite and explained each with Claude Opus 5.5 through a Claude Code login.

- **342 citations** were checked.
- **10 of 12** first drafts were fully correct. The other 2 contained 14 line references that did not exist, and both were fixed on regeneration.
- **0 claims were dropped**, and an independent re-check of every final answer found **0 unverified claims shipped**.
- Median time was 16.5 s per explanation.

### 3. Concept tagger: what does this code use?

**What and why.** About 60 concepts (JWT, async, SQL, regex, threads and so on) feed the learner model and the risky-fog flags. There are three layers:

1. **Static analysis.** Imports actually used, calls, syntax and strings. Each tag keeps its evidence line.
2. **MiniLM.** all-MiniLM-L6-v2, run locally through ONNX, ranks the concepts the AST missed by comparing the function, described in words, with each concept's description. These are only candidates, because embeddings of identifiers are noisy.
3. **An LLM confirms the candidates.** Haiku, through the Claude Code login. It must cite a line and quote the code on it, or the checker rejects the claim. Results are cached by source hash.

**Test** (`scripts/test_tagger_aidev.py`). We took 99 functions from Python files that coding agents added in real pull requests in the AIDev dataset: 17 each from Codex, Cursor, Devin, Claude Code and Jules, and 14 from Copilot. The file is range-read and each file is rebuilt from its patch. The 99 functions were labelled blind, without seeing any tagger output.

| Variant | Precision | Recall | F1 |
|---|---|---|---|
| AST only | 0.964 | 0.749 | 0.843 |
| AST + MiniLM's top suggestion, accepted directly | 0.923 | 0.781 | 0.846 |
| **AST + MiniLM + LLM confirmation (shipped)** | **0.941** | **0.846** | **0.891** |

Embeddings alone buy a little recall at a precision cost. Confirmation with cited lines keeps most of the precision and adds much more recall.

Caveats:

- **The labels are Claude's** (Opus 5.5, `results/tagger_aidev_labels_claude.jsonl`), not hand labels, and the confirming model is from the same family. Hand labels go through `scripts/test_tagger_aidev.py label`.
- **Earlier numbers.** One fix was made after the first run: docstrings and the HTTP verb `"DELETE"` had counted as SQL. That false positive was found in our own repo, not in this test set. The first run gave precision 0.959, 0.919 and 0.937.
- **Weakest concepts.** Logging (static recall 0.33, because loggers are created at module level) and files and paths (0.59).

### 4. Questions with exact answers

Questions and answer keys come straight from the recorded run, so a check can never be graded wrong by a model. Distractors are real values from other recorded calls, or functions the code demonstrably never calls.

### Tests B and C: not run yet

The PRD also plans Test B (6 to 10 developers answer about 20 questions each, and we predict their held-out answers against a "their own average" baseline) and Test C (a small A/B test of generic versus personalised explanations). Both need real participants, and we have not run them. Every answer the app grades is already logged in `.fog/answers.jsonl` for them.

## Limits

- Python only. Tracing uses `sys.settrace`, so large runs are capped (5,000 events by default; `--max-events` raises it).
- AI authorship depends on agent co-author trailers or bot accounts. Code pasted from a chat window looks human-written.
- Understanding is per developer and local. Receipts are only as honest as each person's own checks, and the receipt shows clears that skipped the check separately.
- Concept tags are measured against Claude labels, not hand labels (see above).

## Credits

- **Datasets:** [ASSISTments 2009-2010 skill builder](https://sites.google.com/site/assistmentsdata/) (learner-model test; free for research use, cite Feng, Heffernan & Koedinger, 2009). [AIDev](https://huggingface.co/datasets/hao-li/AIDev) (Li et al., 2026; agent-written pull requests, tagger test; CC BY 4.0).
- **Models:** Claude Opus 5.5 (explanations) and Claude Haiku (tag checks), run through the Claude Code CLI. [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) (Apache-2.0) via [fastembed](https://github.com/qdrant/fastembed) (Apache-2.0) and ONNX Runtime (MIT). Optional APIs: Anthropic API (anthropic SDK, MIT), Google Gemini.
- **Python:** [pyBKT](https://github.com/CAHLR/pyBKT) (MIT), FastAPI (MIT), Uvicorn (BSD-3-Clause), python-dotenv (BSD-3-Clause), the MCP Python SDK (MIT), pyarrow and huggingface_hub (Apache-2.0; test scripts only), pytest (MIT).
- **Web:** Next.js, React, Tailwind CSS, [PixiJS](https://pixijs.com/), [React Flow](https://reactflow.dev/), [Motion](https://motion.dev/), [Shiki](https://shiki.style/) (all MIT), [d3-hierarchy](https://github.com/d3/d3-hierarchy) (ISC). Fonts: Spectral and Spectral SC, Barlow, JetBrains Mono (SIL Open Font License 1.1).
- **Research:** Shen & Tamkin, *How AI Impacts Skill Formation* (Anthropic, 2026). Osmani, *Comprehension Debt* (2026). Corbett & Anderson, *Knowledge Tracing* (1995). Badrinath, Wang & Pardos, *pyBKT* (2021).

## Team 7DS

- **Srivathsa H Honyal (Vathsa)**: backend (the Python core, learner, tagger, explainer, plugin, MCP server)
- **Nishvan Anbumani**: frontend (the web app) and the pitch

Built with Claude Code. Every line Claude wrote carries its co-author trailer, which is why this repo shows up as fog on its own map.

## License

MIT. See [LICENSE](LICENSE).

## Web app development

```bash
fog open <repo> --no-browser     # API on :4242
npm --prefix web run dev         # UI on :3000, proxies /api to :4242
```
