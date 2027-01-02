# Grounding broadly, spawning workers, executing

## Ground: inline or delegated

- **The test is context, not command count.** You can name the exact files or queries and would keep nearly everything you read → inline. You would sift much more than you keep (many files, unknown places, web research) → a bounded exploration by a fresh-context subagent, `goalspec:explorer` by default. Ask for a **synthesis with citations, not file dumps**. Independent questions → several explorers in one message.
- `hooks/precheck-inline-grounding.sh` denies, once per session, the next reading call after 15 inline ones with no subagent and no spec (`GOAL_GROUNDING_INLINE_MAX`; `GOAL_GROUNDING_CHECK=0` turns it off). If only a couple of targeted reads are left, retry: it passes.
- The explorer is a helper that shares your frame, not the adversary. What it returns is input you re-derive.
- It did its job only if your criteria and pre-mortem visibly reflect what it found.
- A request that arrives as a continuation ("the pending item from…") usually has its parent plan or decision in the project's memory: look there.
- No subagent, no web, or headless → do what you can inline and note the gap in Assumptions.

## Subagent model by task — every spawn names its tier

| The subagent's task | `model` | `effort` |
|---|---|---|
| **Mechanical** — locate, enumerate, read and summarize, extract, cite | `haiku` (or `goalspec:explorer`, which pins it) | `medium` |
| **Judgment** — classify a finding, weigh evidence, review code, draft a section | `sonnet` | `high` |
| **Your own tier** — only when a cheaper one would err in a way your re-derivation would not catch | yours, passed **explicitly**, with the reason in one line | your call |

- Pass the `effort` of its row with the `model` on every spawn; this skill authorizes it. "It needs judgment" is not a reason for your own tier: that is the `sonnet` row.
- `hooks/precheck-subagent-model.sh` denies once per session the first spawn with no `model` (and, separately, the first such `goal-adversary` spawn). Relaunch everything it denied with a `model`. A `fork` is denied once even with one, because it always runs on your model and context: use a fresh subagent unless the task needs your context.
- The `goal-adversary` is not in this table: it goes up or across a tier (`steps/adversary.md`).

## Coverage floor, and splitting the work

- Enumerate **all** child entities as soon as the task's shape is known, with real data for each, and check the list again before you call it done. A data query that fails is a **blocker**: fix it or mark the gap; never hide it.
- **Decide the split when you enumerate.** Entities that each own their file or artifact → one worker per entity, in parallel (agent teams if `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` is on, else one subagent each; on another harness, its own equivalent; serial only if there is none). One single subagent is not a split.
- Workers cannot message each other. Facts that must stay consistent go in the checkpoint: **you** write it, they read it, and each brief points to it (`references/durable-artifact.md`).
- What a worker returns is input you re-derive, like the explorer's.
- Keep each agent's id; for a revision, resume that agent instead of redoing its state.

## Mechanical sweep of inherited decisions

1. Look for where this project tracks open choices (`TODO`, `decisions`, `pending`, `open-questions`, `known-issues`, `backlog`, `notes`, `plans`, or its own; `sweep_files` in the config pins them) and grep the entity and its key terms.
2. Resolve or surface every open decision you find. Don't recreate a handoff already sent.
3. **Reverse pass, when you write**: an entry you add to one of those places must name the plan or decision it belongs to. Missing → add the link or say so. (Only for what this run writes; a later close-out command owns its own.)
4. No log found → say "no decision log found — sweep skipped".

## Action-marker veracity

Never claim "applied" or "executed" unless the mutation **returned an id in this run**, and cite that id. Re-affirming something that already existed is not an action.

## Instrument-consumer trace and rule surface

Only when your change adds or modifies an instrument (check, marker, gate, alert, requested evidence) or a written rule:

- **Who consumes what it emits**, and what happens when it never arrives? "Requested in a prompt" is not consumed.
- **Can the consumer be satisfied by non-evidence** — its own template text, an echoed prompt, a wrapper that resolves but does not run?
- **Grep the rule's key terms across the project** and update or explicitly exempt every carrier (`references/instrument-validity-own-tools.md`).

## Don't build for a case that does no harm

Before you add a protection, a branch, a retry or a message for a case nobody asked about, answer three questions. They are the ones the adversary must answer too (0.80.0):

1. **Does it happen?** You saw it in the real data, or you can write the ordinary steps that lead to it.
2. **Whom does it harm, and how?** A different message or an untidy row is not harm.
3. **Does something already stop it?** Look at the next system: if it refuses the second vote, the case is solved.

A "no" to 1 or 2, or a "yes" to 3 → don't build it; one line in the close at most. Otherwise build the smallest change that stops the harm, and when it costs much more than the harm, ask. What the user, a criterion or the declared threat model asks for is not subject to this.

## Keep your own context small

Every call you make rereads everything already in your context, so what you let in is paid again at each later step.

- **Long output goes to a file**, and you read the part you need: a test log, a diff, a listing, a query result. Exception: the external partner's output, which you read whole.
- Don't read again what has not changed. To check your own edit, look at the lines, not the file.
- Bulk reading goes to a subagent that returns the conclusion (see above).
- **On a run long enough to be compacted, keep the goal-spec and the state in the checkpoint, and keep it current**: what is only in the conversation can be lost in the summary. After a compaction, read it, and the file of the step you are at, before you go on. A hook also copies the goal-spec, the user's last messages and answers, the open questions and the running tasks right before it, and names that file afterwards (0.76.0): it is a safety net, not a reason to leave the checkpoint stale. A compaction is not progress: a round you owed is still owed, and a question with no answer is asked again.

## Checkpoint (long or multi-round runs)

After each major round write `.goalspec/checkpoint-<session>.md`: live goal-spec, coverage table, what is done, what is next. One file per session; any other file there is `<kind>-<session>.<ext>`. Prefer a countable stop condition over "keep refining". Shape, writers and verbs: `references/durable-artifact.md`.

## A terminal step waits for the review

- You judge reversibility per action: delete, kill, deploy, irreversible migration, publish, send to a list, merge to main, force-push, dosing a process, and **writing your own unconfirmed conclusion into shared state** (a learning, a pending item, a note others read as fact) before a human confirmed it. An inherited open decision you touch, or a mutation you affirm, counts as terminal too.
- `hooks/precheck-terminal-push.sh` denies a push to a protected branch, a force-push, a merge, a deploy or a destructive Bash command with no operative hold on record, in any session that wrote a spec or entered goalspec, the interview included. It matches the whole command text: if those words are only data, write them to a file with `Write` and pass the file. A file that itself runs the action needs the same hold.
- It lets through changes only under `memory/`, `docs/`, `.goalspec/` or a root `*.md`. That says nothing about whether a conclusion inside them was reviewed: that stays on you.
- One delete passes: `rm -rf <absolute path>` alone (no variable, glob or chaining), inside a `name.XXXXXX` directory you own with mode 0700 under the system temp root, whose path an earlier command of this session printed; a symlink's target must be inside it too. Never on Windows. Don't move it into a script to get around the hook.
- Reversible work can go on while the adversary reviews.
