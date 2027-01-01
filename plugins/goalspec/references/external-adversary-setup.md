# External adversary setup — "the partner reviews, never the host"

**Contents**: [When to use which](#when-to-use-which) · [Enabling the external backend](#enabling-the-external-backend) · [Turning it on is the permission to share](#turning-it-on-is-the-permission-to-share) · [Contract](#contract) · [Safety rails](#safety-rails)

By default the adversary is a `goal-adversary` **subagent**: fresh context — it hasn't seen your
reasoning, so it can't inherit your conversation's blind spots. Since 0.5.0 the executor also spawns
it on a **different model tier** than its own — for **terminal decisions** until 0.47.0, on **every run**
since (a per-spawn
`model` override — zero install, zero config) and verifies where it actually ran from the
adversary's own `[ADVERSARY-MODEL: …]` self-report, because harnesses fall back silently when an
override can't be honored. That closes most of the correlated-bias gap within one model family.
Community prior art on adversarial-review plugins is still blunt about the remainder: a same-vendor
panel is weaker than a genuinely foreign one. For the strongest independence, route the critique to
a **different vendor's model/CLI** — the "partner reviews, never the host" pattern.

## When to use which

| Backend | Independence | Setup | Use when |
|---|---|---|---|
| `subagent` (default) | Fresh context; different *tier* of the same family on every run (self-attested; you declare the degradation, ungated) | None | Every run — it is the round every goalspec run gets |
| `external` | Different **vendor** *and* context | A second CLI on PATH | **Added** to the subagent, not instead of it, and run **after** its hold: on terminal actions (then `backends=both`), and as the mandated switch after two consecutive subagent breaks |

**Since 0.47.0 `external` adds a backend; it no longer replaces one.** Before, `backend: external`
meant "route the adversary here instead of the subagent", so every round of every run went to the
slow, costly partner (measured 2026-10-06: rounds of 18 and 23 minutes on one read-only report).
Now the subagent on a different model runs on every run, plans and investigations included, and the
external partner joins it where undoing is hard. A host that pins subagents to a weak tier (the
reason some setups chose `external` globally) still gets that subagent round; the external partner
is what brings the capable reader on terminal actions, and after two subagent breaks on any run.

**Since 0.66.0 the partner runs after the subagent's hold, on the content it held.**
`hooks/external-adversary.sh` asks `hooks/lib/subagent_gate.py` before it starts the partner. The
partner runs when the subagent's last round in this session held the current content of the
repository, or after two subagent breaks in a row (the switch SKILL.md step 6 mandates). It also
runs with no session id, outside a git repository, or when the gate fails, and (0.68.3) after a
hold whose record the harness cut before it hashed the content (a hook timeout on a very large or
very dirty tree): it then prints that the record was cut and the held content is unknown, and a cut
break still blocks. Otherwise the hook
prints why and an unprefixed `NOT RUN (goalspec external adversary): ...` line, exits 3, and gives
no verdict; the line ends with the goalspec version the session loaded, and says when a newer one
is installed (0.68.4: a session keeps the version it started with; on that server 25 of 27 refused
rounds came from sessions still on 0.66.1 or 0.67.0). When the subagent held a worktree of the
repository the hook runs from, or a repository nested in it, and not that repository, the partner
reviews the held tree and the hook says so (0.68.4: 14 refusals there named such a tree); the
round cap still reads the config of the project the hook was run from, and counts its rounds there. A clone or
another repository is reviewed when the subagent's prompt named an absolute path in it and the hook is run
from it (0.77.2; up to 3 per round, the path with no spaces, never one that holds Claude Code's config
directory or is inside it; an agent that starts again, resumed with a message or by its own background work, keeps the ones its prompt named,
and since 0.79.1 the worktrees too, but when its prompt named only the main checkout, the session was in that checkout
when it spawned the agent, and it has moved to a worktree of it since, that worktree is the one held). Its
own content decides, and it counts only where the hook would otherwise answer that the hold is of another
repository: a held worktree or nested repository goes first. Several adversaries
spawned in one message are each held to the trees of their own prompt (0.77.3), and the round that finishes last
decides: a break after another's hold blocks both. When the transcript does not show the prompt (a teammate's is
wrapped) and they were waiting on different trees, the hold counts for none of them. The session itself
must be in a git repository. "Content" is everything git would add, ignored files left out. Three changes do not
count: a commit of the held content, this session's `.goalspec/` files, and (0.67.0) a change that
no tool call of this session or its subagents made after the hold. Every other change counts,
`memory/` included, because a tracked memory directory is where an unconfirmed conclusion lands.
"Made by this session" is read from its own transcript: a Write, Edit, MultiEdit or NotebookEdit of
the path that did not fail, or a git command that rewrites the tree without naming files (merge,
pull, rebase, checkout, reset, stash and the like; not one inside a heredoc body or a quoted
string), which makes every changed path this session's in the repository it ran in (0.68.4: read
from the cwd the transcript records for that call, a `cd <dir>` earlier in the same command, each
`-C <dir>`, and a variable assigned in the same command; a command in another repository, or in a
directory that cannot be resolved, is not attributed: on a shared server 15 of 27 refused rounds
had one, in a clone under /tmp, another skill's clone, or a nested repository). A Bash write is not attributed. Why: on a shared server where several accounts append to
`memory/review-stats/`, the gate refused the partner on 2026-10-20 in 6 of 32 attempts that the
server's session log states, and probably in 9 more it cannot prove (it keeps no tool outputs), because
the ledger changed between the subagent's hold and the partner. A write this does not see (any
Bash write) lets the partner run on content the subagent did not hold: that costs a round and
never blocks a review. With no transcript found for the session, nothing is
attributed and every change counts, as before. Why: over 15 days in one user's four projects, 414 of 457 partner rounds ran on content the
subagent had not held. Most of their breaks were real defects the subagent round finds too, only
later and slower. On held content, the partner still found real defects the subagent missed, in 17
of 43 rounds. Only the human turns the gate off, with `GOAL_ADVERSARY_AFTER_SUBAGENT=0`.

