#!/usr/bin/env bash
# route-external-adversary.sh — PreToolUse hook. Gives the `adversary.backend: "external"` config a
# MECHANICAL consumer.
#
# The problem it fixes: choosing the external backend (codex / a different vendor) is, in the SKILL,
# a prose instruction the executing agent must remember to read every run. Nothing enforced it, so an
# agent (and the fleet) would default to the zero-config subagent path and silently never route to the
# configured external adversary — a self-report/config emission with no consumer, the exact
# instrument-validity defect the method warns about (references/instrument-validity-own-tools.md).
#
# What it does: fires just before a `goal-adversary` subagent is spawned (Task/Agent tool). If the
# per-key-resolved config says backend=external, it injects a one-line reminder that the external backend
# (hooks/external-adversary.sh, the configured external_cmd) is owed TOO on a terminal run or after two
# consecutive subagent breaks — at exactly the moment it matters. Since 0.47.0 the subagent runs on every
# goalspec run and external is additive, so the reminder no longer says "route here instead".
#
# Deliberately NON-BLOCKING and fail-open, in the method's spirit:
#   * It never denies the spawn. The subagent is still a valid adversary (context-independent), and
#     "run BOTH backends" is strictly better; blocking could also leave a host with no adversary at all
#     if codex is unreachable (e.g. sanitized daemon PATH). The nudge is mechanical, not coercive.
#   * Only fires for a goal-adversary spawn AND backend=external. Every other tool call → silent.
#   * Any parse error / missing input / not-our-tool → exit 0, no output.
#
# Registered as a PreToolUse hook (matcher Task|Agent) by hooks/hooks.json.

INPUT=$(cat)

# Portable interpreter: python3 (macOS/Linux) then python (Windows / Git Bash), python3 first so
# Mac/Linux never fall back. The code targets Python 3 (the only Python shipping in 2026); on a
# py2-only host the config read raises and the hook degrades fail-open (silent, never blocks).
PY=$(command -v python3 2>/dev/null || command -v python 2>/dev/null || echo python3)
# Claude Code writes the payload as UTF-8, but on Windows python reads stdin, prints and open()s
# with the system code page (cp1252): an accented path arrived garbled and the hook went silent,
# and a file with an accent was misread or rewritten (p-ee6150b00b). Force UTF-8 for every python.
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

