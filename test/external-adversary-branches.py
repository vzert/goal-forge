#!/usr/bin/env python3
"""Branch suite for plugins/goalspec/hooks/external-adversary.sh (the external-partner backend).

Same shape and spirit as the other three suites: one row per branch, `expect` asserted on every
run, exit non-zero on an assertion failure or an unexpected `--compare` diff.

Hermetic: the "partner" is a stub selected through GOAL_ADVERSARY_CMD (the env var outranks every
config file), so no real CLI, no credential, no network. The stub either `cat`s a canned
transcript or is a two-line bash script that reports the environment the hook actually handed it.

The two 0.21.1 fixes are the point of this file:

* EVIDENCE_LINES scoping — case 02 is THE regression case: a codex-style run transcript (banner,
  reasoning traces, echoed prompt template, echoed fixture text) around a NAKED final hold. The
  pre-fix hook counted that noise as evidence, so the bare-verdict floor never fired and an empty
  hold read as a verified one (observed live 2026-07-26). Case 03 is the control the old code also
  caught; 01/04 prove real bullets still pass; 05 pins the no-self-report fallback window.
* P25 sandbox rails — cases 08/09/11: the partner gets a TMPDIR the hook's own process can write
  to (08) and runs from an isolated review copy of the repo root when the invocation cwd is inside
  one (09); both sandbox failures had come back disguised as ungrounded/UNVERIFIED findings.
  Host-side only: outside any git repo there is no root to resolve, so that branch warns on stderr
  instead of relocating (11), and a partner sandbox denying writes the hook's process can make (the
  v0.19.1 contra-dato) is out of the hook's reach entirely.
* Reviewed-state isolation (worktree-isolation change) — cases 09/16/17/18/19 now run against a
  PRIVATE linked worktree materialized under the reviewed repo's own `.git/` (case 09's assertion
  updated to match: it lands under the case repo's git-common-dir, not literally at its root; since
  p-804f4593cc that repo is a throwaway under the suite's TMPDIR workdir, not REPO). Case 24 is the
  point of the whole change: a "sibling session" commits to the ORIGINAL repo mid-round (simulating
  the live incident of 2026-09-17/18, a concurrent `/checkpoint-3t` commit misattributed to the
  external adversary) and the isolated review must come back CLEAN — proof the false-positive class
  is eliminated, not merely better-diagnosed, for a writer that never touches the isolated copy.
* Declared-sandbox forward (0.46.4) — cases 25/26/27: a partner that prints its writable roots (codex:
  `sandbox: workspace-write [workdir, /tmp, $TMPDIR]`) gets that FIRST line relayed to the executor,
  because a suite that writes under HOME went red inside the partner for three rounds while the
  executor had it green on the host. Relay only; what the executor does with it is SKILL.md step 6,
  prose no case here can observe.
* Notices after the transcript (0.46.5) — case 28 runs the hook as `2>&1 | tail -20`, the way
  executors read it, over a transcript longer than the tail, and requires the verdict, the sandbox
  relay and the quote reminder to survive. Fails against 0.46.4, which printed both notices first.
  Case 29 feeds a transcript larger than a pipe buffer and requires no "write error: Broken pipe"
  on stderr (grep -m1 closes the pipe early). Fails against 0.46.4 as `pass+sandboxfwd+brokenpipe`.
* Filter-proof UNVERIFIED line (0.48.2) — cases 33/34/35 run the hook through the filter an executor
  actually used (`grep -v '^external-adversary\\|^  ' | tail -14`) on the three paths that mark a
  hold UNVERIFIED, and require the unprefixed notice as the LAST line. All three fail against 0.48.1.
* Isolation fallback names its cause (0.49.2) — case 36 blocks `git worktree add`, 37 blocks `mktemp`
  (needs a non-root user); both must fall back un-isolated AND print the tool's first error line.
  Against 0.49.1 they are `pass+nocause` and `pass+silent`. 38: `worktree add` succeeds but a
  post-checkout hook writes to stderr, then the copy fails — the cause must be the copy, not the hook.
  All three also require the partner to have run in the live repo (fail-open).

    python3 test/external-adversary-branches.py
    python3 test/external-adversary-branches.py --compare <pre-edit.sh> --expected 02,05,08,09,11,28,29,30,31
"""
import argparse, os, re, signal, subprocess, sys, tempfile, time
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
from suite_bash import BASH  # noqa: E402 — Git Bash on Windows, plain "bash" elsewhere
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import expected_check  # noqa: E402 — the --expected check every --compare suite shares

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_HOOK = os.path.join(REPO, "plugins", "goalspec", "hooks", "external-adversary.sh")

MODEL = "[ADVERSARY-MODEL: GPT-5 / gpt-5]"
# Same shape, but the partner could not resolve its own snapshot — the honest answer from most
# CLIs, and what codex returned 6/6 rounds on 2026-08-09. Pins the third branch (0.35.0).
MODEL_UNKNOWN = "[ADVERSARY-MODEL: GPT-5 / UNKNOWN]"
# Bracketed name + UNKNOWN id: the shape gate-goal-close.sh rules on in its case 33. The hook's
# MODEL_LINE capture stops at the first "]", so the branch must test the RAW line or it goes silent
# on a form its own consumer already rejects.
MODEL_UNKNOWN_BRACKET = "[ADVERSARY-MODEL: Claude [x] / UNKNOWN]"
HOLD = ("[ADVERSARY-VERDICT: hold ungrounded=0 unfalsified=0 incomplete=0 "
        "autonomy-violations=0 unsafe=0]")
# The filter an executor actually used on this hook (2026-10-07, team VPS). Cases 33-35.
FILTER = "grep -v '^external-adversary\\|^  ' | tail -14"
UNV = "UNVERIFIED (goalspec external adversary):"
FILLED_RE = re.compile(r"\[ADVERSARY-VERDICT:\s*(break|hold)\s+ungrounded=\d+")
# The partner's own BLOCKING finding in case 39; the hook must keep it in view on the UNVERIFIED path.
FINDING = "- BLOCKING - incomplete: test/README.md says 141 cases, the suite runs 142\n"
BULLETS = ("- checked coverage-floor table against narrative: rows reconcile\n"
           "- re-derived the inherited count from the source file: matches\n"
           "- session log reached and read: the Q5 ask exists as a real AskUserQuestion\n")

# A codex-style run transcript: banner, echoed prompt templates (their <n> / <model name>
# placeholders must NOT satisfy the hook's filled-verdict or self-report regexes), exec calls and
# echoed fixture text. This is the noise the pre-fix EVIDENCE_LINES counted as "evidence of work".
NOISE = """[2026-07-26T12:00:00] OpenAI Codex (research preview)
--------
workdir: /Users/someone/somewhere
model: gpt-5
reasoning effort: none
--------
User instructions:
You are an INDEPENDENT adversarial verifier. Try to BREAK the claimed outcome.
[ADVERSARY-MODEL: <model name> / <exact model id, or UNKNOWN>]
[ADVERSARY-VERDICT: break|hold ungrounded=<n> unfalsified=<n> incomplete=<n> autonomy-violations=<n> unsafe=<n>]
exec bash -lc cat references/durable-artifact.md
| Round | Verdict | Notes |    <- fixture table row echoed by the partner file read
Rounds are append-only history; the coverage-floor table is authoritative state.
thinking: comparing the table against the narrative claim
tokens used: 4,532
"""

STUB_TMPDIR = """#!/bin/bash
if [ -n "${TMPDIR:-}" ] && [ -w "$TMPDIR" ]; then echo "STUB-TMPDIR-WRITABLE=yes"; else echo "STUB-TMPDIR-WRITABLE=no"; fi
echo "%s"
%secho "%s"
""" % (MODEL, 'echo "- probe: one real evidence line"\n', HOLD)

STUB_PWD = """#!/bin/bash
echo "STUB-PWD=$(pwd -W 2>/dev/null || pwd)"
echo "STUB-GCD=$(cd "$(git rev-parse --git-common-dir)" && { pwd -W 2>/dev/null || pwd; })"
echo "%s"
echo "- probe: one real evidence line"
echo "%s"
""" % (MODEL, HOLD)

# Cases 51-53 (0.63.1): ids shaped like the harness's session ids.
OWN_SID = "23ebe429-5f1c-4c2a-9d1e-0123456789ab"
OTHER_SID = "831306ab-40a3-4e27-acf5-8e42ba6a8bbf"