**Structured answer and round cap (0.68.0).** With `codex exec`, the hook adds `--output-schema` and
`-o` and asks for a JSON answer: for each finding, what it attacks (`about`: work, record, process),
what triggers it (`trigger`: ordinary_use, supposed_actor, crafted_input, environment), what
evidence it has, its repro and the name of its root. The hook, not the model, then decides
BLOCKING or MINOR (`hooks/lib/external_review.py`) and writes the same `[ADVERSARY-VERDICT: ...]`
line as before. An ordinary-use defect of the work counts even when it could not be confirmed; a
supposed actor or a crafted input counts only with evidence that it occurs (`actor_evidence`; a cited line of the vulnerable code is evidence of the hole, not of the actor), and since 0.80.0 only with the ordinary steps or the record that show it (`occurs_by`) and the harm it does (`real_harm`, `harm`), unless the threat model, a criterion or the documentation names it. A hole whose harm something existing already stops (`harm_stopped_by`) is MINOR, except a claim that is false, or a criterion that fails, in ordinary use or on a case it names; the verifier's own
environment never counts. When the blocking count did not fall from one round of a cycle to the next, the hook prints `NOT CONVERGED`: stop and hand the decision to the human. After
`adversary.max_external_rounds` rounds in one goal-spec cycle (default 3, `0` = no cap; a new
`## Goal-spec` starts a new cycle) the partner does not run until the human raises it. Why: on one
production plan, 7 rounds broke in a row, 9 of 32 blocking findings needed an actor nobody showed
acts there, and a prompt rule saying so was ignored in a real run; elsewhere, the severity a model
gives its own finding proved close to random. `GOAL_ADVERSARY_SCHEMA=0` turns the structured answer
off (the text answer and its own severity, as before). Other CLIs and Windows keep the text answer;
their rounds still count toward the cap when they give a filled verdict. A run that reviewed nothing
(a usage limit, an auth or network error) never counts. The fields are the model's report: it can fill them
falsely, and the evidence it gives is printed for you to read.

**Two written rules, and what earlier rounds found (0.79.0).** The prompt already called two things
MINOR that the JSON answer had no field for, so the hook counted them. Now it lowers them when every
field agrees: a **stale figure** of the live goal-spec or the coverage table whose current value still
meets its criterion (both values given, not shown to a human to decide, not the threshold itself), and a
**decision of the human that the run will still ask** while the action it governs has not happened (the
decision quoted). A figure in a README or a report, and a decision the run skipped or left to another
session, block as before; so does any finding about the work, or `unsafe`. A wrong rule name over fields
filled truthfully lowers nothing; several wrong fields that agree do.

From the second round of a cycle, the prompt lists what blocked the earlier rounds, each with an id
(`r1-2`), and the partner says whether it is resolved. One it calls unresolved blocks, reported again or
not; for one it did not check, the hook prints a line and you check it. `relation` (unresolved, by_fix,
late, new_scope) does not change the severity; only a finding marked unresolved, with the id, stands for
the earlier one instead of counting apart. A repeated root is judged
like any other finding: until 0.78.0 it was MINOR without a new failing scenario, so a defect nobody had
fixed could turn a break into a hold. `GOAL_ADVERSARY_MEMORY=0` turns the list off. Being told its earlier
findings may also make the partner look less at the rest; that is not measured.

