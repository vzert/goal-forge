# The plain-language close — why it exists, and what it is not

Companion to the `## The plain-language close` section of `skills/goalspec/steps/close.md` (in `SKILL.md` until 0.69.0). That section is the rule;
this is the evidence and the boundary.

## The two sessions that produced it (both audited 2026-08-09, both real)

Every number below was measured from session transcripts and closing comments, not recalled. The
full audit notes with method and reproduction commands live in the goal-forge project's own
`memory/research/` (`audit-seo-agent-goalspec-usage-2026-08-09.md`,
`audit-ppc-agent-goalspec-reporting-2026-08-09.md`) — **that directory is gitignored and does not
ship with the plugin**, so the figures are restated here rather than referenced. Two of them are
worth knowing how to re-derive on your own sessions: the narration/decision split comes from
classifying the assistant `text` blocks of a transcript (not `thinking`, not tool inputs — only what
the human saw), and the retry count comes from counting closing-comment attempts against distinct
closures.

**Agent A — a closure shaped by regexes.** Five issues closed the same day. Each closing comment
carried up to **18 distinct machine markers** (`[QUEUE-DEPTH …]`, `[ECONOMIC-TRIAGE …]`,
`[GROUNDING-AUDIT …]`, …) and **no statement of what was missing**. Two of its lines —
`0 hallazgos accionables` and `Drafts pendientes: 0` — existed only because a gate had denied the
close and the agent appended text to satisfy a `grep`: **16 close attempts for 5 closures**, each
retry longer than the last. The result contradicted itself: `[FOLLOW-UP: none]` sat two paragraphs
below a still-open pending item in the same comment.

**Agent B — a good loop, reported unreadably.** Six adversary rounds, all `break`, findings
`6→3→3→4→4→6`. The adversary caught two defects that would have shipped: a `git add` that aborted
silently (so a claimed commit did not exist) and a deleted skill with a live cron consumer. The
agent then **declined to self-certify** — no completion-review, correctly, because nothing ever
held. All of that was right. But: **8h39m of wall-clock against ~10 human turns**, **56%** of the
visible text was mid-task narration and **3%** was a decision put to the human, and the **last
thing the human read was a note about a git fast-forward**. The work had been pushed on the human's
explicit authorization, never on a verdict — a fact stated once, in a subordinate clause, hours
earlier. The human's own words afterwards: *"no tengo idea de qué pasó."*

**The lesson.** Neither failure was the method. A closure organized around gate regexes and a
closure organized around artifact type (`Changes / Bugs / Plans / Research / Learnings / Pending /
Commits`) fail the same way: neither is organized around what the reader needs to know. The fix is
not less detail — Agent B's round-by-round record is genuinely valuable — it is a fixed, plain
block that **crowns** the detail.

## Why these seven questions and not others

The first draft had four. An external adversary and the operator between them added two, and both
additions come straight from failures above; v0.41.0 added a seventh, at the top, from a third
failure the operator reported (and says other users of the plugin hit too — that is the operator's
report, not theirs):