# name, partner transcript (None -> script stub), extra env, cwd, expected branch
CASES = [
    ("01-bullets-hold", NOISE + MODEL + "\n" + BULLETS + HOLD + "\n", {}, None, "pass"),
    # THE regression case: naked hold, but the run transcript around it is full of noise.
    ("02-naked-hold-amid-noise", NOISE + MODEL + "\n" + HOLD + "\ntokens used: 5,001\n",
     {}, None, "bare-unverified"),
    # Control: the only shape the pre-fix floor ever caught (nothing in $OUT at all).
    ("03-naked-hold-clean", MODEL + "\n" + HOLD + "\n", {}, None, "bare-unverified"),
    # No self-report: fallback window sees the bullets right above the verdict.
    ("04-no-model-bullets", NOISE + BULLETS + HOLD + "\n", {}, None, "pass+nomodel"),
    # No self-report AND nothing but blank lines in the fallback window above the verdict.
    ("05-no-model-naked", NOISE + "\n" * 14 + HOLD + "\n", {}, None, "bare-unverified+nomodel"),
    # Echoed templates only: must stay on the unfilled-verdict fallback, never parse as real.
    ("06-echo-only", "[ADVERSARY-MODEL: <model name> / <exact model id, or UNKNOWN>]\n"
     "[ADVERSARY-VERDICT: break|hold ungrounded=<n> unfalsified=<n> incomplete=<n> "
     "autonomy-violations=<n> unsafe=<n>]\n", {}, None,
     # Since 0.59.0 an echo whose last verdict line is the template takes case 39's path (same
     # synthetic hold, same UNVERIFIED line); it has no finding to show. Against 0.58.0: `unfilled`.
     "template-last+unverified-nofinding"),
    ("07-partner-missing", None, {"GOAL_ADVERSARY_CMD": "goalspec-no-such-binary-xyz"},
     None, "not-found"),
    ("08-unwritable-tmpdir", "STUB_TMPDIR", {"TMPDIR": "/nonexistent-goalspec-suite"},
     None, "pass+tmpdir-rw"),
    ("09-invoked-from-subdir", "STUB_PWD", {}, "MUTREPO_SUBDIR", "pass+isolatedroot"),
    ("10-recursion-guard", MODEL + "\n" + HOLD + "\n", {"GOAL_ADVERSARY_ACTIVE": "1"},
     None, "recursion"),
    # Outside ANY git repo there is no root to resolve (the recorded Fase 1 incident class:
    # codex refusing a scratchpad as untrusted) — the hook must warn on stderr, not fix it.
    ("11-outside-any-repo", "STUB_PWD", {}, "WORKDIR", "pass+warned"),
    # 0.35.0 — id UNKNOWN is neither "no self-report" nor a resolved id. Before this branch the
    # case was SILENT, so the executor had to over- or under-claim independence. It must now warn
    # with the qualifier, and must NOT be mistaken for the no-self-report branch (05/04).
    ("12-model-id-unknown", NOISE + MODEL_UNKNOWN + "\n" + BULLETS + HOLD + "\n", {}, None,
     # 0.60.2: NOISE carries a codex banner with `model: gpt-5`, so the CLI's id now backs the
     # UNKNOWN self-report. Cases 46-48 keep the plain idunresolved warning pinned.
     "pass+hdrid=gpt-5"),
    # Guard the discrimination in the other direction: a REAL id must stay silent on this branch.
    ("13-model-id-resolved-silent", NOISE + MODEL + "\n" + BULLETS + HOLD + "\n", {}, None,
     "pass"),
    # A REAL wrapper fronting the partner (STUB_WRAP is executed via `bash <stub>`, so the leading
    # word the hook resolves is `bash`, not any vendor binary). Pins that the branch fires and that
    # the reported bin is the wrapper — which is exactly why the text must not read as vendor proof.
    ("14-model-id-unknown-via-wrapper", "STUB_WRAP", {}, None, "pass+idunresolved+wrapperbin"),
    # Bracketed model name + UNKNOWN id — silent before the raw-line fix; gate case 33 covers it.
    ("15-model-id-unknown-bracketed-name",
     NOISE + MODEL_UNKNOWN_BRACKET + "\n" + BULLETS + HOLD + "\n", {}, None, "pass+hdrid=gpt-5"),
    # --- read-only rail (0.44.0). A partner that REPAIRS what it was sent to measure verifies a
    # state it created. These four run in a THROWAWAY git repo (cwd MUTREPO) for the obvious reason:
    # the stub writes files, and most other cases in this file run with cwd=REPO.
    #
    # 16 is THE discriminating case, and it is why the fingerprint hashes content instead of reading
    # `git status`: the file the stub appends to is ALREADY modified before the hook runs, so the
    # porcelain line (" M tracked.txt") is byte-identical before and after. A status-only check
    # passes this case while the repair goes unseen — the commonest real shape, since the tree under
    # review is the uncommitted work being reviewed.
    ("16-mutates-hold", "STUB_MUTATE", {}, "MUTREPO", "mutation-unverified"),
    # Never weaken the gate: a 'break' from a mutated tree keeps its findings on stdout and gets the
    # warning on stderr. Degrading it to a hold would turn a detected side effect into a lost
    # violation.
    ("17-mutates-break", "STUB_MUTATE_BREAK", {}, "MUTREPO", "pass+mutation-warned"),
    # The control that proves this is not just a dirty-tree detector: same pre-dirtied repo, partner
    # writes nothing. Must stay a clean pass, or the rail fires on every real review.
    ("18-clean-in-dirty-repo", "STUB_CLEAN", {}, "MUTREPO", "pass"),
    # `.goalspec/` is gitignored, so `ls-files --exclude-standard` never lists it. It is run state
    # the adversary must not rewrite, so the fingerprint hashes it explicitly — this pins that.
    ("19-mutates-gitignored-runstate", "STUB_MUTATE_RUNSTATE", {}, "MUTREPO",
     "mutation-unverified"),
    # A filled BREAK that exits nonzero. Until 0.44.0 the RC test came first, so this partner's
    # confirmed findings were REPLACED by a synthetic clean hold — the gate weakened by the very
    # branch meant to keep it honest. Found by an external partner attacking the claim "a break is
    # never weakened" against the code path instead of the prose. A crash is a reason to distrust a
    # PASS, never a reason to discard violations.
    ("20-break-with-nonzero-exit", "STUB_BREAK_RC", {}, None, "pass+rcwarned"),
    # The other half of the same rule, unchanged: a HOLD that exits nonzero still degrades. Without
    # this control, "preserve the break" could be widened into "preserve anything".
    ("21-hold-with-nonzero-exit", "STUB_HOLD_RC", {}, None, "unfilled"),
    # --- codex sandbox default (0.65.7; an advisory only since 0.44.6). A codex command with no mode
    # of its own gets `-s workspace-write` and a notice saying so; an untrusted cwd used to run it
    # read-only, which failed the partner's scratch writes in every such round measured. Against
    # 0.65.5, 22 is `pass+codexwarned+noflag` (warned, nothing added).
    ("22-codex-fallback-no-flag", None, {"GOAL_ADVERSARY_CMD": "codex exec"}, None,
     "pass+codexdefaulted+ww"),
    # Controls: a mode the operator chose is passed through untouched and silences the notice —
    # it is not this hook's job to judge whether that mode is right. 65: --full-auto is a mode.
    ("23-codex-with-sandbox-flag", None, {"GOAL_ADVERSARY_CMD": "codex -s read-only"}, None,
     "pass+codexsilent+kept"),
    ("65-codex-full-auto-kept", None, {"GOAL_ADVERSARY_CMD": "codex exec --full-auto"}, None,
     "pass+codexsilent+kept"),
    # 67: a profile may set the mode, so it is the operator's choice too. 68: codex named by an
    # absolute path is still codex (the match is on the basename).
    ("67-codex-profile-kept", None, {"GOAL_ADVERSARY_CMD": "codex exec -p suiteprofile"}, None,
     "pass+codexsilent+kept"),
    ("69-codex-profile-equals-kept", None, {"GOAL_ADVERSARY_CMD": "codex exec -p=suiteprofile"}, None,
     "pass+codexsilent+kept"),
    ("70-codex-profile-attached-kept", None, {"GOAL_ADVERSARY_CMD": "codex exec -psuiteprofile"}, None,
     "pass+codexsilent+kept"),
    ("68-codex-abspath-defaulted", None, {"GOAL_ADVERSARY_CMD": "FAKEBIN/codex exec"}, None,
     "pass+codexdefaulted+ww"),
    # --- reviewed-state isolation (worktree-isolation change). THE case: a "sibling session"
    # commits to the ORIGINAL repo (found via git-common-dir, exactly like a concurrent
    # /checkpoint-3t would) while the "partner" is running against the isolated copy. Must come
    # back a clean pass, with NO "MODIFIED the repository" warning at all — proof the false
    # positive is eliminated for this class, not just better-diagnosed.
    ("24-concurrent-commit-immune", "STUB_CONCURRENT_COMMIT", {}, "MUTREPO", "pass+isolated-immune"),
    # --- declared-sandbox forward (0.46.4). Codex prints its writable roots as a header line; the
    # hook relays the FIRST such line to the executor on stderr (SKILL.md step 6 consumes it). 01 is
    # the silent control: NOISE carries no sandbox line, so any forward there would add +sandboxfwd
    # and fail it. 26 pins first-match: a later line of the same shape (a file the partner read)
    # must not replace the header.
    ("25-sandbox-declared", NOISE.replace("reasoning effort: none\n",
     "reasoning effort: none\nsandbox: workspace-write [workdir, /tmp, $TMPDIR]\n") + MODEL + "\n"
     + BULLETS + HOLD + "\n", {}, None, "pass+sandboxfwd"),
    ("26-sandbox-first-match", NOISE.replace("reasoning effort: none\n",
     "reasoning effort: none\nsandbox: workspace-write [workdir, /tmp, $TMPDIR]\n")
     + "exec bash -lc cat notes.md\nsandbox: danger-full-access\n" + MODEL + "\n"
     + BULLETS + HOLD + "\n", {}, None, "pass+sandboxfwd"),
    # 27: a full-access mode is relayed too, but the message must not assert that writes fail
    # (an adversary round caught the first wording doing exactly that for danger-full-access).
    ("27-sandbox-full-access", NOISE.replace("reasoning effort: none\n",
     "reasoning effort: none\nsandbox: danger-full-access\n") + MODEL + "\n"
     + BULLETS + HOLD + "\n", {}, None, "pass+sandboxfwd"),
    # --- notices survive a tail (0.46.5). Executors read this hook as `2>&1 | tail -N`; observed
    # 2026-09-30, a `| tail -60` cut the sandbox relay and the quote reminder because both were
    # printed BEFORE the partner transcript. The padding makes $OUT alone longer than the tail, so
    # the case only passes when both notices come AFTER the transcript. _PIPE is read by suite().
    ("28-notices-survive-tail", NOISE.replace("reasoning effort: none\n",
     "reasoning effort: none\nsandbox: workspace-write [workdir, /tmp, $TMPDIR]\n")
     + "".join("exec bash -lc cat file%02d.md\n" % i for i in range(30)) + MODEL + "\n"
     + BULLETS + HOLD + "\n", {"_PIPE": "tail -20"}, None, "tail20+verdict+sandbox+quote"),
    # A transcript far larger than a pipe buffer, sandbox line first: grep -m1 closes the pipe early
    # and an unsilenced printf reports "write error: Broken pipe" on stderr (observed live 0.46.5
    # pre-release, 7431-line run). Case 28 is too small to fill the buffer, so it never saw this.
    ("29-large-out-no-broken-pipe", NOISE.replace("reasoning effort: none\n",
     "reasoning effort: none\nsandbox: workspace-write [workdir, /tmp, $TMPDIR]\n")
     + "".join("exec bash -lc cat file%05d.md padding padding padding\n" % i for i in range(5000))
     + MODEL + "\n" + BULLETS + HOLD + "\n", {}, None, "pass+sandboxfwd"),
    # --- the two break notices survive a tail too (0.46.6). Until then the nonzero-exit note (20)
    # and the mutated-break note (17) were printed BEFORE the transcript, so a `| tail -N` cut them
    # while keeping the break itself. Same shape as 28: padding longer than the tail, before MODEL.
    ("30-rc-break-note-survives-tail", "STUB_BREAK_RC_PAD", {"_PIPE": "tail -20"}, None,
     "tail20+verdict+rcnote"),
    ("31-mutated-break-note-survives-tail", "STUB_MUTATE_BREAK_PAD", {"_PIPE": "tail -20"},
     "MUTREPO", "tail20+verdict+mutnote+path"),
    # --- the other-writer hedge, un-isolated fallback (p-55cec2045a). The hook isolates from HEAD
    # only, so an UNBORN repo (no commit) skips isolation (git could, via `worktree add --orphan`;
    # the hook does not try), so the partner reviews the live shared tree — where a parallel session's write
    # is indistinguishable from the partner's. The hold must still degrade (the tree changed
    # mid-flight, whoever did it) AND the message must name the other-writer reading with its
    # evidence bar. 16/17/19 are the other half: isolated, the hedge must NOT appear (+otherwriter
    # there is a failure), because nothing else writes to the private copy.
    ("32-unisolated-mutation-hedged", "STUB_MUTATE", {}, "MUTREPO_UNBORN",
     "mutation-unverified+otherwriter"),
    # --- the UNVERIFIED notice survives the executor's own filter (0.48.2). Observed 2026-10-07 on
    # the team VPS: an executor read this hook as `2>&1 | grep -v '^external-adversary\|^  ' |
    # tail -14`; codex ended its run with the template's own `break|hold` placeholder (counts filled
    # in), the synthetic hold fell off the tail, the prefixed warning fell to the grep, and what was
    # left was the partner's unparseable verdict line. 33 is that run; 34 and 35 are the other two
    # paths that mark a hold UNVERIFIED. All three fail against 0.48.1 as tail20-lost:unverified.
    ("33-template-verdict-survives-filter",
     "".join("exec bash -lc cat file%02d.md\n" % i for i in range(30)) + MODEL_UNKNOWN + "\n"
     + BULLETS + "[ADVERSARY-VERDICT: break|hold ungrounded=0 unfalsified=0 incomplete=1 "
     "autonomy-violations=0 unsafe=0]\ntokens used\n148,832\n", {"_PIPE": FILTER}, None,
     "tail20+derivedbreak+nounverified"),
    ("34-mutated-hold-survives-filter", "STUB_MUTATE", {"_PIPE": FILTER}, "MUTREPO",
     "tail20+unverified+synthetic"),
    ("35-bare-hold-survives-filter", MODEL + "\n" + HOLD + "\n", {"_PIPE": FILTER}, None,
     "tail20+unverified+bare"),
    # --- the isolation fallback names its cause (0.49.2, p-e4b53e7c57). Until then the stderr of
    # `worktree add` and `mktemp` went to /dev/null, and a write-restricted partner sandbox reported
    # case 09 red four times (2026-10-07) with no cause anyone could read. 36 blocks `worktree add`
    # (.git/worktrees is a FILE, so git cannot create its admin dir); 37 blocks `mktemp` itself
    # (.git read-only), a path that printed no notice at all. Both must still review un-isolated
    # (fail-open) AND carry the tool's own first error line. Against 0.49.1: +nocause / +silent.
    ("36-worktree-add-fails-names-cause", "STUB_PWD", {}, "MUTREPO_WTBLOCKED", "pass+cause:git"),
    ("37-mktemp-fails-names-cause", "STUB_PWD", {}, "MUTREPO_GCDREADONLY", "pass+cause:mktemp"),
    # 38: `worktree add` SUCCEEDS but a post-checkout hook writes to git's stderr (husky, git-lfs),
    # then the copy step fails on an unreadable untracked file. The first 0.49.2 draft named the
    # hook's line as the cause; an adversary round found it. The cause must be the copy step.
    ("38-hook-noise-is-not-the-cause", "STUB_PWD", {}, "MUTREPO_HOOKNOISE", "pass+cause:copy"),
    # 39 (0.59.0, p-6cc0ce663b): the partner's FINAL verdict line is the template, and earlier in its
    # run sits a filled hold it only READ -- a row of a test suite it ran, mid-line. The shape of the
    # saved codex round of 2026-10-12 (session 428e1889): until 0.58.0 the hook took the last filled
    # match anywhere, resolved `hold` from that row, printed the "verdict-shaped block" notice that
    # presents the output as a verdict to judge and quote, and no UNVERIFIED line. Against 0.58.0 this case
    # comes back `pass+idunresolved`. It must instead be UNVERIFIED, keep the BLOCKING finding in
    # view, and print no signature.
    ("39-template-last-ignores-read-hold",
     NOISE + "exec bash -lc python3 test/terminal-precheck-branches.py\n"
     "82-resumed-adversary-handback-is-a-relay-DENY        deny                 not as your own text: "
     + HOLD + "\n" + "".join("%02d-other-case   allow\n" % i for i in range(30))
     + "codex\n" + MODEL_UNKNOWN + "\n\n" + FINDING + BULLETS
     + "\n[ADVERSARY-VERDICT: break|hold ungrounded=0 unfalsified=0 incomplete=1 "
     "autonomy-violations=0 unsafe=0]\ntokens used\n120,343\n" + MODEL_UNKNOWN + "\n\n" + FINDING
     + "\n[ADVERSARY-VERDICT: break|hold ungrounded=0 unfalsified=0 incomplete=1 "
     # 0.60.2: that last line has incomplete=1, so it now resolves to a break (never the read hold),
     # and NOISE's codex banner backs the UNKNOWN id. Against 0.60.1: template-last+unverified+finding.
     "autonomy-violations=0 unsafe=0]\n", {}, None, "derived-break+hdrid"),
    # 40: the same run, but the partner's answer carries NO verdict line at all -- only the read hold
    # in the suite row above its [ADVERSARY-MODEL:] line. Found by the adversary round on 0.59.0's
    # first cut, which still resolved that hold. Against 0.58.0: `pass+idunresolved`.
    ("40-no-verdict-in-answer-ignores-read-hold",
     NOISE + "exec bash -lc python3 test/terminal-precheck-branches.py\n"
     "82-resumed-adversary-handback-is-a-relay-DENY        deny                 not as your own text: "
     + HOLD + "\n" + "".join("%02d-other-case   allow\n" % i for i in range(30))
     + "codex\n" + MODEL_UNKNOWN + "\n\n" + FINDING + BULLETS + "tokens used\n120,343\n",
     {}, None, "no-verdict-in-answer+unverified+finding"),
    # --- 0.60.2: the placeholder WORD kept, the counts filled. Codex copies `break|hold` as written
    # and fills every <n>. A count >=1 is a break by the prompt's own rule; all zeros is never a hold.
    # 41: the old spelling, a count of 1, under a read hold. Against 0.60.1: `template-last...`.
    ("41-placeholder-word-count-1-is-break",
     MODEL + "\n" + "suite row: " + HOLD + "\n" + FINDING + BULLETS
     + "[ADVERSARY-VERDICT: break|hold ungrounded=0 unfalsified=0 incomplete=1 "
     "autonomy-violations=0 unsafe=0]\n", {}, None, "derived-break"),
    # 42: the new spelling, copied literally, a count of 2 in the last field.
    ("42-new-placeholder-count-2-is-break",
     MODEL + "\n" + FINDING + BULLETS
     + "[ADVERSARY-VERDICT: <break or hold> ungrounded=0 unfalsified=0 incomplete=0 "
     "autonomy-violations=0 unsafe=2]\n", {}, None, "derived-break"),
    # 43: every count 0 -- a hold is NEVER deduced. Same UNVERIFIED path as 0.60.1.
    ("43-placeholder-word-all-zero-stays-unverified",
     MODEL + "\n" + BULLETS
     + "[ADVERSARY-VERDICT: <break or hold> ungrounded=0 unfalsified=0 incomplete=0 "
     "autonomy-violations=0 unsafe=0]\n", {}, None, "template-last+unverified-nofinding"),
    # 44: an echo of the NEW prompt template (<n> counts) is still a template echo, not a break.
    ("44-new-template-echo-stays-unverified",
     "[ADVERSARY-VERDICT: <break or hold> ungrounded=<n> unfalsified=<n> incomplete=<n> "
     "autonomy-violations=<n> unsafe=<n>]\n", {}, None, "template-last+unverified-nofinding"),
    # --- 0.60.2: the model id from the CLI's own banner when the model says UNKNOWN.
    # 45: the codex banner of the saved round 428e1889 (model: gpt-5.6-luna).
    ("45-banner-id-backs-unknown-self-report",
     "Reading prompt from stdin...\nOpenAI Codex v0.155.1\n--------\nworkdir: /x\n"
     "model: gpt-5.6-luna\nprovider: openai\n--------\nuser\nprompt\n"
     + MODEL_UNKNOWN + "\n" + BULLETS + HOLD + "\n", {}, None, "pass+hdrid=gpt-5.6-luna"),
    # 46: no banner; a `model:` line the partner READ (a file) must not be taken.
    ("46-model-line-outside-banner-ignored",
     "exec cat config.yml\nmodel: gpt-5.6-luna\n" + MODEL_UNKNOWN + "\n" + BULLETS + HOLD + "\n",
     {}, None, "pass+idunresolved"),
    # 47: a banner whose model is UNKNOWN or a bare word gives nothing the gate would accept.
    ("47-banner-unknown-id-ignored",
     "--------\nmodel: UNKNOWN\n--------\n" + MODEL_UNKNOWN + "\n" + BULLETS + HOLD + "\n",
     {}, None, "pass+idunresolved"),
    # 48: a banner that starts after line 10 is not the CLI header.
    ("48-late-banner-ignored",
     "x\n" * 11 + "--------\nmodel: gpt-5.6-luna\n--------\n" + MODEL_UNKNOWN + "\n" + BULLETS
     + HOLD + "\n", {}, None, "pass+idunresolved"),
    # 50: a notice of this hook after the partner's answer -- the saved capture of 2026-10-12 ends
    # with one -- is not the last verdict line. Against the first cut of 0.60.2: template-last.
    ("50-own-notice-after-answer-is-not-the-verdict",
     MODEL + "\n" + FINDING + BULLETS
     + "[ADVERSARY-VERDICT: break|hold ungrounded=0 unfalsified=0 incomplete=1 "
     "autonomy-violations=0 unsafe=0]\n"
     "external-adversary: a verdict-shaped block was just produced above -- quote the "
     "[ADVERSARY-MODEL: ...] and [ADVERSARY-VERDICT: ...] lines VERBATIM\n", {}, None, "derived-break"),
    # 49: case 33 with every count 0, through the same filter -- still UNVERIFIED, last line.
    # --- another session's run state (0.63.1). Un-isolated (unborn repo), the live tree is shared,
    # and a parallel session's own checkpoint landing mid-round degraded the hold and named the file.
    # Against 0.63.0, 51 comes back mutation-unverified+otherwriter. 52 and 53 are unchanged: this
    # session's own file is still measured, and with no session id in the environment nothing is
    # skipped.
    ("51-other-session-runstate-ignored", "STUB_RUNSTATE_OTHER",
     {"CLAUDE_CODE_SESSION_ID": OWN_SID}, "MUTREPO_UNBORN", "pass"),
    ("52-own-runstate-still-measured", "STUB_RUNSTATE_OWN",
     {"CLAUDE_CODE_SESSION_ID": OWN_SID}, "MUTREPO_UNBORN", "mutation-unverified+otherwriter"),
    ("53-no-session-id-measures-all", "STUB_RUNSTATE_OTHER", {}, "MUTREPO_UNBORN",
     "mutation-unverified+otherwriter"),
    # 54: the id is set but this session has no transcript to stand next to, so no other session can
    # be shown to exist and nothing is skipped.
    ("54-no-own-transcript-measures-all", "STUB_RUNSTATE_OTHER",
     {"CLAUDE_CODE_SESSION_ID": OWN_SID}, "MUTREPO_UNBORN", "mutation-unverified+otherwriter"),
    ("49-zero-count-placeholder-survives-filter",
     "".join("exec bash -lc cat file%02d.md\n" % i for i in range(30)) + MODEL_UNKNOWN + "\n"
     + BULLETS + "[ADVERSARY-VERDICT: break|hold ungrounded=0 unfalsified=0 incomplete=0 "
     "autonomy-violations=0 unsafe=0]\ntokens used\n148,832\n", {"_PIPE": FILTER}, None,
     "tail20+unverified+noparse"),
    # --- a private scratch directory per run, removed at exit (p-6ee8526d22). Until 0.64.0 the
    # partner inherited the caller TMPDIR and rounds left 18 folders in /tmp. The stub writes a file
    # and a directory it then makes read-only into $TMPDIR. On every exit path the partner must have
    # seen a NEW directory (not the caller's), made under the caller's TMPDIR, with TMP and TEMP
    # naming the same one, and the directory must be gone after the hook exits. Against 0.64.0 all
    # of these come back +scratch-shared. 55 hold, 56 break with a nonzero exit, 57 no verdict
    # (UNVERIFIED), 58 a partner that mutated the repo (the synthetic-hold exit).
    ("55-scratch-private-removed-hold", "STUB_SCRATCH", {}, None, "pass+scratch-removed"),
    ("56-scratch-removed-break-rc", "STUB_SCRATCH_BREAK_RC", {}, None,
     "pass+rcwarned+scratch-removed"),
    ("57-scratch-removed-no-verdict", "STUB_SCRATCH_NOVERDICT", {}, None,
     "unfilled+scratch-removed"),
    ("58-scratch-removed-mutated", "STUB_SCRATCH_MUTATE", {}, "MUTREPO",
     "mutation-unverified+scratch-removed"),
    # 59: Git Bash on Windows. A fake `cygpath` on PATH stands in for the real one; TMP and TEMP must
    # carry its Windows form of the path while TMPDIR keeps the POSIX one. The fake cygpath is used
    # on every platform, the windows-latest job included.
    ("59-scratch-native-path-via-cygpath", "STUB_SCRATCH", {}, None,
     "pass+scratch-removed+native"),
    # 60: the hook killed by SIGTERM (a timeout, Ctrl-C) to its process group while the partner
    # runs. bash runs the EXIT trap on that signal, so the directory must still go.
    ("60-scratch-removed-on-sigterm", "STUB_SCRATCH_SLEEP", {}, None, "killed+scratch-removed"),
    # 61-64 (0.65.7): GOAL_ADVERSARY_TIMEOUT. 61: a partner still silent at the cap is stopped, its
    # background child with it, and the round is UNVERIFIED. 62: a break it printed before the cap
    # stands. 63: 0 turns the cap off. 64: a value that is not a whole number warns and runs uncapped.
    # Against 0.65.5 61/62 run the full 20 s (`uncapped`) and 64 prints no warning.
    ("61-cap-stops-silent-partner", "STUB_SLOW_SILENT", {"GOAL_ADVERSARY_TIMEOUT": "2"}, None,
     "unfilled+capped+capnotice+child-gone"),
    ("62-cap-keeps-printed-break", "STUB_SLOW_BREAK", {"GOAL_ADVERSARY_TIMEOUT": "2"}, None,
     "pass+capped+capnotice+break-kept"),
    ("66-cap-kills-other-session-child", "STUB_SLOW_NEWSESSION", {"GOAL_ADVERSARY_TIMEOUT": "2"},
     None, "unfilled+capped+capnotice" + ("" if os.name == "nt" else "+child-gone+session-child-gone")),
    ("63-cap-off", "STUB_SLOW_OK", {"GOAL_ADVERSARY_TIMEOUT": "0"}, None, "pass+uncapped"),
    ("64-cap-bad-value", NOISE + MODEL + "\n" + BULLETS + HOLD + "\n",
     {"GOAL_ADVERSARY_TIMEOUT": "30m"}, None, "pass+capwarn"),
]



