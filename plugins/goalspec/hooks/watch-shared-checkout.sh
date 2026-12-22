#!/usr/bin/env bash
# watch-shared-checkout.sh — two sessions in one git checkout (p-f60dbca615, 0.73.0).
#
# Why: one session committed believing it was on main while the checkout was on the other's branch
# (2026-10-19), and on 2026-12-21 another window switched the branch during a review. Nothing told
# either agent.
#
#   PostToolUse Write|Edit   when the session writes its `## Goal-spec` to its checkpoint and another
#                            session is active in the same checkout: a note to the agent and the human,
#                            once per other session. A spec posted only as text gets no note.
#   PreToolUse Bash          a `git commit`, or a `git push` of the current branch, when somebody else
#                            switched the branch: denied ONCE per switch and agent, naming both branches. The
#                            retry passes. The session's own switches do not count (exception: a command
#                            left in the background that does not name the branch; it costs one retry).
#
# How it knows, and what it does not see: lib/shared_checkout.py. Only in sessions that entered
# goalspec or wrote a spec, like precheck-terminal-push.sh. GOAL_SHARED_CHECKOUT=0 turns it off.
# Threat model: an accident between sessions of one user. Not a deliberate evasion, another user's
# session, or two agents editing the same files on the same branch.
#
# Fail-open: any error prints nothing. Registered by hooks/hooks.json.

INPUT=$(cat)

# Nothing to say in most calls: leave before python starts (lib/fast_exit.sh; on any doubt, go on).
. "${0%/*}/lib/fast_exit.sh" 2>/dev/null
{ gs_no_commit_nor_checkpoint || gs_no_spec_nor_entry; } 2>/dev/null && exit 0

[ "${GOAL_SHARED_CHECKOUT:-}" = "0" ] && exit 0

PY=$(command -v python3 2>/dev/null || command -v python 2>/dev/null || echo python3)
# UTF-8 for every python: on Windows it would read stdin and files with cp1252 (p-ee6150b00b).
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

RESULT=$(printf '%s' "$INPUT" | LIBDIR="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib" "$PY" -I -S -X utf8 -c '
import json, os, sys
try:
    sys.path.insert(0, os.environ["LIBDIR"])
    import shared_checkout, terminal_actions
    data = json.load(sys.stdin)
    sig = terminal_actions.transcript_signals(data.get("transcript_path"))
    # The spec being written right now is not in the transcript yet; answer() checks that it is one.
    if data.get("hook_event_name") == "PostToolUse" or sig.get("goal_spec") or sig.get("goalspec_entered"):
        out = shared_checkout.answer(data)
        if out:
            print(json.dumps(out))
except Exception:
    pass
' 2>/dev/null)

[ -z "$RESULT" ] && exit 0
printf '%s\n' "$RESULT"
exit 0
