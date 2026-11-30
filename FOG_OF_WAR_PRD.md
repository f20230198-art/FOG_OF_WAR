# Fog of War — PRD

HAH26 hackathon · Track 04: Future of Work · Nov 30, 2026 · Srivathsa (Vathsa)

> This file is the single source of truth for the project. If you are an AI coding agent (Claude Code, Cursor, Codex) reading this: build exactly what is described here, in the order given in "Build plan" and "Build prompts". Do not invent features, mock data or placeholder content that this file does not ask for.

---

## 1. TL;DR

We build **Fog of War**, an open-source tool that shows every developer which parts of their own codebase they actually understand, and clears the rest with explanations made for *them*.

- **Track:** 04 Future of Work. How humans keep up with AI teammates.
- **The picture:** your repo as a map, like a strategy game. Code you understand is lit. AI-written code you never understood is under fog.
- **Clearing fog:** click a foggy area, get an animated walkthrough pitched at your level and grounded in a real recorded run of the code, answer 2 quick questions, and the fog lifts.
- **It learns you:** a knowledge-tracing model (the kind adaptive learning apps use) tracks which concepts you know from how you answer, so explanations skip what you know and spend time on what you don't.
- **Your original review idea lives on:** every PR gets an Understanding Receipt that says whether the person merging it actually understood it, or rubber-stamped it.
- **Ships today:** a CLI and git hook, a Claude Code plugin (skill + hook), an MCP server for Cursor, Codex and OpenCode, and a local web app. MIT licensed.
- **Pitch line:** AI tools tell you what they think your code does. Fog of War shows you what it actually did, then checks you understood.

---

## 2. Hackathon rules (from the kickoff slides)

**Tracks (pick one of four):** 01 EdTech · 02 Accessibility · 03 Smart Cities · **04 Future of Work** (internal tools, workflow automation and collaboration technology). We chose 04.

**AI + data is mandatory:** every project needs a meaningful AI or analytics layer: a model (classify, generate, detect or recommend), a predictive feature (forecast, score or prioritise from data), or an insight layer (turn raw data into decisions users can act on).

**Submission through GitHub:**
- One repo per team, named `hah26-<teamname>`, shared with the organizers before the deadline
- Commits only after the Nov 16 kickoff
- Runnable prototype with setup steps
- Pitch deck as PDF in `/pitch`
- README must cover: problem and chosen track; solution and architecture; AI/data component (what, why, how tested); datasets, models and libraries credited; team members and roles
- **Deadline: Dec 1, 8:00 AM.** No secrets or API keys in commits.

**Pitch:** 5 minutes on stage + 3 minutes of questions. Problem (~1 min), live demo (~2 min), AI/data and how it was tested (~1 min), impact and what's next (~1 min).

**Judging (100 points):**

| Criterion | Points |
| --- | --- |
| Innovation and Problem Fit | 25 |
| AI / Data Component | 25 |
| Technical Execution | 20 |
| Impact and Feasibility | 15 |
| Pitch and Demo | 15 |

**Judges:** two students (likely 3rd years, some with internships) and one person from a hackathon-organizing team.

---

## 3. Problem

Developers now ship code faster than they can understand it, and nothing tells them how big that gap has grown.

**The simple version.** You ask Claude Code for a login system. It writes 2,000 lines. It works, so you ship it. A month later it breaks and you can't fix it, because you never understood it. When you ask Claude to explain, the explanation is long, generic and pitched at nobody in particular.

**It has a name: comprehension debt.** Addy Osmani defines it as the gap between how much code exists and how much of it any human genuinely understands. Unlike technical debt, it gives no warning signs: the codebase looks clean right up until someone has to change it.

**The evidence.**
- **Anthropic's own RCT (Jan 2026):** 52 engineers learning a new Python library. The AI-assisted group scored 17% lower on a comprehension quiz, with no significant speed gain. Biggest gaps: debugging and spotting when code is wrong.
- **How you use AI matters:** in the same study, people who asked follow-up and conceptual questions kept their understanding; people who fully delegated learned almost nothing. Our tool pushes everyone toward the first group.
- **Teams feel it:** a 2026 mixed-methods study of practitioners found agents produced code faster than developers could understand it, and the code was itself hard to understand. Teams knowingly deferred comprehension because "it works".
- **Students too:** a 2026 study of student projects found four patterns of comprehension debt, starting with black-box acceptance of AI code.

**Why existing explanations fail you.** They are one-size-fits-all, they forget you the moment the chat ends, they describe what an LLM *thinks* the code does, and nothing checks whether you actually understood.

---

## 4. Competitors