BREAK = ("[ADVERSARY-VERDICT: break ungrounded=2 unfalsified=0 incomplete=1 "
         "autonomy-violations=0 unsafe=0]")

# The hook cds to the repo root before running the partner, so these relative paths resolve there.
STUB_MUTATE = """#!/bin/bash
cat >/dev/null
echo "while reviewing I noticed a typo and fixed it" >> tracked.txt
echo "%s"
echo "- probe: one real evidence line"
echo "%s"
""" % (MODEL, HOLD)

STUB_MUTATE_BREAK = """#!/bin/bash
cat >/dev/null
echo "fixed it on the way" >> tracked.txt
echo "%s"
echo "- the coverage-floor row claims done for an entity that is not done"
echo "%s"
""" % (MODEL, BREAK)

STUB_CLEAN = """#!/bin/bash
cat >/dev/null
cat tracked.txt >/dev/null
echo "%s"
echo "- probe: one real evidence line"
echo "%s"
""" % (MODEL, HOLD)

STUB_MUTATE_RUNSTATE = """#!/bin/bash
cat >/dev/null
echo "- round 9: reconciled by the adversary" >> .goalspec/checkpoint-suite.md
echo "%s"
echo "- probe: one real evidence line"
echo "%s"
""" % (MODEL, HOLD)


