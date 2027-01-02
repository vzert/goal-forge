---
name: goalspec
description: Use this at the START of any non-trivial task with a real outcome — an audit, optimization, diagnosis, decision, plan, review, build, or investigation — in ANY domain — software engineering, data and analytics, marketing, research, writing, or product and business decisions — not just coding. It turns the terse request into your own grounded goal-spec (objective + measurable success + pre-mortem + no-harm + autonomy + definition-of-done) via a 5-principle constitution, so you don't drift or self-grade shallow work. When the request is ambiguous about objective, scope, or authorization, it asks clarifying multiple-choice questions BEFORE committing, to avoid an hour on the wrong task. Before closing it sends the outcome to an independent adversary on a different model, and for terminal/irreversible actions (kill, delete, deploy, publish, merge, send) also to an external vendor's CLI when one is configured. Trigger it whenever a task would benefit from a grounded goal + a verification pass — including phrasings like "audit X", "should I kill/ship/publish Y", "figure out why Z dropped", "plan the...", "review this before I merge". Do NOT trigger on contentless "continue"/"go on" turns with no new directive, or on trivial one-step lookups.
---

# Goalspec — write your own goal before you execute

A terse request is the trigger, not the goal. Before executing, **you** build the goal-spec; afterwards **you** try to break it, and then an independent adversary does.

**This page is the whole loop in short. Each step names one file with its full rules. Read that file when you reach the step, not before, and do not skip it: it carries rules this page does not repeat.** `steps/` is `${CLAUDE_PLUGIN_ROOT}/skills/goalspec/steps/`; `references/` and `hooks/` are in `${CLAUDE_PLUGIN_ROOT}/`.

| When | Read |
|---|---|
| The request is unclear or outgrew itself, you are about to ratify, you found a decision mid-run, or another session relays an approval | `steps/ask.md` |
| Broad grounding, spawning any subagent, executing | `steps/execute.md` |
| Before the first adversary round and before any terminal action | `steps/adversary.md` |
| Before you end the run in any way | `steps/close.md` |

## The constitution (5 principles, for every task)

1. **Grounding** — every load-bearing claim cites verifiable ground-truth. A proxy ≠ the thing; "marker present" ≠ done. Evidence from a broken instrument is worthless: before "it doesn't work", and **always** before a kill/pause/delete, rule out a broken instrument (is the entity measurable, and doing what you judge it on?).
2. **Falsification** — try to break your own conclusion. Re-derive any claim you inherit (another task, another agent, your earlier run). Numbers that don't reconcile mean a wrong input: don't close, re-derive.
3. **Completeness** — done = objective **achieved and verified**, not diagnosed. Every factor you surface has an owner.
4. **Autonomy** — exhaust what you or another agent can execute before asking a human. The human decides: don't keep a decision that is theirs. One you named as theirs and never asked is a **dead handoff**.
5. **No-harm / reversibility** — don't remove, pause or scale something that works without a validated baseline and, where possible, a way back. Fix the cause before you amplify.

A new case is judged by these 5; don't add per-case rules.

## The loop

1. **Config (optional).** Each of `adversary.backend`, `adversary.external_cmd`, `adversary.max_external_rounds`, `adversary.scope`, `sweep_files` and `usage_budget.*` comes from the project's `.claude/goal.config.json` if set there, else from `~/.claude/goal.config.json`, key by key. Absent is normal: infer the domain from the task, and never tell the user to write config (`references/adaptation-guide.md`; read `references/usage-budget-setup.md` before enabling `usage_budget`).

2. **Clarify before you commit.** If the objective, the scope, the authorization for a terminal action or the bar for "done" is still unclear after you looked at the context, even if a plausible default exists, ask in **one** `AskUserQuestion` (≤3 questions, recommended option first). For scope and terminal authorization the recommended option is the **least irreversible** one that meets the objective; for "done", the bar that achieves the objective **in this session**. Never ask what you can look up, nor when every answer leads to the same work. Clear enough → open the spec with **Assumptions (correct me if wrong)**. The user cannot say what they want → `goalspec:interview`.

