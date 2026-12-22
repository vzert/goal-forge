"""shared_checkout.py -- which other sessions were just active in this git checkout, and what
watch-shared-checkout.sh says about them (p-f60dbca615, 0.73.0).

A session counts when its transcript, or one of its subagents', was written in the last LIVE_SECONDS and the
last directory it records is in the same checkout (a worktree is another one). It may have ended since (the
conversation just left with /clear counts too): the notice gives the minutes. One that works in a worktree by
path, while its recorded directory is still the shared folder, counts as well.

Limits: only sessions of this user, started in the same directory as this one (Claude Code keeps their
transcripts together). One that is open but idle is not seen, nor one that arrives after the spec is written,
nor, for a moment, one whose last 256 KB of transcript carry no directory.
Any error is the caller's to swallow: the hook then says nothing.
"""
import glob, json, os, re, time

import terminal_actions as ta

LIVE_SECONDS = 15 * 60
SAID_RE = re.compile(r"\[shared-checkout ([\w-]+)\]")
NOTE = (
    "goalspec: another session was just active in this same git checkout: {who}. It can switch the branch, "
    "commit or edit files under you. If this task changes files or commits, do it in a worktree of your own "
    "(git worktree add <dir> -b <branch>), and before you pick a version number or publish, look at what "
    "the other one already pushed. {keys}")


def _top(directory):
    out = ta._run(["git", "rev-parse", "--show-toplevel"], directory) if os.path.isdir(directory) else None
    return os.path.normcase(os.path.realpath(out.strip())) if out and out.strip() else ""


def _last_write(transcript):
    subs = glob.glob(os.path.join(glob.escape(transcript[:-6]), "subagents", "**", "*.jsonl"), recursive=True)
    return max(os.path.getmtime(p) for p in [transcript] + subs)


def _last_cwd(transcript):
    with open(transcript, "rb") as fh:
        size = fh.seek(0, 2)
        fh.seek(max(0, size - 262144))
        lines = fh.read().split(b"\n")
    for line in reversed(lines):
        try:
            cwd = json.loads(line).get("cwd")
        except Exception:
            continue
        if isinstance(cwd, str) and cwd:
            return cwd
    return ""


def live_siblings(transcript, cwd):
    """-> [(session id, minutes since it last wrote)], most recent first."""
    top, now, out = _top(cwd), time.time(), []
    for path in glob.glob(os.path.join(glob.escape(os.path.dirname(transcript)), "*.jsonl")) if top else []:
        if os.path.basename(path) == os.path.basename(transcript):
            continue
        age = now - _last_write(path)
        if age <= LIVE_SECONDS and _top(_last_cwd(path)) == top:
            out.append((os.path.basename(path)[:-6], max(0, int(age // 60))))
    return sorted(out, key=lambda x: x[1])


def answer(data):
    """-> the hook's output for this payload, or None."""
    tp, inp = data.get("transcript_path"), data.get("tool_input") or {}
    if data.get("hook_event_name") != "PostToolUse" or data.get("tool_name") not in ("Write", "Edit") \
            or data.get("agent_id") or not (isinstance(tp, str) and tp.endswith(".jsonl") and os.path.isfile(tp)):
        return None
    if not ta.CHECKPOINT_PATH_RE.search(str(inp.get("file_path") or "").replace("\\", "/")) \
            or not ta.has_goal_spec(str(inp.get("content") or inp.get("new_string") or "")):
        return None
    with open(tp, encoding="utf-8", errors="replace") as fh:  # the transcript keeps what this hook printed
        told = {sid for line in fh for sid in SAID_RE.findall(line)}
    new = [(sid, m) for sid, m in live_siblings(tp, data.get("cwd") or os.getcwd()) if sid not in told]
    if not new:
        return None
    who = ", ".join("%s (last wrote %d min ago)" % x for x in new)
    return {
        "systemMessage": "goalspec -- another session was just active in this same folder: " + who +
                         ". The two can change each other's branch and files.",
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": NOTE.format(who=who, keys=" ".join("[shared-checkout %s]" % s for s, _ in new))}}