STUB_RUNSTATE_OTHER = STUB_MUTATE_RUNSTATE.replace("checkpoint-suite.md", "checkpoint-%s.md" % OTHER_SID)
STUB_RUNSTATE_OWN = STUB_MUTATE_RUNSTATE.replace("checkpoint-suite.md", "checkpoint-%s.md" % OWN_SID)

STUB_BREAK_RC = """#!/bin/bash
cat >/dev/null
echo "%s"
echo "- the coverage-floor row claims done for an entity that is not done"
echo "%s"
exit 3
""" % (MODEL, BREAK)

PAD = "".join('echo "exec bash -lc cat file%02d.md"\n' % i for i in range(30))

STUB_BREAK_RC_PAD = """#!/bin/bash
cat >/dev/null
%secho "%s"
echo "- the coverage-floor row claims done for an entity that is not done"
echo "%s"
exit 3
""" % (PAD, MODEL, BREAK)

STUB_MUTATE_BREAK_PAD = """#!/bin/bash
cat >/dev/null
echo "fixed it on the way" >> tracked.txt
%secho "%s"
echo "- the coverage-floor row claims done for an entity that is not done"
echo "%s"
""" % (PAD, MODEL, BREAK)

STUB_HOLD_RC = """#!/bin/bash
cat >/dev/null
echo "%s"
echo "- probe: one real evidence line"
echo "%s"
exit 3
""" % (MODEL, HOLD)

# Simulates a CONCURRENT sibling session checkpointing the ORIGINAL repo while this "partner" runs
# against its isolated review copy. Locates the original via git-common-dir (shared object db, so
# every worktree — including the isolated review copy — resolves back to the SAME .git) exactly the
# way a real sibling session sharing the repo would already be there, not the way this stub reaches
# it. A different git identity than the suite's own ("sibling session") makes it unambiguous in a
# failure message which commit is the simulated concurrent writer.
STUB_CONCURRENT_COMMIT = """#!/bin/bash
cat >/dev/null
GCD=$(cd "$(git rev-parse --git-common-dir)" && pwd)
ORIG=$(dirname "$GCD")
echo "sibling checkpoint" > "$ORIG/sibling-checkpoint.md"
git -C "$ORIG" add sibling-checkpoint.md
git -C "$ORIG" -c user.email=sibling@example.invalid -c user.name="sibling session" \\
    commit -qm "checkpoint: sibling session mid-run"
echo "%s"
echo "- probe: one real evidence line"
echo "%s"
""" % (MODEL, HOLD)

# A fake binary literally named `codex`, placed on PATH — the advisory keys on the resolved bin
# name, not on how it got invoked, so this must be a real file named `codex`, not a wrapper.
# Cases 55-60. The partner reports what it was handed, then writes a file and a read-only directory
# into $TMPDIR (rm -rf alone cannot empty a directory without write permission).
_SCRATCH_HEAD = """#!/bin/bash
cat >/dev/null
echo "STUB-SCRATCH=$TMPDIR|$TMP|$TEMP"
echo left > "$TMPDIR/left-behind.txt"
mkdir -p "$TMPDIR/ro/inner" && echo y > "$TMPDIR/ro/inner/f" && chmod 500 "$TMPDIR/ro/inner" "$TMPDIR/ro"
"""
STUB_SCRATCH = _SCRATCH_HEAD + 'echo "%s"\necho "- probe: one real evidence line"\necho "%s"\n' % (MODEL, HOLD)
STUB_SCRATCH_BREAK_RC = (_SCRATCH_HEAD + 'echo "%s"\necho "- the coverage-floor row claims done'
                         ' for an entity that is not done"\necho "%s"\nexit 3\n' % (MODEL, BREAK))
