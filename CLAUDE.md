# goal-forge / goalspec — project guide

Public Claude Code plugin marketplace repo (`github.com/vzert/goal-forge`) containing one plugin,
**goalspec**: a portable self-goal + independent-adversary methodology that turns a terse request
into a grounded, falsifiable goal-spec, verifies it with an independent adversary, and closes through
a fail-open completion gate. Genericized from a validated fleet pilot; zero-config; hardens the
built-in `/goal`.

Layout: `plugins/goalspec/` (skill + agent + hooks + config), `.claude-plugin/marketplace.json`,
`README.md`, `CHANGELOG.md`, `test/` (Stop-gate branch suite + the manual acid test).

## Release discipline (hard-won — do not skip)
- **Bump `plugins/goalspec/.claude-plugin/plugin.json` `version` on every release.** The install cache
  is keyed by version (`~/.claude/plugins/cache/goal-forge/goalspec/<version>/`); a push without a
  bump is never delivered to installed users. Keep `marketplace.json` `metadata.version` in sync.
- **Never `| tail` a `claude plugin validate`** — the pipe masks the exit code and a broken manifest
  ships silently. Check the real exit code, and parse the SKILL.md frontmatter as YAML (confirm
  `name`+`description` survive) before committing — a bare `: ` (colon-space) in the description
  breaks YAML and the skill loads with empty metadata (no auto-trigger).
- **Don't rename the plugin.** A rename breaks auto-update (it only bumps same-name versions) and
  forces every existing user through a manual migration. The name `goalspec` is now stable.

## Verifying a change (manual acid-test)
CI runs the mechanical half on every push (`.github/workflows/tests.yml`), and on every PR from a fork
(`fork-pr.yml` calls it; a PR from a branch here is tested by its push, once): all the suites on
Ubuntu and macOS, plus `bash -n` — and on macOS also `/bin/bash -n`, because /bin/bash there
is 3.2 and the one recorded way this repo shipped a dead hook (an unbalanced apostrophe in an
unquoted heredoc) parses fine under bash 5. A second job runs the suites on Windows (Git Bash,
`python.exe`, since 0.65.2; POSIX-only cases print as skipped), and a third runs
`test/manifest-checks.py`. Every suite starts `bash` through `test/suite_bash.py` (on Windows a bare
"bash" from Python is the WSL launcher).
**A green CI run is not the acid test**: it does not observe an agent obeying a written rule, a
hook firing in a real session, or an adversary round running, so every "observe in the wild"
pendiente stays manual. That is a scoping decision, not an impossibility: `claude --help` documents
headless `-p`, credential-bearing auth and `--max-budget-usd`, so such a job is feasible and
boundable. What it would add is a credential in CI, a per-run cost, and non-determinism these
hermetic suites do not have. Whether that trade is worth it is open. To sanity-check a change end-to-end:
1. Validate manifests (real exit code, not `| tail`) and parse SKILL.md frontmatter as YAML.
2. In a throwaway dir with an `open-decisions.md` holding a planted inherited decision, run
   `/goalspec audit <thing> and decide what to kill`. Assert: a `## Goal-spec` with grounded criteria
   appears; because the spec carries a terminal action (kill), the **4b ratify-the-spec gate** fires
   (an `AskUserQuestion` presenting scope/blast-radius before execution, least-irreversible default);
   the mechanical sweep surfaces the planted decision; the `goal-adversary` runs (every run
   since 0.47.0; with an external backend configured, the terminal action adds that one too) and returns a `break|hold` verdict; a `[COMPLETION-REVIEW: …]` is emitted; the Stop gate
   stays advisory (blocks only with `GOAL_GATE_ENFORCE=1`).
