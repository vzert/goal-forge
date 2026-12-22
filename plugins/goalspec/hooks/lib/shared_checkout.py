"""shared_checkout.py -- what watch-shared-checkout.sh says when two sessions share one git checkout
(p-f60dbca615, 0.73.0).

Two questions, both answered from files that already exist (no state of its own):

branch_moved()  Did somebody else change the branch this session is about to commit on? HEAD's reflog
                dates every branch switch, and the transcript dates every tool call. A switch inside one
                of this session's calls is its own; any other one is not. Measured on 2026-12-22 over
                the reflog of this project's checkout: 15 of the 15 switches made since the oldest
                transcript kept there fell inside a call of the session that made it. One of them also
                fell inside an unrelated call of a second session, so when two calls cover a switch, the one
                whose git command names it, or names its branch, owns it.
live_siblings() Which other sessions, started in the same directory, wrote to their transcript in the last
                LIVE_SECONDS and were last in this same checkout?

Limits: only sessions of this user, started in the same directory as this one (Claude Code keeps their
transcripts together); an open session that is idle is not seen; a switch made by a command this
session left in the background that does not name the branch, or by a call of the same message, counts as
somebody else's (one retry); a switch while a command of this session runs is taken as its own unless
another session's command names it; an agent that was told and went on with the other branch is not told
when the checkout goes back to the first one.
Any error is the caller's to swallow: the hook then says nothing.
"""
import glob, json, os, re, time

import terminal_actions as ta

LIVE_SECONDS = 15 * 60
SHELLS = ("Bash", "PowerShell")
SAID_RE = re.compile(r"\[(branch-moved|shared-checkout) ([\w-]+)\]")
MOVE_RE = re.compile(r"^checkout: moving from (\S+) to (\S+)$")
# A git command that switches branches. The bare words are not enough: they are in branch and file names.
SWITCH_RE = re.compile(r"\bgit\b[^;&|\n]*?\s(checkout|switch|bisect|stash\s+branch)\b|\bgh\s+pr\s+checkout\b")
CD_RE = re.compile(r"(?:^|[;&|(\n])\s*cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|)]+)")
COMMIT_RE = re.compile(r"\bgit\b[^;&|\n]*?\s(commit|push)\b")


def _git(repo, *args):
    out = ta._run(["git"] + list(args), repo)
    return out.strip() if out else ""


def _same(a, b):
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def commit_repo(command, cwd):
    """-> the directory whose HEAD the first commit, or push of the current branch, in `command` uses;
    "" when there is none, when the command picks the branch itself, or when a path cannot be read."""
    m = COMMIT_RE.search(command)
    if not m:
        return ""
    base = cwd
    for c in CD_RE.finditer(command[:m.start() + 1]):
        base = os.path.join(base, os.path.expanduser(c.group(1).strip("\"'")))
    for sub in ("checkout", "switch"):
        if any("--" not in args for _, args in ta.git_calls(command[:m.start()], sub, base)):
            return ""
    repos = [d for d, _ in ta.git_calls(command, "commit", base)]
    for d, args in ta.git_calls(command, "push", base):
        refs = [a for a in args if not a.startswith("-")][1:]
        if not refs or any(r.lstrip("+").split(":")[0] == "HEAD" for r in refs):
            repos.append(d)  # a push that names its branch does not depend on HEAD
    return repos[0] if repos and os.path.isdir(repos[0]) else ""


def _moves(repo):
    """-> [(unix time, from, to)] of HEAD's reflog, oldest first. A worktree has its own."""
    path = _git(repo, "rev-parse", "--git-path", "logs/HEAD")
    out = []
    if path:
        with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                head, _, msg = line.rstrip("\n").partition("\t")
                m = MOVE_RE.match(msg)
                if m:
                    out.append((int(head.split()[-2]), m.group(1), m.group(2)))
    return out


