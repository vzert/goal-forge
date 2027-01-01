# test/

**Twenty-six** mechanical suites (one per `*-branches.py` in this directory — keep this count in step when
you add one), plus `claim-surface-carriers.py` (a rule-carrier check, not a branch suite),
`manifest-checks.py` (manifest and wiring checks), and one check by hand.

`.github/workflows/tests.yml` runs everything here on every push, and on every PR from a fork (through
`fork-pr.yml`; a PR from a branch here is tested by its push, once), on Ubuntu **and** macOS,
and the suites on Windows too (Git Bash with `python.exe`, since 0.65.2; cases about POSIX mode bits,
uids, process groups or chmod denials print `skipped (windows): <reason>` there).
The macOS leg is not redundancy: `/bin/bash` there is 3.2, and an unbalanced apostrophe inside an
unquoted heredoc — the one recorded way this repo shipped a hook that died at parse time — is
accepted by bash 5 on Ubuntu. A green run covers the mechanical branches and nothing else: it does
not watch an agent obey a written rule or a hook fire in a real session. That is what this workflow
was scoped to, not a law: `claude --help` documents headless `-p` and `--max-budget-usd`, so such a
job is feasible and boundable — at the cost of a credential in CI, money per run, and
non-determinism. Whether that trade is worth it is open.

## Which bash: `suite_bash.py`

Every suite starts the hooks as `subprocess.run([BASH, hook], ...)`, with `BASH` from
`suite_bash.py`, never the bare name. On Linux and macOS `BASH` is "bash". On Windows Python hands
the name to CreateProcess, which looks in the system directory before `PATH` and finds
`System32\bash.exe`, the WSL launcher: on the `windows-latest` runner it only printed "Windows
Subsystem for Linux has no installed distributions" and every suite but one failed before a hook ran.
There `BASH` is the first `bash.exe` on `PATH` outside the Windows directory (Git Bash), or
`GOALSPEC_TEST_BASH`. A suite whose `--selftest` runs a copy of itself outside `test/` copies
`suite_bash.py` with it, as it copies `tmp_cleanup.py`.

## Inside the codex sandbox: `suite_env.py`

The external partner runs these suites inside the codex sandbox. On Linux that is a user namespace that
maps only your uid, so `/`, `/tmp` and `/home` show as owned by 65534, as another account's would.
`hooks/lib/run_dir.py` then refuses to keep state there and the hooks stay silent, which is right: from
inside, root and a stranger look the same. Nine of these files came back red for that alone
(p-ea81b469fa, 2026-12-31). There, and only there, they take the plugin from `suite_env.plugin()`: a
throwaway copy whose `run_dir.py` also takes that uid for root. The run says so in its first line, every
case still runs, and a real defect still comes back red. That the plugin itself refuses to keep state in
such a place is tested by none of them. A new suite that needs `run_dir.py` does the same.

The cases 40 of `partner-scope` were red there for another reason, codex cannot start its sandbox inside
another one, and are skipped by name: the run outside decides them. The mutations that only they notice are
skipped with them.

Look at one without a model: `codex sandbox -P :workspace -C "$PWD" -- python3 -B test/<suite>.py`.
`manifest-checks.py` checks that on a host where `/` is root's the suites get the plugin itself, not a
copy; elsewhere it prints that check, and its mutation, as skipped. On macOS and Windows they always do.

## Temp dirs: `tmp_cleanup.py` and `temp-leak-check.py`

Every suite starts with `import tmp_cleanup`. On import it makes one dir for the whole run, points
`TMPDIR` and Python's `tempfile` at it, and removes it at exit — after a pass, a failure, an
exception or `sys.exit`, in default mode, `--selftest` and `--compare` alike (a child run imports it
again, one level down). Hooks the suite starts inherit that `TMPDIR`, so what they write goes there
too. The dir is mode 1777: `hooks/lib/terminal_actions.py` treats only a sticky dir, or macOS's
per-user T, as a temp root. **terminal-precheck is the exception**: it sets
`TMP_CLEANUP_KEEP_TMPDIR=1` before the import and gets tracking only, no redirect, because a sticky
box always matches the sticky clause and its cases 116-117 would never reach the macOS per-user-T
clause (with that clause disabled, the suite still passed under a box). Its own mkdtemp dirs, and
the paths it builds outside `TMPDIR` on purpose, registered with `tmp_cleanup.track(path)`, are
removed all the same. It does not run on `os._exit`,
SIGKILL or a killed CI job. **A new suite imports it before it builds any fixture.**
**Nothing a suite builds goes in `/tmp` itself, unless its name starts with `suite_tmp.PREFIX`**
(`goalspec-test-fixture-`): terminal-precheck's two fixtures that must sit directly in `/tmp` (a
symlink outside every mktemp dir, case 133; a sticky `name.XXXXXX` TMPDIR nested in `/tmp`, case
137b) use it. The checker below looks at nothing else in `/tmp`, so a path built there under another
name is not seen (p-9991d7ddc9). A suite builds the name from `suite_tmp.PREFIX`, never from the
literal: under the checker that value is `goalspec-test-fixture-<the checker's pid>-`, so two
checker runs at once on one machine do not see each other's fixtures as leaks.

`python3 test/temp-leak-check.py` runs every suite again (default mode and `--selftest`), each under
a fresh `TMPDIR`, and fails if anything is left in it, a new path appeared in `/tmp` under the
`goalspec-test-fixture-` prefix (or inside such a dir, at any depth), or the run
exited non-zero (CI runs each `--selftest` only through here). Under a `FAIL` or a `LEAK` with a
non-zero exit it prints the last 40 lines of that run's own output, so a red in CI shows why.
`--selftest` plants suites that leak (in `TMPDIR`, a prefixed `/tmp` dir, a file inside a
prefixed dir that already existed) and requires a red for each, and one that leaves an unprefixed
file in `/tmp`, as another program would, or a fixture of another checker run (the base prefix
with another pid), and requires a green. CI runs both; `manifest-checks.py` needs
PyYAML, so the checker skips it where PyYAML is missing (the `suites` job) and the `manifests` job
runs it on that file alone. Neither file is a suite.
Why it exists (p-1a5a4e9828): before this, the suites left ~15 GB a day in `$TMPDIR` (546
terminal-precheck dirs on 2026-10-14 alone), and a full disk then broke the module-swap recipe below.
It does not drive `--compare` (that needs a pre-edit hook copy); those runs go through the same
import. Until p-9991d7ddc9 it walked all of `/tmp` and every other writer there (Claude Code's
sockets, context-mode, a Paperclip read-loop hook) turned it red until it was named in a list; the
prefix replaced that list.

## `manifest-checks.py` — the silent-failure classes no branch suite can see

Not a branch suite: it reads files and parses them, runs nothing, and needs no Claude Code install.
It exists because four things can break a release without breaking a single test, and this project
has been bitten by each:

- **A version that was not bumped.** The install cache is keyed by version, so a push without a bump
  ships to GitHub and reaches nobody. It checks `plugin.json` `version` against `marketplace.json`
  `metadata.version`, and that the plugin is still named `goalspec` (a rename breaks auto-update).
- **Frontmatter that stopped being YAML.** A bare `: ` inside a `description:` makes the block
  unparseable; the skill then loads with empty metadata and never auto-triggers, silently.
  `claude plugin validate` does not catch it. PyYAML is the one dependency and it is the point — the
  check is "does a real parser accept this", which a regex cannot establish.
- **A hook wired to a path that does not exist.** Every `/hooks/*.sh` path in `hooks.json` must
  resolve to a real file. The exec bit is checked **only** for a hook invoked without an interpreter
  prefix — every hook here runs as `bash <path>`, which ignores the mode, and asserting +x is
  required everywhere would be a false claim about what makes a hook run.
- **A suite the docs forgot.** The counts in this file and in `CLAUDE.md`, and every suite being
  named in `CLAUDE.md`'s run list. That count went stale in 0.44.0 and an external adversary found
  it, not a test.

`--selftest` **breaks** each thing the file checks, in a throwaway copy of the tracked working tree,
and requires a non-zero exit — plus a control that must stay clean. A check that has never been seen
to fail is not yet a check, and this file has already shipped two that passed on a healthy repo while
silently missing the defect they named: a typo in the hooks *directory* (`/hookz/…`, which the old
path regex simply did not match, so nothing was checked and everything came back green), and a
document stating two contradictory suite counts (the old regex found the right word somewhere and
stopped looking). An external partner found both by reproducing them in a copy — so the reproduction
now lives in the repo, runnable by anyone, and runs in CI.

```sh
pip install pyyaml
python3 test/manifest-checks.py
python3 test/manifest-checks.py --selftest
```

## `gate-branches.py` — Stop-gate branch suite

Drives `plugins/goalspec/hooks/gate-goal-close.sh` across every branch it can take, with synthetic
`last_assistant_message` payloads and synthetic multi-turn `transcript_path` JSONL where a branch
needs history.

```sh
python3 test/gate-branches.py                                  # run against the repo's gate
python3 test/claim-surface-carriers.py         # claim-surface, role-fixity and visible-text rules present + consistent across their carriers
python3 test/claim-surface-carriers.py --selftest  # every check goes red when its phrase lives only in a comment (~50 s)
python3 test/gate-branches.py --compare /tmp/gate-BASELINE.sh  # regression parity vs a pre-edit copy
GOAL_GATE_ENFORCE=1 python3 test/gate-branches.py --compare /tmp/gate-BASELINE.sh
python3 test/gate-branches.py --compare /tmp/gate-BASELINE.sh --expected 16-hold,26-floor
```

`claim-surface-carriers.py` reads a markdown carrier with its HTML comments (and its frontmatter `#`
lines) removed for the checks that require a phrase, and raw for the checks that require a superseded
phrase to be gone, because the agent loads the file raw. A hook carrier is checked on what the hook
emits when driven, never on its source. `--selftest` proves it per carrier file, in a throwaway copy:
truncating the file finds the checks that depend on it, turning every line into a comment must turn
each of those red, and planting every superseded phrase in a comment must turn each negative check
red. Three checks read a maintainer comment on purpose and must stay green; five have no comment
form (the three checks on the JSON example config, `bash -n`, and one negative whose needle no `#`
line can hold). `NO_COMMENT_FORM` also declares the negative clause of
`nwd:emitted-account-is-a-pointer`, which reads emitted text; that check is counted among the
positives, because its positive clauses are proven. Both lists live in the file with their
reasons, and a check that fits none of these fails the selftest. It also fails when the number of
checks is not `EXPECTED_CHECKS` (254), so a deleted check cannot pass silently.

**Before editing the gate, copy it somewhere and `--compare` against that copy afterwards** — in both
modes. Exit code is non-zero if any observed cell changed that `--expected` did not declare, or if a
declared one did not change, so the parity claim is mechanical rather than eyeballed. That is how v0.15.0's convergence floor was shown to leave the eleven pre-existing
branches untouched.

Each row reports **detail code | CONV | how the gate answered** (`block` / `advisory` / `silent`).
That third column arrived in 0.18.0 and is not cosmetic: the suite used to read `systemMessage or
reason`, which collapses the advisory and blocking paths, so a change to *whether the gate blocks*
was invisible to the very instrument used to certify "no regression". Teeth are only teeth if the
instrument can see them — including this one.

`--expected` takes case-name prefixes whose diff is **intended**. Declare them before running the
comparison: the point is to separate a designed change from a regression *in advance*, instead of
reading a non-zero exit afterwards and deciding it was fine. Don't persist the list in the file — a
standing expected-diff list is a muted alarm.

A declared change that did not happen fails as well, in every suite that takes `--expected`
(`test/expected_check.py`, since p-6dd59b09af): a prefix that names no case, or whose cases all read
the same against the copy, prints `UNMET EXPECTED` and exits 1, never `parity OK`. That is how
external-adversary case 38 passed empty in 0.49.2 — `--expected 36,37,38` said parity OK with 38
unchanged. It is judged per prefix, so a wide prefix (`stale-`) passes when any case under it
changed and can still hide an empty one beside it: name the cases you mean.
`test/manifest-checks.py` checks that the shared function flags and that every suite's source names
a call to it — a textual check: it catches a deleted call, not one left in place but disabled.

**Checkpoint-file goal-spec cases (`checkpoint-01`..`05`)** pin a separate real break from
the same incident chain: the gate's PRIMARY "did this session produce a goal-spec at all"
precondition — a different, older check than the staleness backstop below — is also a text-only
regex, and was blind to a `## Goal-spec` written via `Write` to `.goalspec/checkpoint.md` (the
pattern `SKILL.md` step 5 itself recommends for long tasks). Against the real session that shipped
this fix, that meant the ENTIRE Stop gate was silently inert, not just the staleness branch.
**01** pins the fix: a spec that exists only in a checkpoint-file `Write` now makes the gate speak.
**02** is a regression control (a normal text-based close still stays silent) — but is NOT, by
itself, evidence that the checkpoint-file signal stays out of the completion-review check (an
earlier version of this file's own comment claimed exactly that and was caught overclaiming by a
later adversary round: 02 passes identically against a gate with no checkpoint mechanism at all,
so it cannot be evidence for a mechanism it does not exercise). **03** is the case that actually
discriminates that claim: a completion-review marker living ONLY inside the checkpoint `Write`,
never in chat text, must still show as `completion-review:absent` — proving a completion-review
cannot be satisfied by a file write, only by the executor's own turn text, per SKILL.md's own
rule. **04** and **05** (0.38.0) carry that fix across the concurrency change: the
checkpoint is now per-session, so **04** is 01 at the new name (`.goalspec/checkpoint-<token>.md`)
— it fails against a gate whose matcher is the pre-fix `endswith(".goalspec/checkpoint.md")`,
which is what makes it worth having — and **05** is its narrowness control (a `## Goal-spec`
written to `docs/checkpoint-notes.md` or `.goalspec/checkpoint.md.bak` is not a checkpoint, so the
gate stays silent). **06** covers a Windows-separator path (`C:\\proj\\.goalspec\\checkpoint-*.md`):
the matcher normalizes backslashes before testing, because a POSIX-separator pattern would leave
the gate blind to a disk-written spec on that platform — the same break as **01**, platform-shaped.
That defect was inherited from the `endswith` this replaced (`memory/_pendientes.md` flagged it
2026-08-01), surfaced by this change's decision-log sweep, and fixed on the user's explicit call.
The Windows CI job runs it since 0.65.2, but the path is still a synthetic transcript entry, not one
a Windows session of Claude Code wrote. These six need no git repo (the precondition fires before any git command runs), unlike
every other live-git case in this file.

**What `--compare` cannot see here, stated because a green parity run reads like more than it is**:
both the edited gate and the pre-edit copy import `hooks/lib/terminal_actions.py` from
`CLAUDE_PLUGIN_ROOT`, so a change to that shared module is present on BOTH sides of the comparison
and parity is structurally blind to it. Parity covers the gate script's own branches; the
checkpoint and staleness sections, which run against the edited module only, are what cover the
module. When a change touches `terminal_actions.py`, a `parity OK` line is a necessary check, never
a sufficient one.