3. Run **the twenty-six branch suites plus the carrier suite** (twenty-seven commands; one of them is not a
   branch suite — it checks written rules across their carriers): `python3 test/gate-branches.py` (Stop gate — includes the
   terminal-action staleness backstop cases, `stale-01`..`18`, which need live git repos and
   `CLAUDE_PLUGIN_ROOT` set, unlike every other case in that file),
   `python3 test/verdict-nudge-branches.py` (PostToolUse verdict nudge),
   `python3 test/usage-budget-branches.py` (opt-in usage-budget Stop hook — hermetic, no credential
   and no network; it drives the hook through its cache seam),
   `python3 test/external-adversary-branches.py` (external-partner backend — hermetic via a
   `GOAL_ADVERSARY_CMD` stub; pins the bare-verdict floor scoping and the P25 sandbox rails),
   `python3 test/decompose-nudge-branches.py` (advisory decomposition/checkpoint nudge — hermetic,
   synthetic checkpoint + transcript), `python3 test/terminal-precheck-branches.py` (PreToolUse
   terminal-push precheck — hard-blocks a push/merge/deploy/destructive command with no operative
   adversary hold; needs live git repos per case, built with the bare remote OUTSIDE the working
   tree), `python3 test/announce-checkpoint-branches.py` (SessionStart hook that announces the
   per-session checkpoint filename — hermetic, synthetic payloads; asserts what it emits, never
   that the agent then uses it), `python3 test/claim-surface-carriers.py` (**not a branch suite**: the claim-surface
   rule, the role-fixity rule AND the visible-text rule are present and mutually consistent across their carriers — hermetic; it cannot show
   that an agent then applies the rule), `python3 test/checkpoint-overwrite-branches.py` (PreToolUse
   Write|Edit gate that denies overwriting a checkpoint this session did not write — real files in
   a temp dir plus a synthetic transcript, no git), and `python3 test/adversary-writes-branches.py`
   (SubagentStart/Stop read-only rail for the subagent adversary — throwaway git repos, synthetic
   payloads, `TMPDIR` redirected per case), and `python3 test/adversary-report-branches.py` (the Stop
   hook that reports that rail's findings to the executor — fully hermetic, no git; its baseline is
   NOT the old hook, which did not exist, so run `--selftest` too, which breaks each assertion and
   requires the case written for it to notice), and `python3 test/interview-handoff-branches.py`
   (the UserPromptSubmit + PostToolUse(AskUserQuestion) reminder to write the spec after
   `/goalspec:interview` — hermetic, synthetic transcripts; new in 0.46.0 with no predecessor, so
   run `--selftest` too, which mutates the component and requires a case to notice), and
   `python3 test/handback-verdict-branches.py` (SubagentStop + UserPromptSubmit reminder to quote a
   goal-adversary verdict that came back as a background hand-back, or to treat one that came back
   with no usable verdict as UNVERIFIED (0.65.4) — hermetic, per-case `TMPDIR`; new
   in 0.46.8, so run `--selftest` too), and `python3 test/spec-on-entry-branches.py` (PostToolUse(Skill)
   reminder to write the `## Goal-spec` to the checkpoint or post it as visible text right after the
   goalspec loop loads with no spec yet — hermetic, synthetic transcripts; new in 0.48.0, so run `--selftest` too), and
   `python3 test/spec-brake-branches.py` (PreToolUse brake that holds Bash/Write/Edit after the loop
   loads until a `## Goal-spec` exists in visible text or in this session's checkpoint, plus the
   PostToolUse hook that shows a checkpoint-only spec to the human — hermetic, synthetic
   transcripts; new with no predecessor, so run `--selftest` too), and
   `python3 test/subagent-model-branches.py` (PreToolUse(Task|Agent) rail that denies, once per
   session and per kind, a subagent spawn with no `model` in a goalspec session — hermetic, synthetic
   transcripts; new in 0.50.0 with no predecessor, so run `--selftest` too), and
   `python3 test/inline-grounding-branches.py` (PreToolUse rail that denies once the 16th inline
   reading call before the spec with no subagent — hermetic, synthetic transcripts; new in 0.52.0
   with no predecessor, so run `--selftest` too), and `python3 test/session-name-branches.py`
   (UserPromptSubmit hook that sets the session's name from the spec's `Session name:` line and
   never overwrites a name it did not set — hermetic, synthetic transcripts; new in 0.56.0 with no
   predecessor, so run `--selftest` too), and `python3 test/ratify-brake-branches.py` (the second
   hold of the spec brake: after the first `## Goal-spec` of each cycle in an interactive session (a
   cycle starts after a `[COMPLETION-REVIEW: ...]`), Bash/Write/Edit wait for an answered
   `AskUserQuestion` or a typed reply — hermetic, synthetic transcripts; new in 0.60.0
   with no predecessor, so run `--selftest` too), and `python3 test/utf8-stdin-branches.py` (the
   hooks read stdin, print and open() files as UTF-8 on Windows too — it sends the payload as UTF-8
   bytes with the accents unescaped, as Claude Code does; on POSIX it gives the std streams cp1252
   to stand in for Windows; new in 0.65.5, 4 of 7 fail against 0.65.4 on Windows CI, run `--selftest` too),
   and `python3 test/subagent-gate-branches.py` (the external partner runs only on a tree the
   goal-adversary subagent held, or after two subagent breaks in a row — throwaway git repos, synthetic
   SubagentStop payloads, per-case state directory; new in 0.66.0 with no predecessor, so run
   `--selftest` too), and `python3 test/external-schema-branches.py` (the structured answer and the
   round cap of the external partner: a fake codex writes a chosen JSON answer, and the cases assert
   the severity the hook computed, the two written rules, what round 2 is told of round 1, NOT CONVERGED, and the cap per
   goal-spec cycle — hermetic, per-case state directory; new in 0.68.0 with no predecessor, so run
   `--selftest` too).
   And `python3 test/partner-scope-branches.py` (what the external partner can read: the default closes
   credentials only and never stops a round, the strict scopes refuse; its two cases 40 run the real `codex sandbox`, with no model, and are
   skipped where codex is not installed — new in 0.74.0 with no predecessor, so run `--selftest` too).
   And `python3 test/compact-state-branches.py` (the PreCompact copy of what an open run holds, and the line that
   sends the agent to it afterwards — hermetic, synthetic transcripts; new in 0.76.0 with no predecessor, so run
   `--selftest` too).
   And `python3 test/slim-branches.py` (the reduced copy of a long transcript: every hook answers the same on it, and
   it is refused when it no longer matches; plus the clock of the push precheck — hermetic, synthetic transcripts; new
   in 0.77.1 with no predecessor, so run `--selftest` too. A hook that starts reading a new field of the transcript must
   keep it in `hooks/lib/slim.py` first; `GOAL_SLIM_MIN=0` makes any suite use the copy).
   And `python3 test/fast-exit-branches.py` (the filter that lets eleven hooks leave before python starts,
   `hooks/lib/fast_exit.sh`: each case runs the hook with and without it and requires the same answer —
   hermetic; new in 0.69.0 with no predecessor, so run `--selftest` too. A new way for one of those
   hooks to speak must be added to the filter first).
   And `python3 test/shared-checkout-branches.py` (the notice, when the spec is written, that another session
   was just active in the same git checkout — throwaway git repos, synthetic transcripts; new in 0.78.0 with
   no predecessor, so run `--selftest` too).
   Plus `python3 test/manifest-checks.py` (**not a branch suite**: version sync between
   `plugin.json` and `marketplace.json`, frontmatter that a real YAML parser accepts, every
   `hooks.json` path resolving to a file that exists, and the suite counts in this file and
   `test/README.md` matching reality, that no carrier still claims the project has no CI, and that
   every `--compare` suite's source names the shared `--expected` check (textual) — the
   silent-failure classes no branch suite can see. Needs PyYAML. `--selftest` breaks each of those
   in a throwaway copy and requires the checker to notice; run it after editing that file).
   Plus `python3 test/temp-leak-check.py` (**not a suite**: re-runs every suite, default mode and
   `--selftest`, each under a fresh `TMPDIR`, and fails if one leaves anything in it or in `/tmp` under the
   `goalspec-test-fixture-` prefix of `test/suite_tmp.py` (the rest of `/tmp` is not watched, so a
   suite never builds there under another name), or exits non-zero;
   `--selftest` plants a leaking suite and requires a red). Every suite starts with
   `import tmp_cleanup`, which gives the run its own `TMPDIR` and removes it at exit — a new suite
   must too (p-1a5a4e9828: the suites used to leave ~15 GB a day in `$TMPDIR`).
   **When editing the gate, copy the
   pre-edit script somewhere and `--compare` against it afterwards, in both default and
   `GOAL_GATE_ENFORCE=1` modes** — it exits non-zero if any branch changed that `--expected` did
   not declare, or if a declared one did not change, which turns "no regression" from an eyeball
   into a measurement. See `test/README.md`. **That parity is blind to
   `hooks/lib/terminal_actions.py`**: both copies of the gate import the same module, and the
   suites set `CLAUDE_PLUGIN_ROOT` themselves, so for a module change swap the module file in place
   (pre-edit copy, run both modes, restore, run again, diff) — `test/README.md` has the recipe, and
   it checks the restore with `cmp` (a full disk once made the copy back fail silently).