**Time cap (0.65.7).** The hook stops the partner after `GOAL_ADVERSARY_TIMEOUT` seconds (default
1800; `0` turns it off), killing it and every process below it at that moment —
the commands codex runs in sessions of their own included; one that already left that tree (a double
fork) survives. A break it had already printed stands; with
none, the round is an UNVERIFIED hold, so re-run it with a narrower payload or route it to the
subagent. Set it in the `env` block of `settings.json` to change it for every session. Measured over
490 rounds (the Bash calls that ran the hook, started before 2026-10-19 22:00Z; a
recount by another method gave 491) of `codex exec -m gpt-5.6-luna` (effort `high`; `max` in the first days of the window) in four projects,
2026-10-05..19: the median round took 3.4 to 6.2 minutes per project, and 12 rounds ran 30 minutes or
more, up to 53 — all of them in one project. With no Python interpreter, a value that is not a whole
number of seconds, or on Windows when this bash has no Windows path, the partner runs uncapped and
the hook says so. On Windows (since 0.66.1) the cap starts the partner through Git Bash's own bash,
found with the `pwd -W` builtin, because `python.exe` cannot start `bash`, a `codex.cmd` shim or a script itself; 0.65.8
had turned the cap off there.

## Enabling the external backend

1. Install a second CLI. Any of these work; pick what you have:
   - **A different Claude model as the partner** — `external_cmd: "claude -p --model claude-sonnet-5"`
     — the one verified end-to-end against a real CLI (v0.4.0), and it reads stdin natively.
   - **OpenAI Codex CLI** — `external_cmd: "codex exec"` (reads stdin; verify your install actually
     runs — `printf 'say OK' | codex exec`. The npm wrapper can be on PATH while its vendored binary
     is missing, which `command -v` cannot detect.) **Since 0.65.7 a codex command that sets no
     sandbox mode gets `-s workspace-write` from the hook** — since 0.74.0 only when no
     profile of the hook applies ("What the partner can read" below); the profile gives the same writes (the review copy, `/tmp` and `TMPDIR`
     writable; no network), and the hook says so on stderr. Before, codex's own trust level for the
     cwd decided it, and a project codex did not trust ran read-only: measured 2026-10-05..19, every
     round of that kind that showed its sandbox said `read-only` in the two untrusted projects of one
     user, and the scratch writes its probes and suites need failed there, while nobody saw the
     stderr warning that was the only sign of it. A mode you set wins: `-s`/`--sandbox`, a
     `sandbox_` override, `--full-auto`, the bypass flag or a profile (`-p`, `-p=NAME`, `-pNAME` or `--profile`) are passed
     through untouched. A `sandbox_mode` set only in `~/.codex/config.toml` is not visible to the hook
     and the added flag overrides it — put the mode in `external_cmd` to keep it. Network
     stays off unless you add `-c sandbox_workspace_write.network_access=true` yourself — with it, a
     partner that can read your SSH keys could push. Other CLIs are never changed (see "Your partner
     keeps its write sandbox" below for why `-s read-only` is not the fix).
   - **Google Gemini CLI** — needs an adapter: `gemini -p` takes the prompt as an **argument**, not on
     stdin, so it cannot be used bare with this script. Wrap it, e.g. a `gemini-stdin` on your PATH:
     `#!/usr/bin/env bash` + `exec gemini -p "$(cat)"`, then `external_cmd: "gemini-stdin"`.
2. In `.claude/goal.config.json` (project) **or** `~/.claude/goal.config.json` (user-global):
   ```json
   "adversary": { "backend": "external", "external_cmd": "codex exec" }
   ```
   **Resolution is per-key, project→global.** Each of `adversary.backend`, `adversary.external_cmd`,
   `sweep_files` is taken from the project file if set there, else from the global file — it is *not*
   whole-file precedence. Put `adversary` in `~/.claude/goal.config.json` and *every* project inherits
   the external backend with no per-repo file — the right place when you've decided you always want a
   different-vendor adversary (e.g. your host pins subagents to a weak tier, so the subagent backend
   can't give you a capable one; the external CLI runs as a shell command, not a subagent, and sidesteps
   that entirely). A project file can then override just one key (point at a different CLI, or set
   `backend: "subagent"` to opt out) **or** add only `sweep_files` **without** nulling the global
   adversary. **Whatever `backend` resolves to is a default, never a ceiling**: the skill requires the
   *other* backend for the next round after two consecutive breaks from one of them (step 6). One value
   suspends that since 0.80.0: `"subagent"` in a **project** file, where the hook refuses to run the partner. Both surfaces use this same per-key fallback — `/goalspec` step 6 reads `adversary.backend`,
   `external-adversary.sh` reads `external_cmd` — so the routing decision and the command invoked are
   drawn from the same resolution and never disagree.
3. On a terminal run (and after two consecutive subagent breaks), `/goalspec` step 6 will then also run `hooks/external-adversary.sh`, which pipes the pointer payload +
   the adversary prompt to that command on stdin and expects the standard
   `[ADVERSARY-VERDICT: ...]` block back.

## Turning it on is the permission to share

The external backend is off by default. Setting `adversary.backend` to `"external"`, in a project's config or in
your own `~/.claude/goal.config.json`, is your decision to send the company behind `external_cmd` what
`adversary.scope` lets the partner read. Since 0.80.0 the method says so to the agent: it runs the partner when it
is due and does not refuse, or ask again, because the project holds personal data. Before, no text said it, and a
user's agent declined codex on its own judgement in a project with citizens' data, without telling them.

**Know what you are turning on.** With `codex exec` the data goes to **OpenAI**, under the terms of the account codex
is signed in with. That Anthropic already has the conversation changes nothing about that: it is another company.
The `guarded` scope closes credential files, not personal data: names, IDs, messages and the session transcript can
be read. The global setting covers **every** project you open, those of your clients included.

| You want | Set |
|---|---|
| The partner in every project | `"backend": "external"` in `~/.claude/goal.config.json` |
| Never in this project | `"backend": "subagent"` in its `.claude/goal.config.json`. **The hook itself refuses to run there**, whatever an agent decides. Use this one for data that must not leave. |
| In this project, but only on the change | `"scope": "repo"` or `"files"` there |
| To say it in words | a line in the project's `CLAUDE.md`, such as "this project's data must not be sent to third parties". The agent is told to obey it and to tell you that the partner did not run, but no hook reads that line: it is as strong as any other instruction. |

If Claude Code itself denies the command (a permission rule or auto mode), no text of this plugin changes that:
allow the command in your settings.

**When it is due and has not run, you are told.** After two goal-adversary breaks in a row with the external
configured, a hook tells the agent that the external round is next and shows you one line; if the agent starts
another internal round anyway, you see that too (`hooks/lib/switch_notice.py`). It tells, it does not block. It
stays silent once the round cap is used up.

## What the partner can read

The partner is there to break the work, so by default it reads what the work rests on and only credentials are
closed. Measured over about 450 codex reviews on one machine (2026-11-21..12-25): 97% read a Claude transcript, 55%
files in `/tmp` and 27% another project. Of 1,126 blocking findings, 187 cite the transcript, 98 a file in
`/tmp` and 79 another project. 0.74.0 closed all of that by default; 0.75.0 opens it again.

`adversary.scope` in `goal.config.json` decides it. It is the human's to set.

| Value | What the partner reads |
|---|---|
| `"guarded"` (default) | Everything your user can, except credential files. |
| `"open"` | Everything your user can. |
| `"repo"` | The private review copy, this repository's `.git` (its history included), the installed programs, the parts of `/etc` they need and its scratch directory. |
| `"files"` | Only the files the payload lists, one `review-file: <path in the repository>` line each (the goal-spec's file too), plus `goalspec-change.diff`, their change against the base. No list, a missing file, a git-ignored one or one outside the repository → no round. |

A project's value wins over the global one. When several project files apply (where the hook was run, the
repository reviewed, its main checkout when that is a linked worktree, the repository it is a submodule of), the
strictest wins. A config file that does not parse, or that sets `scope` outside `adversary`, means no round.

### `guarded`

- **Closed**: `~/.ssh`, `~/.aws`, `~/.secrets`, `~/.gnupg` and the like; the login files of Claude Code, codex, `gh`,
  `gcloud`, `wrangler`, `doctl`, npm and others; `.env` and `.dev.vars` files (not `.env.example`) in the repository, its neighbours and the
  directories the payload names; and, only when they hold a credential, shell and settings files, what is under
  `~/.config`, `.mcp.json`, `.pem` and `.key` files. At most 200 paths, the ones above first: each one slows the
  partner's commands. The list is `closed_credentials()` in `hooks/lib/partner_scope.py`. Nothing in the
  review copy is closed: what git tracks is the work.
- **The commands the partner runs** do not get the environment variables named or shaped like a credential, and
  get the rest. The codex process keeps them all: one may be the key of your model provider.
- **Your `~/.codex/config.toml` applies**, except its sandbox settings (`writable_roots`, `network_access`): the
  profile decides those. To use yours, put a sandbox option in `external_cmd`; then no file is closed.
- **It never stops a round.** What looks like a credential in the change or the payload is a notice with the file
  and the line, never the value. If the limit cannot be applied (another CLI, a sandbox option in `external_cmd`,
  Windows, a codex that ignores the profile, a host where its sandbox cannot start), the partner runs as before
  and the hook says so.
- `adversary.read_paths` (a list of absolute paths) opens again something this closes. An entry that cannot be used is ignored, with a notice.
- **What it does not close**: a credential pasted in a transcript or a document. The partner is told to name the
  place and never the value.

### `repo` and `files`

For a repository whose content must not reach the partner's company. They cost findings: see the figures above.

- **The sandbox closes the reads.** Before each round the hook checks it with `codex sandbox`, which runs no model;
  if a file outside the copy can be read, the round does not run.
- **The environment is cleaned**: the partner gets `PATH`, `HOME`, the locale and the scratch paths.
  `~/.codex/config.toml` is not loaded except `model` and `model_reasoning_effort`; connectors, plugins and the
  browser are off.
- **A scan stops the round before anything is sent.** It looks for credentials in the whole copy and the payload,
  and for public IP addresses and emails (not `noreply@`, `git@`, example domains or the name of an address
  block, such as `2000::/3`) in the payload and in what the change adds, or in every file with `files`. For a
  fixture, the human adds its `sha256:` mark to `adversary.scan_allow` (a list). It accepts one exact value,
  never a file or a folder.
- **The session transcript is out of reach**, so the partner reports the dead-handoff check as
  `UNVERIFIABLE-BY-THIS-BACKEND`. The goal-adversary subagent still does it on every run.
- A toolchain the partner cannot find goes in `adversary.read_paths`. `/` and your home directory are refused.
- A repository nested in this one is left out of the copy, with a notice.
- A round that cannot be limited does not run: a CLI other than codex, a codex command with its own sandbox mode,
  profile or `--add-dir`, a `~/.codex/config.toml` that sets `model_provider` or a base URL, and Windows.

**What the scan does not see.** It knows shapes, not secrets: a password in prose passes, and so does text that is
sensitive for what it says. It does not read the git history, binary files or files over 2 MB (their number is
reported). Codex's own web search stays on.

### The record

Each codex round leaves the commands the partner ran in `~/.local/state/goalspec/external-log/`
(`$XDG_STATE_HOME` when set), readable only by you. Every refusal in this section prints
`NOT RUN (goalspec external adversary): <why>` and exits 3. A round stopped from outside prints
`NOT FINISHED (goalspec external adversary): …`. Neither is a verdict.

## Contract

`external-adversary.sh` reads a **pointer payload** on stdin — where the goal-spec and outcome are
written, where the work lives, the session transcript path and which decisions to look for in it —
and prints exactly the same verdict grammar the subagent produces, including the model self-report
that opens it. Paths, not narration: the rule and the reason live in `/goalspec` step 6 (both
backends take the same payload), and this file does not restate them. Its warnings go to stderr
with an `external-adversary:` prefix, and every path that marks a hold UNVERIFIED ends with one
unprefixed `UNVERIFIED (goalspec external adversary): …` line (0.48.2). Read its whole output, never
through `grep -v`, `tail -N` or `head` (`/goalspec` step 6, same grep term: whole output).

```
[ADVERSARY-MODEL: <name> / <exact id, or UNKNOWN>]
...confirmed-violation bullets...
[ADVERSARY-VERDICT: <break or hold> ungrounded=<n> unfalsified=<n> incomplete=<n> autonomy-violations=<n> unsafe=<n>]
```

The model line exists because "I routed to a different model" is itself a load-bearing claim, and
the routing parameter (config, spawn override) is not evidence for it — a wrapper can be broken, a
harness can fall back silently. Only the partner can attest what it is; `UNKNOWN` is honest and
downgrades the independence claim, a fabricated ID would poison it.

One exception since 0.60.2, and it is the tool, not the parameter: a model usually cannot read its
own id, but the CLI that runs it can. Codex prints `model: <id>` in its banner, before the prompt.
When the partner's self-report says `UNKNOWN` and that banner (its first `--------` within the first
10 lines of the output) names an id the gate would accept, `external-adversary.sh` prints
`[ADVERSARY-MODEL: <name> (id from the codex CLI header) / <id>]` last on stdout. Quote that line and
`model=different` is open to you, when that id is not your own model. A `model:` line anywhere else in
the output (a file the partner read) is ignored. This trusts the CLI's banner as it trusts the
partner's line: a wrapper that forges one can forge the other.