def _events(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if '"timestamp"' not in line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            ts = ta._ts_seconds(ev.get("timestamp")) if isinstance(ev, dict) else None
            if ts is not None:
                yield ts, ev


def _start(path):
    for ts, _ in _events(path):
        return ts
    return None


def _files(transcript, since):
    """The transcript and those of its subagents, the ones written after `since`."""
    subs = glob.glob(os.path.join(glob.escape(transcript[:-6]), "subagents", "**", "*.jsonl"), recursive=True)
    return [transcript] + [f for f in subs if os.path.getmtime(f) >= since]


def _calls(transcript, since):
    """-> [(from, to, the command, when it names a switch, else "")] of every command that could have run
    after `since`. A command still running, or left in the background, ends at infinity."""
    out = []
    for path in _files(transcript, since):
        pending = {}
        for ts, ev in _events(path):
            content = (ev.get("message") or {}).get("content")
            if isinstance(content, str) and "<bash-input>" in content:  # typed by the human with "!"
                out.append((ts - 60, ts + 60, content if SWITCH_RE.search(content) else ""))
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    inp, name = b.get("input") or {}, str(b.get("name"))
                    if name in SHELLS:
                        text = str(inp.get("command") or "")
                    elif name.startswith("mcp__"):  # it may be a shell too
                        text = "\n".join(v for v in inp.values() if isinstance(v, str))
                    else:
                        continue
                    named = text if SWITCH_RE.search(text) else ""
                    if named or name in SHELLS:
                        pending[b.get("id")] = (ts, named, inp.get("run_in_background") is True)
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                    a, named, background = pending.pop(b["tool_use_id"])
                    if background and named:
                        ts = float("inf")
                    if ts >= since:
                        out.append((a, ts, named))
        out.extend((a, float("inf"), named) for a, named, _ in pending.values() if named)
    # The reflog has whole seconds.
    return [(int(a), b, named) for a, b, named in out]


def _claim(calls, t, branch):
    """How well `calls` explain a switch to `branch` at `t`: 3 a command that names a switch and the
    branch, 2 one that names a switch, 1 any other command (a script may do it), 0 none. A command with no
    known end explains only a switch to a branch it names: it must not own every later one."""
    here = re.compile(r"(?<![\w./-])(?:origin/)?" + re.escape(branch) + r"(?![\w/-])")
    best = 0
    for a, b, named in calls:
        if a <= t <= b:
            if named and here.search(named):
                return 3
            if b != float("inf"):
                best = max(best, 2 if named else 1)
    return best


def _siblings(transcript):
    return [f for f in glob.glob(os.path.join(glob.escape(os.path.dirname(transcript)), "*.jsonl"))
            if not _same(f, transcript)]


def branch_moved(transcript, repo, told=()):
    """-> (unix time, branch expected, branch now) when the current branch is there because of a switch
    this session did not make and was not `told` about, else None. Being told does not change the branch
    expected: only a switch of its own does."""
    start = _start(transcript)
    moves = [m for m in _moves(repo) if start is not None and m[0] >= int(start)]
    if not moves:
        return None
    calls = _calls(transcript, moves[0][0])
    others = None
    expected, foreign = moves[0][1], None
    for t, _, to in moves:
        mine = _claim(calls, t, to)
        if 0 < mine < 3:  # a script of ours, or somebody else's switch while our command ran
            if others is None:
                others = [c for f in _siblings(transcript)
                          if max(os.path.getmtime(p) for p in _files(f, 0)) >= moves[0][0]
                          for c in _calls(f, moves[0][0])]
            theirs = _claim(others, t, to)
            mine = 0 if theirs > max(mine, 1) else mine
        if mine:
            expected, foreign = to, None
        else:
            foreign = t
    now = _git(repo, "symbolic-ref", "--short", "-q", "HEAD") or moves[-1][2]
    if foreign is None or foreign in told or now == expected or now != moves[-1][2]:
        return None
    return foreign, expected, now


def _last_cwd(path):
    with open(path, "rb") as fh:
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


def live_siblings(transcript, cwd, now=None):
    """-> [(session id, minutes since it last wrote)], most recent first."""
    now = time.time() if now is None else now
    top = _git(cwd, "rev-parse", "--show-toplevel")
    out = []
    for f in _siblings(transcript) if top else []:
        age = now - max(os.path.getmtime(p) for p in _files(f, 0))
        if age > LIVE_SECONDS:
            continue
        other = _last_cwd(f)
        other = _git(other, "rev-parse", "--show-toplevel") if other and os.path.isdir(other) else ""
        if other and _same(other, top):
            out.append((os.path.basename(f)[:-6], max(0, int(age // 60))))
    return sorted(out, key=lambda x: x[1])


def said(transcript, agent_id=None):
    """-> {(kind, value)} of the notices this hook already gave: the transcript keeps what it printed. A
    subagent's payload names its parent's transcript, but what it was told is in its own."""
    files = [transcript]
    if agent_id:
        subs = _files(transcript, 0)[1:]
        files = [f for f in subs if os.path.basename(f) == "agent-%s.jsonl" % agent_id] or subs
    out = set()
    for path in files:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                out.update(SAID_RE.findall(line))
    return out


DENY = (
    "goalspec: the branch changed under this session. {repo} is on `{now}`; this session last had it on "
    "`{expected}`, and the switch at {at} was not made by any of its own calls: another session, or a "
    "person, shares this checkout. Look before you commit or push (git status, git log --oneline -5). If "
    "this work belongs on `{expected}`, do not switch the shared checkout back under the other session: "
    "take your changes to a worktree of your own (git worktree add). If `{now}` is right, run the command "
    "again: each agent is told once per switch. {key}")
NOTE = (
    "goalspec: another session was just active in this same git checkout: {who}. It can switch the branch, "
    "commit or edit files under you. If this task changes files or commits, do it in a worktree of your own "
    "(git worktree add <dir> -b <branch>), and before you pick a version number or publish, look at what "
    "the other one already pushed. {keys}")


def answer(data):
    """-> the hook's output for this payload, or None."""
    tp, cwd = data.get("transcript_path"), data.get("cwd") or os.getcwd()
    inp = data.get("tool_input") or {}
    event, tool = data.get("hook_event_name"), data.get("tool_name")
    if not (isinstance(tp, str) and tp.endswith(".jsonl") and os.path.isfile(tp)):
        return None
    if event == "PreToolUse" and tool == "Bash":
        repo = commit_repo(str(inp.get("command") or ""), cwd)
        told = {int(v) for k, v in said(tp, data.get("agent_id")) if k == "branch-moved" and v.isdigit()} if repo else ()
        moved = branch_moved(tp, repo, told) if repo else None
        if not moved:
            return None
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": DENY.format(
                repo=repo, now=moved[2], expected=moved[1], key="[branch-moved %d]" % moved[0],
                at=time.strftime("%H:%M:%S", time.localtime(moved[0])))}}
    if event == "PostToolUse" and tool in ("Write", "Edit") and not data.get("agent_id"):
        path = str(inp.get("file_path") or "").replace("\\", "/")
        if not ta.CHECKPOINT_PATH_RE.search(path) \
                or not ta.has_goal_spec(str(inp.get("content") or inp.get("new_string") or "")):
            return None
        told = said(tp)
        new = [(s, m) for s, m in live_siblings(tp, cwd) if ("shared-checkout", s) not in told]
        if not new:
            return None
        who = ", ".join("%s (last wrote %d min ago)" % x for x in new)
        return {
            "systemMessage": "goalspec -- another session was just active in this same folder: " + who +
                             ". The two can change each other's branch and files.",
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": NOTE.format(
                    who=who, keys=" ".join("[shared-checkout %s]" % s for s, _ in new))}}
    return None