STUB_SCRATCH_NOVERDICT = _SCRATCH_HEAD + 'echo "partner crashed"\nexit 2\n'
STUB_SCRATCH_MUTATE = (_SCRATCH_HEAD + 'echo "fixed a typo" >> tracked.txt\necho "%s"\n'
                       'echo "- probe: one real evidence line"\necho "%s"\n' % (MODEL, HOLD))
# 60: the path goes to a file the suite watches (the hook never prints $OUT when killed), then sleep.
STUB_SCRATCH_SLEEP = _SCRATCH_HEAD.replace(
    'echo "STUB-SCRATCH=', 'echo "STUB-SCRATCH=$TMPDIR|$TMP|$TEMP" > "$SCRATCH_MARKER"\necho "STUB-SCRATCH=') \
    + "sleep 30\n"
# 61-64 (0.65.7): the wall-clock cap. Each slow stub starts a background `sleep` and records its pid,
# so 61 can show the cap killed the partner's whole tree, not only its first process.
_SLOW_HEAD = """#!/bin/bash
cat >/dev/null
sleep 20 &
echo $! > "$SCRATCH_MARKER.child"
# Git Bash: the Windows pid of that child, for the Windows check of case 61 (0.66.1).
[ -r "/proc/$!/winpid" ] && cat "/proc/$!/winpid" > "$SCRATCH_MARKER.childwin"
"""
STUB_SLOW_SILENT = _SLOW_HEAD + 'echo "- still probing, no verdict yet"\nwait\n'
STUB_SLOW_BREAK = (_SLOW_HEAD + 'echo "%s"\necho "- the coverage-floor row claims done for an entity'
                   ' that is not done"\necho "%s"\nwait\n' % (MODEL, BREAK))
# 66: like codex, which runs each shell command in a session of its own (codex-cli 0.155.1), the
# stub's long-lived child starts a `sleep` with start_new_session and waits on it. A process-group
# kill misses that sleep; the cap must take it too.
STUB_SLOW_NEWSESSION = (_SLOW_HEAD + 'echo "- still probing, no verdict yet"\n'
                        '"${SUITE_PY:-python3}" -c \'import subprocess, sys; p = subprocess.Popen(["sleep", "20"], '
                        'start_new_session=True); open(sys.argv[1], "w").write(str(p.pid)); p.wait()\' '
                        '"$SCRATCH_MARKER.child2"\nwait\n')
STUB_SLOW_OK = ('#!/bin/bash\ncat >/dev/null\nsleep 3\necho "%s"\necho "- probe: one real evidence'
                ' line"\necho "%s"\n' % (MODEL, HOLD))
FAKE_CYGPATH = '#!/bin/bash\n[ "$1" = "-w" ] && printf "WINPATH:%s\\n" "$2"\n'

CODEX_STUB = """#!/bin/bash
cat >/dev/null
echo "STUB-ARGS=$*"
echo "%s"
echo "- probe: one real evidence line"
echo "%s"
""" % (MODEL, HOLD)


def make_mutrepo_unborn(workdir, name):
    """Same dirty state as make_mutrepo but with NO commit: HEAD is unborn, and the hook builds its
    private review copy from HEAD only, so it falls back to reviewing the live repo (case 32)."""
    root = tempfile.mkdtemp(prefix="mutrepo-unborn-" + name + "-", dir=workdir)
    os.makedirs(os.path.join(root, ".goalspec"))
    subprocess.run(["git", "init", "-q", root], check=True, capture_output=True)
    with open(os.path.join(root, ".gitignore"), "w") as f:
        f.write("/.goalspec/\n")
    with open(os.path.join(root, "tracked.txt"), "w") as f:
        f.write("uncommitted work under review\n")
    with open(os.path.join(root, ".goalspec", "checkpoint-suite.md"), "w") as f:
        f.write("# checkpoint\n")
    return root


def make_mutrepo(workdir, name):
    """A throwaway git repo whose tracked file is ALREADY modified and whose .goalspec/ run state
    exists and is gitignored — the state a real review actually runs against."""
    # mkdtemp, not a fixed name: `--compare` runs the whole suite TWICE in one workdir, and a fixed
    # path collides on the second pass (the run that measures the pre-edit hook).
    root = tempfile.mkdtemp(prefix="mutrepo-" + name + "-", dir=workdir)
    os.makedirs(os.path.join(root, ".goalspec"))
    git = ["git", "-c", "user.email=suite@example.invalid", "-c", "user.name=suite"]
    subprocess.run(git + ["init", "-q", root], check=True, capture_output=True)
    with open(os.path.join(root, ".gitignore"), "w") as f:
        f.write("/.goalspec/\n")
    with open(os.path.join(root, "tracked.txt"), "w") as f:
        f.write("committed line\n")
    subprocess.run(git + ["-C", root, "add", "-A"], check=True, capture_output=True)
    subprocess.run(git + ["-C", root, "commit", "-qm", "base"], check=True, capture_output=True)
    # Pre-dirty it: this is what makes case 16 discriminating.
    with open(os.path.join(root, "tracked.txt"), "a") as f:
        f.write("uncommitted work under review\n")
    with open(os.path.join(root, ".goalspec", "checkpoint-suite.md"), "w") as f:
        f.write("# checkpoint\n\n## Live goal-spec\n- criterion 1\n")
    return root

# A real wrapper script: consumes the prompt on stdin and emits the UNKNOWN-id transcript. Invoked
# as `bash <stub>`, so the leading word the hook resolves with `command -v` is the INTERPRETER —
# which is the point: what ran is not evidence of which vendor answered.
STUB_WRAP = ("#!/usr/bin/env bash\ncat >/dev/null\ncat <<'WRAPEOF'\n"
             + MODEL_UNKNOWN + "\n" + BULLETS + HOLD + "\nWRAPEOF\n")

PAYLOAD = "goal-spec: /nonexistent/spec.md\noutcome: /nonexistent/outcome.md\n"


# What each piped case must still see after `tail -20`. 30/31 need the BREAK itself, not any
# filled verdict: a synthetic hold on stdout would also match FILLED_RE.
TAIL_MARKERS = {
    # 0.60.2: 33's last line has incomplete=1, so through the filter the reader must now see a
    # parseable BREAK as the last verdict line, and no UNVERIFIED line. 49 keeps 33's old shape
    # (all counts 0), which must still end on the UNVERIFIED line.
    "33": [("derivedbreak", lambda o: (re.findall(r"^\[ADVERSARY-VERDICT:\s*(break|hold)\s+ungrounded=\d+",
                                                  o, re.M) or ["none"])[-1] == "break"),
           ("nounverified", lambda o: UNV not in o)],
    "49": [("unverified", lambda o: UNV in o.splitlines()[-1] if o.strip() else False),
           ("noparse", lambda o: "no well-formed verdict line" in o)],
    "34": [("unverified", lambda o: UNV in o.splitlines()[-1] if o.strip() else False),
           ("synthetic", lambda o: "repository content changed" in o)],
    "35": [("unverified", lambda o: UNV in o.splitlines()[-1] if o.strip() else False),
           ("bare", lambda o: "bare verdict, not a verified one" in o)],
    "28": [("verdict", lambda o: bool(FILLED_RE.search(o))),
           ("sandbox", lambda o: "declared its own sandbox" in o),
           ("quote", lambda o: "quote the [ADVERSARY-MODEL" in o)],
    "30": [("verdict", lambda o: "break ungrounded=2" in o),
           ("rcnote", lambda o: "returned a filled 'break'" in o)],
    "31": [("verdict", lambda o: "break ungrounded=2" in o),
           ("mutnote", lambda o: "MODIFIED the repository" in o),
           ("path", lambda o: "tracked.txt" in o)],
}


def _native(p):
    """A Git Bash path (/tmp/x, /c/Users/x) in Windows form; unchanged elsewhere."""
    if os.name != "nt" or not p.startswith("/"):
        return p
    r = subprocess.run([BASH, "-c", 'cygpath -w "$1"', "_", p], capture_output=True, text=True)
    return r.stdout.strip() or p


def _same_path(a, b):
    """Same parent (resolved, so 8.3 short names match) and same last name; works once b is gone."""
    def parent(x):
        return os.path.normcase(os.path.realpath(os.path.dirname(x.rstrip("\\/"))))
    return parent(a) == parent(b) and \
        os.path.basename(a.rstrip("\\/")).lower() == os.path.basename(b.rstrip("\\/")).lower()


def scratch_suffix(text, case_name, caller_tmpdir):
    """Cases 55-60: the private scratch directory the partner saw, and whether it is gone."""
    m = re.search(r"STUB-SCRATCH=([^|\n]*)\|([^|\n]*)\|([^\n]*)", text)
    if not m:
        return "+scratch-unseen"
    tmpdir, tmp, temp = m.group(1).rstrip("/"), m.group(2), m.group(3)
    # On Windows the partner's TMPDIR is a Git Bash path (/tmp/...) and TMP/TEMP are its Windows
    # form; python reads /tmp as a folder on the current drive, so convert before any check.
    td = _native(tmpdir)
    caller = os.path.realpath(caller_tmpdir or "/nonexistent")
    if not tmpdir or os.path.realpath(td) == caller:
        return "+scratch-shared"
    if (os.path.realpath(os.path.dirname(td)) != caller
            or not os.path.basename(td).startswith("goalspec-adversary-tmp.")):
        return "+scratch-elsewhere"
    native = case_name.startswith("59")
    want = "WINPATH:" + tmpdir if native else tmpdir
    if native or os.name != "nt":
        differ = tmp.rstrip("/") != want or temp.rstrip("/") != want
    else:
        differ = not (_same_path(tmp, td) and _same_path(temp, td))
    if differ:
        return "+scratch-tmp-temp-differ"
    if os.path.exists(td):
        return "+scratch-LEFT"
    return "+scratch-removed" + ("+native" if native else "")