- **"What were we working on?" (Q0, v0.41.0)** — orientation, the one thing the six below assume
  and never state. The operator runs several agents in parallel for hours, each on its own loop,
  and reads each close cold: *"cuando termina y da el resumen de lo que hizo, es difícil saber qué
  se supone que ese agente estaba haciendo."* Audited 2026-09-09 on that operator's own agent logs
  (23 sessions; 38 close blocks authored by the agent across 17 of them, counted structurally as
  assistant `text` blocks carrying the heading — a raw grep gives 88 lines, counting re-quotes and
  tool inputs): **3 sessions read end to end, 9 closes, 0 name the task.** They open on results — *"corregí todo
  lo que r6 y r10 encontraron"*, *"192 pruebas verdes"* — and the objective sits only in the
  `## Goal-spec` written hours earlier, off screen. The fix is two lines: the ask **in the user's own
  words** (what they remember typing, even after a 300-word "resume from…" prompt) and **what it
  became** (the spec's objective), so a reframe is visible in the same breath; when the close is one
  part of a longer session, the session's opening ask is named too — after five detours, "which was
  the original thing" is the whole question. The words are **copied from the `## Goal-spec`'s new
  `Asked (your words):` line, not recalled**: an agent at hour six reconstructing the request from
  memory is exactly the reader who no longer has it, and a line that exists in the spec is one the
  adversary can check against the transcript. Numbered Q0 on purpose — Q5 is referenced by a hook
  and a test, and renumbering buys nothing.

  **v0.41.1 — the first live close under the rule failed it, and the rule was the cause.** Same
  session that shipped v0.41.0, second cycle: the operator said *"hagamos el push"*, the agent
  re-entered the loop for that terminal action, wrote a fresh `## Goal-spec` whose `Asked` line was
  *"hagamos el push"*, and the close copied it — as instructed. Read cold, the operator's words:
  *"pero si lo revisas y yo lo leo sin ningún contexto entre 10 agenes que tenga corriendo, no tengo idea nuevamente de manera general e inicial en qué estabamos trabajando"* (a verbatim excerpt of that turn — it opens "aquí por ejemplo justamente me pones el What were we working on? nuevo," — typos included). Two defects, both in the
  v0.41.0 wording: (1) the session's opening ask was a **conditional** ("if the session opened with a
  broader ask, name both"), and "copy, don't recall" from a later cycle's spec loses it by
  construction; (2) nothing asked for the **project or system** — "publish 0.41.0" among ten agents
  on ten repos names nothing. So Q0 is now a fixed order with no conditions: the project or system in
  plain words, then the ask that opened the session, then this part if different and what it became;
  and the scaffold's `Asked` line keeps the session's opening ask through every later cycle, so
  copying cannot drop it. What the line should have read: *"El plugin goalspec (tu método de
  goal-spec para Claude Code). Al inicio pediste que el resumen final de un agente diga en qué estaba
  trabajando; esta parte fue publicar esa versión a GitHub."*

- **"What changed that is hard to undo?"** — principle 5 (no-harm) made legible. Agent B pushed to
  three repositories and deleted eight tools; a reader could not separate that from "I only read
  things" without parsing a commit list. Users of this plugin span every level of technical skill,
  and this is the question that does not require any.
- **"Do you need to decide anything?"** — principle 4 (autonomy) made legible. The rule is that a
  human decision is **asked**, not narrated; the common way it dies is burial in prose. Agent B
  decided unilaterally to stop the loop after six rounds — defensible, but never put to the human.
  The heading is a trap if answered `Yes, there are decisions pending`: that is the dead handoff
  the principle names. Each decision must be written **as a question the reader can answer**.
  **v0.39.0 found that this was not enough.** Two agents (2026-08-13) did write each decision as a
  well-formed question — in prose — and both handoffs still died, because prose is not answerable:
  the reader has to compose a reply, and the turn already looked finished. Q5 now names the
  decisions in a line and the **`AskUserQuestion` below the block** is where they are actually
  asked. The heading survives as the record of *what* was asked; the modal is the asking.

  **v0.40.0 — Q6 is what tells you the modal is owed.** The v0.39.0 rule fired where the agent
  classified its own turn as an ending, and missed where it did not. Measured across every session
  log on one machine, in both languages this block gets written in: **11 stops ran with the rule
  loaded and 2 raised no modal**, and both of those sat in sessions that raised it correctly at their
  *other* endings — inconsistent classification, not ignorance of the rule. One followed a
  `[GOAL-CLOSE-WAIVED …]`, more work, and a second ending; the other answered Q6 *"the cause yes, the
  fix isn't applied, and nobody independent reviewed this"* with two live decisions named in Q5. So
  the trigger stops asking for a classification that is exactly what went wrong: **anything but a
  clean `Yes` in Q6 means you are in an ending**, and Q6 is written before the modal decision by
  construction. The main `SKILL.md`'s
  "Ending a run that did not finish" is the home of that test; this note records why it exists.

## v0.53.0 — one fixed shape: two tables between bold lines