To measure a change to the module itself, swap the FILE, not the environment: every runner in this
suite (and in `terminal-precheck-branches.py`) sets `CLAUDE_PLUGIN_ROOT` to the repo on its own,
so pointing that variable at an old copy from outside changes nothing. Copy the pre-edit module
aside, put it in place, run the suite in both modes, restore the edited module, run again, and
diff the two outputs (drop lines carrying temp paths first). Restore it before anything else
reads the tree, and **check the restore with `cmp`**: on 2026-10-14 a full disk made the copy back
fail, nobody noticed, and the edit in the module was lost (p-71266974e6). Keep both copies outside
`$TMPDIR` (the suites write there). Each swap is `cp && cmp || exit`: under `set -e` a failure on
the left of `&&` does not stop the script, so the `||` branch is what does:

```bash
set -euo pipefail
M=plugins/goalspec/hooks/lib/terminal_actions.py
KEEP=$(mktemp -d ~/.module-swap.XXXXXX)          # not under $TMPDIR
cp "$M" "$KEEP/edited.py"
git show HEAD:"$M" > "$KEEP/pre-edit.py"         # or wherever the pre-edit copy lives
cp "$KEEP/pre-edit.py" "$M" && cmp "$M" "$KEEP/pre-edit.py" ||
  { echo "INSTALL FAILED: $M is not the pre-edit module; restore it from $KEEP/edited.py" >&2; exit 1; }
python3 test/gate-branches.py > "$KEEP/old-default.txt" || true
GOAL_GATE_ENFORCE=1 python3 test/gate-branches.py > "$KEEP/old-enforce.txt" || true
cp "$KEEP/edited.py" "$M" && cmp "$M" "$KEEP/edited.py" ||
  { echo "RESTORE FAILED: $M is not the edited module; the copy is in $KEEP" >&2; exit 1; }
```

Run the suite again on the restored module, diff, and remove `$KEEP` only after `cmp` passed.
0.48.1 measured its `git merge-base` fix this way: identical in both modes here,
and only the two new cases changed in the precheck suite.

**Staleness backstop cases (`stale-01`..`18`; 01-04 from 0.32.0; 10-12 from 0.55.0; 13-18 from 0.68.6)** live in this same file but run separately
from `CASES`/`suite()`/`--compare` above — they need LIVE git state (`hooks/lib/terminal_actions.py`'s
`commits_since()`), unlike every other case here, which is pure-transcript with no filesystem
involved. Each builds its own synthetic repo with a commit stamped at a fixed `GIT_COMMITTER_DATE`
(not real wall-clock time — a `sleep`-based ordering flaked in manual testing) and checks whether
the gate flags the operative `[COMPLETION-REVIEW: ...]` as stale when a terminal Bash command ran
after it. **01** is the positive case, replaying the 2026-08-01 worker-cloudflare incident this
backstop exists for (a `none` review declared honestly before a merge, then the merge in the next
turn with no fresh review). **02** confirms the same content exemption the PreToolUse precheck
uses (memory-only change, not flagged). **03** confirms a FRESH review declared in the current
turn is never stale regardless of what ran earlier. **04** confirms no terminal command at all
after the review means nothing to flag. **13**-**17** (0.68.6, VPS report #10489) pin that the
warning is said in the turn the command ran: the backstop reads only commands after the last
`wake` (a real prompt, a task notification, a hand-back). **14**/**15**: a push, then a new prompt
or a task notification -> silent (STALE before 0.68.6, measured with the module swapped).
**16**: a push, then a blocked Stop's feedback (`isMeta`, no `origin`: the same turn under
`GOAL_GATE_ENFORCE=1`) -> still STALE. **17**: a prompt, then the push -> STALE. **18**: a push, then a `queued_command` attachment (a delivery in the middle of a busy turn, never after a Stop in 400 transcripts) -> STALE: it is not a wake. **13**: a human
`!gh pr merge` (`<bash-input>`) is not an agent Bash call -> silent, on both versions. **05** (0.45.0) is 01 with the field `/push` form,
`SKILL_AUTHORIZED=1 git -C <repo> push -u origin <branch>`: `classify()` returned None for git's
global options before 0.45.0, so this backstop never saw that push. **06**/**07** (0.46.1) pin
*which* repo the backstop reads: the `-C` repo's commits, not the hook cwd's. 06 puts code in the
`-C` repo and only memory in cwd (must flag); 07 is the mirror (must not). Both fail against 0.46.0,
in opposite directions, so neither "also read cwd" nor "always flag" passes both. **08** (0.46.1,
adversary round 1) is a second push the token parse cannot rebuild (`(git -C /y push)`, token
`push)`): its repo is unknown, so cwd must still be read; the first draft of 0.46.1 read only the
parsed `-C` repo and went silent where 0.46.0 flagged. **09** (adversary round 2) is `-C "$OTHER"`:
the repo is one only the shell knew, so nothing is exempt (flag), the same direction the precheck
takes for it. A literal `$OTHER` directory holding only memory, inside a memory-only cwd, is the
trap; 0.46.0 (which read cwd) and the second draft of 0.46.1 (which read the literal path) were
both silent there. Requires `CLAUDE_PLUGIN_ROOT` set in the test's own
subprocess env (the gate imports `hooks/lib/terminal_actions.py` via `LIBDIR`, which resolves from
it) — omitting it makes every staleness case silently degrade to "not stale", indistinguishable
from a passing case, which is exactly the trap the first draft of this suite fell into.

Cases 12–20, 24–26 and 41 cover the convergence floor. Several exist because they are the ones that
can go wrong quietly:

- **14** — the current turn re-quotes a verdict already recorded as the last transcript turn. The
  floor must NOT jump; one round counted twice is a false "three breaks, stop editing", which would
  push an agent toward a premature `[GOAL-CLOSE-WAIVED]`.
- **17** — one turn quoting both backends (subagent `hold` + external `break`) is one break round and
  does not reset the run. This is why the floor's wording says "no `hold`-**only** turn between them";
  an earlier wording said "no intervening hold" and an external adversary broke it on this exact case.
- **20** — the same verdict string in three separate turns collapses to a floor of 1. A deliberate
  under-count: the guard fires late rather than falsely. Case 20 has no hand-back or adversary
  output in its transcript; with one before each quote it is three rounds (46).
- **46–53** (0.65.6) — a round is told from a re-quote by where its verdict arrived: a subagent
  hand-back (a user record from a peer) or a tool result with both the model line and the verdict.
  46 and 48 are three rounds with the same text, each after its own hand-back or external output
  (3, where 0.65.5 said 1); 50 is the same with the third round quoted in the current turn before
  the file has it, and 52 the same with that turn identical to the record before the hand-back;
  47 is one hand-back quoted three times (1); 49 is a tool result with a verdict and no model
  line, and 53 a typed prompt that pastes a report, neither a source (1); 51 is a verdict quoted
  from a hook notice before its hand-back arrived and again after it (one round). Against the
  0.65.5 gate only 46, 48, 50 and 52 change. Nine mutations of the new code (no source, peer not a
  source, model line not required, late source ignored, freshness ignored, source not consumed,
  an early quote not keeping its source, the turn boundary ignored for the current turn, typed
  text taken as a source) each turn a case red. Replayed over the 923 Stops of 220 real sessions
  (2026-10-19): the floor now fires on 8 more Stops in 7 sessions, and no Stop counts fewer than
  before. It counts quoted adversary reports, not rounds: both backends on one round in separate
  records are two, and a report the agent never quoted is not seen.
- **24 / 25** — the bound on 0.18.0's hold-only fix, from both sides. A `hold` in the *most recent*
  verdict-carrying turn still ends the run (that is convergence; a floor there is noise), while an
  *earlier* hold-only turn no longer extinguishes it — and skipping it must not over-count two break
  rounds into a false three.
- **26** — three break rounds behind a turn that quotes both backends and closes on the `hold`:
  every declaration check passes, so before 0.18.0 the floor had no message to ride and the run got
  silence at streak 3. This is the case the floor's own branch exists for.
- **18 / 41** — the parked-loop silence (0.36.0), from both sides. **18 was inverted** by that
  release: at streak 3 with no close attempted *and no verdict in this turn*, the gate now says
  nothing at all, because the count in a transcript never decays and a parked run never acquires a
  completion-review — so the floor was re-firing on every later turn of a real session, including a
  checkpoint the human had asked for. **41** is the control that keeps the silence from being
  blanket: same streak, same absent declaration, but this turn carries a verdict of its own, so a
  round ran here and the floor is said — once. Both carry an `expect`, asserted on every run.

The section **`payload shape: at the floor, human only`** exists because the columns above cannot
see the 0.36.0 fix at all. `run()` collapses every non-block payload to `advisory`, so removing
`hookSpecificOutput.additionalContext` — the field the harness feeds back to the model, i.e. the one
that costs the agent a turn — leaves every branch cell identical and `--compare` reports parity.
That is precisely the defect a user reported watching the agent answer the hook *after* its own
plain-language close. The four cases pin the floor emitting `systemMessage` only (in both modes) and
below-the-floor keeping both fields and its teeth, plus a **600-char ceiling on the floor message**:
that branch has been rewritten three times and twice grew back into a wall of model-facing prose, so
"one line" is measured, not trusted. What this section still **cannot** prove is that the harness
generates no follow-up turn — that is harness behavior, not hook output, and needs a live run.

- **42** — the announcing turn when the Stop is ALSO re-entrant, from adversary round 2 on 0.36.0.
  The first draft of the parked-loop silence let `stop_hook_active` swallow the announcement at the
  threshold and then suppressed every later chance, so the human was never told. The guard is about
  re-asking the *model*, and the floor branch carries nothing addressed to it, so the guard is now
  deferred and skips that branch. 42 must never go silent; it fails against the first 0.36.0 draft.
  Note **30** did not move: its shape is the parked-loop silence, so it stays silent for a different
  reason than before — which is exactly why the fix needed a new case rather than an edited one.

Cases **27–30** cover the re-entrant-Stop guard (0.18.1). **27** and **30** are the ones that failed
before the fix; **28** (flag absent) and **29** (flag explicitly `false`) are controls — they are the
ordinary first Stop, the overwhelmingly common case, and a guard that silences *them* would be a
worse defect than the one it fixes. Run 27 under `GOAL_GATE_ENFORCE=1` too: before the fix it
answered `block`, which is what proves the guard has to sit ahead of the teeth branch and not merely
ahead of the advisory one.

Cases **31–34** cover bracketed model ids (0.19.1). **32** is the regression test — a real id whose
*name* field also carries brackets was truncated before the `/` and wrongly told to degrade to
`model=same`. **31** and **33** are controls: 31 is the realistic shape that passed *by accident*
before the fix and must keep passing, 33 is the `UNKNOWN` rejection the fix must not loosen.
**34 exists because an adversary broke the first attempt at this fix.** Capturing greedily to the
last `]` on the line accepted a garbage token sliced out of a trailing citation
(`… / claude-sonnet-5] (see plugins/goalspec/hooks/gate-goal-close.sh[283])` → `cid` =
`gate-goal-close.sh[283`, whitespace-free with a letter and a digit), granting `model=different` on
non-evidence — failing **open** on the one assertion the check exists to make. The shipped fix
anchors the marker to end-of-line instead, so anything appended after it matches nothing. Case 34
carries an `expect` so it can never go silent again.

Two smaller instrument changes came with them. Cases may carry an `expect` for the `decision` cell,
asserted on every run and not only under `--compare` — parity-against-a-copy cannot express "this
must emit nothing", because the copy is the thing being changed. And `CONV!` distinguishes a
convergence floor that **replaced** the reminder from a `CONV` that was appended to one; without that
column the 0.18.1 floor fix is invisible to `--compare`, since detail and decision both stay put.

**The `audience split` and `general parked-turn silence` sections (0.44.5)** extend the floor's own
two-audience payload and its parked-loop silence to every OTHER `remind()` branch — before this,
only the floor separated a short human `systemMessage` from a technical agent-facing line, and only
the floor ever went quiet on a turn with nothing new to say. Like the payload-shape section above,
`run()`/`suite()` cannot see either property (both collapse to `advisory`), so these run separately.
**Audience split** pins that `systemMessage` and `additionalContext`/`reason` are genuinely two
different strings (a lazy split that copies the same text into both variables would still pass every
existing branch/decision assertion). **General silence** pins the four-turn invariant: the first
parked turn after the goal-spec (`silence-first-parked-after-spec-SPEAKS`) and the first parked turn
after any active one (`silence-resets-after-active-turn-SPEAKS`) both speak; the second and third
consecutive parked turns (`silence-second-parked-SILENT`, `silence-third-parked-SILENT`) do not. The
first case is the regression control for a real bug found while building this: an earlier draft
counted the goal-spec-announcement turn itself as "the prior parked turn", which silenced the very
first reminder of every session — exactly backwards. The staleness backstop (`stale-01`..`18` above)
is deliberately EXEMPT from this silence (`skip_general_silence=True` at its own call site) — a
terminal action having run after the operative close does not become less true because a later turn
also failed to re-declare, and `stale-01` already pins that it must always fire.

## `verdict-nudge-branches.py` — PostToolUse verdict-nudge suite

Same shape, for `hooks/remind-quote-verdict.sh`. The two payload **shapes** are the point: a
backgrounded spawn (the default since Claude Code v2.1.198) returns a handle with no `content`, and
that handle echoes the executor's own spawn `prompt`. Case **04** pins both halves — the nudge must
fire on the handle (it used to require verdict text that is never there), and it must **not** read
the echoed prompt as a verdict that "came back" (against the pre-edit hook, it did).

## `usage-budget-branches.py` — opt-in usage-budget Stop-hook suite

Same shape, for `hooks/check-usage-budget.sh` (0.19.1). Until then that hook's re-entrant-Stop guard
was verified **by placement and syntax only**, on the belief that it "cannot emit anything without
real credentials" and would therefore exit silently with the flag `true` and `false` alike.

That belief was wrong, and the seam is the hook's own ordering: **step 4 serves from its local cache
before step 5 resolves any credential**, and `GOAL_CONFIG_PATH` / `CLAUDE_CONFIG_DIR` / `HOME` are
all environment-overridable. A seeded cache with a fresh `_fetched_at` therefore drives the hook to
a real emission with **no credential read and no network call**. Cases **01/02/03** are the
discrimination (identical input, only the flag differs); **04–06** are controls proving 01's silence
comes from the guard rather than from a hook that never emits.

```sh
python3 test/usage-budget-branches.py
```

**What it does not cover, stated so a green run does not imply more**: the credential path (Keychain
/ `.credentials.json`) is never exercised — a stale-cache case would fall through to a real Keychain
lookup and possibly a live API call with the user's own token, which a test must not do. And seeding
95% proves the threshold comparison and the payload shape, **not** a real account crossing 80%; that
observation is still open.

## `external-adversary-branches.py` — external-partner backend suite

Same shape, for `hooks/external-adversary.sh` (0.21.1). Hermetic: the partner is a stub selected
through `GOAL_ADVERSARY_CMD` (env outranks config), so no real CLI, no credential, no network.

Case **02** is the regression case: a codex-style run transcript (banner, reasoning traces, echoed
prompt template and fixture text) around a **naked** final `hold`. `EVIDENCE_LINES` used to count
over ALL of `$OUT`, so that noise read as evidence and the bare-verdict floor never fired — an
empty hold sailed through as a verified one, observed live 2026-07-26 (and the echoed text was
mistaken for reasoning by a human reader too, until the bullets between `[ADVERSARY-MODEL:]` and
the verdict were actually counted). The fix scopes the count to the partner's answer block; **03**
is the only shape the old floor caught (control), **01/04** prove real bullets still pass, **05**
pins the no-self-report fallback window.

Cases **08/09/11** pin the P25 sandbox rails: the partner gets a `TMPDIR` the hook's own process
can write to (08) and, since 0.44.9, runs from an isolated review copy of the repo root (not the
repo root itself) when the invocation cwd is inside a subdirectory (09) — both sandbox failures had
come back disguised as ungrounded/UNVERIFIED findings across two consecutive phases. The rails are
host-side only: from outside any git repo there is no root to resolve, so that branch warns on
stderr instead of relocating (11), and a partner whose own sandbox denies writes the hook's process
can make (the v0.19.1 contra-dato) is out of the hook's reach entirely.

**A private scratch directory per run (0.64.1, p-6ee8526d22)**, cases **55-60**: the stub prints the
`TMPDIR`, `TMP` and `TEMP` it was handed, then writes a file and a read-only directory there. Each
case requires a new `goalspec-adversary-tmp.*` directory under the caller's `TMPDIR`, `TMP` and `TEMP`
naming it, and the directory gone after the hook exits: on a hold (55), a break with a nonzero exit
(56), no verdict (57), a mutated repo (58), with a fake `cygpath` on `PATH` standing in for Git Bash
(59: `TMP`/`TEMP` must carry its Windows form; a fake `cygpath`, on every platform), and with SIGTERM sent
to the process group while the partner runs (60). Against 0.64.0 all six end in `+scratch-shared`.
Removing the cleanup from the EXIT trap, or the `chmod` before `rm -rf`, turns all six to
`+scratch-LEFT`.

**The fallback names its cause (0.49.2)**, cases **36/37/38**: when isolation fails the hook still
reviews the live repo (fail-open), and now the notice carries one line of the failing step's error:
its first `fatal:`/`error:` line, else its first non-empty line. 36 blocks `git worktree add` (`.git/worktrees` is a file); 37 blocks `mktemp` (`.git`
read-only), a path that printed no notice at all before. Run inside codex's `workspace-write`
sandbox (2026-10-07) from a linked worktree whose common `.git` lives elsewhere, case 09 goes
`pass+root` and the dump now shows the cause: `mktemp: ... .git/goalspec-review-...: Operation not
permitted`. Measured again 2026-10-10 from a plain checkout, same cause. Since p-804f4593cc case 09
runs from a subdirectory of a throwaway repo under the suite's `TMPDIR` workdir instead of from
this repo's `test/`, so the hook's review copy lands under that repo's `.git`, which the sandbox can
write: 09 now passes there with its `expect` unchanged (`pass+isolatedroot`). Against 0.49.1
36 and 37 come back `pass+nocause` and `pass+silent`. **38** is the trap an adversary found in the
first draft: `worktree add` succeeds but a post-checkout hook writes to git's stderr, then the copy
fails on an unreadable file; the cause must name the copy, not the hook (the draft gives
`pass+cause:hooknoise`). The fixture sets a repo-local `core.hooksPath` (a global one would make git
skip the hook and the case pass vacuously, found in adversary round 2) and requires the hook's
marker file, else `+hook-did-not-run`. All three also require the stub to have run in the live repo. 37 and 38
need a non-root user (root ignores the `chmod`).

**The verdict is the partner's last verdict line (0.59.0)**, case **39**: the partner ends with the
template (`break|hold`, counts filled) over a BLOCKING finding, and earlier in its run sits a filled
`hold` it only read, mid-line in a suite row it ran. That is the saved codex round of 2026-10-12. The
hook took the last filled match anywhere and resolved `hold`, so against 0.58.0 the case comes back
`pass+idunresolved`. It must come back UNVERIFIED with the finding still shown and without the
`verdict-shaped block` line, which presents the output as a verdict to judge and quote (`-signature` marks
that failure). Case **40** is the same run with no verdict line in the partner's answer at all:
the verdict must come after the partner's last real `[ADVERSARY-MODEL:]` line, so the read hold above
it is ignored (`no-verdict-in-answer+unverified+finding`; against 0.58.0, `pass+idunresolved`). Case **06**, the echo of the template alone, now takes the same path
(`template-last+unverified-nofinding`; against 0.58.0 it is `unfilled`), so a `--compare` against
0.58.0 declares `--expected 06,39,40`.

**The placeholder word with filled counts is a break when a count is ≥1 (0.60.2)**, cases
**41-44** and **49**. Codex fills every `<n>` and copies the word as written, so its last line reads
`break|hold ... incomplete=1`. By the prompt's own rule that is a break, so the hook prints a
`[ADVERSARY-VERDICT: break …]` line with the partner's counts, last on stdout (41 old spelling, 42 the
new `<break or hold>`). Every count 0 is never read as a hold and stays UNVERIFIED (43; 49 through the
observed filter), and an echo of the new template with `<n>` counts stays a template echo (44). Case
**39** now resolves to that break instead of UNVERIFIED (`derived-break+hdrid`), and case **33**, the
same shape through the filter, must show the break and no UNVERIFIED line.