Explaining AI code is already crowded; remembering what each person understands, grounding explanations in real execution, and showing people their blind spots is not.

| Tool | What it does | What it doesn't do |
| --- | --- | --- |
| [Claude Code output styles](https://code.claude.com/docs/en/output-styles) (Explanatory, Learning) | Adds "Insights" while coding; Learning mode leaves `TODO(human)` gaps for you to write | Forgets you after the session; no map of what you understand |
| [Cline Explain Changes](https://cline.bot/blog/cline-v3-39-explain-changes) | Explains AI-generated changes before you ship | Cline-only; same explanation for everyone |
| [PR Explainer](https://www.producthunt.com/products/pr-explainer-2) (open source) | Explains any PR, calibrated to a role you describe once | You self-describe; it never measures or learns what you know |
| [DiffLearn](https://github.com/lertsoft/difflearn), [explain-changes MCP](https://github.com/vltansky/code-explainer-mcp) | Terminal / MCP diff explanations and annotations | No personalization, no memory, no proof of understanding |
| JetBrains AI "Explain commits" | Explains selected commits in the IDE | Same gaps; IDE-locked |

**Our four differences.**
1. **We measure understanding, not just explain.** A knowledge-tracing model per developer, updated from real answers.
2. **We show the debt.** The fog map makes comprehension debt visible across the whole repo, not one diff at a time.
3. **We ground everything in real execution.** Explanations and questions come from a recorded run of the code, not an LLM's guess.
4. **Agent-agnostic.** A git hook sees changes from any agent, plus a plugin for Claude Code and MCP for the rest.

---

## 5. Research backing

| Paper / report | What it found | What it gives us |
| --- | --- | --- |
| [How AI Impacts Skill Formation](https://www.arxiv.org/pdf/2601.20245) (Shen & Tamkin, Anthropic, Jan 2026) | RCT, 52 engineers: AI group scored 17% lower on comprehension; people who asked conceptual follow-ups kept their mastery. | The core problem, and our design rule: turn delegation into inquiry. |
| [Comprehension Debt](https://addyosmani.com/blog/comprehension-debt/) (Osmani, 2026) and [O'Reilly Radar](https://www.oreilly.com/radar/comprehension-debt-the-hidden-cost-of-ai-generated-code/) | Names the gap between code that exists and code anyone understands; it breeds false confidence. | Our vocabulary and the "fog" metaphor. |
| [How Do Practitioners Build SE Agents?](https://arxiv.org/pdf/2607.10856) (2026) | Agents generate code faster than teams can understand it; teams defer comprehension because it works. | Evidence from industry, not just students. |
| [Comprehension Debt in GenAI-Assisted SE Projects](https://arxiv.org/pdf/2604.13277) (2026) | Four accumulation patterns, led by black-box acceptance and verification bypass. | Categories for our debt signals. |
| [Deep Knowledge Tracing](https://ar5iv.labs.arxiv.org/html/1506.05908) (Piech et al., NeurIPS 2015) | RNN knowledge tracing gave a 25% AUC gain over the best prior result. | Upgrade path for our learner model. |
| [pyBKT](https://arxiv.org/abs/2105.00385) (Badrinath, Wang, Pardos, 2021) | Open-source, fast Bayesian Knowledge Tracing library with model variants. | What we use tonight: BKT per concept, trains in seconds. |
| [Security in the Age of AI Teammates](https://arxiv.org/abs/2601.00477) and [AIDev](https://arxiv.org/abs/2602.09185) (2026) | Large public datasets of agent-written PRs, with security-related subsets. | Real AI-written diffs to build and test concept tagging and questions on. |
| [Perry et al., CCS 2023](https://arxiv.org/abs/2211.03622) | AI-assisted users wrote less secure code and felt more confident. | Why "it works and looks clean" is not understanding. |

---

## 6. How it works (user journey)

From an AI commit to cleared fog, all running locally on your machine.

1. **Install once.** `fog init` (later `npx fogofwar init`) scans the repo, builds the map (every function becomes a tile), installs a git hook, and adds the Claude Code plugin if Claude Code is present.
2. **Onboarding (about 1 minute).** Experience level, what you know, how you like to learn, plus 6 calibration questions. See section 8.
3. **Open the map.** `fog open` starts a local server and opens `localhost:4242`. Code you wrote is lit; code AI wrote is under fog.
4. **Work normally.** Use Claude Code, Cursor or anything else. After an agent edits files, the hook marks them; the terminal prints a one-liner like `3 files fogged · type /fog or open the map`, and fog rolls over those tiles on the map.
5. **Clear the fog.** Click a foggy tile; a side panel opens:
   - Code on the left, important lines highlighted.
   - **Predict first:** "What do you think happens when the token is reused?"
   - An explanation written for you, grounded in a real recorded run.
   - A play button: a dot travels through the real functions in order, carrying the real values from the trace, with a one-line caption at each stop. Scrub it like a video.
   - 2 questions about this exact code, with answers known from the trace. Right answers dissolve the fog and raise your concept scores; a wrong answer explains the miss and keeps the fog.
6. **Terminal option.** Type `/fog` inside Claude Code to get a short version with the questions, without the browser.
7. **Understanding Receipt on the PR.** When you open or merge a PR, a comment says how much of the change the author and reviewer cleared, and which risky areas are still in fog.
8. **Over time.** It remembers what you know across projects, stops explaining what you've mastered, and warns you before you edit a file you've never understood.

**Where data lives:** a `.fog/` folder in the repo, git-ignored. Profile, graph, traces and explanations are stored there. Explanations are interactive pages in the local web app, not markdown files; an export button can save any explanation as markdown if you want notes.

**Example.** Claude Code adds refresh tokens to your app. Three tiles go foggy. You know Express and async, but your JWT score is 0.3. The walkthrough skips middleware basics, explains token rotation with a "cinema ticket that gets swapped at every entry" analogy, replays the recorded request flow, and asks: "What happens if a stolen refresh token is used after the real user already rotated it?" You get it right, the fog lifts, and your JWT score goes to 0.7.

---

## 7. Grounded in real execution (the core differentiator)

Every competitor asks an LLM what the code does; Fog of War records what the code actually did and replays it, so nothing on screen is a placeholder.

1. **Real map from real structure.** Parse the repo (Python `ast` tonight, tree-sitter later) into files, functions and imports, and build the real call graph. `git blame` plus commit trailers say who or what wrote each line, so fog sits exactly on AI-written lines.
2. **Real runs.** Run the project's tests (or one request) with a tracer on (`sys.settrace` / `sys.monitoring` in Python). Record the call order and the actual values: `token = "eyJhb…"`, `user_id = 42`, `old.used = True → revoke_all()`. Store traces in `.fog/traces/`.
3. **Replay, not illustration.** The flow animation replays that exact trace: a dot moves through the real functions carrying the real values.
4. **Fact-checked explanations.** The explainer receives code + call graph + trace + your profile and must return JSON that cites line numbers and trace values. Every citation is checked against the repo and the trace; anything that doesn't match is dropped and regenerated.
5. **Questions with exact answers.** Questions come from the trace ("`old.used` is `True` here. What runs next?"), so grading is exact, not an LLM's opinion.

**Fallback if tracing fights us tonight:** static call graph + LLM, still citation-checked. Grounded, just without live values.

**Toolkit for the map and animations.**

| Need | Tool | What it gives us |
| --- | --- | --- |
| Fog + hex map | PixiJS (WebGL), or ogl for a custom fog shader | Smooth drifting fog and the reveal |
| Region layout | d3-hierarchy + a hex grid | Folders grouped like countries |
| Function graph | React Flow (xyflow) | The real call graph, draggable |
| Flow dot + panels | Motion (Framer Motion) | Dot along edges, panel transitions |
| Before → after code | shiki-magic-move | Old code visibly morphs into the AI's new code |
| Line-by-line walkthroughs | Code Hike | Code highlights step by step with the story |
| Shareable explainer videos (later) | Motion Canvas or Remotion | A 30-second clip to drop into a PR |

---

## 8. Onboarding and personalization

One minute of setup gives a first guess; after that the learner model corrects it from your real answers.

**Onboarding (about 1 minute).**
1. Experience: student, junior, mid or senior.
2. What you know well: pick languages and areas (e.g. "Python strong, React weak, new to auth").
3. How you learn: visual-first, analogy-first or code-first.
4. Depth: quick gist or full walkthrough.
5. Six calibration questions to check the self-report.

**Why it keeps going.** Self-description is only the prior; this is where PR Explainer stops and we start. Say "senior" but keep missing JWT questions, and JWT gets explained properly. Say "student" but ace async, and async explanations disappear.

**Same change, three people.** The AI added refresh-token rotation.

| Profile | What they see |
| --- | --- |
| Student | "You get two tickets: a short one and a long one. Each use swaps the long one for a new one. If someone uses an old stolen one, the app notices and logs everyone out." Plus the trace replay with real values. |
| Mid-level | "Refresh tokens are now single-use. `refresh.py:42` checks `old.used`; on reuse it calls `revoke_all()`. Tradeoff: two tabs refreshing at once can log you out." |
| Senior | "Rotation with reuse detection. Note the race at line 42: no transaction around find-and-update." |

**Settings you can change anytime:** style and depth, "never explain these again", explanation language (English, Arabic, Hindi…), and which folders count (e.g. skip tests and config).

---

## 9. Features

Build the P0s tonight, demo one or two P1s, pitch P2s as "what's next".

| # | Feature | What it does, simply | Priority |
| --- | --- | --- | --- |
| 1 | **Fog map** | Repo as a game-style hex map. Lit = understood, fog = AI code you haven't understood. Shows a total "comprehension debt" score. | P0 |
| 2 | **AI change detection** | Git hook + Claude Code hook + commit trailers mark which code came from an agent. | P0 |
| 3 | **Concept tagging** | Tags each changed chunk with the concepts it uses. | P0 |
| 4 | **Learner model** | Knowledge tracing per concept, per developer, updated from every answer. | P0 |
| 5 | **Personal walkthrough** | Explanation for your level: skips what you know, analogies from what you do know, small concrete examples. | P0 |
| 6 | **Trace replay** | Replays a real recorded run: a dot moves through the actual functions carrying the actual values. Scrub like a video. | P0 |
| 7 | **Check questions** | 2 questions per tile from the actual code and trace; correct answers lift the fog. | P0 |
| 8 | **Predict, then reveal** | Asks what you think the code does before replaying what it actually did, then compares. | P0 |
| 9 | **Understanding Receipt** | PR comment: what the author and reviewer cleared, what's still fogged in risky areas (auth, payments, secrets). | P1 |
| 10 | **Comprehension-aware agent** | Writes your skill profile into `CLAUDE.md` (or serves it over MCP) so Claude Code explains what you're learning inline and leaves `TODO(human)` for small pieces. | P1 |
| 11 | **What-if replay** | Change one value in a recorded run, re-run it, and watch the code take a different path. | P1 (stretch) |
| 12 | **"Explain it my way" settings** | Visual-first, analogy-first or code-first; the model also learns which style gets you more right answers. | P1 |
| 13 | **Claude Code plugin** | `/fog` skill to clear fog in the terminal; a hook that fogs every change Claude makes. | P1 |
| 14 | **MCP server** | Cursor, Codex and OpenCode push changes in and pull your concept profile, so their explanations fit you too. | P1 |
| 15 | **Team map** | Merge teammates' maps: see areas nobody understands (bus-factor-zero code). | P2 |
| 16 | **Fog alerts** | "You're about to edit a file you've never understood. Clear it first?" | P2 |
| 17 | **Streaks and decay** | Understanding fades if code changes again or months pass; light streaks keep the habit. | P2 |

**Privacy promise:** everything runs locally; code is only sent to the LLM you already use (your own key or your Claude Code login).

---

## 10. More ways to make it stronger (upgrade ideas)

| # | Upgrade | What it does, simply | Why it's strong | When |
| --- | --- | --- | --- | --- |
| 1 | **Predict, then reveal** | Before the explanation, ask "What do you think this function does when the token is reused?" Then replay the real trace and compare. | Anthropic's RCT found people who asked conceptual questions kept their skills; this forces that habit. Cheap to build. | Tonight |
| 2 | **Comprehension-aware agent** | Write a short profile into `CLAUDE.md` (or serve it over MCP): "User is learning JWT; explain JWT changes inline; leave a `TODO(human)` for small JWT pieces." Claude Code now writes code you can follow. | Prevention, not just cure: the AI adapts to your understanding. Demo-able in one prompt. | Tonight |
| 3 | **What-if replay** | In the trace replay, change one value (e.g. mark the token expired) and re-run: the dot takes a different path. | Turns explanations into experiments. Huge "wow" on stage. | Tonight, stretch |
| 4 | **Ask the trace** | Ask "why did user 42 get logged out?" and get an answer citing the exact trace step. | Q&A that can't hallucinate. | Next |
| 5 | **Teach-back** | Explain the code in your own words (text or voice); the model grades it against the trace. | Strongest proof of understanding. | Next |
| 6 | **Danger fog** | Fog over auth, payments, secrets and SQL pulses red; optional pre-commit check: "you're committing to auth while it's fogged". | AI-security angle; connects to real incidents. | Next |
| 7 | **Fog regrows** | Understanding fades when code changes or months pass; spaced re-checks keep it lit. | Matches how memory works. | Next |
| 8 | **Team map + who to ask** | Merge teammates' maps; for a fogged tile, suggest the teammate with the highest score on its concepts. | Personal debt becomes team knowledge. | Later |
| 9 | **New-joiner tour** | Guided path through the fog for someone new, ordered by dependencies. | Onboarding is a real company pain. | Later |
| 10 | **Explainer clips** | Export a 30-second animated explainer (Remotion) and attach it to the PR. | Shareable; great for the open-source launch. | Later |

---

## 11. AI and data component

Three AI parts, one of them a real learner model we fit and test, so this is clearly not a ChatGPT wrapper.

**1. Concept tagger (what does this code use?).**
- A fixed list of ~60 concepts (JWT, async, SQL joins, React hooks, caching, race conditions, regex, OAuth…).
- Fast path: static analysis (imports, AST patterns) + embeddings of each chunk matched to concept descriptions (MiniLM, runs locally).
- LLM fallback for chunks the fast path is unsure about.
- **Test:** hand-label concepts on ~100 AI-written diffs (from the AIDev dataset); report precision and recall per concept.

**2. Learner model (what do *you* know?).**
- Bayesian Knowledge Tracing per concept via pyBKT: per concept it learns the chance you already knew it, the chance you learn it per explanation, and the chance of a lucky guess or a slip.
- Every answer updates your probabilities. A tile clears when its questions are answered and every concept it uses is above 0.7.
- **Test A (does the model work?):** fit and evaluate pyBKT on a public knowledge-tracing benchmark (e.g. ASSISTments) and report next-answer AUC.
- **Test B (does it work on code?):** have 6–10 people answer ~20 questions each; hold out each person's last answers and report how well the model predicts them versus a "use their average" baseline.
- **Upgrade path:** Deep Knowledge Tracing once there's more user data.

**3. Personal explainer (an LLM, steered by the model and grounded in the trace).**
- The prompt is built from your profile (concepts to skip, concepts to teach, preferred style, analogies from concepts you know) plus the code, call graph and trace.
- Output is structured JSON: steps, flow graph for the animation, example, 2 questions with answer keys, and citations (line numbers + trace event ids). Citations are verified; failures are regenerated.
- **Test C (does personalizing help?):** mini A/B with the same people: generic explanation for one change, personalized for another, then the quiz. Report the difference honestly and say the sample is small.

**What we say on stage:** "Our model predicted which questions you'd get wrong with AUC X, and personalized explanations raised quiz scores by Y points in our small test." Only quote numbers we actually measure.

---

## 12. Architecture

Everything runs on your machine; only the explainer calls your own LLM.

```mermaid
flowchart LR
  CC["Claude Code<br/>plugin hook + /fog skill"] --> CORE
  OA["Other agents<br/>Cursor, Codex, OpenCode via MCP"] --> CORE
  AA["Any agent<br/>git hook + commit trailers"] --> CORE
  subgraph CORE["fogofwar core (runs locally)"]
    S["1. Scanner + map<br/>ast call graph, git blame, AI fog"] --> T["2. Concept tagger<br/>AST + MiniLM, LLM fallback"]
    TR["Tracer<br/>sys.settrace on tests"] --> E
    T --> L["3. Learner model<br/>pyBKT, one score per concept"]
    L --> E["4. Personal explainer<br/>citation-checked JSON + questions"]
    E --> DB[("Local store: .fog/ SQLite + JSON")]
  end
  CORE --> WEB["Web app (Next.js)<br/>fog map, trace replay, questions"]
  E <--> LLM["Your LLM<br/>own API key or Claude Code login"]
  CORE --> GH["GitHub PR<br/>Understanding Receipt via gh CLI"]
```

| Piece | Pick | Why |
| --- | --- | --- |
| CLI + git hook | Python CLI (`fog`) tonight; `npx fogofwar` wrapper later | Works in any repo. |
| Claude Code plugin | A skill (`/fog`) + a PostToolUse hook that fogs every file Claude edits | Native for the tool we already use. |
| MCP server | Small MCP server: `report_change`, `get_profile`, `explain_for_me` | Cursor, Codex and OpenCode plug in. |
| AI core | Python: `ast`, `sys.settrace`, pyBKT, sentence-transformers (MiniLM); tree-sitter later | Runs locally, trains in seconds. |
| Local API | FastAPI on port 4242 | Same language as the AI core. |
| Store | SQLite + JSON in `.fog/` (git-ignored) | Private per developer. |
| Web app | Next.js + TypeScript + Tailwind + PixiJS/WebGL fog + Motion + d3 hex layout + React Flow + shiki-magic-move | The look that sells it. |

**Scope tonight: Python repos only.** TypeScript support comes after the hackathon.

---

## 13. Design and animations

The look is **"a strategy-game map drawn by a cartographer"**: a dark map of hex tiles, warm lantern light where you understand the code, and real drifting fog where you don't. The animation is the product, not decoration.

**The map.** Each function is a hex tile, grouped into regions by folder (like countries). Region names sit in an italic serif, like labels on an old map. Lit tiles glow warm; fogged tiles sit under soft, slowly moving fog.

| Element | Choice | Why |
| --- | --- | --- |
| Canvas | Deep ink navy `#0E1116`, faint hex grid lines | Lets light and fog do the talking. |
| Understood | Warm lantern amber `#F2B84B` glow, brighter with higher scores | One accent colour only. |
| Fog | Grey-blue volumetric noise `#8A97A8` at 40–70% opacity, always drifting slowly | Alive and a little uneasy: debt you can see. |
| Risky fog | Faint red pulse under fog on auth, payments, secrets tiles | Points at dangerous unknowns without shouting. |
| Type | Instrument Serif (italic) for map labels, Geist for UI, Geist Mono for code | Cartography meets engineering. |
| Walkthrough panel | Slides in from the right like a field journal; code left, explanation right | Reads like a guide, not a chatbot. |

**The five animations (and only these five).**
1. **Fog drift:** ambient, slow, always on. Fragment shader or canvas noise, under 2% CPU.
2. **Fog roll-in:** after an AI commit, fog sweeps in from the map edge over changed tiles (~1.2 s). The "oh no" moment.
3. **Reveal:** on passing a tile's questions, fog dissolves in a ring outward from the tile and the lantern light warms up (~0.8 s). The payoff moment. Polish this hardest.
4. **Trace replay:** a small glowing dot travels through the functions in the order of the real trace, pausing at each step with a one-line caption and the real values. Scrubbable.
5. **Debt meter:** the comprehension debt number ticks down as fog clears.

**Banned (looks like AI slop):** purple-to-blue gradients, glassmorphism, sparkle icons, emoji in the UI, chatbot bubble UI, neon cyberpunk, confetti, generic "AI-powered" badges, centred hero text with a glow.

**Screens.**
1. **Map** (home): fog map + debt meter + "recent AI changes" strip.
2. **Walkthrough:** code + personal explanation + trace replay.
3. **Check:** predict card, 2 question cards, then the reveal.
4. **You:** concept profile drawn as a constellation (known concepts bright, unknown dim).
5. **PR receipt:** the GitHub comment with a small static map snapshot.

**Mockup of the main screen (described):** top bar with "Fog of War" in italic serif on the left and "my-app · comprehension debt 38%" on the right. Left half: hex map with regions `src/routes`, `src/auth`, `src/db`, `src/payments`; amber tiles lit, grey tiles fogged, one auth tile selected with an amber outline; legend "understood / fog (AI code you haven't cleared)". Right half: "src/auth/refresh.py · written by Claude Code · 2h ago", a serif explanation line, a dark code block with one highlighted line, a play row "request → middleware → token check → db", and a "Check 1 of 2" card with three answer options, plus "Your JWT score: 0.3 → 0.7 if correct".

**Tip:** build the map + fog shader first and get it beautiful before anything else; everything else is panels around it.

---

## 14. Demo script (5 minutes)

The demo runs on **this hackathon's own repo**, built overnight with Claude Code, so the fog on screen is real.

**Setup:** the repo open in the app; a small, pre-written Claude Code task ready to run (or a pre-made commit to cherry-pick if live is slow); one teammate's profile calibrated; a full screen recording as backup.

| Time | Beat | On screen | What you say |
| --- | --- | --- | --- |
| 0:00–0:20 | Hook | Black slide: "How much of your code do you understand?" | "Hands up if you've shipped code from Claude or Cursor that you couldn't explain line by line." |
| 0:20–1:00 | Problem | Anthropic RCT: 17% lower comprehension; "comprehension debt" | "AI made us faster at writing code and slower at understanding it. Nothing shows you how deep that hole is." |
| 1:00–1:30 | The map | Our own repo as the fog map. Debt meter high. | "This is our project. We built it overnight with Claude Code. Most of it is fog. We didn't really understand it either." |
| 1:30–1:50 | Fog roll-in | Run the Claude Code task live; fog sweeps over new tiles. | "Every AI change rolls fog in. Watch." |
| 1:50–2:40 | Clear it | Click a tile: predict card, personal walkthrough, trace replay with real values, 2 questions. Correct: fog dissolves, meter ticks down. | "It knew I already get async, so it skipped that and spent the time on JWT, which I keep getting wrong. And everything you see came from a real run." |
| 2:40–3:00 | Prevention + receipt | `CLAUDE.md` profile; PR comment: author cleared 80%, auth tile still fogged. | "It even tells Claude how to write code I can follow. And every PR says whether anyone actually understood it." |
| 3:00–4:00 | AI part | Concept tagger precision, learner model AUC vs baseline, mini A/B result. | "It's not a chatbot. It's a learner model that predicts what you don't know, tested on real answers." |
| 4:00–5:00 | Impact | Install command, works with any agent; next: team maps, what-if replay | "It's open source and on GitHub right now. Install it tonight." |

**Judge questions to prepare for.**
- "Isn't this just Claude's Explanatory mode?" That explains during one session and forgets you. We remember what you know, measure it, ground it in real runs, and map it across the repo.
- "Can't people guess the questions?" Questions come from the specific code and trace, and BKT models lucky guesses explicitly.
- "Why would a busy dev bother?" You only clear what matters: risky tiles and files you're about to edit. About 2 minutes per tile.
- "What about privacy?" Everything runs locally; code only goes to the LLM you already use.

---

## 15. Judging rubric mapping

| Criterion | Points | How Fog of War scores |
| --- | --- | --- |
| Innovation and Problem Fit | 25 | Makes comprehension debt visible; measures understanding; grounds explanations in real execution. Fits "Future of Work": humans keeping up with AI teammates. |
| AI / Data Component | 25 | Concept tagger + Bayesian Knowledge Tracing learner model + trace-grounded, citation-checked explainer, each with its own test. |
| Technical Execution | 20 | Real CLI, git hook, tracer, Claude Code plugin, MCP server and a polished WebGL map, all working. |
| Impact and Feasibility | 15 | Every developer using AI has this problem; open source and installable today; research-backed. |
| Pitch and Demo | 15 | Our own repo covered in fog; live fog roll-in and reveal; hands-up hook. |

---

## 16. Build plan (tonight, Dubai time)

About 20 hours before the Dec 1, 8:00 AM deadline. Get the map, one full clear-the-fog loop and the learner model working by 2 AM, then polish and rehearse.

| Window | Track 1: AI / core | Track 2: CLI, hooks, plugin | Track 3: Web app + pitch |
| --- | --- | --- | --- |
| 12:30–15:00 | Python only: `ast` call graph, git blame authorship, `sys.settrace` tracer on pytest | `fog init`: scan repo, tiles, git hook, AI-change detection | Hex map layout + fog shader (make it beautiful first) |
| 15:00–19:00 | pyBKT learner model, calibration quiz, benchmark test (Test A) | Local API (FastAPI) serving map, tiles, traces, profile | Fog roll-in and reveal animations, debt meter |
| 19:00–23:00 | Grounded explainer (citation-checked JSON) + trace-based questions + predict-then-reveal | Claude Code plugin: `/fog` skill + PostToolUse hook | Walkthrough panel + trace replay animation + question cards |
| 23:00–02:00 | Run Test B and Test C with 6–10 people | `CLAUDE.md` profile writer, MCP server (stretch), PR receipt via `gh` | What-if replay (stretch), "You" constellation, PR receipt look |
| 02:00–05:00 | Write real numbers into README | Bug fixes, install from scratch on a clean machine | Pitch deck PDF in `/pitch`, record backup demo |
| 05:00–07:30 | All: 3 timed rehearsals, README check, final push | | |

**Cut in this order if behind:** MCP server, team map, "You" constellation, what-if replay, PR receipt (show a static mock), npm wrapper (run from repo).

**Never cut:** the fog map + reveal animation, one complete grounded, personalized walkthrough with questions, the learner model with a measured number.

**Submission checklist:**
- [ ] Repo `hah26-<teamname>` shared with organizers before the deadline
- [ ] All commits after the Nov 16 kickoff
- [ ] Runnable prototype with setup steps
- [ ] Pitch deck PDF in `/pitch`
- [ ] README: problem + track, solution + architecture, AI component (what, why, how tested), credits (pyBKT, AIDev, MiniLM, the LLM used, PixiJS, d3, React Flow, shiki-magic-move), team members and roles
- [ ] No secrets or API keys in any commit (`.env` + `.gitignore`; run a secret scanner before the last push)

**Open-source launch (after judging):** MIT license, a 20-second GIF of fog lifting at the top of the README, then "Show HN", r/ClaudeAI and the Claude Code plugin directory.

**Top risks:** the fog shader eats the night (cap at 3 hours; fall back to CSS blur + noise texture); LLM walkthroughs inconsistent (force a JSON schema + citation checks); too few testers for Tests B/C (ask in the GDGoC group chat around 10 PM); tracing breaks on some code (fall back to static call graph).

---

## 17. Build prompts (in order)

**Prompt 1 — foundation (real map, real fog, real traces):**

> We're building "Fog of War", an open-source tool that shows developers which parts of their codebase they understand. Read this whole brief, then propose a file plan before writing code.
>
> Goal for this session: a working map of a real Python repo with real fog.
>
> 1. CLI (Python, `fog` command via a pyproject entry point):
>    - `fog init <path>`: scan the repo with Python's `ast` module. Extract every module, function and class, plus the call graph. Save to `.fog/graph.json`. Add `.fog/` to `.gitignore`.
>    - Authorship: use `git blame --line-porcelain` plus commit messages. Mark a line as AI-written if its commit has a `Co-Authored-By:` trailer naming Claude, Cursor, Codex, Copilot or Devin, or was made by a known agent bot account. Each function gets `ai_fraction` (0 to 1).
>    - `fog trace -- <command>`: run a command (e.g. pytest) under `sys.settrace`, recording function calls in order with argument and return values (repr, truncated to 80 chars, max 5,000 events). Save to `.fog/traces/<timestamp>.json`.
>    - `fog open`: start a local FastAPI server on port 4242 serving the graph, traces and the web app.
> 2. Web app (Next.js + TypeScript + Tailwind, in `/web`):
>    - Hex-tile map: one hex per function, grouped into regions by folder (d3-hierarchy for layout).
>    - Render with PixiJS. Tiles with `ai_fraction > 0.3` and not yet understood are under fog: animated noise drifting slowly (`#8A97A8`, 40–70% opacity). Understood tiles glow `#F2B84B`. Background `#0E1116`.
>    - Region labels in Instrument Serif italic; UI in Geist; code in Geist Mono.
>    - Clicking a tile opens a right-side panel with the function's real source and its callers/callees.
>    - A reveal animation (fog dissolves outward from the tile over 0.8 s) triggered by a temporary "mark understood" button.
> 3. Rules: no placeholder or mock data; no purple gradients, glassmorphism, emoji, sparkle icons or chatbot UI; no secrets in the repo (read keys from `.env`); test on this repo plus one small open-source Python project.
>
> When done, tell me exactly how to run it and what to look at.

**Next prompts, in order:**
2. Trace replay animation (React Flow + Motion), driven by `.fog/traces/*.json`.
3. Grounded explainer: structured JSON with citations (line numbers + trace event ids), verified against repo and trace, regenerated on failure.
4. Trace-based questions with exact answer keys + predict-then-reveal card.
5. Onboarding + calibration quiz + pyBKT learner model; tile clears when its concepts are above 0.7.
6. Concept tagger (AST patterns + MiniLM embeddings + LLM fallback).
7. `CLAUDE.md` profile writer (comprehension-aware agent).
8. Claude Code plugin: `/fog` skill + PostToolUse hook.
9. PR Understanding Receipt via `gh`.
10. Stretch: what-if replay, MCP server, "You" constellation.
11. README with real measured numbers, pitch deck PDF in `/pitch`.

---

## 18. Sources

- [How AI Impacts Skill Formation (Shen & Tamkin, 2026)](https://www.arxiv.org/pdf/2601.20245) and [Anthropic's write-up](https://www.anthropic.com/research/AI-assistance-coding-skills)
- [InfoQ: AI coding assistance reduces skill mastery by 17%](https://www.infoq.com/news/2026/02/ai-coding-skill-formation)
- [Addy Osmani: Comprehension Debt](https://addyosmani.com/blog/comprehension-debt/)
- [O'Reilly Radar: Comprehension debt](https://www.oreilly.com/radar/comprehension-debt-the-hidden-cost-of-ai-generated-code/)
- [How Do Practitioners Build SE Agents? (2026)](https://arxiv.org/pdf/2607.10856)
- [Comprehension Debt in GenAI-Assisted SE Projects (2026)](https://arxiv.org/pdf/2604.13277)
- [Deep Knowledge Tracing (Piech et al., 2015)](https://ar5iv.labs.arxiv.org/html/1506.05908)
- [pyBKT (Badrinath, Wang, Pardos, 2021)](https://arxiv.org/abs/2105.00385)
- [AIDev dataset paper](https://arxiv.org/abs/2602.09185) and [Hugging Face dataset](https://huggingface.co/datasets/hao-li/AIDev)
- [Security in the Age of AI Teammates (2026)](https://arxiv.org/abs/2601.00477)
- [Perry et al., CCS 2023](https://arxiv.org/abs/2211.03622)
- [Claude Code output styles docs](https://code.claude.com/docs/en/output-styles)
- [Cline Explain Changes](https://cline.bot/blog/cline-v3-39-explain-changes)
- [PR Explainer](https://www.producthunt.com/products/pr-explainer-2)
- [DiffLearn](https://github.com/lertsoft/difflearn)
- [explain-changes MCP](https://github.com/vltansky/code-explainer-mcp)