The seven questions did not change; their **shape** did. The operator's report: in the terminal the
close looks like every other paragraph of the session, so when it scrolls up it has to be hunted
for. Measured 2026-10-09 on that operator's own agent logs (215 transcripts on disk that day — older ones are deleted automatically, so a later re-run sees
fewer; assistant `text`
blocks only, thinking excluded): **136 messages in 75 sessions carry the marker, and 5 of them hold
any markdown table**; those messages run 1–114 lines (median 32.5). The headings were there — English
in 29 of the 120 before 2026-10-01, Spanish in 51, neither in 40; Spanish in all 16 since — but as
bold or all-caps lines of plain text, often inside a code fence, so they look like everything else.
Another developer on the same team gets a different result by asking his agent for "a summary of
the plan and a table of what we've done and what's left": a bold lead line, then boxed tables with
✅/⏳ states and **Who / When** columns on the pending work (screenshots he shared; his transcripts
were not read). Claude Code draws a markdown table as a boxed grid — the one element that does not
look like the prose around it.

So the block is now: `Where we are` (Q0), a `What's done` table (✅ done = Q1, ❌ not done with its
reason = Q2), a `What's left` table with Who and When (Q4), and three bold lines — `Hard to undo`
(Q3), `You decide` (Q5), `Closed?` (Q6). Q2 never goes implicit: with nothing skipped, the done table still ends in a `Skipped | ❌ Nothing` row,
since a table, unlike a heading, can lose a question silently. Q3 keeps a line of its own on purpose: folded into a table
row it is the easiest answer to drop, and it is the no-harm one. Labels follow the user's language
(the shape, not the language, is what is fixed). The question
numbers are kept because the rest of `SKILL.md` refers to Q5 and Q6 by number.

What this does **not** fix: in the same logs the close is usually **not the last thing in its
turn** — checkpoint narration and a separate self-review often follow it. That is a position
problem, deliberately left out of this release (the operator is solving it with a terminal banner
that reopens the close on click). A better-looking close that is still buried is still buried.

## What this block is not

- **Not a second constitution audit.** Grounding and falsification are carried by the `## Goal-spec`,
  the adversary verdict and the `[COMPLETION-REVIEW: ...]`. Do not re-encode them here; a summary
  that tries to prove things stops being a summary.
- **Not a replacement for the marker.** The gates read `[COMPLETION-REVIEW: ...]` (or, on a
  residual-break close, `[GOAL-CLOSE-WAIVED ...]`); nothing about this block changes that. The
  ordering rule — block after marker, nothing after the block **except the `AskUserQuestion` the
  ending owes** (v0.39.0) — describes **the conversation turn**, the only place the marker exists.
  That single exception is deliberate and narrow: a modal under the block is the signal that the run
  did not finish, which the block alone could never carry, since a summary reads as a summary
  whatever Q6 says. Nothing else may go there. A written artifact is a different document: it
  carries no marker and no modal, so nothing there for the block to follow, and it leads instead.
- **Not a replacement for the detail.** Everything technical stays above, in full.
- **Not optional on small runs.** A block that appears only on "big" closes is a block nobody
  learns to trust. A five-minute read-only lookup gets the whole shape, most answered `Nothing`.

## Known limits (do not read this rule as more than it is)

- **Unverified in a live session at the time of writing.** It was validated statically (manifests,
  frontmatter) and reviewed across four adversarial rounds, not exercised end-to-end by a real
  closing agent. Round 2 caught it contradicting an existing rule of this same skill, and round 4
  caught a sibling change contradicting its own consuming gate — both were shipped-shaped mistakes
  a static check cannot see, which is the reason to keep the block's claims small.
- **Nothing enforces it.** No hook checks for the block. It is prose discipline, like most of this
  skill — a gate that greps for the headings or the tables would be gameable in exactly the way the audited
  markers already were, which is the failure this rule exists to undo.
- **Compaction survival since 0.69.0.** The close moved to `steps/close.md`, and what must survive is
  the short page that sends the agent there. `SKILL.md` is under 13,000 bytes: it fits the window of
  about 5,000 tokens at any ratio above 2.6 bytes per token (not measured with a tokenizer). That the
  agent opens the step file after a compaction has not been observed yet. The figures below describe
  the file as it was until 0.68.8.
