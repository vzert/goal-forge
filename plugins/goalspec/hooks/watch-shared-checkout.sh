#!/usr/bin/env bash
# watch-shared-checkout.sh — PostToolUse hook (matcher: Write|Edit), new in 0.73.0 (p-f60dbca615).
#
# Why: two sessions in one git checkout switch each other's branch. One committed believing it was on main
# while the checkout was on the other's branch (2026-10-19), and it happened again on 2026-12-21. Neither
# agent knew the other was there.
#
# What it does: when the session writes its `## Goal-spec` to its checkpoint and another session was just
# active in the same checkout, it tells the agent and the human, once per other session, and suggests a
# worktree. It never stops anything: an agent that stays in the shared folder can still commit on the wrong
# branch. A spec posted only as text gets no notice.
#
# Who counts as "just active", and the limits: lib/shared_checkout.py. GOAL_SHARED_CHECKOUT=0 turns it off.
# Fail-open: any error prints nothing. Registered by hooks/hooks.json.

INPUT=$(cat)

# Nothing to say in most calls: leave before python starts (lib/fast_exit.sh; on any doubt, go on).
. "${0%/*}/lib/fast_exit.sh" 2>/dev/null
gs_payload_without_checkpoint_spec 2>/dev/null && exit 0

[ "${GOAL_SHARED_CHECKOUT:-}" = "0" ] && exit 0

PY=$(command -v python3 2>/dev/null || command -v python 2>/dev/null || echo python3)
# UTF-8 for every python: on Windows it would read stdin and files with cp1252 (p-ee6150b00b).
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

RESULT=$(printf '%s' "$INPUT" | LIBDIR="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib" "$PY" -I -S -X utf8 -c '
import json, os, sys
try:
    sys.path.insert(0, os.environ["LIBDIR"])
    import shared_checkout
    out = shared_checkout.answer(json.load(sys.stdin))
    if out:
        print(json.dumps(out))
except Exception:
    pass
' 2>/dev/null)

[ -z "$RESULT" ] && exit 0
printf '%s\n' "$RESULT"
exit 0