So the rest of the loop (`/goalspec` step 6, the completion-review declaration, the Stop gate) is
identical regardless of backend.

**One check depends on your partner's reach.** The dead-handoff check (did a decision named as the
human's actually get *asked*?) is grounded in the session log, because that is the one source the
executor doesn't author. Whether your partner can read it is a property of **the CLI you chose, not of
"being external"** — a file-capable partner on the same host (`claude -p --model …`, or codex/gemini
with filesystem access) can and must go read it; a sandboxed or remote one, and codex with `adversary.scope`
`"repo"` or `"files"`, reports
`UNVERIFIABLE-BY-THIS-BACKEND` and does not count it, since counting would manufacture a `break` on a
correct ask and passing silently would be toothless. The prompt tells the partner to **test its reach
rather than assume**.

> An earlier draft of this paragraph asserted that an external partner "cannot read the session log".
> That was false, and it is worth knowing how it was caught before release: 0.4.0 drafted it as fact,
> six same-model adversary rounds accepted it (one explicitly blessed it as "a real engineering
> decision, not rationalization"), and then a **Sonnet partner refuted it by simply reading the log** —
> the thing the design called impossible. That is the correlated-bias failure this backend exists to prevent, demonstrated on the
> backend's own documentation. Keep the trade in view: the subagent is context-independent but
> **model**-correlated; the external partner is the only one that can catch a premise your own model
> finds plausible. Running both is strictly better than either.

**Your partner keeps its write sandbox — and its writes to the repo are detected.** Two facts that
look contradictory and are not. (1) In the configuration this project actually ran, a read-only
sandbox failed the partner's suite runs and its scratch writes, and those failures came back
disguised as `ungrounded`/`UNVERIFIED` counts — a broken instrument fabricating findings. The
recorded fix was to widen the sandbox
(`codex exec -s workspace-write -c sandbox_workspace_write.network_access=true`), not to narrow it. Since
0.74.0 a sandbox option in `external_cmd`, this one or any below, also leaves the credential files open.
**Read that as one measured configuration, not as a proof that no read-only setup can work** — an
external partner broke exactly that overreach in review. The option surface was never exhausted:
`codex` exposes `--sandbox read-only` alongside `workspace-write`, plus profiles, config overrides
and `--add-dir`; a `claude -p` partner has permission modes and allowed/disallowed tools; a wrapper
or an OS-level sandbox is another surface again. What is actually load-bearing here is narrower and
does hold: **`external_cmd` belongs to the operator**, so this hook cannot impose a sandbox mode
portably across CLIs it does not own (the one exception, since 0.65.7: a codex command with no
mode of its own gets `-s workspace-write`, the widening this section records) — it can only hand the partner a writable `TMPDIR` so scratch
has somewhere legitimate to go, and then measure. Since 0.64.1 that `TMPDIR` is a private directory
made for each run (`goalspec-adversary-tmp.*` under your own `TMPDIR`; `TMP` and `TEMP` name it too,
in Windows form under Git Bash), removed when the hook exits, a SIGTERM included. Before, rounds left
their scratch behind: 18 folders in `/tmp` on 2026-10-17. Codex follows `TMPDIR` (measured), but its
`workspace-write` sandbox also allows `/tmp` by name, and a write there is outside this directory: the
prompt tells the partner not to, and nothing measures it. If you want a tighter sandbox, that is yours to
configure, and worth trying: the measurement below stays honest either way.
(2) But an adversary that **repairs** what it was sent to measure then verifies a state it created —
principle 1 turned on the verifier — and the clean `hold` that follows is indistinguishable from an
honest one. So the prompt tells the partner it verifies and does not repair, and
`hooks/external-adversary.sh` **measures** it: it fingerprints repository *content* (blob hashes, the
staged diff, and the gitignored `.goalspec/` run state — not `git status`, which is blind to one more
line in an already-modified file) before and after the run. If anything changed it names the paths,
and it degrades a `hold` to the same synthetic `UNVERIFIED` hold a broken partner gets. A `break` is
printed unchanged: findings are never suppressed, the warning goes to stderr — and that holds for a
nonzero exit too, since a crash is a reason to distrust a pass, never a reason to discard violations.

**The writable `TMPDIR` does not cover `HOME`, and the hook does not redirect `HOME`.** Measured
2026-09-30: under codex's `workspace-write` (built-in profile `:workspace`), writes to the repo and
to `TMPDIR` pass and `mkdir -p ~/.claude/projects/x` fails with `Operation not permitted`. A suite
that keeps state under `HOME` then goes red inside the partner, and in three consecutive field
rounds the partner filed that red as "unrelated" without a cause. The hook does not export
`HOME=<scratch>`, for two reasons: it cannot know where an operator-owned CLI keeps its auth and
config (codex keeps it under `~/.codex`), and a redirected `HOME` changes the world the repo's own
suite measures and hides the real `~/.claude/projects` from the dead-handoff check. Instead the
prompt makes the partner classify every red it runs: sandbox/environment (path + errno, reported
`UNVERIFIABLE-BY-THIS-BACKEND`, never counted as passing) or real. Since 0.54.0 a
sandbox/environment red is also never counted as a finding: it is a MINOR note, and you adjudicate
it against your host run (SKILL.md step 6). Before that, the prompt's skeptical default ("if you
cannot verify a claim, count it") turned it into a BLOCKING one.

**Two more things the partner no longer counts (0.54.0), for the same reason: they are not defects
in the work.** (1) The terminal action the round gates (a push, a merge, a deploy, a publish, a
send) not having happened yet, and whatever only exists after it (CI on the pushed commit, a merged
PR). The payload must say which action the round gates; if it does not, the partner counts it as
before. (2) A line of the executor's account of the run (a checkpoint `Outcome`, delta notes, the
sentences of the payload) that disagrees with an artifact that is right: a stale commit label, a
figure the deliverable states correctly. It is still a break when the artifact is wrong, when the
line was shown to a human to obtain a decision, or when it claims an action happened that did not
(a "merged" for a PR that is still open). Measured 2026-10-09 on the Mac and on a shared
server: of 48 codex breaks over a tree the subagent had held, 17 found no defect in the work. The
gated push or its CI was counted in 9 of them, a line of the account in 4 and a sandbox red in 6
(one round can carry several). Some of those rounds also broke on things these rules leave counted
on purpose: a criterion of the goal-spec the delta had made stale (2 rounds), a negative claim in
the spec left undemonstrated (1), an account line saying
a PR was merged while it was still open (1), a coverage-floor table that contradicted itself (1),
and a payload that did not point at the surfaces governing a negative claim (1).