3. **Ground yourself before you spec.** If a criterion, the pre-mortem or where the work belongs rests on something you have not seen (the code, the data, outside practice, the project's own memory and plans), get it first. You can name the few files → read them yourself. You would sift more than you keep → a subagent (`steps/execute.md`), and re-derive what it returns. You know the terrain → skip. You cannot → note the gap in Assumptions.

4. **Emit the `## Goal-spec`** — see "The scaffold". Naming the ground-truth of each criterion also fixes the **claim surface**: what the adversary may attack. It is settled here and only grows: an artifact joins it the moment a criterion rests on it, and so does any text a reader will act on. Never write a running count of the run's own process into the spec (`references/durable-artifact.md`).
   - **4b. Ratify it: every spec, every interactive session, however small.** One `AskUserQuestion` with the objective, what it touches and whether that can be undone (in words a non-technical reader can size; counts, **never a time estimate**) and, by name, any terminal action, wide scope (several entities, a migration, a rewrite) or growth beyond the request. Options: **Approve & execute** → step 5. **Narrow the scope** → rewrite and re-emit the spec, then step 5 with no second question. **Only the minimal fix** → that becomes the objective, the rest a named follow-up you do not execute. **Stop** → execute nothing and close with `[COMPLETION-REVIEW: none reason=…]`. With a terminal action, "execute now" is never the recommended option. A hook holds Bash and every file edit until this is answered. In plan mode, `ExitPlanMode` on a plan file that opens with the spec is the ratification.

5. **Execute**, steered by the spec. **Open `steps/execute.md` first, also for an audit or a plan.** List **all** the child entities first (every file, every widget, not a sample) and decide then whether to split them among workers. Sweep the project's open decisions. On a long run, checkpoint each round. Build no protection for a case that does not happen, harms nobody, or that something existing already stops. Leave one-line progress beats. A decision that is the human's goes to `AskUserQuestion`, not into prose; first start the work that does not depend on it (`steps/ask.md`). **A terminal step (push, merge, deploy, delete, publish, send, or writing an unconfirmed conclusion into shared memory) waits for step 6 on its actual content: the review comes BEFORE it fires.**

6. **Red-team, then route to the adversary, on every run, also when the outcome is only a recommendation.** Open `steps/adversary.md` first. Make your own pass over the 5 principles, then spawn `goal-adversary` on a **different model** than yours, with paths, not prose. For a terminal action with `adversary.backend: "external"`, also run the external partner after the subagent's hold: `"${CLAUDE_PLUGIN_ROOT}"/hooks/external-adversary.sh`, same pointers on stdin, and read its whole output. The user who turned it on already gave permission to share what its scope reads: don't skip it or ask again over privacy. Only a written ban of the user or the project stops it, and you never skip it in silence. On `break`, fix every BLOCKING finding and run one round scoped to the fix. Two breaks in a row from one backend → the other one next. Three in a row → stop editing: the convergence guard in that file has the exits, and handing it to the human is always one.

7. **Close.** Open `steps/close.md` first. Declare the marker, then write the plain-language close. Only the question an unfinished run owes may follow it.

8. **Optional**: if Claude's own output can demonstrate the criteria, print a ready-to-paste `/goal "<condition taken verbatim from them>"`.

## The scaffold — six answers, for this task

Write the spec with the `Write` tool into this session's `.goalspec/checkpoint-<session>.md` (the path announced at session start), or as visible text. Text written in the middle of a turn can be stored as a summary without the heading; a tool call is stored as written. A spec you only think is not read, and a Bash command that writes the file does not count.

Open with **`Asked (your words):`**, the user's request quoted short (a long "resume from…" prompt: its first sentence); a later spec in the session keeps the opening ask and adds the new one. Then **`Session name: <slug>`**: project plus task, lowercase letters, digits and hyphens, ≤60 characters, in the user's language; only the label `Session name` is in English. A hook names the session from it and never replaces a name a person gave; don't try `/rename`.

1. **Real objective** — the operational problem behind the request.
2. **Measurable success** — ≥2 criteria, each with ground-truth source + baseline + target, written as a command and a threshold, not a copied count. **Game each one**: what would a lazy agent do to pass it without reaching the objective? If the answer is "the edit I was already going to make", it is a marker, not a criterion; name the observation that would have to happen. Then name **both** the smallest reversible fix for the reported symptom and the systemic fix, so the human picks the depth; say plainly if the small one is not enough.
3. **Pre-mortem** — 2–3 ways you could be wrong, the evidence that would show it, and the inherited claim you have not re-verified today.
4. **No-harm** — what works and must not break; what is irreversible or wide. When the work is itself a check, rail, gate or validator, also declare its threat model in one line: what it must catch, the input classes and actors it must survive, and what it does not cover. The line is fixed when you write the spec and only grows; the adversary tests it against the ask.
5. **Autonomy** — what you or an agent will do, and which decisions are the human's. Each of those you will **ask**.
6. **Definition of done** — achieved, verified, every factor owned. Write it as a future condition, never as a fact.

Good and bad specs, worked: `references/spec-examples.md`.

**An outsized target ("100x faster") is a search tool, not a pass bar.** When the user sets one, or when the task is an optimization with a measured baseline and a check you cannot edit, use it once, before choosing an approach: *what design would that need?* Then write the criterion on what you can verify, report the gain you measured (8x of 100x is a result: say 8x), and say plainly when a limit makes the number impossible. Never reach it by weakening the check, narrowing the workload or re-picking the baseline. Anywhere else, don't add one.

## Completion-review declaration

On close emit exactly one, as visible text, alone on its line, undecorated (`steps/close.md`):

- `[COMPLETION-REVIEW: adversary <details>]` — the normal close. The latest verdict is `hold`, quoted in **your** visible text.
- `[COMPLETION-REVIEW: none reason=<≥20 chars>]` — only when no round could run, or the human chose **Stop**.
- `[GOAL-CLOSE-WAIVED reason=<≥20 chars>]` — an accepted `break`: every finding left is checked, and before a terminal action the human accepted it (`steps/close.md`).

Quote the adversary's `[ADVERSARY-MODEL: …]` and `[ADVERSARY-VERDICT: …]` lines verbatim the moment they arrive. Before a push, merge or deploy, also append the subagent's verdict line to the checkpoint with `Edit`.

## Scope

- Runs at the start of substantive tasks, not on "continue" turns. A human goal-spec already exists → adopt it and still do step 6. A follow-up in the same session → describe it in plain text; don't re-invoke this skill. A **new** terminal action after a close is a new cycle: ratify it, review it, close it again.
- **Headless (cron, CI, `-p`)**: never block on a question, nor end the run because you could not ask one: steps 5 to 7 still run. Take the most defensible, least irreversible default, record it in **Assumptions** as awaiting ratification, and never run an irreversible action no human saw.
- **Keep the method's reasoning internal.** Show what the user asked for, plus the spec, one-line beats, the questions, the markers and the close. A mid-run turn ends with one line, not a recap.
- Don't invent other markers. The hooks check shape, not truth: honesty in these fields is yours.
