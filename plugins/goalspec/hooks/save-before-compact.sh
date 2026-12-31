#!/usr/bin/env bash
# save-before-compact.sh -- PreCompact hook (0.76.0). With a goalspec run open, copies what the summary
# could lose into the session's run directory, and prints the instructions Claude Code adds to the
# compaction summary. hooks/lib/compact_state.py has the why and the limits.
# Never blocks and never fails: exit 0 whatever happens, and silent when no run is open.
# Consumer: the summary (stdout), and announce-checkpoint-name.sh after the compaction (the file).
INPUT=$(cat 2>/dev/null)
[ -n "$INPUT" ] || exit 0
PY=$(command -v python3 2>/dev/null || command -v python 2>/dev/null || echo python3)
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
LIB="$(dirname "$0")/lib/compact_state.py"
[ -f "$LIB" ] || LIB="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib/compact_state.py"
printf '%s' "$INPUT" | "$PY" "$LIB" save 2>/dev/null
exit 0