Check your own partner's reach without a model call:
`codex sandbox -P :workspace -C <repo> -- bash -c 'mkdir -p ~/.claude/projects/probe && echo ok'`.
The narrower operator-side option exists and is yours, not the hook's: `codex exec --add-dir <dir>`
(or `-c sandbox_workspace_write.writable_roots=[...]`) makes one more directory writable to the
partner. Weigh what it grants before pointing it at `~/.claude/projects`: that directory holds the
session transcripts, including the one the dead-handoff check reads, and the read-only rail
fingerprints the repository only, so a partner write there would go unmeasured. `CODEX_HOME` would
let a redirected `HOME` keep codex's config, but it is one vendor's variable — the hook runs any CLI
the operator names. If your suites need `HOME`, give them a hermetic one inside the test itself — that fixes the
partner run and the suite at once. When the partner prints its own sandbox line (codex does, as
`sandbox: workspace-write [workdir, /tmp, $TMPDIR]`), the hook relays that line to you on stderr,
after the partner transcript, so a `| tail` of the hook output keeps it.
The partner's classification is prose it may ignore; the rule that does not depend on it is the
executor's (SKILL.md step 6): every red the adversary ran and did not count is crossed against your
host run before a `hold` closes.

**Reviewed-state isolation (0.44.9).** A fingerprint of the LIVE, shared repo cannot tell "the
partner wrote this" from "anything else sharing this working tree wrote this during the same
window" — another local session's routine commit landed on a shared repo mid-round and was reported
as adversary tampering (2026-09-17). So before invoking the partner, the hook now materializes the
exact reviewed state (unstaged + staged + untracked + `.goalspec/` — the same set the fingerprint
already enumerates) into a **private linked worktree**, created under the repo's own
`git-common-dir` (never system `/tmp`), and runs the partner and the fingerprint against that copy
instead. Nothing else on the host writes there, so a mutation found there is the partner's, full
stop. Fail-open: an unborn `HEAD`, a git without `worktree` support, or any materialization failure
falls back to reviewing the live repo directly — today's (pre-0.44.9) behavior; since 0.74.0 only for a
round without `adversary.scope` `"repo"` or `"files"`, which do not run then — with a diagnostic
noting which commit(s) landed on `HEAD` during the run, if any, since the partner is told never to
`git commit`. **Two declared gaps, not fixed by this**: (1) isolation only protects reads the
partner makes RELATIVE to its cwd — an ABSOLUTE payload pointer into the live repo still resolves
there, bypassing isolation for that one read (not with `adversary.scope` `"repo"` or `"files"`: the live tree is closed); the "paths, not prose, relative-in-repo" calling
convention is what keeps this narrow. (2) it is a **bet**, not a verified guarantee, that an
external CLI's directory-trust resolution inherits from being a physical descendant of the project
— see the codex note above for what was actually observed. **The subagent backend does NOT get this
fix** — a subagent's cwd can't be relocated the way a spawned CLI's can, so it still fingerprints the
shared live tree and carries the same concurrent-writer exposure this release closed only for the
external-CLI side.