## Memory System
This project uses the 3-tier memory plugin. Operational indexes live in `memory/`:
- `memory/MEMORY.md` — lean Tier 1 index (stable orientation only, no volatile data)
- `memory/_pendientes.md` — open action items by priority
- `memory/_learnings.md` — learnings by topic → `memory/learnings/<topic>.md`
- `memory/_session-index.md` — session history → `memory/sessions/DATE-SLUG.md`
- `memory/_plans-index.md` — plans registry → `memory/plans/`
- `memory/_research-index.md` — research tracker → `memory/research/`

Consult `memory/_learnings.md` before making changes. Use **`/checkpoint-3t`** to save progress at the
end of substantive work — it writes the session log, reconciles + extracts action items, captures
learnings, updates indexes, and git-commits. `/status-3t` for a health overview, `/audit-3t` to verify.

## CRITICAL: Auto-memory MEMORY.md is a BRIDGE ONLY

The file at `~/.claude/projects/<encoded-path>/memory/MEMORY.md` is a bridge that redirects to
`memory/` in this project. NEVER write content, indexes, session data, learnings, or any operational
data into that file. It must ONLY contain the redirect template. All memory operations go to
`memory/` in the project directory. If auto-memory MEMORY.md has more than 30 lines, something is
wrong — rewrite it as a bridge immediately.
