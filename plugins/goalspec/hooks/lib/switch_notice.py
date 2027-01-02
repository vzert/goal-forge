"""switch_notice.py — says that the external partner is due NOW: the goal-adversary subagent broke twice in a row.

WHY (issue #20, 0.80.0). step 6 makes the other backend mandatory after two breaks in a row from one. With
`backend: external` configured and codex working, an executor broke twice on Sonnet, had the rule on screen
15 seconds before, spawned Sonnet again, and told nobody. No hook could say it: the reminder on the first spawn
"cannot see your streak", and the convergence floor speaks at 3, on Stop. subagent_gate.py already counted the
breaks, but only once the external hook was called.

WHO CALLS IT: remind-handback-verdict.sh `remind` (the second break arrives in the background),
remind-quote-verdict.sh (it arrives in the foreground), route-external-adversary.sh (the executor spawns the
subagent again anyway: that text arrives after the spawn, so there it is mostly for the human).

notice() -> (text for the agent, line for the human), or None when nothing is due: fewer than two breaks in a
row since the last hold or the last external round, backend not external, or the cap of external rounds used up.

Declared limits: it tells, it never blocks. A new `## Goal-spec` does not reset the count (an executor rewrites
its spec between rounds), as in subagent_gate.gate(). An external round that gave no verdict is not recorded,
so the notice comes back at the next break. Two breaks of one agent less than RESTART seconds apart are one
round; a restart that takes longer counts twice, and the notice comes a round early. With no session id or no run
directory it is silent.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import external_review  # noqa: E402
import run_dir  # noqa: E402
import subagent_gate  # noqa: E402


# An agent whose own background work ends starts again and leaves a second record of the same round. This catches only
# the quick ones: of 1,247 goal-adversary transcripts on one machine (2027-01-01), 24 started again after their report,
# 13 of them more than 30 s later; 6 of those 13 had broken, and would count twice. The shortest real second round seen
# in the records came 75 s later, so a longer wait would start to hide real rounds.
RESTART = 30


def _adversary(path):
    try:
        with open(path, encoding="utf-8") as fh:
            adv = (json.load(fh) or {}).get("adversary")
        return adv if isinstance(adv, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def backend(cwd):
    """adversary.backend per key: the project's config, else the user's. The cwd of a payload follows a `cd`,
    so the directory the session started in is read too."""
    tail = os.path.join(".claude", "goal.config.json")
    paths = [os.environ.get("GOAL_CONFIG_PATH") or os.path.join(cwd or ".", tail)]
    if os.environ.get("CLAUDE_PROJECT_DIR"):
        paths.append(os.path.join(os.environ["CLAUDE_PROJECT_DIR"], tail))
    paths.append(os.path.join(os.path.expanduser("~"), tail))
    for p in paths:
        v = _adversary(p).get("backend")
        if isinstance(v, str) and v.strip():
            return v.strip().lower()
    return ""


def _last_external(snap):
    """-> the epoch of the last external round that returned a verdict in this session, or 0."""
    last = 0.0
    try:
        with open(os.path.join(snap, external_review.LEDGER), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    last = max(last, external_review._epoch(json.loads(line).get("ts")) or 0.0)
                except (ValueError, AttributeError):
                    continue
    except OSError:
        pass
    return last


def streak(session_id, arrived=()):
    """-> how many goal-adversary rounds in a row broke, since the last hold or external round.
    arrived: [(agent id, verdict, report time)] of reports in hand. A background report can reach the executor
    before SubagentStop records it (see remind-handback-verdict.sh), so one not recorded yet is added here."""
    snap = run_dir.existing(session_id)
    rounds = subagent_gate.read_rounds(snap)[0] if snap else []
    for agent, verdict, when in sorted(arrived, key=lambda a: str(a[2])):
        if not any(r.get("agent") == agent and str(r.get("ts"))[:19] >= str(when)[:19] for r in rounds):
            rounds.append({"agent": agent, "verdict": verdict, "ts": when})
    since = _last_external(snap) if snap else 0.0
    n, later = 0, None
    for r in reversed(rounds):
        at = external_review._epoch(r.get("ts")) or 0.0
        if r["verdict"] != "break" or at < int(since):
            break
        if not (later and later[0] == r.get("agent") and later[1] - at < RESTART):
            n += 1
        later = (r.get("agent"), at)
    return n


def notice(session_id, cwd, arrived=()):
    if not session_id or backend(cwd) != "external":
        return None
    n = streak(session_id, arrived)
    if n < 2 or not external_review.cap(session_id, cwd or ".", "")[0]:
        return None
    hook = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "external-adversary.sh")
    return (
        "goalspec: THE EXTERNAL PARTNER IS DUE NOW. The goal-adversary subagent broke %d rounds in a row and "
        "adversary.backend is external, so the next round is not another goal-adversary: fix what it found, then "
        "pipe the same pointer payload to `%s` (steps/adversary.md, \"After a break\"). A round scoped to the "
        "fixes is that next round too. The human turned this partner on, and that is their permission to send it "
        "what adversary.scope lets it read: do not skip it over privacy on your own judgement. If the user or the "
        "project forbids it in writing, or it cannot run, tell the human so in one visible line now, before any "
        "other round." % (n, hook),
        "goalspec: %d rechazos seguidos del revisor interno; la siguiente revisión le toca al externo." % n)