**One limit, stated plainly**: the fingerprint covers tracked content, the staged diff and the
gitignored `.goalspec/` run state (since 0.63.1 minus any file whose name ends in another session's
token, read from `CLAUDE_CODE_SESSION_ID`, when that session has a transcript beside this one's —
see `references/durable-artifact.md`, "Where it lives"; with no session id in the environment, or no
transcript of this session to find, nothing is skipped); **other gitignored paths are invisible to it**, so a partner that
writes into an ignored directory is not caught. Widening it to every ignored path would drown the
signal in build output and `node_modules`, so the choice is deliberate — but it is a gap, not a
guarantee, and a clean run means "nothing changed where this looks". Nothing is reverted —
this hook does not touch files it does not own; what to keep is yours to decide. The subagent backend
carries the same rule (`agents/goal-adversary.md`) with its own consumer, split across two hooks:
`hooks/watch-adversary-writes.sh` measures on `SubagentStart`/`SubagentStop` and records, and
`hooks/report-adversary-writes.sh` reports to the executor on `Stop`. The split exists because a
`SubagentStop` hook's output is delivered to the subagent that just stopped and never to the
executor — measured on 2026-09-12 — so v0.44.0, which emitted there, sent a second-person warning to
the very adversary it was about, and one of them read it as a role change and wrote to five files.