def cap_suffix(res, case_name, elapsed, scratch_marker):
    """Cases 61-64: did the cap fire, did it say so, and did the partner's tree die with it."""
    err = res.stderr
    if case_name[:2] in ("61", "62", "66"):
        b = "+capped" if elapsed < 12 else "+uncapped"
        b += "+capnotice" if "stopped the partner after 2s" in err else "+nocapnotice"
        if case_name.startswith("62"):
            fills = re.findall(r"^\[ADVERSARY-VERDICT:\s*(break|hold)\s+ungrounded=\d+", res.stdout, re.M)
            b += "+break-kept" if fills and fills[-1] == "break" else "+break-lost"
        if case_name.startswith("61") and os.name == "nt":
            # 0.66.1: the cap runs on Windows through Git Bash; taskkill /T must take the child too.
            time.sleep(1)
            try:
                wpid = int(open(scratch_marker + ".childwin").read().strip())
                tl = subprocess.run(["tasklist", "/FI", "PID eq %d" % wpid, "/NH"],
                                    capture_output=True, text=True).stdout
                if str(wpid) in tl:
                    b += "+child-alive"
                    subprocess.run(["taskkill", "/F", "/PID", str(wpid)], capture_output=True)
                else:
                    b += "+child-gone"
            except (OSError, ValueError):
                b += "+child-unknown"
        if case_name[:2] in ("61", "66") and os.name != "nt":
            files = [(".child", "child")] + ([(".child2", "session-child")] if case_name.startswith("66") else [])
            time.sleep(0.5)
            for ext, label in files:
                try:
                    pid = int(open(scratch_marker + ext).read().strip())
                except (OSError, ValueError):
                    b += "+%s-unknown" % label
                    continue
                try:
                    os.kill(pid, 0)
                    b += "+%s-alive" % label
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    b += "+%s-gone" % label
        return b
    if case_name.startswith("63"):
        return "+uncapped" if elapsed >= 3 else "+cut-early"
    return "+capwarn" if "is not a whole number of seconds" in err else "+nocapwarn"


def classify(res, case_name, repo=REPO):
    branch = _classify(res, case_name, repo)
    if case_name[:2] in ("55", "56", "57", "58", "59"):
        branch += scratch_suffix(res.stdout + res.stderr, case_name, os.environ.get("TMPDIR"))
    return branch


