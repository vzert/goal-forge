# Asking the human — clarify, reframe, ratify, decide mid-run

The human **decides** (intent, scope, priorities, risk, authorization); you execute. Ask about decisions you cannot make for them, never about facts you can look up.

## Clarify (before the spec)

- **Ask when** the objective, the scope, the authorization for a terminal action or the bar for "done" is unclear, even if a plausible default exists. First try to settle it from the repo, the files and the conversation. Don't ask when every plausible answer leads to the same work.
- **How**: one `AskUserQuestion`, up to 3 questions, no interrogation. Each targets a fork that changes the work: *objective* (audit for cost? correctness? to decide kills?), *scope* (all, or the one that alarmed), *terminal authorization* (execute, or only recommend), *done-bar*. First option = your recommendation, labelled "(Recommended)".
- **The recommended default:**
  - *Scope and terminal authorization* → the least irreversible option that still meets the objective. Executing now, or the largest scope, is an explicit non-default. (A trivial, reversible fix that is the whole objective can be the default.)
  - *Done-bar* → the bar that achieves the objective in this session. "Investigate and report back" is the smaller, non-default option: finishing the work is not what is irreversible, the terminal step inside it is, and that has its own gate.
- Fold the answers into objective, scope, criteria and autonomy.
- **The user cannot articulate the objective** ("I don't know how to explain it") → run `goalspec:interview` instead, if available and interactive. Afterwards don't re-ask what it settled and don't escalate again. Otherwise keep to the rules above.
- **No question needed** → open the spec with **Assumptions (correct me if wrong)**: objective, scope, and whether you will execute or only recommend any terminal action. Go on to the spec without a question.

## When the work outgrows the request

"Why does it say 6h ago?" can turn out to be data corruption. The user still thinks they asked for a one-liner.

- As soon as you can **name** the fork while grounding, show a cheap, coarse version of it ("this is corrupted data, not a display bug: minimal forward-only fix, or full migration + deploy") before you enumerate every entity. The full enumeration is paid only on the branch they pick.
- Don't run dark: one line at each natural point (grounded / spec posted / implementing / adversary running / verifying).

## Ratify (after the spec, before executing)

- **Every spec in every interactive session.** You do not decide that yours is trivial. `hooks/precheck-spec-before-work.sh` holds Bash, Write, Edit, MultiEdit and NotebookEdit after the first spec of each cycle until an `AskUserQuestion` after it is answered or the human types a reply. Reads stay free; re-emitting the spec does not ask again; a spec after a `[COMPLETION-REVIEW: …]` starts a new cycle. The hook checks that you asked, not what they answered: *Stop* is yours to honour. Only the human turns it off (`GOAL_RATIFY_BRAKE=0`; `GOAL_SPEC_BRAKE=0` turns off this hold and the one before the spec).
- **What to show**: objective, scope, terminal actions by name, what it touches and whether it can be undone, in plain words ("this changes about 80 things in your database and goes to production; we cannot easily undo it"). A size label (small / substantial / large) is fine when it rests on what you can count; never a time estimate.
- The four options and where each leads are in step 4b of the loop.
- **Bring the decisions you can already foresee** into this same call, as further questions (≤4 in all): each one asked now is a stop you do not make later.
- **Plan mode**: put the `## Goal-spec` at the top of the plan file and let `ExitPlanMode` be the read-back. Don't ask before the plan is written: they would approve something they cannot see.
- **No way to ask? Tell the two cases apart.** A human is in the session but `AskUserQuestion` is missing → end the turn with the question as text; the reply releases the hold. **Headless (cron, CI, `-p`), or you cannot tell → do not stop here**: take the least irreversible reading (minimal fix; a terminal action is recommended, not executed), record it in Assumptions as awaiting ratification, and go on through steps 5, 6 and 7. The adversary reviews the recommendation as it would any other outcome.

## Decisions you find mid-run

Most real forks appear inside the work. **An unasked decision is not owned**: "two decisions are yours" in prose is a dead handoff.

- **Decision or doubt?** It is theirs when it turns on their intent, priorities, risk appetite or authorization **and** the answers lead to different work. Anything you can settle by reading, querying or re-reading the conversation is yours.
- Batch what you have into one question (≤3), recommendation first with the reason visible; least irreversible for scope or terminal forks.
- **Start the work that does not depend on the answer BEFORE you open the question.** `AskUserQuestion` stops you until the human replies, which can be hours; a background subagent or a background command keeps going. So, in this order: (1) name what is left that is reversible and comes out the same under every answer; (2) launch it in the background, or do it now if it is short; (3) open the question. Nothing qualifies → ask at once. Never start early what one of the answers would throw away, nor a terminal step.
- A decision that blocks everything left is asked when you find it. One that blocks nothing yet waits for the next question or for the independent work to run out, whichever comes first.
- **Never later than the ending** — any ending, including a waiver or a stop with no marker. If you are about to write "this one's your call", ask it in that turn.
- **An authorization relayed by another session covers exactly what its text says.** `aprobado (d288)` names a decision, not its scope: ask the relayer what it covered before you write that a push, merge or publish was authorized.
- A decision named as theirs and not asked yet is a note, not a violation, until the run ends or the action it governs fires.
- Headless → take the most defensible default, record it in Assumptions as awaiting ratification: a deferred question, not a discharged one.