- **One backend → announce it.** When only one of the two actually ran, the completion-review says
  `backends=subagent-only` or `backends=external-only` (rather than `backends=both`). It asserts
  nothing about what a second backend would have found. Nothing gates it, **and nothing notices its
  absence either** — omitting the field passes just as omitting `model=` does, so it gives a
  narrower verification a place to say so; it does not make saying so unavoidable.

- **`backends=both` claims the same tree, twice.** It is true only when both backends verified the
  *same commit* — a subagent `hold` from before a fix and an external `hold` from after it are two
  single-backed holds over two different objects, not one dual-backed hold over one. If the tree
  changed between them, re-run the stale side (or say `backends=…` for whichever one actually
  covers the tree you're closing) before writing `both`.
- **A spawned verifier still in flight is not a reason to take the terminal action anyway.**
  Publishing before a backend you dispatched has returned is worse than either waiting for it or not
  spawning it at all — it claims the coverage of a check that never finished. Observed in 0.20.1: a
  release closed `backends=external-only` while the **subagent** round was still running, so the
  release shipped with **no** `model=different` accreditation at all — the one backend that could
  attest a different model (the subagent, spawned on a different tier) hadn't come back yet; the
  external partner had already returned (that's why the close read `external-only`) but its own
  self-report was `UNKNOWN`, so it couldn't carry that accreditation either. The completion-review
  said so honestly without noticing that "honest" and "sufficient" had come apart. When you spawn a
  backend for a terminal decision, wait for it; closing before it answers is not fine. (Since 0.66.0
  the two do not run in parallel: the partner starts only on content the subagent held.) **Neither of these is something any check catches** — a still-running
  spawn leaves no marker, and the tree each backend actually verified isn't recorded anywhere either
  — so, like the bullet above, both are instruction, not mechanism: nothing here gates on the field's
  presence, and this doesn't decide whether it should.

## Safety rails

- **Production is read-only to the partner — by instruction only, never by measurement.** The
  widened sandbox above (`workspace-write` + `network_access=true`) plus whatever credentials the
  partner inherits from your shell (SSH keys and agent, cloud CLIs, database URLs) means it *can*
  change live systems. Observed in the field: a partner sent to verify a production deploy ran
  `git pull` on the production host over SSH as a side effect of checking it. The prompt tells it
  every reachable system is read-only and that a claim it can only verify by changing state is
  reported unverifiable, not verified — but the content fingerprint sees the **local repo only**, so
  a remote side effect leaves no trace and nothing degrades the verdict. The real rail is yours:
  (1) in the payload, hand it captured evidence or read-only commands for live systems, never a
  write-capable path; (2) don't run the partner from a shell holding write credentials to production
  you aren't willing to have it use — a dedicated read-only SSH user/key or DB role is the mechanical
  fix; (3) if you need a hard wall, configure one in `external_cmd` (e.g. `codex exec -s read-only`,
  or `codex exec -s workspace-write -c sandbox_workspace_write.network_access=false`) and accept the
  trade recorded above.

- **Missing binary → fail-open.** If the configured CLI isn't on PATH, the script prints a `hold`
  verdict *plus a stderr note that no independent check ran* — treat that `hold` as UNVERIFIED, not
  as a pass. It never blocks the host.
- **Missing self-report → independence UNVERIFIED.** A filled verdict with no `[ADVERSARY-MODEL: …]`
  line still counts as a verdict, but the script says so on stderr and the completion-review must
  claim `model=same`, not `model=different`. The Stop gate requires a `model=different` close to have
  at least one `[ADVERSARY-MODEL: …]` self-report naming a real, non-`UNKNOWN` id present in the turn —
  it does **not** re-match the claimed id against the self-report (id-precision and cross-run provenance
  are the outcome loop's job, not the marker's); advisory, fail-open.
- **Anti-recursion.** If the external command is itself a Claude that has this plugin installed, the
  script exports `GOAL_ADVERSARY_ACTIVE=1`; a nested invocation detects the flag and refuses to
  re-enter the loop. Without this, an external-Claude backend could recurse indefinitely.