# PLUGIN_ROOT must be set on the PYTHON process (not on printf) or os.environ never sees it.
RESULT=$(printf '%s' "$INPUT" | PLUGIN_ROOT="${CLAUDE_PLUGIN_ROOT:-}" "$PY" -c '
import json, sys, os, re

def silent():
    sys.exit(0)

try:
    data = json.load(sys.stdin)
except Exception:
    silent()

# 1. Only our tool + only a goal-adversary spawn.
if data.get("tool_name") not in ("Task", "Agent"):
    silent()
ti = data.get("tool_input") or {}
# subagent_type is the canonical field; be defensive about a couple of aliases.
subagent = ""
for k in ("subagent_type", "subagentType", "agent_type", "agentType"):
    v = ti.get(k)
    if isinstance(v, str) and v:
        subagent = v; break
# Anchored, the same match remind-quote-verdict.sh and the once-per-session check below use: a
# lookalike type (not-goal-adversary-example, goal-adversary-extra) is not a goal-adversary
# (external review round 2 on 0.63.0; the substring match predated 0.63.0).
if not re.search(r"(^|:)goal-adversary$", subagent.strip().lower()):
    silent()

# 1b. Once per session (0.63.0, p-c6f0719a23). The reminder never changes within a session, so it
#     is said on the first goal-adversary spawn only: an earlier goal-adversary spawn (a different
#     tool_use id, its type exactly goal-adversary or plugin:goal-adversary, the same anchored match
#     remind-quote-verdict.sh uses: a lookalike type must not silence it, external review round 1)
#     in the transcript of this session means it was already said. Read from the transcript,
#     not from a state file. An unreadable transcript speaks, as before.
def spawned_before(path, current_id):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "goal-adversary" not in line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if not isinstance(ev, dict) or ev.get("type") != "assistant":
                    continue
                for blk in ((ev.get("message") or {}).get("content") or []):
                    if isinstance(blk, dict) and blk.get("type") == "tool_use" \
                            and blk.get("name") in ("Task", "Agent") and blk.get("id") != current_id \
                            and re.search(r"(^|:)goal-adversary$", str((blk.get("input") or {}).get("subagent_type") or "").strip().lower()):
                        return True
    except Exception:
        return False
    return False

# 1c. Two breaks in a row and the subagent is spawned again (0.80.0, hooks/lib/switch_notice.py): said on
#     every such spawn, also when the reminder below was already said. Fail-open.
try:
    sys.path.insert(0, os.path.join(os.environ.get("PLUGIN_ROOT") or "", "hooks", "lib"))
    import switch_notice
    due = switch_notice.notice(data.get("session_id") or "", data.get("cwd") or "")
except Exception:
    due = None
if due:
    print(json.dumps({
        "systemMessage": due[1] + " El agente lanzó otra vez al interno.",
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": due[0]},
    }))
    sys.exit(0)

_tp = data.get("transcript_path")
if isinstance(_tp, str) and _tp and spawned_before(_tp, data.get("tool_use_id")):
    silent()

# 2. Resolve adversary.backend per key: project .claude/goal.config.json OVERRIDES user-global
#    ~/.claude/goal.config.json — the SAME precedence external-adversary.sh applies to external_cmd,
#    so the hook that nudges and the command that runs never disagree.
def read_key(path, key):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            adv = (json.load(fh).get("adversary") or {})
        v = adv.get(key)
        return v if isinstance(v, str) and v.strip() else ""
    except Exception:
        return ""

proj = os.environ.get("GOAL_CONFIG_PATH") or ".claude/goal.config.json"
home = os.environ.get("HOME") or ""
glob = os.path.join(home, ".claude", "goal.config.json") if home else ""

backend = read_key(proj, "backend") or (read_key(glob, "backend") if glob else "")
if backend.lower() != "external":
    silent()

ext_cmd = read_key(proj, "external_cmd") or (read_key(glob, "external_cmd") if glob else "") or "codex exec"
root = os.environ.get("PLUGIN_ROOT") or ""
hook_path = os.path.join(root, "hooks", "external-adversary.sh") if root else "hooks/external-adversary.sh"

msg = ("goalspec config resolves adversary.backend=external (" + ext_cmd + "). The subagent you are "
       "spawning is owed on every run; since 0.47.0 the external backend is ADDED to it, not routed "
       "instead of it. It is owed TOO when this run carries a terminal/irreversible action (push, merge, "
       "deploy, delete, publish, send; or the sweep touched an inherited decision, or you affirmed a "
       "mutation) and as the mandated switch after two consecutive subagent breaks (step 6). If either "
       "holds, pipe the same pointer payload the subagent spawn takes (paths to where the goal-spec/"
       "outcome are written, where the work lives, and the session transcript; not a narrated account) "
       "to `" + hook_path + "` (it runs the configured `" + ext_cmd + "`) AFTER this subagent holds and "
       "before you change the work again: since 0.66.0 the hook refuses (NOT RUN, exit 3, no verdict) "
       "on content the subagent did not hold, unless it broke twice in a row. Read its "
       "[ADVERSARY-VERDICT:]/[ADVERSARY-MODEL:] from there; a terminal run closes backends=both. If neither holds "
       "(a plan, an investigation, a draft not sent, no break streak) the subagent alone is the rule "
       "and you can ignore this. This nudge cannot see whether the run is terminal; a second break in a "
       "row gets its own notice. The human turned this partner on, and that is their permission to send "
       "it what adversary.scope lets it read: do not skip it over privacy on your own judgement; only a "
       "written ban of the user or the project stops it, and then you tell the human. If the external binary is unreachable it fails open to an "
       "UNVERIFIED hold — not a block.")

# 0.63.0: the human gets one short line; the full reminder goes to the agent only. On PreToolUse
# additionalContext does not appear as a chat message in the interface (code.claude.com/docs/en/
# hooks, "Add context for Claude", read 2026-10-17); only Stop/SubagentStop show it as hook
# feedback. The configured command is left out of the human line so a long one cannot grow it.
human = ("goalspec: el revisor externo también toca si el trabajo es terminal o tras dos breaks "
         "seguidos; el detalle va al agente.")
print(json.dumps({
    "systemMessage": human,
    "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": msg},
}))
' 2>/dev/null)

# Fail-open: empty output → allow the spawn silently.
[ -z "$RESULT" ] && exit 0
printf '%s\n' "$RESULT"
exit 0