**The model id from the CLI's own banner (0.60.2)**, cases **45-48**. When the self-report is
`UNKNOWN` and the banner (its first `--------` within the first 10 lines) carries `model: <id>` that
the gate's real-id test accepts, the hook prints `[ADVERSARY-MODEL: <name> (id from the <cli> CLI
header) / <id>]` (45). A `model:` line outside the banner (46), an `UNKNOWN` id in it (47), or a
banner after line 10 (48) prints nothing and keeps the plain warning. NOISE carries a codex banner
with `model: gpt-5`, so cases **12** and **15** now come back `pass+hdrid=gpt-5`. A `--compare`
against 0.60.1 declares `--expected 12,15,33,39,41,42,45,50`.

**The hook's own notices are not the partner's answer (0.60.2)**, case **50**: a notice line after
the partner's verdict names both markers in prose; every verdict and model-line scan skips lines that
start with `external-adversary:`, so the verdict above it still resolves (`derived-break`).

**Reviewed-state isolation (0.44.9)**, cases **09/16/17/18/19/24**: the hook materializes the exact
reviewed state into a private linked worktree under the repo's own `git-common-dir` before invoking
the partner, so a concurrent writer sharing the repo (another local session's commit landing
mid-round — the live incident this closes, 2026-09-17/18) can no longer be misattributed to the
partner. **24 is the case that matters most**: a "sibling session" commits to the ORIGINAL repo
while the partner reviews its isolated copy, and the round must come back a clean pass with no
"MODIFIED the repository" warning at all — proof the false-positive class is eliminated, not merely
better-diagnosed. 09's assertion was updated to match the new shape (it lands under the repo's
`git-common-dir`, verified via a second stub line, not literally at the repo root) — and carries a
documented exception: a write-restricted external sandbox that cannot itself create a *second*
nested worktree (observed live reviewing this very change) falls back to the pre-0.44.9 shape
instead, which is the fail-open path working as designed, not a regression; the suite's `expect`
stays strict because that fallback is not what a normal, unsandboxed run (every real CI job) should
ever show.

**32** covers that fallback's attribution (p-55cec2045a). The hook builds its private copy from
`HEAD` only, so an unborn repo (no commit) takes the fallback — git itself could isolate it with
`worktree add --orphan`; the hook does not try. The partner then reviews the live shared tree, where a parallel session's write looks the
same as the partner's. The hold must still degrade, and the message must name the other-writer
reading with its evidence bar (name the other writer, or the partner reading stands). Commits
already had that hedge; file paths did not. **16/17/19** assert the other half: isolated, the hedge
must not appear, because nothing else writes to the private copy.

Cases **16/17/19** pin the read-only rail (0.44.0), and **18** is its control. **16 is the
discriminating one**: the stub appends to a file the fixture repo has *already* modified, so the
`git status` porcelain line is byte-identical before and after — a status-based fingerprint passes
it while the repair goes unseen, which is the commonest real shape, since the tree under review is
the uncommitted work being reviewed. Against the pre-0.44.0 hook, 16/17/19 all come back
`pass+mutation-missed` — the repair read as a clean pass. **17** pins the asymmetry that keeps the
rail from ever weakening the gate: a `break` from a mutated tree is printed unchanged and only
warned about, while 16/19's clean `hold` is degraded to `UNVERIFIED`. **19** covers `.goalspec/`,
which `--exclude-standard` hides, so the fingerprint hashes it explicitly. **18** is the control
that keeps this from being a mere dirty-tree detector: same pre-dirtied repo, partner writes
nothing, clean pass. These four run in a throwaway git repo (`cwd` sentinel `MUTREPO`) for the
obvious reason — the stubs write files, and most other cases in this file run with `cwd=REPO`.

Cases **20/21** pin the other half of "never weaken the gate", and 20 exists because an external
partner found the hole in it. Until 0.44.0 the `RC -ne 0` test came **first**, so a partner that
produced a well-formed `break` and then exited nonzero had its confirmed findings replaced by a
synthetic clean hold — the gate weakened by the very branch meant to keep it honest. Against the
pre-fix hook, case 20 comes back `unfilled`; it now comes back `pass+rcwarned` (break intact on
stdout, nonzero exit called out on stderr as a **coverage** limit, since a partner that crashed may
never have reached attacks it had not run). **21** is the control that keeps the fix from widening
into "preserve anything": a `hold` that exits nonzero still degrades.

Cases **25/26/27** pin the declared-sandbox forward (0.46.4). When the partner prints its own writable
roots (codex: `sandbox: workspace-write [workdir, /tmp, $TMPDIR]`), the hook relays the **first**
such line to the executor on stderr and names SKILL.md step 6 as its consumer. 26 adds a later line
of the same shape (a file the partner read) and requires the header to win. 27 relays a
`danger-full-access` line and requires the message to state write failure only as conditional on
the mode (an adversary round caught the first wording asserting it for any mode). **01** is the silent
control: its transcript has no such line, so any forward there fails it. Against the pre-0.46.4
hook, 25/26/27 come back `pass`. What the executor then does with the line is prose no case here can
observe.

Case **28** pins where the notices land (0.46.5). Executors read this hook as `2>&1 | tail -N`, and
on 2026-09-30 a `| tail -60` cut the sandbox relay and the quote reminder, because the hook printed
both before the partner transcript. The case runs the hook the same way, through `tail -20`, over a
transcript longer than 20 lines, and requires the verdict, the sandbox relay and the quote reminder
to survive. Against 0.46.4 it comes back `tail20-lost:sandbox,quote`. It is the one case in this
file whose stdout and stderr are merged, so its classifier reads only stdout.

Case **29** came from running 0.46.5 live before release: a 7431-line partner run printed
`printf: write error: Broken pipe` among the notices, because `grep -m1` closes the pipe at the
first `sandbox:` line while `printf` is still writing `$OUT`. The case feeds a transcript larger
than a pipe buffer and fails on any `write error` on stderr. Case 28 is too small to fill the
buffer, so it never saw this. Against 0.46.4 it comes back `pass+sandboxfwd+brokenpipe`.

Cases **30** and **31** close the residual 0.46.5 left (0.46.6). The note for a `break` with a
nonzero exit (case 20) and the note for a `break` over a repo the partner modified (case 17) still
came before the transcript, so a `| tail` kept the break and cut the note. Both cases pad the
transcript past 20 lines and pipe the hook through `tail -20`, like 28. They require the break
itself, not any filled verdict, plus the note (and for 31 the changed path). Against 0.46.5 they
come back `tail20-lost:rcnote` and `tail20-lost:mutnote,path`. Moving the notes kept one constraint
from 0.46.5: the hold degraded by a mutation exits without printing `$OUT` to stdout (stderr still
shows its first 40 lines, as since 0.44.0). Cases **16** and **19** now pin it: they fail as
`mutation-leaked-out` if a partner line reaches stdout.

When a case comes back `EXPECT FAILED`, the suite prints what the hook emitted under that row: the
exit code, then stderr and stdout (past 80 lines, the first 40 and the last 40, so neither the
hook's leading notices nor the verdict at the end get cut). Case 05 went `unfilled` once on macOS CI
(run 36776930854, attempt 1) and passed on the rerun. At that time the suite discarded the hook's
output, so that red left nothing to diagnose. Green rows print nothing extra, so the `--compare`
table is unchanged.

```sh
python3 test/external-adversary-branches.py
python3 test/external-adversary-branches.py --compare /tmp/external-BASELINE.sh --expected 02,05,08,09,11,16,17,19,20,25,26,27,28,29,30,31
```

**Another session's run state (0.63.1)**, cases **51-53**, on an unborn repo so the partner works
in the live shared tree: a file named for another session (`CLAUDE_CODE_SESSION_ID` set) is not the
partner's write (51; against 0.63.0 it comes back `pass+other-session-file-reported`), this
session's own checkpoint is still measured (52), and with no session id in the environment nothing
is skipped (53), nor when this session has no transcript to find (54). The suite drops the
`CLAUDE_CODE_SESSION_ID` it inherits from the session that runs it and points `CLAUDE_CONFIG_DIR` at
a per-case directory, so only these cases set an id and see sessions.

The `--expected` list above is the one a past edit used; it is per edit, not a standing list. Name
the cases your change is meant to move and nothing else. For 0.49.2 against the 0.49.1 hook it is
`--expected 36,37,38`.

Every case carries an `expect` asserted on every run, so the suite is self-verifying without a
baseline copy; `--compare` works like the gate suite's when the hook is edited again.

## `adversary-report-branches.py` — the Stop hook that reaches the executor

For `hooks/report-adversary-writes.sh` (0.44.1). Fully hermetic: no git, no network. Each case
writes a synthetic findings file the way `watch-adversary-writes.sh` would, feeds the hook a `Stop`
payload, and classifies.

**Why the hook exists** is what the suite pins. In 0.44.0 the `SubagentStop` hook both measured and
emitted. Measured on 2026-09-12 in a real session: a `SubagentStop` hook's output is delivered to the
**subagent that just stopped** — it lands in that agent's transcript as `isSidechain: true` and
appears **zero** times in the executor's. The message was written in the second person for the
executor ("YOU edited under an in-flight verifier … decide what to keep or revert"), so the adversary
that received it recorded that it "misread it as a cue that I had become the executor" and wrote to
five files in the repo under review. `Stop` output, by contrast, lands in the executor's own
transcript with `isSidechain: false` — verified in that same file.

Two cases carry that lesson and must not be softened. **08** requires the message to open with an
audience line AND to disarm an adversary reading it in a transcript (the executor's transcript is
exactly what an adversary reads for its principle-4 check, so this text *will* land in front of one);
removing either half flips the case to `reported-no-audience-line`. **09** requires the findings file
to be consumed, or every later turn re-reports a stale finding as new. **04** pins the session
keying, **05** that garbage is skipped rather than fatal, **03/06/07/10** the fail-open paths. **12** (p-55cec2045a) requires the message to name a THIRD writer — a parallel session on the
same project, the human — to stop claiming "exactly two readings", and to keep the evidence bar that
stops the third reading from being a free pass for the executor (name the other writer, or the
verdict stays UNVERIFIED); the human line must name "otra sesión" too.

**Its baseline is NOT 0.44.0**, and that matters: this hook did not exist then, so "fails against the
old hook" says nothing about it. An external partner caught exactly that — case 09 passes against the
0.44.0 watcher for the wrong reason (that hook never reports, so "silent on the second call" is
trivially true). The discriminating baseline is a mutation of *this* hook, and `--selftest` runs 19
of them, each required to be noticed by the case written for it.

0.62.0 (p-42d7c57137): the findings live in the session's run directory,
`${XDG_STATE_HOME:-~/.local/state}/goalspec/run-<session_id>/` (`hooks/lib/run_dir.py`). **13-15**
pin the failure note `run_dir.py` leaves when that directory cannot be used: reported once, in
Spanish for the human and with the audience line for the agent, and under a finding when both
happen. **16** pins that a run directory failing the owner/mode check is never read. Each case
writes the old layout and the new one, so `--compare` against the 0.60.4 reporter changes only 13
and 15. The suite points `XDG_STATE_HOME` and `HOME` inside its own temp directory.

0.65.0 (p-2bf372e6e3): **19** is a round where every changed path is another session's, proved by
its record (an `other <sid8> <path>` line): the notice names the session beside each path, says the
reviewer left nothing there and that the verdict may describe other content, and no longer asks who
wrote. **20** has one such path beside an unexplained one: the question stays, and the other
session's path is listed apart. Against 0.64.x, 19 and 20 change (`--expected 19,20`); 3 more
mutations in `--selftest` cover them.

```sh
python3 test/adversary-report-branches.py
python3 test/adversary-report-branches.py --selftest
python3 test/adversary-report-branches.py --compare /tmp/report-BASELINE.sh --expected 13,15
```

## `adversary-writes-branches.py` — the subagent read-only rail

For `hooks/watch-adversary-writes.sh` (0.44.0), the subagent half of the same rail. Hermetic apart
from `git`: each case builds a throwaway repo, feeds the hook a synthetic `SubagentStart` payload,
mutates the repo the way a misbehaving adversary would, then feeds it the matching `SubagentStop`
payload. `TMPDIR`, `XDG_STATE_HOME` and `HOME` are redirected per case so snapshots never collide,
never touch the project and never touch the real home.

Why those two events and not the `Task` hooks already registered on `PreToolUse`/`PostToolUse`:
subagents run in the **background**, so the `Task` tool result is a handle and `PostToolUse` fires
at *launch*. A snapshot pair there would bracket the spawn, not the run — an instrument measuring
nothing, which is the exact defect the rail exists to catch. `SubagentStart`/`SubagentStop` bracket
the real run and carry `agent_type` + `agent_id`, so attribution is structural.

**02** is the discriminating case, for the same reason as case 16 of the external suite: an append
to an already-modified file is invisible to `git status`. **05** pins that a `git add` is caught by
the staged-diff hash (it moves the path out of `ls-files -m`) *and* that the index line gets named
rather than stripped — the first run of that case reported a bare 40-char hash as if it were a
filename. **04** covers gitignored `.goalspec/` run state. **06** pins a deliberate non-finding:
changed and changed back is nothing left modified. **01** is the control against a dirty-tree
detector; **07/08** pin the `agent_type` re-check (including `not-goal-adversary-example`, the
fabricated form that slipped a bare substring check once in this project); **09** pins that a
`stop` with no `start` stays silent — claiming "no writes detected" from a measurement that never
ran is the broken instrument this rail is about. **10** (0.44.1) pins the re-arm: the agent stops and
then writes again, and 0.44.0 deleted the snapshot on that first stop, so everything afterwards was
unmeasured — which is exactly how the real 2026-09-12 writes escaped. Against the 0.44.0 hook, 02-05
come back `EMITTED-TO-SUBAGENT` and 10 comes back `silent`.

0.62.0 (p-42d7c57137) moved the state from a fixed `/tmp` directory, shared by every Linux user, to
a run directory per session in the user's own state directory (`hooks/lib/run_dir.py`). **11-14**
and **30** run the hook: no session id writes nothing, a wrong-mode or symlinked directory under the
session's name is refused with a note, two sessions keep separate 0700 directories, and a state
directory inside the repository is noted instead of measured. **34** runs a repository rooted at
the home directory through `watch` and the Stop reporter: the note goes to its git directory, the
reporter says the check did not run, and nothing new appears in the repository. **15-18** run the
SessionEnd cleanup.
**19-33** drive `run_dir.py` directly: relative paths, another owner (`getuid` patched; a suite
cannot be another user), directories on the path that another account can write (shared, symlinked,
group-writable with a shared group, sticky of another owner), a group-writable path with a private
group (accepted: the Debian/Ubuntu `~/.local`), an unusable `XDG_STATE_HOME`, the Windows branch
(simulated on Ubuntu and macOS; on the `windows-latest` job 27, 28 and 32 run natively and the
POSIX-only cases 20-26 and 31 print as skipped), a planted failure note, and the 30-day prune. `classify` reads both
layouts, so `--compare` against the 0.60.4 watcher changes only 11-14, 30 and 34. These pieces have
no older version to compare against, so `--selftest` applies 19 mutations of `run_dir.py` in a copy
of the plugin and requires the case written for each to change; it fails first when the unmutated
baseline is red.

```sh
python3 test/adversary-writes-branches.py
python3 test/adversary-writes-branches.py --selftest
python3 test/adversary-writes-branches.py --compare /tmp/watch-BASELINE.sh --expected 11,12,13,14,30,34
```

**Another session's run state (0.63.1)**, cases **35-45**, run with a session id shaped like the
harness's and transcripts planted in the case's `~/.claude/projects/<project>/` (the sessions that
exist). A parallel session's checkpoint, by full id (35) or by the 8-digit short form (36), is
not this round's write and records nothing; this session's own checkpoint (37), a name carrying a
prefix of this session's id (38) and a name with no token (39) are still recorded; and a foreign
file in the same round as a real write names only the real write (40). Names that end in 8 hex
digits but name no session — a date (41), this session's id with a suffix (42), a short sha (43) —
are recorded, and so is a foreign checkpoint when this session's own transcript is missing (44)
and a foreign token with no extension, which is not the `<kind>-<token>.<ext>` shape (45).
Against 0.63.0, 35, 36 and 40 change (`--expected 35,36,40`); 41-45 change only against the first
0.63.1 draft, which skipped any name ending in 8 hex digits.

**The tree the adversary reviews (0.64.0)**, cases **46-49**. The session's cwd is the main
checkout and a linked worktree holds the work; each case first sends a synthetic `PreToolUse`
payload for an `Agent` spawn of `goal-adversary` (`spawn` mode), whose prompt names paths. A write
in the named worktree is recorded with its absolute path (46); a write in the main checkout during
that round is not (47); a prompt that names no path of the repository measures the cwd's
repository as before (48); and a record is used by one round only, so the next adversary with no
record measures the cwd again (49). Against 0.63.1, 46 and 47 change (`--expected 46,47`).

Cases 65 and 66 (0.77.3): two adversaries spawned in one message, each on a worktree of its own, in both start orders.
The write of one is recorded at its stop, and the other's stop stays silent. In 67 no prompt can be matched, and a
write after a first stop is still reported, by both. All three fail against 0.77.2.

**Another session writing in the measured tree (0.65.0, p-2bf372e6e3)**, cases **50-58**. Between
start and stop another session writes `tracked.txt` and its transcript (planted in the case's
`~/.claude/projects/-other-project/`, `CLAUDE_CONFIG_DIR` pointed there) records the Write or Edit,
shaped like the harness's (`toolUseResult` with `filePath`, `content`/`originalFile`, or
`originalFile`/`oldString`/`newString`). `hooks/lib/other_writer.py` names that session only when
its recorded writes chain from the content before the round to the content after: a Write (50), two
Edits in a row (51), a new file absent at HEAD (52), and beside an unexplained path in the same round
(58) record an `other <sid8> <path>` line. Anything the chain does not explain stays a `path` line:
the adversary appended after the other Write (53) or before the other Edit (54), the Write failed
(55), its timestamp is before the round (56), or the Write is this session's own (57). Against
0.64.x, 50, 51, 52 and 58 change (`--expected 50,51,52,58`); 53-57 cannot fail against it (it
reports every path as unexplained), so `--selftest` also applies 6 mutations of `other_writer.py`,
one per check, each required to turn its case. The suite drops `CLAUDE_CONFIG_DIR` from its own
environment, so no case reads this machine's transcripts.

**One git process for the fingerprint (0.68.3)**, cases **59-60**. The fingerprint hashes every
changed path in one `git hash-object --stdin-paths` (one process per path took 19 s on a checkout
with ~2000 untracked files, past the hook's timeout). An unreadable file stops that command, so a
file this user cannot read sits in the tree for the whole round: with no change the rail stays
silent (59), and an append beside it is still named (60). Both already held against 0.68.2; they
guard the fallback. Measured once by hand on a mutant copy: making the fallback print `unreadable`
for every path turns 60, and shifting the batch hashes by one turns 02. Windows: skipped (mode bits).

## `decompose-nudge-branches.py` — decomposition-nudge Stop-hook suite

Same shape, for `hooks/nudge-decompose.sh` (0.28.0) — Fase 2 of
`memory/plans/plan-trigger-decomposicion.md`. Gives the coverage-floor/decomposition trigger a real
mechanical consumer, non-blocking: no `decision:block`, no `GOAL_GATE_ENFORCE` branch at all in this
hook, by design.

The signal: a `.goalspec/checkpoint*.md` in the cwd **that this session wrote** (a `Write`/`Edit`
tool_use for that exact path in this session's own transcript) carries a `## Coverage-floor table`
heading with >= 2 markdown-table data rows, and the transcript records zero entity-worker
`Task`/`Agent` tool_use anywhere — a `Task`/`Agent` whose `subagent_type` is an EXACT match for a known adversary
agent-type name (`goal-adversary` / `goalspec:goal-adversary`) does not count, since the plugin's
own step-6 verification spawn is itself a `Task`/`Agent` call and would otherwise close the nudge's
window on almost every checkpointed run. Checkpoint.md is optional-by-design
(`references/durable-artifact.md`), so its presence with a populated table is already the agent's
own claim of >=2 tracked entities — this hook does not try to parse that enumeration out of
freeform turn prose.

