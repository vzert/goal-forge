# Step 7 — ending the run

A run ends in one of three ways: a completion-review, a waiver, or a stop with no marker. **A turn that yields to the human with the spec undischarged is an ending**, whatever you call it. One exception: something will resume it on its own (a background job, a verification in flight). That is a wait: say in one line what you wait for, with no close block and no question. If resuming needs the human to do anything, even paste or reply, it is an ending.

## Before you declare

- No decision you called the human's is still unasked.
- Deferring work you could do now needs a **named blocker**: a permission that is theirs, a hard limit (context, usage), or an outside dependency that does not answer. Otherwise do it in this session.

## Completion-review

Exactly one, alone on its line, undecorated, after the verdict it rests on is quoted in your visible text:

- `[COMPLETION-REVIEW: adversary <details>]` — the latest verdict is `hold`. In the details:
  - `model=different (<its reported id>)` only with a real id different from yours, taken from its `[ADVERSARY-MODEL: …]` line, never from your spawn parameter. `UNKNOWN` → `model=same`; if you believe the difference is real anyway, say so in prose beside the marker, never in the field. If the CLI's own banner named the model, the hook prints that line with the id: use it.
  - `backends=both`, `backends=subagent-only` or (only when no subagent could run) `backends=external-only`: what really ran. `both` means both verified the same tree and neither is still running. The external partner was owed and did not run → say so and why. No hook checks this field.
- `[COMPLETION-REVIEW: none reason=<≥20 chars>]` — the exception, not a low-stakes shortcut: no round could run (say which: no spawn, refused, no backend), or nothing was executed because the human stopped at ratification. "Low stakes" is not a reason, and neither is waiting for an approval: an audit, a plan or a recommendation is an outcome, and it goes to the adversary. Rejected over an unresolved `break`.

The adversary's grammar, for recognizing it:

```
[ADVERSARY-VERDICT: <break or hold> ungrounded=<n> unfalsified=<n> incomplete=<n> autonomy-violations=<n> unsafe=<n>]
```

**Waiver** — `[GOAL-CLOSE-WAIVED reason=<≥20 chars>]`. Only over a residual `break` you judged, on evidence, not actionable; say what and why. Not for a break you could act on (stop and hand it back) nor for "no adversary could run" (`none`). It skips the gate's checks, and it lets exactly one terminal command through, in the same turn. To be seen before that command, write it to the checkpoint with `Edit`, worded differently from any earlier one; the closing waiver is visible text.

## The plain-language close — the last thing you write, every time

After the marker, for the human; only the question below may follow it. On a stop with no marker it stands alone. In the user's language, labels too. Copy the shape line for line, blank lines included:

```
**Where we are:** <Q0, 1–3 lines>

**What's done**

| Step | Status |
|---|---|
| <finished> | ✅ <result> |                      ← Q1
| <skipped> | ❌ <the reason> |                   ← Q2

**What's left**

| # | What | Who | When |
|---|---|---|---|
| 1 | ⏳ <action> | <owner> | <date or trigger> |  ← Q4

**Hard to undo:** <pushed, deleted, sent — or "nothing, I only read">   ← Q3

**You decide:** <each decision AS A QUESTION>                           ← Q5

**Closed?** <Yes | No + the one reason>                                 ← Q6
```

Spanish labels: Dónde quedamos · Qué está hecho (Paso, Estado) · Qué falta (#, Qué, Quién, Cuándo) · Difícil de deshacer · Decides tú · ¿Cerrado?

- ≤6 rows per table, one line per cell. Nothing to report is written: `| — | Nothing |`. With nothing skipped, the first table still ends in `| Skipped | ❌ Nothing |`.
- **Q0**, in this order: the project in plain words; the request that **opened the session**, copied from the spec's `Asked` line, not recalled; this part, if different; what it became.
- **Words a 12-year-old reads without stopping**: no `break`, `hold` or waiver, no marker names, paths, line numbers, commit hashes, tool or hook names, or counts of the method's rounds. Plain is not vague: name who did what ("an independent reviewer tried to break it twice: the first time it found a real fault, which I fixed").
- **`Closed?` agrees with the marker.** No adversary held → `No`. If the work fought back, say so.
- It crowns the technical detail above it; it does not replace it.
- **Position**: in a conversation it is last, and only the question below may follow it. In a written file (log, report) it goes at the top, with no marker and no question.

## The question an ending owes

**If `Closed?` is anything but a clean `Yes`, the ending owes one `AskUserQuestion`, below the block.**

- Decisions pending → ask them all in it (≤4 questions, recommendation first, least irreversible for scope or terminal forks).
- None pending but the spec did not close → ask about continuing: try another path / leave it here / you take it from here.
- A clean close with nothing pending → no question: the question is what marks a run as unfinished.
- `No` only because your own later edits went unreviewed → that is a round you owe, not an ending.
- Headless → no question; take the least irreversible default (for continuity, leave it here) and record it in Assumptions.

## The checkpoint file

- **Clean close** → delete the checkpoint this session wrote or adopted, and only that one (another may be a live session's state), once every verdict it fed is quoted and no backend is running. Leave it if the project commits `.goalspec/` on purpose.
- **Work left undone** (stop, waiver with open work, cutoff) → keep it: it is the state whoever resumes will read. Print no resume prompt.

## A completion-review closes the spec, not the session

A new terminal action later in the session (a second release, a follow-up mutation) is not covered by the earlier close. Give it its own objective and scope, reuse only what has not changed, and go straight to 4b (ratify), then step 6, then a **fresh** completion-review. The Stop gate flags a terminal command that ran after the last one. Why: `references/mid-session-retrigger.md`. The reasons behind the close: `references/plain-close.md`.
