#!/usr/bin/env bash
# announce-checkpoint-name.sh — SessionStart hook. Non-blocking, one line of context (two after a
# compaction).
#
# What it does: tells this session the exact filename its durable checkpoint must use —
# `.goalspec/checkpoint-<session_id>.md` — because the harness knows the session id and the agent
# does not.
#
# Why it exists. `references/durable-artifact.md` ("Where it lives") asks the agent to DERIVE a
# per-session token so two concurrent sessions in one project stop writing to one shared file.
# (Not "cannot clobber": nothing here guarantees that, and saying so is the overclaim two
# separate adversary rounds on this hook kept catching.) That rule was written after a live incident (two paperclip agents, one fixed path), and
# two adversary rounds on it landed the same complaint from different angles: a token the agent
# picks is not guaranteed distinct, and a token the agent derives from "a timestamp with seconds"
# or a pid is not distinct in the limit either. Both criticisms are about the agent having to
# invent uniqueness it has no access to.
#
# It never had to. The SessionStart payload carries `session_id` — verified by running it, not by
# reading about it: a probe hook in a throwaway project injected this exact message, and a child
# session asked (with no tools available) for its own checkpoint path answered with the announced
# name. So the token is not derived, not picked, and not probabilistic: it is handed over, and the
# naming rule degrades to "use the name you were given".
#
# What that is NOT, because an adversary round on this very hook caught the first draft claiming
# it: the harness DOCUMENTS the `session_id` field, it does not publish a uniqueness guarantee. So
# neither this hook nor the rule it serves may say two sessions "cannot" collide. What is
# supported, and all this claims: the token is the identifier the harness itself reports, the
# agent neither picks nor derives it, and in the one live check the announced id was exactly the
# session transcript basename. That is the third overclaim of the same class on this one rule --
# stating a guarantee nobody handed us -- which is why the wording here is deliberately narrow.
#
# What this is NOT: a gate. It cannot refuse a write and does not try to — `SessionStart` has no
# such power. The enforcing half lives in `hooks/precheck-checkpoint-overwrite.sh` (`PreToolUse` on
# `Write|Edit`) and is deliberately NARROWER than this announcement: it refuses only a write over a
# checkpoint that already exists and that this session never wrote, never a name that merely
# differs from the one announced here. So an agent that ignores this line and invents its own name
# is not stopped -- it is only stopped from taking somebody else-s file.
#
# Consumer of what it emits (instrument-consumer trace): the AGENT, via `additionalContext` — no
# code reads it. If it never arrives (older harness, no `session_id`, hook disabled, another
# harness entirely), nothing breaks and nothing is gated: the rule in `references/durable-artifact.md`
# still stands on its own and the agent derives a token as before. Fail-open is the whole contract.
#
# Behavior:
#   * `source` is "compact" and `.goalspec/checkpoint-<session_id>.md` exists in the cwd, the
#     project dir or a folder above them -> a
#     second line: reread it, and the step file of the step in course, before going on.
#   * `source` is "compact" and hooks/save-before-compact.sh left its copy less than 30 minutes ago ->
#     one more line that sends the agent to it (0.76.0, hooks/lib/compact_state.py).
#   * `session_id` present -> one line of additionalContext naming the exact path. Always, on every
#     source (startup / resume / clear / compact) — a compacted session is precisely one that may
#     have lost the name.
#   * No `session_id`, unreadable stdin, malformed JSON -> silent exit 0. Never blocks, never errors.
#
# Registered by hooks/hooks.json alongside enable-autoupdate.sh (two SessionStart hooks, each
# fail-opening on its own — same shape as the three Stop hooks).

INPUT=$(cat)

# Portable interpreter resolver — same as every other hook in this plugin.
PY=$(command -v python3 2>/dev/null || command -v python 2>/dev/null || echo python3)
# Claude Code writes the payload as UTF-8, but on Windows python reads stdin, prints and open()s
# with the system code page (cp1252): an accented path arrived garbled and the hook went silent,
# and a file with an accent was misread or rewritten (p-ee6150b00b). Force UTF-8 for every python.
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

GS_LIB="$(dirname "$0")/lib"
[ -f "$GS_LIB/compact_state.py" ] || GS_LIB="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib"
export GS_LIB
RESULT=$(printf '%s' "$INPUT" | "$PY" -c '
import json, os, sys, re

def silent():
    sys.exit(0)

try:
    data = json.load(sys.stdin)
except Exception:
    silent()

sid = data.get("session_id")
if not (isinstance(sid, str) and sid.strip()):
    silent()
sid = sid.strip()

# The id goes into a FILENAME, so it is constrained to what the read-side matchers accept
# (hooks/lib/terminal_actions.py CHECKPOINT_PATH_RE and nudge-decompose.sh, both
# `checkpoint(-[A-Za-z0-9._-]+)?\.md`). A real session id is a uuid and passes untouched; anything
# carrying a path separator or an exotic character would silently produce a name those matchers
# reject, so refuse to announce a name rather than announce a broken one.
if not re.match(r"^[A-Za-z0-9._-]+$", sid):
    silent()

# NOT truncated. Eight characters would read better and would be very unlikely to collide, but
# "very unlikely" is a probabilistic claim someone then has to defend -- and defending exactly that
# kind of claim is what cost this rule two adversary rounds. The full id carries whatever
# distinctness the harness put in it, no more and no less, and costs nothing but filename length.
msg = (
    "[GOALSPEC] If this session writes a durable checkpoint (SKILL.md Execute step -- only for a "
    "long or multi-round run; never create one speculatively), use this exact path: "
    ".goalspec/checkpoint-{}.md -- the token is the identifier the harness reports for this session, "
    "handed to you rather than chosen or derived by you. Do not invent a different name. "
    "Any other file this session creates in .goalspec/ is named <kind>-{}.<ext> too, so the "
    "goalspec rail that watches the adversary can tell it from another session\x27s files."
).format(sid, sid)

# After a compaction the agent has a summary, not the spec. If this session already wrote its
# checkpoint, say so and send it back there; without that file there is nothing to reread.
if data.get("source") == "compact":
    name = "checkpoint-{}.md".format(sid)
    roots = []
    for root in (data.get("cwd"), os.environ.get("CLAUDE_PROJECT_DIR")):
        # A cd moves the payload cwd below the project, so the parents are looked at too.
        while isinstance(root, str) and os.path.isabs(root) and root not in roots:
            roots.append(root)
            root = os.path.dirname(root)
    for root in roots:
        path = os.path.join(root, ".goalspec", name)
        if os.path.isfile(path):
            msg += (
                "\n[GOALSPEC] This conversation was just compacted, and this session has a checkpoint: "
                "{}. If its goalspec run is still open, Read it before anything else: the live "
                "goal-spec, what is done and what is next are there, and a summary can drop or change "
                "them. Then Read the steps/ file of the step you are at (execute.md, adversary.md or "
                "close.md, next to the skill page) before you go on. A verdict you only remember from "
                "the summary is not a quoted verdict. If the run is already closed, ignore this."
            ).format(path)
            break
    # What save-before-compact.sh copied from the transcript (0.76.0). It needs no checkpoint.
    try:
        sys.path.insert(0, os.environ.get("GS_LIB") or "")
        import compact_state
        saved = compact_state.note(sid)
    except Exception:
        saved = ""
    if saved:
        msg += "\n" + saved

print(json.dumps({
    "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg},
}))
' 2>/dev/null)

[ -z "$RESULT" ] && exit 0
printf '%s\n' "$RESULT"
exit 0