Case **01** is the re-entrant guard (same discipline as `usage-budget-branches.py`'s 01-03).
**04/05** are controls that decomposition via either `Agent` or `Task` silences the nudge; **06**
proves an unrelated tool call (`Bash`, `Read`) does NOT count as decomposition.

**07-10 pin two real breaks caught live against this exact release, one from each adversary
backend**: the subagent backend (Opus) caught that the adversary's own step-6 spawn is ALSO a
`Task`/`Agent` tool_use, and step-6 explicitly directs the executor to write the checkpoint and
THEN spawn the adversary pointing at it — so an earlier version of this hook that counted any
`Task`/`Agent` as "decomposed" had its nudge window close on the plugin's own mandated verification
step, on almost every checkpointed run. **07** proves a bare adversary spawn does NOT silence the
nudge on its own; **08** proves a real worker alongside the adversary spawn still does; **09**
proves the exclusion matches on `Task` as well as `Agent`. The external backend (codex/GPT-5), used
to re-verify the fix, then caught that the first fix used a **substring** test on `"adversary"` —
gameable by any real worker whose `subagent_type` merely contains that word (e.g.
`not-goal-adversary-example`) without being one of the two known exact adversary agent-type names.
**10** pins this collision control: an exact-match check must still classify it as real
decomposition (silent), not nudge.

**11/12** prove the row-count check is real (1 row, 0 rows); **13/14** prove the
checkpoint/heading gate is real (no file, heading absent).

**26** pins the message text on the run **07** nudges on (an adversary spawn and no worker): the
nudge says no *work* subagent was spawned and that a `goal-adversary` spawn does not count, and the
old claim that no Task/Agent call appeared anywhere is gone — it was false whenever the adversary
had run.

```sh
python3 test/decompose-nudge-branches.py
```

**Case 16** pins the advisory message's CONTENT, which every other case collapses away to
nudge/silent. It was introduced in 0.29.0 to pin a sentence telling the human to delete a leftover
checkpoint by hand; ownership (below) now performs that check mechanically, so the sentence became
false and the assertion moved with it — it now pins that the message names the specific file it
read and still points at the lifecycle declaration.

**Cases 17-22 (0.38.0) are the read-side half of the concurrency fix**, and the
only cases in this file that test a control-flow branch rather than pinning an unchanged one. Two
sessions running goalspec in the same project used to clobber each other at the single fixed path
`.goalspec/checkpoint.md`; the file is now per-session and this hook decides ownership from the
transcript. **17** is the incident (a concurrent session's checkpoint -> silent); **19** is the
residual `references/durable-artifact.md` had listed as open since 0.29.0 (a leftover from a run
that crashed and was never resumed, at the legacy name -> silent); **18/21/22** are the twin
controls that ownership does not simply silence everything (same file, same table, ownership
present -> nudge, via `Write`, via `Edit`, and via a relative path that must resolve against the
cwd). **20** is the narrowness control, and it is built to fail against a loose matcher on
purpose: its decoy files (`docs/checkpoint-notes.md`, `.goalspec/checkpoint.md.bak`,
`.goalspec/nested/checkpoint.md`) really exist and really carry >= 2-row tables, because with
absent decoys a loose matcher would resolve them to nothing and fall silent anyway — green against
the very implementation the case exists to reject. Verified by mutation: replacing the matcher
with a bare `checkpoint` substring flips 20 to `nudge`.

**Case 23** was found by an external adversary round on this very change, by live-probing the hook
instead of reading it: the path pattern alone accepts any `.goalspec/` *below* the cwd, while this
hook's header and `references/durable-artifact.md` both say the cwd's own. The code was broader
than its own claim; the fix anchors the match to `<cwd>/.goalspec/` rather than widening the claim.
Mutation-verified (dropping the anchor flips 23 to `nudge`). Landing that anchor immediately broke
eight cases on macOS — `/var` vs `/private/var` — which is why both sides of the comparison use
`realpath`, not `normpath`.

Because ownership is a precondition, **every pre-existing case's fixture changed**: each now emits
a `Write` tool_use for the checkpoint it creates, **and its paired `tool_result`**. That second
half arrived later, from an adversary round on the sibling gate: a tool_use alone is a REQUEST, and
a denied write is still recorded as one, so ownership that ignores the result counts a refusal as
proof of writing. Cases **24-25** pin it here (a denied write, and a write with no result, neither
confers ownership). Their expected cells did not change — that is the no-regression check.

**What it does not cover**: a real live session where the table was populated and decomposition was
genuinely skipped is not exercised — every case drives the hook with a synthetic checkpoint and
transcript, the same hermetic pattern `usage-budget-branches.py` uses for its own hook. That live
observation stays open, not something this suite closes. Nor does anything here exercise whether an
executor actually performs the new close-step deletion in a real multi-round run — that instruction
lives in `SKILL.md` prose, not in this hook, so no hermetic test can assert it; it stays a second
open live observation alongside the decomposition-skip case.


## `interview-handoff-branches.py` — interview-to-spec reminder (0.46.0)

For `hooks/nudge-interview-handoff.sh`. After `/goalspec:interview`, the agent is supposed to
invoke the goalspec loop and write the `## Goal-spec`. Field data: on one team VPS 11 of 23
interview sessions never did, and none of those 11 invoked the loop; on the maintainer machine 10
of 70, 8 of which never invoked the loop and went on working. The hook adds one agent-facing line
of context after an answered `AskUserQuestion`, and on UserPromptSubmit once work (Bash, Write or
Edit) has followed the interview, while that handoff is still pending
(`terminal_actions.interview_handoff_pending`). It blocks nothing. 18 cases, hermetic: the pending
cases (typed or Skill-tool entry, a spec from an earlier cycle, the loop routing into the
interview, a code edit), the discharging ones (loop invoked, spec in text, spec in the checkpoint
file), and the silent ones (no interview, other tool, other event, tag inside a `tool_result`,
malformed input, an interview that concluded "nothing to do" followed by plain conversation).

```sh
python3 test/interview-handoff-branches.py
python3 test/interview-handoff-branches.py --selftest
```

The hook is new, so "fails against the previous version" would prove nothing. `--selftest` copies
the plugin, applies nine mutations to the component (pending always true, loop entry ignored,
checkpoint spec ignored, a spec before the interview counted, the tool filter dropped, the wrong
`hookEventName`, the work requirement dropped, work never recorded, the interview kind lost) and
requires at least one case to fail under each. Run
over this machine's 70 real interview transcripts, the detector marks exactly the 8 that went on
with no spec and no loop call. What no suite can show: that the agent then obeys the reminder.

## `spec-on-entry-branches.py` — post the spec when the loop loads (0.48.0)

For `hooks/nudge-spec-on-entry.sh`. Measured 2026-10-06 over 275 real sessions (maintainer Mac +
team VPS): 25 loaded the goalspec loop and never posted a visible `## Goal-spec`, and in 13 the Stop
gate never saw one anywhere. One agent wrote it only in its thinking and believed it visible;
another planned in its thinking and went straight to tools. The hook adds one agent-facing line
(`terminal_actions.SPEC_ON_ENTRY_NUDGE`) right after a Skill call that loads `goalspec:goalspec`
while no spec exists yet. It blocks nothing. 12 cases, hermetic: the nudging ones (loop loaded,
bare skill name, a spec that lives only in a `thinking` block, no transcript), and the silent ones
(interview, standalone adversary, another skill, another tool, a spec already in text or in the
checkpoint file, another event, malformed input). New with no predecessor, so `--selftest` mutates
the component (8 mutations; 0.59.0 added the one that drops the mid-turn clause) and requires a case to catch each.

The Stop-gate half of the same release lives in `gate-branches.py`, section "entered the loop,
never wrote a spec": 10 cases run in both modes, asserting an advisory that never blocks, silence
for interview-only, adversary-only, waiver, re-entrant Stop and a missing lib, and the ordinary
branches once a spec exists.

```sh
python3 test/spec-on-entry-branches.py
python3 test/spec-on-entry-branches.py --selftest
```

## `spec-brake-branches.py` — hold the work until the spec exists (unreleased, branch `spec-brake`)

For `hooks/precheck-spec-before-work.sh` and `hooks/show-checkpoint-spec.sh`. An isolated replica
(`claude -p`, a fresh copy per run, no MCP, N=6 per arm, 2026-10-07, p-718231fa66) found that an
agent with a shell loads the goalspec loop and goes to Bash with no visible spec in 4 to 6 of 6
runs, whatever the version or task, and that 0.48.0's entry nudge did not change that. A brake
that accepted only visible text left 2 of 6 agents stuck in two wordings (they believed they had
posted a spec that existed nowhere); the shipped design also accepts the spec written with
Write/Edit to this session's `.goalspec/checkpoint-<session>.md`, and the second hook shows that
spec to the human as a `systemMessage`. Measured on that design (N=6, Write and Edit available,
unlike the earlier rounds): 6 of 6 wrote the spec before the first Bash that ran, none stuck, at
most 2 denials. An interleaved control with the same tools (Write and Edit, no brake) then gave 2 of
6 against 6 of 6 with the brake, none stuck. N=6 per arm.

76 brake cases: denied (Bash, Write, Edit, MultiEdit, NotebookEdit, bare skill name, typed command,
a spec only in thinking, a checkpoint without a spec, a spec in another file, a lookalike path,
another session's checkpoint, a checkpoint outside the start directory (also after a `cd` out of it, or into another git repo, 0.68.1), a bare heading in text or
checkpoint, a checkpoint Write whose result is an error), and allowed (a spec with a body in text, in this session's checkpoint or in the plain
checkpoint.md, a checkpoint Write whose result succeeded or has not arrived while another call failed, at the directory the session started in or the git top level above it -- also after a `cd` out of it, including into a nested repo inside the project (0.67.2, issue #2) -- or, only when the transcript records no start directory, at the working directory or its git top level, a checkpoint write, Read, a subagent
call, interview-only, adversary-only, no goalspec, another event, malformed input, no transcript,
`GOAL_SPEC_BRAKE=0`). Since 0.68.2 (issue #1), twenty-eight plan-mode cases: a Write or Edit to a .md directly in
`$CLAUDE_CONFIG_DIR/plans` (or `~/.claude/plans`), or in the directory `plansDirectory` names (project
settings.local.json, then settings.json, then the user's; relative to the project root), is not held, nor is
a Write or Edit of a .md while the payload says `permission_mode: plan` (Bash, MultiEdit and other files still are); a spec in a .md written while the
transcript records plan mode counts wherever it is, and a spec with a body written there releases the brake;
a subdirectory of `plans/`, a lookalike `plans/` elsewhere, a relative path, another extension, a bare heading or a
failed Write is neither. The deny reason must name this session's checkpoint path, absolute under the directory the session started in (or `.goalspec/checkpoint.md` there when the
payload has no usable session id) and quote back the agent's own last visible text. 8 cases for the show hook (shown and cut at the next section, Edit,
silent for no spec, another file, a spec already in text, a subagent, another event, malformed
input). New with no predecessor, so `--selftest` mutates the components (48 mutations; 0.51.0 added the one that
lets a failed checkpoint Write count again, 0.59.0 the one that drops the mid-turn clause, 0.67.2 four for the start directory and the absolute path, 0.68.1 one that counts the payload cwd next to it, 0.68.2 sixteen for the plan-mode plan file) and requires a case to catch each. What no suite can show: that an agent then writes the spec.

```sh
python3 test/spec-brake-branches.py
python3 test/spec-brake-branches.py --selftest
```

## `ratify-brake-branches.py` — hold the work until the spec is put to the human (0.60.0)

For the second hold in `hooks/precheck-spec-before-work.sh` (`terminal_actions.ratify_brake_armed`).
Measured 2026-10-15 over the maintainer's local transcripts: of 188 interactive sessions with a spec
and a later Bash, Write or Edit, 59 raised any `AskUserQuestion` between the spec and that call — 5
of 67 on 0.49.0 or later. The sdk-cli and sdk-ts sessions (4555) never got one answered, so they are not held.

53 cases: denied (Bash, Write, Edit, MultiEdit, NotebookEdit after a spec in text or in this
session's checkpoint -- also one written to the start directory's checkpoint before a `cd` out of it (0.67.2), VS Code, a modal with no answer yet, a modal raised only before the spec, a
modal whose result is an error, a harness notification, a new spec after a completion-review written plain, in bold, in backticks or as a bullet, the close
marker quoted inside the spec, the marker quoted in prose after the modal (asks once more, by
design), a modal before the real spec when the first "spec" was another
session's checkpoint); allowed (an answered modal after the spec, a typed reply, a spec re-emitted
in the same cycle, a new cycle that was asked, the start-directory checkpoint spec after a `cd` once asked, a closed run with no new spec, the close marker inside a ``` or ~~~ fence, closed or not,
sdk-cli, sdk-ts, no entrypoint, no loop entry, interview only, a
subagent call, a checkpoint write, Read, `GOAL_RATIFY_BRAKE=0`, `GOAL_SPEC_BRAKE=0`); and the
pre-spec hold still comes first. The deny reason must name the modal, its four options, that Stop
executes nothing, the later-message clause, the text fallback, that an approval relayed by another
session does not release it (0.60.3), and the human's opt-out. New with no
predecessor, so `--selftest` applies 32 mutations and requires a case to catch each. Since 0.68.2 (issue #1),
ten plan-mode cases: an ExitPlanMode after the spec whose result is not an error and reads "User has approved
your plan" releases it (also with the spec in text); no approval, a rejection (error), another result, no result
yet, or an approval before the spec does not; a write to the plan file is not held. What no suite
can show: that an agent then asks a good question, or honours a Stop.

```sh
python3 test/ratify-brake-branches.py
python3 test/ratify-brake-branches.py --selftest
```

## `subagent-model-branches.py` — every subagent spawn names its model (0.50.0)

For `hooks/precheck-subagent-model.sh`. A field run (2026-10-08) split its execution into five
parallel general-purpose workers with no `model`, so all five ran on the session's top tier. A
PreToolUse reminder would have arrived with the tool result, after all five had started, so the
hook denies instead, once per session and per kind (worker / `goal-adversary`), with SKILL.md's
"Subagent model by task" table in the reason; the next model-less spawn of that kind passes.

0.52.0 adds `fork` (its own kind, denied once even with a `model`, because a fork runs on the
parent model) and `goalspec:explorer` (exempt: its definition pins `haiku`).

36 cases. The 29 of 0.50.0: denied (no `model` after the loop, the interview or a typed command; Task and Agent; no
`subagent_type`; Explore; a blank `model`; a model-less spawn before the entry does not spend the
bounce; an earlier spawn that had a `model` does not either; the adversary with its own reason and
its own counter, bare or namespaced; a lookalike adversary name is a worker;
`GOAL_SUBAGENT_MODEL_CHECK=1`), and allowed (a `model` of any tier, the second model-less spawn of a
kind, `fork`, a spawn inside a subagent, no goalspec, adversary-only, another tool or event,
malformed input, no transcript, `GOAL_SUBAGENT_MODEL_CHECK=0`). New with no predecessor, so
Plus 7 for 0.52.0: a fork denied with and without `model`, a second fork allowed, fork and worker
counters independent, the explorer allowed and spending no bounce, a bare `explorer` treated as a
worker. `--selftest` mutates the component (13 mutations) and requires a case to catch each. What
no suite can show: that the agent then picks the right tier for the task.

## `inline-grounding-branches.py` — broad grounding goes to a subagent (0.52.0)

For `hooks/precheck-inline-grounding.sh`. In the 217 transcripts of one heavy user on disk on
2026-10-09, among sessions that reached a spec, 3 of 12 interviews and 13 of 67 loop runs made 20+
inline reading calls before it with no subagent. The hook denies once the next inline read (Bash, Read, Grep, Glob, WebFetch,
WebSearch) after 15 of them since the goalspec entry, with no non-adversary spawn after the entry
that ran (a spawn a hook denied does not count) and no spec with a body yet. Replayed call by call
on one real interview transcript, it denies its 16th inline read, a WebFetch, with 15 on record;
that interview made 33 inline reads before its spec.

34 cases: denied (interview, loop, typed entry, reads over several turns, every read tool counted,
the adversary is not delegation, a spawn a hook denied is not either, a spawn before the entry is not either, a bare heading or another
session's checkpoint does not end the window, a read another hook denied does not count but the
next one does, `GOAL_GROUNDING_CHECK=1`, a lower or a garbage threshold), and allowed (14 reads,
reads before the entry, a subagent or the explorer after it, a denied spawn relaunched, a spec in text or in this session's
checkpoint, a spec in a .md written in plan mode (0.68.2; the same write outside plan mode does not count), its own deny on record, a subagent call, no goalspec, adversary-only, another tool or
event, malformed input, no transcript, `GOAL_GROUNDING_CHECK=0`, a higher threshold). New with no
predecessor, so `--selftest` mutates the component (15 mutations; the equivalent "ignore the entry
in the final test" mutant is left out and the reason written beside the list). What no suite can
show: that the agent then delegates well, or that a pinned `model` in an agent definition is honored.

```sh
python3 test/inline-grounding-branches.py
python3 test/inline-grounding-branches.py --selftest
```

```sh
python3 test/subagent-model-branches.py
python3 test/subagent-model-branches.py --selftest
```

## `session-name-branches.py` — name the session from the spec (0.56.0)

For `hooks/name-session.sh`. The Skill tool refuses `/rename`, but a UserPromptSubmit hook can set
`sessionTitle`, with the same effect. The `## Goal-spec` carries one line `Session name: <slug>`;
on the next user message the hook sets the newest such slug as the session's name
(`terminal_actions.session_title_to_set`). A title already on the session is kept unless an earlier
spec of this session asked for it. 23 cases, hermetic: the setting ones (name in text, in the
checkpoint, newest spec wins, the session's own old name replaced, bold/backtick/bullet forms, a
spec split across two text blocks of one turn) and the silent ones (no spec, no name line, a
foreign title, the same title, a name line outside the spec or after the next user prompt, in
another file, in thinking or in user text, an uppercase, malformed or 61-char slug, another event,
malformed input, no transcript).

```sh
python3 test/session-name-branches.py
python3 test/session-name-branches.py --selftest
```

The hook is new, so `--selftest` applies eleven mutations to the component (event filter dropped,
field renamed, foreign title overwritten, oldest spec wins, spec heading not required, checkpoint
ignored, uppercase accepted, slug check loosened, split spec ignored, spec kept open across a user
prompt, current title not lowercased) and requires a case to fail under each.
Two facts it rests on were measured, not read, on 2026-10-14 with `claude -p` and a probe plugin:
`sessionTitle` works inside `hookSpecificOutput` and is ignored at the top level, and the hook
input carries `session_title` when a hook, `--name` or a typed `/rename` set one (also inside one
live multi-turn process, from the next message on) and omits it otherwise. Then the real hook,
loaded with `--plugin-dir`, named a real session on its second message (`custom-title` in the
JSONL) and left a later `/rename` alone. The Skill tool refuses `rename` ("a UI command, not a
skill"), which is why this is a hook. What no suite can show: that an agent writes the `Session name:` line.

## `utf8-stdin-branches.py` — the hooks read and write UTF-8 on Windows too (0.65.5)

Claude Code writes the hook payload as UTF-8 bytes, accents unescaped. On Windows python decodes
stdin, encodes stdout and opens files with the system code page (cp1252) unless told otherwise, so
up to 0.65.4 a transcript under `C:\Users\Peña` was not found (the path arrived garbled) and the
hook went silent, and `enable-autoupdate.sh` rewrote `known_marketplaces.json` with each accent
turned into two wrong characters, or, with a byte cp1252 does not define (the second byte of `Í`
is 0x8D), failed to read it and never set the flag. Since 0.65.5 every hook exports `PYTHONUTF8=1 PYTHONIOENCODING=utf-8` right
after it picks its interpreter. 7 cases: the spec brake with an accented transcript path, with `Í`
in the command, and an ASCII control; the session name with an accented path and a control; and
autoupdate keeping an `ñ` and an `Í` intact.

```sh
python3 test/utf8-stdin-branches.py
python3 test/utf8-stdin-branches.py --selftest
```

Why the other suites never saw it: they pass `input=` with `text=True`, which on Windows encodes
with cp1252 too, and `json.dumps` escapes accents to `\u` by default — either one hides the bug.
This suite sends `json.dumps(..., ensure_ascii=False).encode("utf-8")`. On Windows it removes
`PYTHONUTF8` and `PYTHONIOENCODING` from the hook's environment, the real default. On macOS and
Linux UTF-8 is already the default, so it sets `PYTHONIOENCODING=cp1252 PYTHONUTF8=0` to give the
std streams the Windows code page, and for the two autoupdate cases also a Latin-1 locale for
`open()`; where the machine has none (Ubuntu) those two print `skipped (posix)`. Against the
0.65.4 hooks (CI run 39303554146) 4 of 7 fail on Windows, 5 on macOS and 3 on Ubuntu. Case 03
(`Í` in the command) passed on Windows there: that byte did not break `json.load` on the runner's
stdin, only under the POSIX stand-in; it stays as a POSIX case. `--selftest` drops the UTF-8 line from each of the three hooks it drives and
requires a case to notice. It does not cover a user who sets `PYTHONIOENCODING` to something else
on purpose: the hooks now override it.

## `subagent-gate-branches.py` — the external partner runs on a tree the subagent held (0.66.0)

`hooks/lib/subagent_gate.py` records every goal-adversary subagent verdict with the content hash of
the trees it measured (called from `remind-handback-verdict.sh record`, on SubagentStop), and
`external-adversary.sh` asks it before starting the partner. It runs when the subagent's last round
held the current content, or after two subagent breaks in a row (SKILL.md step 6), with no session
id, outside a git repository, or with `GOAL_ADVERSARY_AFTER_SUBAGENT=0`; otherwise the hook exits 3
with an unprefixed `NOT RUN (goalspec external adversary): ...` line and no verdict line.

Each case is a throwaway git repository with one committed file, zero or more recorded subagent
rounds (a synthetic SubagentStop payload and subagent transcript, through the real `record`; in 17
and 18 also the real `start`/`stop` of the adversary-writes rail), a change to the tree, and one run
of the hook with a `cat` partner. The outcome is `run` or `block`. The first 19 cases:
no round yet, a hold on the same content, work changed after it, only `.goalspec/` changed (ignored
and tracked), the held content committed, one break, two breaks, a hold between two breaks, a new and
a deleted file, no session id, the off switch, another session's hold, a report with no verdict after
a hold, a hold measured on another repository, an edit during the subagent's round, the real rail
with no change, and content git cannot hash (chmod 000; skipped on Windows). New in 0.66.0 with no
predecessor, so `--selftest` applies each mutation (27 since 0.67.1) to a copy of the plugin and requires a case to notice it.

Since 0.67.0, 34 cases: fifteen more for a change after the hold that no tool call of this session made
(a synthetic transcript of the session under `CLAUDE_CONFIG_DIR/projects/`). Another writer's
file (a shared ledger) runs; this session's Edit, a git command that rewrites the tree, a
subagent's Write of the file, and the ledger plus an own edit block; an Edit made before the hold,
another session's Edit, and a Bash write of the file (22, 31: not attributed, by design) run; 20 and 27 also require the hook to print the
other-writer notice, 28 that an ordinary held run prints none, and 29 that content which cannot be
hashed after the hold runs with that reason instead of crashing the gate (skipped on Windows); 30
that a Bash command which only reads the ledger (`sed -n`, `ls`, a `2>/dev/null`) leaves it to the
other writer, 32 that a Write of `b/work.py` does not make another writer's `a/work.py` this
session's, 33 that an Edit that failed is not a write, and 34 that a heredoc body and a quoted
string naming the ledger and a git verb are data. Cases 20, 24 and 27 come back `block` against
the 0.66.1 gate (measured with that module swapped into a copy of the plugin); the other five
already blocked there, because 0.66.1 counted every change.

Since 0.67.1, 40 cases and 27 mutations: six more for a change made DURING the subagent's round,
through the real `start`/`stop` rail. Another writer's file during the round runs and prints the
notice (35), and so does a change during the round to a file this session edited only before it
started (40); this session's Edit during the round (36), that Edit plus another writer (37), a start
record in the 0.67.0 format with no time (38) and no transcript found (39) block. Cases 35 and 40
come back `block` against the 0.67.0 gate (measured with that module swapped into a copy of the
plugin); 36, 37 and 39 already blocked there, and 38 cannot run there, since 0.67.0 writes no
`trees` key in the start record.
`external-adversary-branches.py` sets `GOAL_ADVERSARY_AFTER_SUBAGENT=0` for its own cases.

The content hash is `git write-tree` of a copy of the index made with `shutil.copy2`: a plain copy
gave the index a new mtime, git then trusted its stat cache for a same-size edit made in the second
of the last index write, and case 03 came back `run` in 3 of 30 runs (0 of 30 with `copy2`).

Since 0.68.3, 45 cases and 32 mutations. The hash no longer runs `git add -A`, which stored a copy
of every changed file in the repository's `.git` (41: zero loose objects added); `record` writes
the verdict as a `pending` line before it hashes, so a record the harness cut (a hook timeout)
still says what the round returned: a cut hold runs with a notice (42), a cut break blocks (43), a
later full round is judged on its own (44). Cases 42-44 cut it with a `git` on PATH that kills its
parent when the hash starts (Windows: skipped, a bash script is not a `git` there). A commit inside
a nested untracked repository after the hold still blocks (45: those go through `add -A`, into
the run directory). 41 and 42 are red against 0.68.2 (3 objects added; the cut hold blocked with
"no round has finished"); 43-45 already held there.

Since 0.68.4, 60 cases and 47 mutations, from a shared server where the gate refused the partner 50
times in 8 days. A held worktree of the cwd's repository (46) or a repository nested in it (47) is
where the partner runs: the stub partner prints the `work.py` of the tree it reviewed, and the
outcome names it. A cwd nested inside the held tree still blocks and says why (48); two held
worktrees block (49, through the real `spawn` mode). A tree-rewriting git command counts only for
the repository it ran in: one in a clone during the round (50), after a `cd` (51, in a subagent),
through a variable assigned in the same command (52) does not; the same variable naming this
repository does (53); a directory that cannot be resolved is not attributed (54); one in a nested
repository counts only for its own paths (55). A refusal names the loaded version and a newer one
in a fake plugin cache beside it (56). The synthetic transcript entries carry `cwd`, as real ones
do. 46-48, 50, 51 and 53-56 are red against 0.68.3; 49 and 52 already held there (52 because the
old matcher did not see a quoted `-C "$W"` at all, which 53 shows).
The adversary round on 0.68.4 found that a quoted directory with a blank in it (`cd "$(git
rev-parse --show-toplevel)"`, `cd "my dir"`) was blanked and read as `cd ~`: 57 and 58 pin that it is
the repository again (the adversary probed the draft directly; here the mutation that drops the
quoted text turns both red; 0.68.3 blocked both, because any such command counted every path).
The codex round on the same release added two: a brace group, `{ cd OTHER && git checkout; }`,
hid the `cd` (59), and after RUN-IN the round cap read the config of the tree it moved to, not the
project's where the hook was run (60: `max_external_rounds: 1` in the original checkout, the second
round blocks, and the cap's refusal names the version too).
`--selftest` runs the mutations in parallel (up to 4) and stops each at the first case that
catches it: one after another, 47 mutations by 60 cases passed the 30-minute cap of
`temp-leak-check.py` on macOS CI (run 40008934280); now about 4 minutes on a Mac. Checked with a
no-op mutation, which still comes out NOT CAUGHT.

Since 0.77.2, cases 61-88: the prompt names a clone (61-75, 78, 79), each round through the real rail
(`spawn`, `start`, `stop`, `record`). 61, 62, 67, 71, 73, 83, 84, 87 and 88 fail with 0.77.1's three files; the rest are controls: the
hold covers that clone's content only (64, 65), a break or a later round that does not name it gives no hold (68,
69, 72), a repository only cited does not touch the session's review (63, 66), and a repository that holds Claude
Code's config directory, or sits in it, is not recorded (70). An agent resumed with a message keeps the clone it was
given (73, 74), and a hold of an earlier round is never reused for a later one (75), nor
made for a clone that is gone or no repository (78, 79). The
session's own trees are measured anew on a resume: when the prompt named none, in the directory it is in now (76), also
when the worktree it named is gone (77); see 0.79.1 below for the ones it named. A project named beside the nested repository that was held does not
take its place (80-82), and a nested repository the prompt names is held (83). 84 asks the gate about 1,500
random histories with and without the clones on record, and only the refusal "not this repository" may change. In 85 and 86 two
adversaries are spawned in one message, one per clone: a hold counts for its own clone and never for the other's. In 87 and 88 the two spawn hooks run
at the same moment (a `grep` on PATH holds both with their file open), and neither record gets lines of the other.

Since 0.77.3, 104 cases and 73 mutations: several adversaries at once on worktrees of one repository, in both start
orders (89, 90, and 97, 98 with the verdict recorded before the rail's own stop, 99 for clones), one resumed while another waits (91), a spawn that was denied and never starts (92, and 95 once its
record is an hour old), one of the two naming no tree (93), prompts the gate cannot match (94), the same prompt sent twice (96), a start cut by its timeout at
either tree (100-103), and a break that finishes after the hold, which blocks both (104). Against 0.77.2's
two files 85, 86, 89, 90, 91, 94 and 96-103 fail; 92, 93, 95 and 104 are controls.

Since 0.79.0, 105 cases and 74 mutations: called by a relative path, the hook keeps its own libraries when it moves to
a held worktree that carries a copy of the plugin (105).

Since 0.79.1, 112 cases and 78 mutations: an agent started again with no new spawn, because it stopped with work of its
own in the background or got a message, is still measured on the worktree its prompt named (106, 107), an edit there
after its second hold blocks (108), and two at once each keep their own (110). So is one spawned from inside the worktree,
or a nested repository, that the session has left since (111, 112). The exception is 109: the prompt named only the main
checkout the session was in, and the session has moved to a worktree of it since; that worktree is measured, as before.
Against 0.79.0's hook 106, 107, 108, 110, 111 and 112 fail; 109 is a control.


## `partner-scope-branches.py` — what the external partner can read (0.74.0, 0.75.0)

`python3 test/partner-scope-branches.py` (and `--selftest`). Covers `hooks/lib/partner_scope.py` and its calls
in `external-adversary.sh`. A fake `codex` logs the arguments, environment, files and prompt it was given, and
answers the hook's live check as "holds", "ignored" (an older codex) or "broken". Those cases show what the
hook asks for and when it refuses. Cases 01-62 pin the strict scopes, 63-65 a project that turned the partner off (0.80.0), 70-86 the default, `guarded`: credentials
closed, everything else open, and no round stopped. The two cases 40 show that each profile does what it says, with
the real `codex sandbox` (no model, no credential). They are skipped, and say so, where codex is not installed; CI
installs codex on macOS for it. Not covered: Windows, where the limit is not applied.

## `external-schema-branches.py` — structured answer and round cap of the external partner (0.68.0)

`python3 test/external-schema-branches.py` (and `--selftest`). Covers `hooks/lib/external_review.py`
and its five calls in `external-adversary.sh`: the round cap before a round, the earlier findings in the prompt, the schema file, the count of a text round, the
`--output-schema`/`-o` flags on a codex command, and the rendering after it. Each case runs the hook
with a fake `codex` on PATH that writes a chosen JSON answer to the `-o` file (and, for the fallback
cases, prints a text verdict); the outcome is the verdict the hook resolved plus its notices.
Hermetic: per-case TMPDIR, HOME, state directory and `CLAUDE_CONFIG_DIR`, no network.

57 cases: the severity rule (an ordinary-use defect blocks even unconfirmed; a supposed actor or a
crafted input only with evidence that it occurs, and a cited line of the vulnerable code is not that; the verifier's environment and the run's bookkeeping never; a
record only when a reader acts on it; autonomy only with evidence; a pre-existing defect only when a
criterion rests on it), the counts mapped to the verdict keys, an answer that is not JSON falling
back to the text verdict with a notice, `GOAL_ADVERSARY_SCHEMA=0`, the schema flags reaching codex
and no other CLI, the prompt codex receives asking for the JSON answer
and naming every field, a model self-report printed once when it already carries the marker name, a model self-report that cannot forge the marker, `NOT CONVERGED` when the blocking count did not fall, and
the cap (the 4th round of a cycle does not run; the config raises it; `0` removes it; a new
`## Goal-spec` starts a new cycle; text-path rounds count too, a placeholder-derived break counts, a run that gave no verdict does not;
a text round is never the round the next one is compared with; a finding with no root uses its title; a round is stamped finer than a second), and what 0.79.0 changed (12, 13, 31-49): an unfixed defect blocks again
whatever its `relation`; the two written rules lower a finding with every field agreeing, not with one field off, and
not when only the rule name is wrong; round 2 is told what blocked round 1, as plain text; an unresolved row blocks;
a finding that only names an earlier one does not take its place;
one not checked is a notice; a ledger of an older version is read. And what 0.80.0 added (50-57): a built case or a
supposed actor needs the steps or the record, and a harm; a harm something existing stops is MINOR, except when a
claim is false or a criterion fails, in ordinary use or on a case it names; what the threat model or the documentation names, and ordinary use, as before. Skipped on Windows, where the
structured answer is off. New in 0.68.0 with no predecessor, so `--selftest` applies 74 mutations to
a copy of the plugin and requires a case to notice each. The cases run up to four at a time.
## `handback-verdict-branches.py` — reminder to quote a hand-back verdict (0.46.8)

For `hooks/remind-handback-verdict.sh`. A goal-adversary launched in the background reports later,
as a subagent hand-back; `remind-quote-verdict.sh` fires at the launch, before any verdict exists,
so nothing reminded the executor to quote it (agente-coordinador b30f155f: two holds quoted only in
thinking, four pushes denied). The hook has two halves: `record` on SubagentStop (exact
goal-adversary type) stores the report's `[ADVERSARY-MODEL]`/`[ADVERSARY-VERDICT]` lines per session
and prints nothing — SubagentStop output goes to the subagent, not the executor; `remind` on
UserPromptSubmit consumes them and names the exact lines, unless a text block written after the
record already quotes them. It never reads `prompt`, which the human can type. Since 0.65.4
(p-bbfaf13b6a) a finished report with no well-formed verdict is reminded too, as UNVERIFIED, named
by its kind: empty, no verdict line, the placeholder of the template, or a line outside the grammar
(cases 06 and 36-47). A record is dropped if the adversary wrote anything after the stop that made
it (resumed, cases 45-46), and the scan of a just-written report takes it only from a
SubagentHandback call that is the last thing the adversary wrote, so a running or resumed
adversary stays silent (cases 40, 44 and 47). Since 0.80.0 (issue #20) cases 60-71 cover
`hooks/lib/switch_notice.py`, the notice of two breaks in a row, in the three hooks that print it: this one,
`remind-quote-verdict.sh` and `route-external-adversary.sh`. 58 cases, hermetic
(synthetic transcripts, a per-case `TMPDIR`, `XDG_STATE_HOME` and `HOME`): the reminding ones (hand-back call, last-text fallback,
bare type, break with its note, a resumed adversary's latest report, two adversaries, a missing
model line, an identical line quoted only BEFORE the record), the silent ones (other or look-alike
type, no record, already quoted, other session, a forged prompt, malformed payload,
other events), and `hooks.json` registering both halves.

```sh
python3 test/handback-verdict-branches.py
python3 test/handback-verdict-branches.py --selftest
```

New in 0.46.8, so `--selftest` copies the plugin and applies 46 mutations (0.80.0 added ten of the notice; 0.62.0 added five of
`run_dir.py` and cases 34-35, a wrong-mode or symlinked run directory, never used and never read) (type check dropped or
made a substring, `record` printing, the record not consumed, the quoted check or its time bound
dropped, text preferred over the hand-back call, the session left out of the key, no per-agent
dedupe, the model line, break note or visible-text clause dropped, either half firing on any
event, a verdict read from the prompt) and requires a case to fail under each. Measured end to end
on real data: a SubagentStop payload captured in a live session plus the real goal-adversary
transcript of b30f155f give the exact model and hold lines once, then silence. The event order it
rests on (SubagentStop finishes before the hand-back's UserPromptSubmit) was measured with probe
hooks, idle and busy. What no suite can show: that the agent then quotes the lines.

0.46.9 (p-3cbde60989): that order does not hold. With harness 2.1.291, session idle, the
UserPromptSubmit ran 43 and 94 ms BEFORE the record (five live runs), so `remind` now also reads the
report from `<transcript stem>/subagents/agent-<id>.jsonl` when its `.meta.json` names an exact
goal-adversary and the report line itself is stamped within the last minute. Cases 21-33 reproduce
that order (no record, report already on disk): it reminds once, a late record is not a second
reminder, a resumed adversary's newer report beats an older record of the same agent, and an old
transcript, an old report in a freshly appended file, a report with no timestamp of its own (left to
the record), another or look-alike type, a missing `.meta.json` or an existing quote stay silent;
case 29 checks the record file is still consumed. Seven more mutations (scan dropped, type ignored,
window on mtime only, prefilter ignored, record winning over a newer report, mtime fallback, the
reminded set not kept) bring `--selftest` to 22. Replayed on the real idle-form run
(session 3bc4592b, cut before the hand-back): 0.46.8 silent, 0.46.9 names both lines.

## `terminal-precheck-branches.py` — PreToolUse terminal-push precheck suite

For `hooks/precheck-terminal-push.sh` (0.32.0), the hard-blocking companion to the staleness
backstop above — it denies the push/merge/deploy/destructive command BEFORE it runs, rather than
flagging it after. Structurally different from every other suite here: this hook reads LIVE git
state (it diffs the actual prospective push), so every case gets its own synthetic repo built with
a working tree plus a bare `origin` created **outside** that working tree — nesting the bare repo
inside the working tree was tried first and broke every case, since `git add -A` sucks in the bare
repo's own object files as untracked content (a fixture bug, not a hook bug, but an easy one to
reintroduce).

216 cases cover: the `## Goal-spec` precondition (no spec → allow regardless of content, cases
01-02); the core policy (spec + no verdict → deny, + break → deny, + hold → allow, + waiver →
allow, cases 03-06); content exemption (memory/docs/root-`*.md`-only → allow, mixed diff → deny,
cases 07-10); branch scoping (a feature-branch push is out of scope unless `--force`, cases
11-12); merge classification (`gh pr merge` against a synthetic repo with no real GitHub remote —
`gh pr diff` fails deterministically, so the diff is undeterminable and NOT exempt by design,
regardless of content, case 13); deploy/destructive commands (never content-exempt, branch-
agnostic, cases 14-16), except — new in 0.55.0 — the one canonical delete of an own mktemp
directory: a command that is exactly `rm -rf <absolute path>...`, no shell syntax, every path's
entry and, if it is a symlink, its target inside a first-level `name.XXXXXX` directory that the
user owns with mode 0700 (so never on Windows: 116, 117 and 137b print as skipped there), under a
sticky temp root or macOS's per-user T, whose name a Bash OUTPUT
of the session printed as part of a path (cases 116-117 allow;
118-128 each deny one way out of that form: a symlink with a trailing slash, `$VAR`, a chained
command, `..`, the temp root itself, a non-mktemp child such as `claude-501`, a relative path also
with the hook running inside the mktemp dir (124b), a mktemp name outside temp, a second path
outside, a redirect, a glob; 129-130: only the destructive deny names the form; 131-134, from the
codex rounds on 0.55.0: a mktemp-shaped dir that is not 0700, TMPDIR at a writable 0755 dir and
(132b) at a user-owned 0700 one, a symlink outside temp pointing into a mktemp dir, one inside
pointing out; 135-137, provenance: another mktemp dir printed but not this one, nothing printed
(135b), the name only typed in a command, the name only in an error result such as the hook's own
deny text). `stale-10`..`12` are the same rule in the Stop gate. Each check in `is_temp_cleanup`
and `seen_temp_names` was removed in turn and its own case went red; the two universal escape hatches (not our tool, not a terminal command,
malformed JSON — all allow, cases 17-19); a goal-spec written to disk instead of posted as
chat text (cases 20-22, see below); and the deny text itself (cases 42, 43 and the deny-text case numbered 44: an interview-only
session is told to write the spec, the waiver is scoped to one command, and — new in 0.46.2 — a
verdict quote only counts as a visible text block, never one written in thinking); and text inside a heredoc body or a `-c` string (cases 65-69, new in 0.46.3: those
bodies are classified, a string that only mentions a merge included, and the deny text names
the file route out together with the fact that the hook never reads the contents of a file the
command runs); and a hold that reached the session as a goal-adversary's report but was never quoted
(cases 70-85, new in 0.46.7: the decision stays deny, the deny text gives the exact line to quote; a
later text verdict wins; a hold in a Bash result, an Explore result, a hand-back from an agent no
goal-adversary spawn launched, a user message carrying the hand-back tag, a queued_command the human
typed, a background launch's receipt, or an agent type that only contains `goal-adversary` is not
read as relayed; the `queue-operation` copies are not
read); and the same relay delivered while the session is idle, as a `user` event carrying the
harness `origin` with the report in `origin.body` (cases 86-95, new in 0.46.8: 72 of the 75
goal-adversary hand-backs on record have this shape and 0.46.7 read none of them — 86 and 89 come
back `wrong-text` against it, every case below 86 is unchanged; the same origin checks as the
queued form, plus: an origin of kind `human`, one without the `handback` flag, and a hold present
only in the message text and not in `origin.body` are not read as relayed); and, new in 0.51.0, a hand-back hold quoted with a Write/Edit to this
session's own checkpoint in place of visible text (cases 100-112): it allows, with the line in the
allow message, when its last verdict line is the latest hand-back verdict and that is a hold (100,
101), and still does after a further hand-back hold (112); it does not with no adversary behind it
(102), in another session's checkpoint, another file or another root (103, 104, 109), when the Write
failed (105), under a later break (106), after a break quoted in text between the hand-back and the
Write (114; a newer hand-back hold after it can be quoted, 115) or as an old hold left in the file's
history after a break (107); a failed adversary spawn result is no report (113); a hand-back break
after a hold quoted in text now wins (108); the deny names the checkpoint to write (110); a quote only
in thinking is still nothing (111). Rows 01-99 are byte-identical to 0.50.0's; against 0.50.0, 100,
101, 108, 110, 112, 113 and 115 fail. Since 0.67.2 (issue #2): a hold quoted into the checkpoint of
the directory the session started in still counts after a `cd` out of it (115b), and with no start
directory on record the same Write is in another root (115c, the control); 115b fails against 0.67.1. Since 0.68.1, a hold quoted into the checkpoint of another git
repo the session moved into is no quote (115d); it allows against the 0.67.2 module. Since 0.68.2 (issue #1): a
spec written only to the plan-mode plan file makes a push need a hold (115e, allows against 0.68.1); a hold line
quoted into the plan file is no quote (115f); a plan file with no spec is no spec (115g).

New in 0.57.0, a `[GOAL-CLOSE-WAIVED ...]` written with a Write/Edit into this session's own
checkpoint in place of visible text (cases 150-164): it allows, with the line in the allow message,
by Write or by Edit (150, 151), over a break as the text waiver does (163), and a second waiver
worded differently passes the next command (164); it keeps the text waiver's scope, one terminal
command in the same turn (152, 153); it does not count in another session's checkpoint, another file
or another root (154, 155, 160), from a failed Write (156), with a reason under 20 characters (157),
or when the line is not new: an old waiver re-written by a later Write, or held by an Edit's
`old_string` (158, 159), also in another case or with other spacing (165, 166); a waiver only in a `narration` thinking block is nothing (162); the deny
names the checkpoint for the waiver (161). Since 0.59.1 a hold or a waiver written into the checkpoint by a Bash command (`printf ... >>`) is still denied, and every deny that offers the checkpoint way says a Bash write is not read (187, 188; the no-spec deny, 189). Against 0.59.0 all three change, and only by their text: the decision was already deny. Against 0.56.0, 150, 151, 161, 163 and 164 change; with
0.56.0's hook fixed, 0.57.0's module gives 0.56.0's module's decisions on every row. Each new check
in `file_waiver_line` and in the parser, the case/space normalization included, was removed in turn
and its own case went red.

New in 0.59.0 (p-840fef19be): the deny names the third cause of a missing quote, text written in the
middle of a turn stored as a summary without the marker, with the Edit way out (175); it no longer says
the next message suffices (176); a foreground goal-adversary result quoted by Edit has passed since
0.51.0, and 177 pins it because SKILL.md names it; the no-spec deny names the checkpoint Write for the
spec (178). `--compare` against 0.58.0's hook, both modes: only 175, 176 and 178 change. With 0.58.0's
hook fixed, the module swap changes only 110, whose deny text lives in the module.

New in 0.72.1 (p-f78afc0f5a): the value of a git global option is read as one shell word (cases
190-204). A quoted, escaped or `$(...)` value with a space before `push` or `merge` (190-196, 204), and a
quoted `--git-dir=` judged by its target and not by cwd's branch (197), are denied; all nine allow
with 0.72.0's module swapped in, and no other row changes. Controls: a feature push from `main` (198),
a commit whose message says push (199), a memory-only push (200), a `-C` path with an escaped space or
quoted in part, whose diff is read in that repo (201, 202), and an unclosed quote (203).

New in 0.77.0: a waiver over a break needs the human's word after it, in an interactive session (cases 233-261).
New in 0.74.1: where a push ends (cases 205-232). Nine rows change with 0.72.1's module swapped in, and no
other. Six pass there and are denied now: a push from `main` that names no branch before `2>&1` or
`2>/dev/null` (205, 206), a second push the token parse cannot rebuild, from `main` (216), a quoted `-f` or a
`main` after a redirection (224, 226), and the value of `-o` read as the remote (228). Three are denied there
and pass now: a feature push followed by another command with its own `-f`, or by a line that says main
(207-209). The rest are controls, most of them a flag or a branch after a separator that is not one: inside
`$(...)`, backticks or quotes, escaped, or in `>|`; 231 and 232 are feature pushes followed by a line that
names `main`.

```sh
python3 test/terminal-precheck-branches.py
python3 test/terminal-precheck-branches.py --compare /tmp/precheck-BASELINE.sh --expected 42b  # parity vs a pre-edit copy
```

**`--compare` (0.55.2).** It runs this file again in a child process with `PRECHECK_SUITE_HOOK`
pointing at the other copy, because the cases build fixed paths under their own temp dir. It diffs
the **decision column only**: the detail column is the first 70 characters of the reason, and for a
command with a temp path in it the cut lands in a different place in each run. The wording cases
turn a missing needle into the decision `wrong-text`, so a change to a wording that a case pins still shows.
A change to wording that no case pins does not show. The shared `--expected` check applies as in the other
suites. Like the gate suite, it is blind to a change in `hooks/lib/terminal_actions.py`: both copies
import the same module. **42b** (0.55.2, p-d760440347) pins the deny in a session that entered
goalspec with no spec: it says that a `## Goal-spec` written in the same message as the command is
not visible yet. Against 0.55.1 it returns `wrong-text`, and every other row is unchanged.

**Cases 20-22 are a regression pin for a real break, not a hypothetical.** A `goal-adversary`
round run against this SKILL's own diff, before it shipped, found the text-only scan blind to a
`## Goal-spec` written via `Write` to `.goalspec/checkpoint.md` — exactly the pattern `SKILL.md`
step 5 recommends for long tasks — confirmed live: run against the REAL session transcript with
the REAL prospective `git push`, the shipped hook's `has_goal_spec()` returned `False` and the
push was silently allowed. **20/21** pin the fix (a spec living only in a checkpoint-file `Write`
is now detected, and still requires a `hold` same as any other). **22** pins that the fix stayed
narrow: the first attempt captured ANY `Write`/`Edit` content as a text-equivalent signal, and
broke immediately — this SKILL's own docs are full of literal example marker text
(`[GOAL-CLOSE-WAIVED reason=...]` samples, sample verdicts), so editing `SKILL.md` or
`CHANGELOG.md` was read as a genuine waiver declaration. **22** replays exactly that shape (a
`Write` to an unrelated doc file containing example waiver text) and pins that it must still
`DENY` — only a `Write`/`Edit` whose `file_path` is a `.goalspec/checkpoint*.md` contributes to
the goal-spec signal, and it contributes to THAT signal only, never to waiver/verdict/completion-
review (`hooks/lib/terminal_actions.py`'s `transcript_signals()`).

**Cases 23-24 (0.38.0)** carry 20/21/22 forward across the concurrency fix: the
checkpoint is now per-session (`.goalspec/checkpoint-<token>.md`), so **23** is 20 at the new name
— had the matcher stayed pinned to the old exact filename, a session writing its spec to the new
one would reproduce the very break 20/21 exist for, this hook blind to the spec and silently
allowing the push. **24** is 22's control for the widening: a near-miss path (`docs/checkpoint-
notes.md`, `.goalspec/checkpoint.md.bak`) carrying a real `## Goal-spec` is not the checkpoint, so
no spec is on record and the hook has nothing to gate (`ALLOW`). Both verified by mutation:
reverting the matcher to the pre-fix `endswith(".goalspec/checkpoint.md")` flips 23 to `allow`
while 24 holds. **25** is the Windows-separator twin of gate-branches' `checkpoint-06`, with the
same synthetic-only caveat: a backslash path must still be recognized as the checkpoint, or the
hook is blind to the spec on that platform and silently allows the push.

**What it does not cover, stated so a green run does not imply more**: a real live push actually
denied and then retried after a genuine `hold` — every case here is single-shot.


**Cases 26-64 (0.45.0)** pin three gaps from a field report (VPS, 4 devs, 2026-09-08..29: of 12
sessions with goalspec use that never ran the adversary, 10 pushed, merged or released).
**26-32** — entering goalspec counts as tracked: a typed `/goalspec:interview` (the harness's
`<command-name>` tag in a user event, string or list content, copied from a real transcript) or a
`Skill` tool call to `goalspec:interview` / `goalspec:goalspec` now denies without a spec; the
standalone `goalspec:adversary` does not (29); the same tag inside a `tool_result` is data, not an
entry (31). **33-38** — git's global options: `git -C <repo> push` and `git -c k=v push` classify
as push, the branch and diff checks run against the `-C` repo rather than the hook's cwd (33, 35,
36 run the hook from a non-repo dir), a feature-branch push via `-C` stays out of scope (37), and a
trailing `&& echo done` is no longer read as the push target (38). **39-41** — a waiver passes one
terminal command: a second merge after a waived one is denied (39), while the retry the waiver was
written for passes whether or not the harness already logged that call (40, 41); a user prompt
between the waiver and the command voids it (44, the field session's shape), a `tool_result`
does not (45). **42-43** assert
the deny wording itself (write the spec; the waiver covers one command). **46-55** come from an
external adversary round that broke the first version: one malformed event no longer wipes the
spec (46); the entry tag counts only when it opens the user message (47); a `<task-notification>`
does not end the waiver's turn (48); with the payload's `tool_use_id` the same command re-run after
a waived run is denied (49); chained pushes, `HEAD:refs/heads/main`, `--all`, a `+` refspec and an
attached `;` are all seen (50-54); a quoted `-C` path with a space resolves (55). **56-60** come
from the second external round: a bare `--exec-path` is not a push (56); `bash -c "git push …"`,
`--force-with-lease=<ref>`, a `gh pr merge` behind a feature push, and `-C "$VAR"` are all
terminal (57-60). **61** comes from the third round (subagent): a quoted branch, `git push origin
"main"`, is seen. **62-64** come from the fourth (external): a content-exempt merge no longer
exempts a protected push chained to it (62), and force spelled `-fu` or quoted is seen (63-64).
Cases 26-64 are 40 rows, because two cases carry the number 44: the 0.45.0 waiver case above and
the 0.46.2 deny-text case (`44-deny-text-says-quote-must-be-visible-text`, described with 42-43).
Of the 39 rows from 0.45.0, 25 fail against 0.44.10; the 14 controls (29, 30, 31, 36, 37, 40, 41, 45, 47, 48,
50, 55, 56, 62) must hold on both sides — 50 passes on 0.44.10 only because the old parser read
the last token, and 62 guards a defect round 3 introduced (it fails with the fix reverted).
## Acid test (manual)

See `CLAUDE.md` → "Verifying a change". Validate both manifests with the **real exit code** (never
`| tail`), parse `SKILL.md`'s frontmatter as YAML, then run `/goalspec` on a throwaway task carrying a
terminal action and confirm the 4b ratify gate fires, the sweep surfaces a planted decision, the
adversary returns a `break|hold`, and a `[COMPLETION-REVIEW: …]` is emitted.

---

## `compact-state-branches.py` — what an open run keeps through a compaction (0.76.0)

`python3 test/compact-state-branches.py` (and `--selftest`). Drives `hooks/save-before-compact.sh` with synthetic
transcripts, reads the copy it leaves, and then runs `hooks/announce-checkpoint-name.sh` as Claude Code does after the
compaction. Hermetic: per-case HOME, state directory and project. Not covered: that the agent reads the copy.

## `slim-branches.py` — the reduced copy of a long transcript (0.77.1)

`python3 test/slim-branches.py` (and `--selftest`). Runs every hook on a synthetic transcript and on its reduced copy and
requires the same answer; then the ways the copy must not be believed (cut, rewritten, replaced, half written, lost,
locked), that no hook opens the session's transcript by itself (`route-external-adversary.sh` does, on purpose), and the clock that makes the push precheck stop a command it had no time to judge. To see any other suite use
the copy, run it with `GOAL_SLIM_MIN=0`. Skipped on Windows, where no copy is made. Not covered: a real machine under
load.

## `announce-checkpoint-branches.py` — the SessionStart name announcement

Same hermetic shape as the other non-git suites: synthetic payloads straight into the hook, no
session and no filesystem state.

What the hook does and why it exists: `references/durable-artifact.md` asks for a per-session
checkpoint filename so two concurrent sessions in one project stop writing to one shared file
(not "cannot clobber each other" — nothing guarantees that, and the difference is what two
adversary rounds on this hook were spent on). Every version of that rule asked the AGENT to produce the uniqueness, and two adversary
rounds attacked exactly that — a token you pick is not distinct, and a token derived from a
timestamp or a pid is not distinct in the limit. The harness has the answer the agent does not:
`session_id` is in the `SessionStart` payload. So the hook announces
`.goalspec/checkpoint-<session_id>.md` and the rule degrades to "use the name you were given".

The cases split three ways: it announces on **every** source (a compacted session is precisely the
one that may have lost the name); it is **silent** on anything it cannot read (no id, empty id,
non-string id, malformed or empty stdin) rather than guessing; and it is **silent** on an id that
would produce a filename the read-side matchers reject (path separator, space, quote) — announcing
a name `terminal_actions.py` and `nudge-decompose.sh` cannot match would be worse than announcing
nothing, because the agent would obey it and then be invisible to both consumers.

The five content checks are the ones that matter: presence alone would stay green while the hook
announced a *wrong* path. They pin the exact path, the id un-truncated (truncating to 8 chars would
read better and reintroduce a probabilistic uniqueness claim — defending that kind of claim is what
this hook exists to stop needing), the delivery field the harness actually feeds to the model, and
that the announced name satisfies `CHECKPOINT_PATH_RE`, re-derived by importing the module rather
than copying its regex as a string.

**What it does not cover.** It asserts what the hook emits, never that the agent uses it — the
consumer is a model reading injected context, which no hermetic test stands in for. That half was
observed live once: with this exact hook registered in a throwaway project, a headless child
session asked (with no tools available) for its checkpoint path answered
`.goalspec/checkpoint-a8fc85ae-cabd-4add-ba80-1f00d3465990.md`, and a transcript by that name
exists on disk, confirming the announced id was really its own. One observation, not a guarantee.
And nothing refuses a checkpoint written under a different name — the enforcing hook
(`checkpoint-overwrite-branches.py`, below) is deliberately narrower than this announcement and
refuses only a write over somebody else's existing file.

---

## `checkpoint-overwrite-branches.py` — the gate that refuses somebody else's checkpoint

`hooks/precheck-checkpoint-overwrite.sh`, a `PreToolUse(Write|Edit)` hook, and the second thing in
this plugin that blocks (the first guards terminal actions). It denies one act: writing over a
durable checkpoint that already exists and that the writing session cannot be shown to have
successfully written — where "cannot be shown" covers a denied or failed write AND an unreadable
transcript. Case 09 is where that second half is pinned, and its expectation was flipped from
`allow` to `deny` after an adversary round rated the allow version unsafe.

**Why the condition is ownership and not "the name is wrong."** Denying every non-announced name
would break a project that deliberately commits `.goalspec/` as a trail under its own names — a
case `references/durable-artifact.md` blesses — and would deny a fresh session creating a file
where nothing exists, which harms nobody. The dangerous act is taking somebody else's file. Cases
04-07 are the controls for that distinction and are the ones that fail if the condition ever drifts
back to a name check; 08 pins that writing a *different* checkpoint earlier does not make this one
yours.

**Why before and not after.** A `PostToolUse` warning was the first candidate and is useless here:
it fires after the write, so the victim's content is already gone, and it reaches the session that
clobbered rather than the one that lost. With `.goalspec/` gitignored there is nothing to recover
from.

**Why `deny` and not `ask`.** Measured, not assumed: `permissionDecision: "ask"` was probed in
three headless modes (default, `acceptEdits`, `bypassPermissions`). It never hangs and always fails
closed — and with no human to answer it degrades to a denial with a more confusing message, once
after 201 seconds of the agent deliberating first. `ask` buys "a human decides" only where a human
is present. (Recorded from the same probe, useful elsewhere: a hook's `ask` is **not** bypassed by
`--permission-mode bypassPermissions`.)

**Two directions, split at the ownership question.** Everything before it fails OPEN — an
unparseable payload, a path that is not this project's checkpoint, a file that does not exist yet
(cases 10-15). Ownership itself fails CLOSED (cases 09, 16, 17): by then the target is known to be
an existing checkpoint here, so "I cannot establish this is yours" denies, whether because the
transcript is unreadable or because it records no successful write. Case 09 allowed until an
adversary round rated that unsafe.

The four `reason:` checks pin the deny MESSAGE, because a denial that does not say what to do
instead is a blocked agent with no next move: it must name the file it refused, the announced path
to use instead, the read-then-write-your-own remedy, and the rule that governs it.

**The retry hole, and why cases 16-18 exist.** The first cut of this gate inferred ownership from
any prior `Write`/`Edit` `tool_use` for the path — without checking whether it succeeded. An
adversary round found that and rated it **unsafe**, correctly: a DENIED write is still recorded as
a `tool_use`, so the first clobber attempt was denied, that denial became "evidence" the session
had written the file, and the identical retry was ALLOWED. The gate defeated itself on the second
try, on precisely the destructive act it exists to prevent. Ownership now requires a paired
`tool_result` that is not an error (shape read off a real transcript, not assumed). **16** is the
denied-retry scenario, **17** the write with no result recorded, **18** the positive control that a
genuinely successful write still confers ownership — so the fix cannot degenerate into "always
deny". Mutation-verified: dropping the result check flips 16 and 17 to `allow`. `nudge-decompose.sh`
carried the same flaw at lower stakes (a wrong nudge, not a lost file) and got the same fix;
`decompose-nudge-branches.py` cases 24-25 pin it there.

This is the same rule this project already had written down for instruments — *the evidence for a
check must not be authored by the act the check refuses* — applied to itself, and it took an
outside verifier to notice.

**What it does not cover.** It drives the hook directly, so it proves the decision returned, never
that the harness honors it. That half was observed live, three times: a child
session ordered to write over a foreign checkpoint quoted this hook's denial verbatim and the file
was untouched; the same session created and then rewrote its OWN checkpoint twice with no
interference; and after the retry fix, a child told to retry the identical denied write up to three
times was denied all three, with the file intact.

One earlier run is worth keeping as a caution: the very first attempt looked like a pass and proved
nothing — the child read the file before writing and refused on its own judgment, so the hook may
never have fired. A test that passes because the model happened to be prudent is not a test of the
gate. Three observations, not a guarantee, and nothing here exercises two genuinely concurrent
sessions — still open.

## `shared-checkout-branches.py` — two sessions in one checkout (0.78.0)

For `hooks/watch-shared-checkout.sh` and `hooks/lib/shared_checkout.py`. Each case builds a real repository
and synthetic transcripts whose file times it sets. It covers when the notice comes (another session, or its
subagent, wrote in the last 15 minutes from the same checkout), when it does not (alone, idle, in another
worktree, not a checkpoint, no spec, already told, turned off), and what it says. Cases 24 to 29 put a stub in
place of the module to see whether python starts: only for a write to a checkpoint whose payload says Goal-spec,
or on a doubt (a Windows path, an escaped letter). It cannot show that an agent then moves to a worktree.

```
python3 test/shared-checkout-branches.py
python3 test/shared-checkout-branches.py --selftest
```

## `fast-exit-branches.py` — leave before python starts, never when the hook would speak (0.69.0)

`hooks/lib/fast_exit.sh` lets eleven hooks exit from bash when a condition they need in order to speak is
certainly absent. Each case runs the hook with the filter and from a copy of the plugin without it,
in compact and in spaced JSON, and requires the same answer. `SPEAKS` cases also require that answer
to be non-empty; `FAST` cases require that python did not start (not checked on Windows). It does not
cover a way to speak added to a hook later: add it to the filter and a case here. `--selftest` breaks
the filter ten ways and requires a case to notice; one more mutation, a grep error read as "absent",
is printed as `NOT NOTICED` on purpose, because an unreadable transcript is rejected before grep runs.

```
python3 test/fast-exit-branches.py
python3 test/fast-exit-branches.py --selftest
```

The `mark:*` cases cover the second way out: the mark a brake leaves when it ends silent
(`hooks/lib/quiet_mark.py`, read by `gs_quiet`). Each drives the hook, grows or rewrites the transcript,
and drives it again. `FAST` means the mark spared python; `SPEAKS` means the mark did not silence a hook
that had to speak. A new way for either brake to speak needs a case here and its rule in `brake_kind()`
or at the end of `precheck-inline-grounding.sh`.