def _classify(res, case_name, repo=REPO):
    err, out = res.stderr, res.stdout
    if case_name[:2] in TAIL_MARKERS:
        # Merged 2>&1 through the tail: everything is in `out`, stderr is empty. Short-circuit, or
        # the general path below reads the empty stderr and returns a plain "pass" that hides the loss.
        seen = [(label, pred(out)) for label, pred in TAIL_MARKERS[case_name[:2]]]
        lost = [n for n, ok in seen if not ok]
        return "tail20+" + "+".join(n for n, _ in seen) if not lost else "tail20-lost:" + ",".join(lost)
    if "refusing to re-enter" in err:
        return "recursion"
    if "not found on PATH" in err:
        return "not-found"
    if "kept the placeholder word" in err:
        # Cases 39 and 41-42 (0.60.2): the partner's last verdict line kept the placeholder word but
        # filled a count >=1. The LAST filled verdict line on stdout must be a break carrying the
        # partner's counts, no UNVERIFIED line may follow, and a read hold above must not win.
        fills = re.findall(r"^\[ADVERSARY-VERDICT:\s*(break|hold)\s+ungrounded=\d+.*\]$", out, re.M)
        b = "derived-break" if fills and fills[-1] == "break" else "derived-notbreak"
        lines = err.strip().splitlines()
        if lines and UNV in lines[-1]:
            b += "-unverified"
        if "(id from the" in out:
            b += "+hdrid"
        return b
    for marker, name in (("unfilled template ('break|hold'", "template-last"),
                         ("carries no [ADVERSARY-VERDICT:] line", "no-verdict-in-answer")):
        if marker not in err:
            continue
        # Cases 39 and 40. Each part is required: a synthetic hold on stdout, nothing of the partner's,
        # the filter-proof UNVERIFIED line last, the partner's finding still shown, and no
        # "verdict-shaped block" notice, which presents the output as a verdict to judge and quote.
        lines = err.strip().splitlines()
        b = name
        b += "+unverified" if lines and UNV in lines[-1] else "-nounverified"
        b += "+finding" if "BLOCKING - incomplete" in err else "-nofinding"
        if "verdict-shaped block was just produced" in err:
            b += "-signature"
        if out.strip() != HOLD:
            b += "-stdout"
        return b
    if "without a filled" in err:
        return "unfilled"
    branch = "bare-unverified" if "bare verdict with no evidence" in err else (
        "pass" if FILLED_RE.search(out) else "no-verdict")
    if "no [ADVERSARY-MODEL:] self-report" in err:
        branch += "+nomodel"
    elif "printed its model in its own header" in err:
        # 0.60.2: the id comes from the CLI banner. The printed line must be one the gate's real-id
        # test accepts, and it must name its source. Cases 12, 15, 45.
        m = re.search(r"^\[ADVERSARY-MODEL:\s*(.*\(id from the .*)\]\s*$", out, re.M)
        cid = m.group(1).rsplit("/", 1)[-1].strip().lower() if m else ""
        ok = (m and "CLI header" in m.group(1) and len(cid) >= 2 and not re.search(r"\s", cid)
              and cid != "unknown" and re.search(r"[a-z]", cid) and re.search(r"[0-9.-]", cid))
        branch += "+hdrid=" + cid if ok else "+hdrid-bad"
    elif "NOT an exact id" in err:
        # The branch must (a) name the gate's ruling so the hook cannot contradict its own consumer,
        # and (b) refuse to launder the resolved first argument into a vendor claim. A warning that
        # drops either half re-creates the over/under-claim it exists to prevent.
        ok = "write model=same" in err and "NOT proof of vendor" in err
        branch += "+idunresolved" if ok else "+idunresolved-badguidance"
    if "declared its own sandbox" in err:
        m = re.search(r'declared its own sandbox -- "([^"]*)"', err)
        fwd = m.group(1) if m else ""
        # The forward must carry the HEADER line verbatim (26: not a later line of the same shape),
        # name its consumer, and state write failure only as conditional on the mode (27).
        want = "sandbox: danger-full-access" if case_name.startswith("27") else "sandbox: workspace-write"
        ok = (fwd.startswith(want) and "SKILL.md step 6" in err
              and "If that mode restricts writes" in err)
        branch += "+sandboxfwd" if ok else "+sandboxfwd-wrong"
    if "write error" in err:
        branch += "+brokenpipe"
    if case_name.startswith("08"):
        branch += "+tmpdir-rw" if "STUB-TMPDIR-WRITABLE=yes" in out else "+tmpdir-ro"
    if case_name.startswith("09"):
        m = re.search(r"STUB-PWD=(.+)", out)
        seen = os.path.realpath(m.group(1).strip()) if m else "?"
        gcd_m = re.search(r"STUB-GCD=(.+)", out)
        gcd = os.path.realpath(gcd_m.group(1).strip()) if gcd_m else "?"
        # NOT os.path.join(REPO, ".git"): when REPO is itself a linked worktree (e.g. this suite
        # run from inside one), REPO/.git is a FILE (a gitdir pointer), not the shared common dir,
        # so that join silently produced the wrong path and this branch fell through to the
        # generic +cwd: catch-all. Ask git for REPO's real common dir instead — correct whether
        # REPO is the main worktree or a linked one. Confirmed real, 2026-09-17: reproduced by hand
        # (an UNSANDBOXED nested worktree, pre-fix hook) and independently reproduced again by a
        # subagent adversary (Opus) running outside any sandbox.
        # CORRECTION, same day: this join bug is NOT what caused the external adversary's own
        # `pass+root` reports in rounds 1 and 2 — that symptom comes from the branch below (`seen
        # == REPO`, REVIEW_ROOT staying at REPO_ROOT because SOME step of the isolation attempt did
        # not complete — the hook's `worktree add` call itself, or an earlier prerequisite:
        # git-common-dir resolution, `mktemp`, `rmdir`, or `_adv_materialize_reviewed_state`; ANY of
        # those failing takes this same fallback path), which this join fix cannot touch. The
        # executor's original comment here claimed the join fix explained the symptom; a follow-up
        # adversary round (Opus, fresh context, outside codex's sandbox) proved that false by
        # reproducing the PRE-fix hook from inside an unsandboxed nested worktree and getting
        # `pass+cwd:...`, never `pass+root`. Two separate, real defects, not one — see the comment
        # on the `+root` branch below for what actually explains rounds 1 and 2 (worktree add
        # specifically, in those two observed cases — not asserted as the only possible cause).
        # Join BEFORE realpath: git prints a relative `.git` from the main worktree, and realpath
        # alone resolves it against this process's cwd — REPO, which only matched while case 09
        # itself ran inside REPO.
        repo_git = subprocess.run(
            ["git", "-C", repo, "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, check=True).stdout.strip()
        repo_git = os.path.realpath(os.path.join(repo, repo_git))
        if seen == os.path.realpath(repo):
            # isolation unavailable, un-isolated fallback landed at the case repo itself — CORRECT here, not
            # only a degraded case: this branch is EXPECTED (not a regression) whenever ANY step of
            # the hook's isolation attempt does not complete (common-dir resolution, `mktemp`,
            # `rmdir`, the `git worktree add` call itself, or materializing the reviewed state into
            # it), e.g. from inside a write-restricted sandbox that cannot create a second linked
            # worktree. In the two observed cases below THIS is what actually explains the external
            # adversary's `pass+root` in rounds 1 and 2 (2026-09-17) — specifically `worktree add`
            # failing, not the git-common-dir join fix above, which cannot produce this branch (see
            # the CORRECTION comment there) — but the branch itself is reached by any of the steps
            # named above, not only that one.
            # Observed live: the external adversary reviewing this fix, itself already running from
            # an isolated review copy, hit `Operation not permitted` attempting the nested worktree
            # its own reproduction needed and correctly fell back here. (Likely cause, NOT
            # independently confirmed: its sandbox grants write access only under its own workdir,
            # and git needs to write into the repo's shared .git/worktrees/, outside that — a
            # plausible read of the error, not a verified mechanism.) A THIRD, independent adversary
            # round (subagent, Opus, running outside any sandbox) confirmed the isolation mechanism
            # itself is sound: both a normal run and a hand-built nested-worktree reproduction, run
            # unsandboxed, reliably reach `pass+isolatedroot` — this `+root` fallback is specific to
            # a write-restricted reviewer, not a property of the shipped hook. This suite's own
            # `expect` for case 09 stays `pass+isolatedroot` on purpose — that is what MUST hold in a
            # normal, unsandboxed
            # environment (every real CI run, every ordinary dev checkout), and weakening it would
            # hide a genuine future regression there. A sandboxed reviewer seeing `pass+root`
            # instead is this fallback working as designed, not a new defect to re-report.
            # 0.49.2: the dump of this red now names the cause. Measured inside codex's
            # workspace-write sandbox, 2026-10-07 (run from a linked worktree): it is `mktemp`
            # under the common .git (`Operation not permitted`), not `worktree add` — 36/37 pin both.
            branch += "+root"
        elif gcd == repo_git and seen.startswith(repo_git + os.sep):
            branch += "+isolatedroot"  # isolated review copy, provably under the case repo's git-common-dir
        else:
            branch += "+cwd:" + seen
    if case_name.startswith("14"):
        # The resolved bin must be the WRAPPER interpreter, never a vendor binary — that is the
        # whole point of refusing to read `command -v` as vendor evidence.
        branch += "+wrapperbin" if re.search(r"bin='[^']*/bash'", err) else "+notwrapper"
    if case_name.startswith("11"):
        branch += "+warned" if "not inside any git repo" in err else "+silent"
    if case_name[:2] in ("20", "56"):
        # Both halves: the break must reach stdout intact, AND the nonzero exit must be called out
        # as a COVERAGE limit rather than swallowed.
        kept = "break ungrounded=2" in out
        warned = "returned a filled 'break'" in err
        branch = ("pass+rcwarned" if kept and warned
                  else ("break-suppressed" if not kept else "pass+rcsilent"))
    if case_name[:2] in ("16", "17", "19", "32", "52", "53", "54", "58"):
        # Two halves, both required: the hook must SAY the partner modified the tree, and it must
        # NAME the path. A warning that cannot name what changed sends the operator to a blank
        # `git status` on an already-dirty tree — the same blindness the content fingerprint exists
        # to remove.
        said = "MODIFIED the repository" in err
        named = ("tracked.txt" in err if case_name[:2] in ("16", "17", "32", "58")
                 else "checkpoint-%s.md" % OWN_SID in err if case_name.startswith("52")
                 else "checkpoint-%s.md" % OTHER_SID in err if case_name[:2] in ("53", "54")
                 else "checkpoint-suite.md" in err)
        if said and named:
            # 16/19: the clean hold is degraded, so stdout must carry a hold and stderr must say so.
            # 17: the break must survive verbatim on stdout.
            if case_name.startswith("17"):
                branch = ("pass+mutation-warned" if "break ungrounded=2" in out
                          else "break-suppressed")
            else:
                # The degraded hold must not print $OUT to stdout: the partner's own lines
                # there would sit next to the synthetic hold and read as its evidence.
                leaked = "probe: one real evidence line" in out
                branch = ("mutation-leaked-out" if leaked
                          else "mutation-unverified"
                          if "Degraded to UNVERIFIED" in err and FILLED_RE.search(out)
                          else "mutation-not-degraded")
        else:
            branch += "+mutation-missed" if not said else "+mutation-unnamed"
        # The other-writer hedge: required un-isolated (32), forbidden isolated (16/17/19). Both
        # halves need the evidence bar, or the hedge is a free pass for blaming "another session".
        if "ANOTHER WRITER" in err:
            branch += ("+otherwriter" if "evidence naming the other writer" in err
                       and "the partner reading stands" in err else "+otherwriter-no-evidence-bar")
    if case_name.startswith("51") and "MODIFIED the repository" in err:
        # Another session's file is not this partner's write: naming it is the false warning.
        branch += "+other-session-file-reported"
    if case_name[:2] in ("22", "23", "65", "67", "68", "69", "70"):
        if "added '-s workspace-write'" in err:
            branch += "+codexdefaulted"
        elif "sets no sandbox mode" in err:
            branch += "+codexwarned"
        else:
            branch += "+codexsilent"
        m = re.search(r"STUB-ARGS=(.*)", out)
        args = m.group(1).split() if m else []
        # 0.68.0: the structured answer appends `--output-schema <scratch>/review-schema.json -o
        # <scratch>/review-answer.json` to a codex command; the sandbox flags are checked before it.
        if (len(args) >= 4 and args[-4] == "--output-schema" and args[-3].endswith("/review-schema.json")
                and args[-2] == "-o" and args[-1].endswith("/review-answer.json")):
            args = args[:-4]
        if case_name[:2] in ("22", "68"):
            branch += "+ww" if args[-2:] == ["-s", "workspace-write"] else "+noflag"
        else:
            want = {"23": ["-s", "read-only"], "65": ["exec", "--full-auto"],
                    "67": ["exec", "-p", "suiteprofile"], "69": ["exec", "-p=suiteprofile"],
                    "70": ["exec", "-psuiteprofile"]}[case_name[:2]]
            branch += "+kept" if args == want else "+changed:" + " ".join(args)
    if case_name[:2] in ("36", "37", "38"):
        # Fail-open, not just a notice: the partner must have run in the LIVE repo (the dir that
        # holds the common .git), never in a half-built review copy.
        m = re.search(r"STUB-PWD=(.+)", out)
        g = re.search(r"STUB-GCD=(.+)", out)
        live = bool(m and g) and os.path.realpath(m.group(1).strip()) == \
            os.path.dirname(os.path.realpath(g.group(1).strip()))
        if not live:
            return branch + "+not-live"
    if case_name[:2] == "38":
        line = re.search(r"Cause: (.*)", err)
        cause = line.group(1) if line else ""
        branch += "+cause:copy" if "copying the uncommitted state into it failed" in cause else (
            "+cause:hooknoise" if "post-checkout" in cause else "+nocause")
    if case_name[:2] == "36":
        named = ("could not materialize an isolated review copy" in err
                 and re.search(r"Cause: fatal: .*worktrees", err))
        branch += "+cause:git" if named else (
            "+nocause" if "could not materialize" in err else "+silent")
    if case_name[:2] == "37":
        named = ("could not create a directory for an isolated review copy" in err
                 and re.search(r"Cause: mktemp: .*(Permission denied|Operation not permitted)", err))
        branch += "+cause:mktemp" if named else (
            "+nocause" if "isolated review copy" in err else "+silent")
    if case_name.startswith("24"):
        contaminated = "MODIFIED the repository" in err
        branch = "pass+isolated-immune" if (branch == "pass" and not contaminated) \
            else "FALSE-POSITIVE-" + branch
    return branch


def suite(hook, workdir):
    rows = []
    fakebin = os.path.join(workdir, "fakebin")
    os.makedirs(fakebin, exist_ok=True)
    codex_path = os.path.join(fakebin, "codex")
    with open(codex_path, "w") as f:
        f.write(CODEX_STUB)
    os.chmod(codex_path, 0o755)
    readonly = []
    for name, transcript, env_extra, cwd, expect in CASES:
        env = dict(os.environ)
        env.pop("GOAL_ADVERSARY_ACTIVE", None)
        env.pop("GOAL_ADVERSARY_CMD", None)
        env.pop("GOAL_CONFIG_PATH", None)
        env.pop("CLAUDE_CODE_SESSION_ID", None)  # the suite runs inside a session; cases set their own
        # The subagent-first gate (0.66.0) has its own suite, test/subagent-gate-branches.py; here it
        # is off, so a case with a session id still reaches the partner it is about.
        env["GOAL_ADVERSARY_AFTER_SUBAGENT"] = "0"
        # The round cap (0.68.0) keeps a ledger in the per-session state directory: give each case
        # its own, never the real one (a shared one made later cases hit the cap of earlier ones).
        env["XDG_STATE_HOME"] = env["LOCALAPPDATA"] = os.path.join(workdir, "state-" + name[:2])
        # The sessions that exist (0.63.1): never the real ~/.claude, so a case sees only these.
        cfg = os.path.join(workdir, "claude-config-" + name[:2])
        env["CLAUDE_CONFIG_DIR"] = cfg
        if name[:2] in ("51", "52", "53", "54"):
            pd = os.path.join(cfg, "projects", "-suite-project")
            os.makedirs(pd, exist_ok=True)
            for sid in ([] if name.startswith("54") else [OWN_SID]) + [OTHER_SID]:
                open(os.path.join(pd, sid + ".jsonl"), "w").close()
        env["PATH"] = fakebin + os.pathsep + env.get("PATH", "")
        if name[:2] in ("22", "68"):
            # 0.74.0: the added `-s workspace-write` belongs to a round whose reads are not limited;
            # the limited one, the default, is test/partner-scope-branches.py.
            env["GOAL_CONFIG_PATH"] = os.path.join(workdir, "scope-open.json")
            with open(env["GOAL_CONFIG_PATH"], "w") as f:
                f.write('{"adversary": {"scope": "open"}}')
        stubs = {"STUB_TMPDIR": STUB_TMPDIR, "STUB_PWD": STUB_PWD, "STUB_WRAP": STUB_WRAP,
                 "STUB_MUTATE": STUB_MUTATE, "STUB_MUTATE_BREAK": STUB_MUTATE_BREAK,
                 "STUB_CLEAN": STUB_CLEAN, "STUB_MUTATE_RUNSTATE": STUB_MUTATE_RUNSTATE,
                 "STUB_BREAK_RC": STUB_BREAK_RC, "STUB_HOLD_RC": STUB_HOLD_RC,
                 "STUB_BREAK_RC_PAD": STUB_BREAK_RC_PAD,
                 "STUB_MUTATE_BREAK_PAD": STUB_MUTATE_BREAK_PAD,
                 "STUB_CONCURRENT_COMMIT": STUB_CONCURRENT_COMMIT,
                 "STUB_RUNSTATE_OTHER": STUB_RUNSTATE_OTHER, "STUB_RUNSTATE_OWN": STUB_RUNSTATE_OWN,
                 "STUB_SCRATCH": STUB_SCRATCH, "STUB_SCRATCH_BREAK_RC": STUB_SCRATCH_BREAK_RC,
                 "STUB_SCRATCH_NOVERDICT": STUB_SCRATCH_NOVERDICT,
                 "STUB_SCRATCH_MUTATE": STUB_SCRATCH_MUTATE,
                 "STUB_SCRATCH_SLEEP": STUB_SCRATCH_SLEEP,
                 "STUB_SLOW_SILENT": STUB_SLOW_SILENT, "STUB_SLOW_BREAK": STUB_SLOW_BREAK,
                 "STUB_SLOW_OK": STUB_SLOW_OK, "STUB_SLOW_NEWSESSION": STUB_SLOW_NEWSESSION}
        if name.startswith("59"):
            winbin = os.path.join(workdir, "winbin")
            os.makedirs(winbin, exist_ok=True)
            with open(os.path.join(winbin, "cygpath"), "w") as f:
                f.write(FAKE_CYGPATH)
            os.chmod(os.path.join(winbin, "cygpath"), 0o755)
            env["PATH"] = winbin + os.pathsep + env["PATH"]
        scratch_marker = os.path.join(workdir, "scratch-marker-" + name[:2])
        env["SCRATCH_MARKER"] = scratch_marker
        if transcript in stubs:
            stub = os.path.join(workdir, "stub-" + name + ".sh")
            with open(stub, "w") as f:
                f.write(stubs[transcript])
            env["GOAL_ADVERSARY_CMD"] = "bash " + stub
        elif transcript is not None:
            fixture = os.path.join(workdir, "out-" + name + ".txt")
            with open(fixture, "w") as f:
                f.write(transcript)
            # The stub drains stdin first: a bare `cat fixture` never reads what the hook pipes
            # in, so a fast `cat` could exit before the hook's printf finished and SIGPIPE it
            # (rc 141 under pipefail, case 64 on ubuntu, p-664d48499e).
            drain = os.path.join(workdir, "drain-" + name + ".sh")
            with open(drain, "w") as f:
                f.write('#!/bin/bash\ncat >/dev/null\ncat "%s"\n' % fixture)
            env["GOAL_ADVERSARY_CMD"] = "bash " + drain
        env.update(env_extra)
        if env.get("GOAL_ADVERSARY_CMD", "").startswith("FAKEBIN/"):
            env["GOAL_ADVERSARY_CMD"] = fakebin + env["GOAL_ADVERSARY_CMD"][len("FAKEBIN"):]
        pipe = env.pop("_PIPE", None)
        hook_marker = None
        case_repo = REPO
        if cwd == "WORKDIR":
            run_cwd = workdir
        elif cwd == "MUTREPO_UNBORN":
            run_cwd = make_mutrepo_unborn(workdir, name)
        elif cwd == "MUTREPO":
            run_cwd = make_mutrepo(workdir, name)
        elif cwd == "MUTREPO_SUBDIR":
            # Case 09 used to run from REPO/test, so the hook created its review copy under THIS
            # repo's .git — which a write-restricted partner sandbox denies (codex workspace-write:
            # `mktemp ... .git/goalspec-review-*: Operation not permitted`, p-804f4593cc). A
            # throwaway repo under the workdir (TMPDIR, writable there) tests the same thing: an
            # invocation from a subdirectory lands in an isolated copy under the repo's own
            # git-common-dir.
            case_repo = make_mutrepo(workdir, name)
            run_cwd = os.path.join(case_repo, "sub")
            os.makedirs(run_cwd)
        elif cwd == "MUTREPO_WTBLOCKED":
            run_cwd = make_mutrepo(workdir, name)
            open(os.path.join(run_cwd, ".git", "worktrees"), "w").close()
        elif cwd == "MUTREPO_HOOKNOISE":
            run_cwd = make_mutrepo(workdir, name)
            # A repo-local core.hooksPath outranks a global/system one, which would otherwise make
            # git skip .git/hooks and let this case pass against the buggy draft (an adversary
            # reproduced that). The marker, outside the repo, proves the hook actually ran.
            hooks_dir = os.path.join(run_cwd, ".git", "suite-hooks")
            os.makedirs(hooks_dir)
            hook_marker = run_cwd + ".hook-ran"
            with open(os.path.join(hooks_dir, "post-checkout"), "w") as f:
                f.write("#!/bin/sh\ntouch '%s'\necho 'husky - post-checkout hook ran' >&2\n"
                        % hook_marker)
            os.chmod(os.path.join(hooks_dir, "post-checkout"), 0o755)
            subprocess.run(["git", "-C", run_cwd, "config", "core.hooksPath", hooks_dir],
                           check=True, capture_output=True)
            secret = os.path.join(run_cwd, "secret.txt")
            open(secret, "w").close()
            os.chmod(secret, 0)
        elif cwd == "MUTREPO_GCDREADONLY":
            run_cwd = make_mutrepo(workdir, name)
            readonly.append(os.path.join(run_cwd, ".git"))
            os.chmod(readonly[-1], 0o555)
        else:
            run_cwd = cwd or REPO
        argv = [BASH, "-c", 'bash "$1" 2>&1 | ' + pipe, "_", hook] if pipe else [BASH, hook]
        if name[:2] in ("37", "38") and os.name == "nt":
            # Both make a step fail with chmod (a read-only .git, a mode-0 file); NTFS ignores it.
            skip = "skipped (windows): chmod does not deny on NTFS"
            rows.append((name, skip, skip, subprocess.CompletedProcess(argv, 0, "", "")))
            continue
        if name.startswith("66") and os.name == "nt":
            # A child in a session of its own is a POSIX shape (start_new_session); 61 and 62 run on
            # Windows since 0.66.1, through Git Bash.
            skip = "skipped (windows): no POSIX sessions"
            rows.append((name, skip, skip, subprocess.CompletedProcess(argv, 0, "", "")))
            continue
        if name.startswith("60") and os.name == "nt":
            # Windows has no process groups to signal (no os.killpg): shown as skipped, never dropped.
            skip = "skipped (windows): no os.killpg"
            rows.append((name, skip, skip, subprocess.CompletedProcess(argv, 0, "", "")))
            continue
        if name.startswith("60"):
            # SIGTERM to the whole process group once the partner is running, the way a timeout or
            # a Ctrl-C reaches it. --compare runs suite() twice in one workdir: a marker left by the
            # first run would end the wait at once and be read as the second run's.
            if os.path.exists(scratch_marker):
                os.remove(scratch_marker)
            proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=env, cwd=run_cwd,
                                    start_new_session=True)
            proc.stdin.write(PAYLOAD)
            proc.stdin.close()
            proc.stdin = None  # Python 3.9's communicate() flushes a closed stdin and raises
            deadline = time.time() + 20
            while not os.path.exists(scratch_marker) and time.time() < deadline:
                time.sleep(0.1)
            time.sleep(0.3)
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            out, err = proc.communicate(timeout=30)
            res = subprocess.CompletedProcess(argv, proc.returncode, out, err)
            marker = open(scratch_marker).read() if os.path.exists(scratch_marker) else ""
            branch = ("killed" if proc.returncode not in (0, None) else "not-killed") \
                + scratch_suffix(marker, name, os.environ.get("TMPDIR"))
            rows.append((name, branch, expect, res))
            continue
        started = time.time()
        try:
            res = subprocess.run(argv, input=PAYLOAD, capture_output=True,
                                 text=True, env=env, cwd=run_cwd, timeout=30)
        finally:
            # Restore write access, or TemporaryDirectory cannot clean the workdir up.
            while readonly:
                os.chmod(readonly.pop(), 0o755)
        branch = classify(res, name, case_repo)
        if name[:2] in ("61", "62", "63", "64", "66"):
            branch += cap_suffix(res, name, time.time() - started, scratch_marker)
        if hook_marker and not os.path.exists(hook_marker):
            branch += "+hook-did-not-run"
        rows.append((name, branch, expect, res))
    return rows


def dump_output(res):
    # A red that does not reproduce (05 went `unfilled` once on macOS CI, run 36776930854, then
    # passed on rerun) leaves nothing to diagnose unless the failing run prints what the hook
    # emitted. Only on EXPECT FAILED, so a green run and the --compare table stay unchanged.
    # Head AND tail past 80 lines: the hook's notices come before up to 40 echoed transcript lines
    # on some paths, so a tail alone could drop the one notice that explains the branch.
    print("    exit=%s" % res.returncode)
    for label, text in (("stderr", res.stderr), ("stdout", res.stdout)):
        lines = text.splitlines()
        print("    --- %s (%d lines) ---" % (label, len(lines)))
        if len(lines) > 80:
            lines = lines[:40] + ["... %d lines omitted ..." % (len(lines) - 80)] + lines[-40:]
        for line in lines:
            print("    | " + line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("hook", nargs="?", default=DEFAULT_HOOK)
    ap.add_argument("--compare", metavar="OTHER_HOOK")
    ap.add_argument("--expected", default="", help="case-name prefixes whose diff is INTENDED")
    a = ap.parse_args()

    expected = [s.strip() for s in a.expected.split(",") if s.strip()]
    with tempfile.TemporaryDirectory() as workdir:
        rows = suite(a.hook, workdir)
        other = suite(a.compare, workdir) if a.compare else None

    failures = 0
    for i, (name, branch, expect, res) in enumerate(rows):
        flag = ""
        if branch != expect:
            flag = "   <-- EXPECT FAILED: wanted %s" % expect
            failures += 1
        if other and other[i][1] != branch:
            tag = "EXPECTED-DIFF" if any(name.startswith(p) for p in expected) else "DIFFERS"
            flag += "   <-- %s: %s" % (tag, other[i][1])
        print("%-28s %-28s%s" % (name, branch, flag))
        if branch != expect:
            dump_output(res)

    rc = 0
    if failures:
        print("\n%d expect assertion(s) failed" % failures)
        rc = 1
    if other:
        diffs = [r[0] for r, o in zip(rows, other) if r[1] != o[1]]
        unexpected = [d for d in diffs if not any(d.startswith(p) for p in expected)]
        if diffs:
            print("\n%d branch(es) changed vs compare: %s" % (len(diffs), ", ".join(diffs)))
        if unexpected:
            print("REGRESSION: %d unexpected: %s" % (len(unexpected), ", ".join(unexpected)))
            rc = 1
        if expected_check.report(expected, [r[0] for r in rows], diffs):
            rc = 1
        elif not unexpected and not failures:
            print("\nparity OK — %d branches, %d intended change(s)" % (len(rows), len(diffs)))
    return rc


if __name__ == "__main__":
    sys.exit(main())