- **Compaction survival until 0.68.8: measured, and the margin was the thing to watch.** Auto-compaction
  retains roughly the first 5,000 tokens of the skill, and this rule must survive it because closes
  happen late in long sessions. The section sits early in `SKILL.md` — before the loop, the clarify
  step and every reference — which is why it was placed there. Until v0.39.0 that was an intention
  and not a fact; it has since been measured with `tiktoken`'s `cl100k_base` (a real BPE, though
  still a **proxy** — it is not Claude's own tokenizer, so treat these as indicative, not exact):

  | Boundary | Cumulative tokens |
  | --- | --- |
  | start of `## The plain-language close` (line 49) | 3282 |
  | end of that section (= start of `## Ending a run that did not finish`) | 4498 |
  | end of that next section's prose, i.e. up to but **not** including its `[GOAL-CLOSE-WAIVED]` paragraph | 5492 |
  | end of the whole section, waiver paragraph included | 5856 |

  **Re-measured at v0.53.0 (2026-10-09)**: the rows above are current. The figures this table
  carried until then (2787 / 4029 / 5023 / 5357, v0.41.1) had gone stale — against the file as it
  stood just before v0.53.0 (3282 / 4524 / 5518 / 5882) — by 495–525 tokens through
  text added *above* the section, unmeasured — the region now ends **856** over the window. v0.53.0
  itself is net −26 (5882 before, 5856 after): the table template was paid for by compressing the
  section's own bullets. The history paragraph below keeps its v0.41.1 numbers as history.

  Method: the file's text from line 1 up to each boundary, encoded **as one string**. A per-line
  sum overcounts by roughly 28 tokens here and was the instrument behind an earlier draft of this
  table (caught by an adversary round); the row values above are the single-string figures.

  Read the third and fourth rows carefully — the `[GOAL-CLOSE-WAIVED]` paragraph sits **inside**
  `## Ending a run that did not finish`, so 5023 is an internal boundary and **5357** is where that
  section actually ends. **This table is the single authority for the current boundaries, and no other
  file restates them** — deliberately: a measured number with two homes is the stale-figure defect
  this same release names, and it bit the CHANGELOG twice before the rule took. Superseded
  measurements appear below *as history of how this section was sized*, never as current state; that
  is the same standing the run-state checkpoint's Rounds section has. An adversary round caught the first version of this table calling 4347 the
  section end; the numbers were right and the label was wrong, which in a table meant to be quoted
  later is the same defect as a wrong number. The last row is the one that matters, and it says
  something this table did not say before v0.41.0: **the region is over the 5000-token window, by
  357** (5357 − 5000). v0.40.0 grew the ending section without re-measuring — this table still read
  4845 with "155 of headroom" while the file measured 5367 — which is the stale-figure defect one
  paragraph up, committed by the table that names it. v0.41.0 added Q0 and the `Asked` line (about
  250 tokens of new text) and paid for them by compressing prose in both sections, ending 9 tokens
  **below** the v0.40.0 figure, not below 5000: the window was already blown. v0.41.1 repeated the
  trade (Q0's fixed order and the `Asked` carry-over, paid by compressing prose again: 5357, net
  −1 against v0.41.0). Getting back under it needs another 357 tokens out of this region — whether more compression alone can pay that, or a
  rule has to move, has not been tried and is a separate decision (recorded as a pending item in
  the operator's own memory, which does not ship with the plugin). Treat "does the close survive compaction" as **unmeasured since v0.40.0** until that is
  settled. The tokenizer caveat stands: `cl100k_base` is a proxy, not Claude's, so no claim here
  says these rules *will* survive compaction, only that this is the best evidence obtainable. **Measure before adding anything above or inside this
  region** — and note the v0.39.0 lesson about *how* to check for a tokenizer: `import tiktoken`
  failing in the first `python3` on PATH proves nothing, because a host commonly has several
  (`type -a python3`; it was installed in the second one). If the region no longer fits, compress
  the prose rather than move a rule out of the window — v0.39.0's new section was written at 1167
  tokens, measured at 22 tokens of margin, and compressed to 536 with no rule dropped.

- **Proportionality is a judgment, not a measurement.** Two tables and four lines on a trivial run is
  a real cost. The bet is that a fixed shape the reader never has to hunt through beats a shape
  that adapts; if usage shows otherwise, shrink the set — do not make it conditional.
