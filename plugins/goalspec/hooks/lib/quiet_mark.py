"""quiet_mark.py -- the note a brake leaves for its next call: "I had nothing to say up to byte N, and
I can only speak again if this appears after it". fast_exit.sh (gs_quiet) reads it in bash, so inside
a goalspec session most calls no longer start python nor parse the whole transcript (p-5f2291bfd8).

A mark is written only when the hook ended silent AND its silence cannot be undone except by one of
the texts named in `kind`:
  done    nothing in the transcript can make this hook speak again
  entry   a goalspec entry must appear
  close   a [COMPLETION-REVIEW: ...] must appear (only then can the ratify brake start a new cycle)
  spec    a ## Goal-spec heading must appear
  count   `need` more tool_use blocks must appear
The silence rules live in brake_kind() below and at the end of precheck-inline-grounding.sh. A new way
for one of those hooks to speak must be added to them first.

The mark holds the last line read (its final bytes), so a transcript that was cut, rewritten near the
end or swapped does not match, and the hook runs in full. A rewrite of OLDER lines that leaves that
line at the same offset is not noticed: Claude Code appends to its transcripts.

It lives in the session's run directory (run_dir.py: 0700, per user, removed at SessionEnd). When that
directory cannot be used the mark is just not written: this is a cache, so no failure note is left.
Nothing is written on Windows (bash and python name the paths differently there): the hooks run in full.
"""
import os, re

FORMAT = "goalspec-quiet-1"
WINDOW = 65536
TAIL = 300


def snapshot(transcript):
    """-> (1-based start of the kept line tail, its bytes), taken BEFORE the transcript is parsed, so
    lines added meanwhile are looked at again, never skipped. None when there is no complete line."""
    try:
        with open(transcript, "rb") as fh:
            size = fh.seek(0, 2)
            base = fh.seek(max(0, size - WINDOW))
            buf = fh.read(size - base)
    except Exception:
        return None
    end = buf.rfind(b"\n")
    if end < 1:
        return None
    tail = buf[max(0, buf.rfind(b"\n", 0, end) + 1, end - TAIL):end]
    if len(tail) < 20 or b"\0" in tail:
        return None
    return base + end - len(tail) + 1, tail


def _in_git_tree(path):
    while True:
        g = os.path.join(path, ".git")  # a worktree's file, or a real git directory (not an empty one)
        if os.path.isfile(g) or os.path.lexists(os.path.join(g, "HEAD")):
            return True
        up = os.path.dirname(path)
        if up == path:
            return False
        path = up


def _directory(session_id):
    import run_dir
    if run_dir.IS_WINDOWS or not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", session_id or ""):
        return ""
    for b in run_dir.bases():
        # A state directory inside a repository would show up there as a change: no mark.
        if _in_git_tree(os.path.realpath(b)):
            return ""
        p = os.path.join(b, run_dir.PREFIX + session_id)
        try:
            run_dir._makedirs_private(b)
            os.mkdir(p, 0o700)
        except FileExistsError:
            pass
        except OSError:
            continue
        return "" if run_dir.check(p) else p
    return ""


def save(name, session_id, transcript, snap, kind, need=0, setting="-"):
    if not snap or not kind:
        return
    try:
        d = _directory(session_id)
        if not d:
            return
        fields = [FORMAT, os.environ.get("CLAUDE_PLUGIN_ROOT", ""), transcript, str(snap[0]), kind,
                  str(need), setting]
        if any("\n" in f for f in fields):
            return
        tmp = os.path.join(d, ".quiet-%s.%d" % (name, os.getpid()))
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write("\n".join(fields).encode("utf-8") + b"\n" + snap[1] + b"\n")
        os.replace(tmp, os.path.join(d, "quiet-" + name))
    except Exception:
        pass


def brake_kind(ta, items, state, session_id):
    """The mark for precheck-spec-before-work.sh, given that neither hold is armed over `items`.
    -> a kind, or "" when the silence could end some other way (then no mark: run in full)."""
    if not items:
        return ""  # unreadable, or nothing in it yet
    if not any(it["kind"] == "goalspec_entry" and it.get("skill") == "goalspec" for it in items):
        return "entry"
    answered, failed = state.get("answered_tool_uses") or set(), state.get("failed_tool_uses") or set()
    own = ta.own_checkpoint_re(session_id)
    start = ta.session_start_cwd(items)

    def settled(it):
        """This spec counts now and nothing later can stop it counting: visible text, or a write whose
        result arrived, to this session's checkpoint in the directory the session started in. A plan
        file depends on settings, and a checkpoint at the git top level on git: neither is settled."""
        if it["kind"] == "text":
            return ta.spec_has_body(it["text"])
        p = it.get("path") or ""
        return (it["kind"] == "goal_spec_file" and not it.get("plan") and ta.spec_has_body(it["text"])
                and it.get("id") in answered and it.get("id") not in failed and bool(start)
                and os.path.isabs(p) and bool(own.search(p))
                and os.path.dirname(os.path.dirname(os.path.realpath(p))) == os.path.realpath(start))

    if not any(settled(it) for it in items):
        return ""  # the first hold could come back
    ep = next((it.get("value") for it in items if it["kind"] == "entrypoint"), None)
    if ep is not None and ep not in ta.RATIFY_ENTRYPOINTS:
        return "done"
    cr = ta._last_close_index(items)
    cycle = items[0 if cr is None else cr + 1:]
    first = next((i for i, it in enumerate(cycle) if settled(it)), None)
    if first is None:
        # No spec since the last close. One written but not counted today could count tomorrow.
        return "" if any(it["kind"] == "goal_spec_file" for it in cycle) else "spec"
    if any(it["kind"] in ("ask", "user_prompt", "plan_approved") for it in cycle[first + 1:]):
        return "close"
    return ""
