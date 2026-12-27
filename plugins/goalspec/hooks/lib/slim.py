"""slim.py -- a reduced copy of a long transcript, kept up to date by reading only what was added.

WHY (0.77.1). Every hook reads the whole transcript, and a transcript only grows: compacting does not
shrink it. On one machine a session reached 90 MB, most of these hooks took 2 to 8 s each on it, and in
two days their time limit cut 124 of them. Five of those were the push precheck, and a hook that is cut
lets the command through. The hooks use a small part of those 90 MB.

  path(transcript) -> the file a hook should read: the reduced copy, or the transcript itself.

The copy keeps the transcript's lines in order, without what no hook reads: thinking, images, the bodies
of files written, long tool outputs, the harness's own records. The rules are in reduce(). A hook that
starts reading something new must keep it there first: test/slim-branches.py compares every hook on
the transcript and on its copy.

IT IS TRUSTED ONLY WHEN IT MATCHES: same file (inode), same first bytes, same bytes right before the point
already read, and a size that did not shrink. Anything else rebuilds it. Claude Code appends to its
transcripts; a rewrite of older lines that keeps both ends and the length is not noticed.

In any doubt -- a short transcript, no lock, no private directory, Windows, any error -- path() returns
the transcript, and the hook does what it did before. The work is saved every few MB, so a hook that is cut
leaves the next one less to do. The copy lives in the session's run directory (0700) and goes with it.
"""
import hashlib
import json
import os
import re
import time

FORMAT = "goalspec-slim-1"
MIN_BYTES = 2_000_000  # below this, reading the transcript costs less than the bookkeeping
STEP = 8_000_000
EDGE = 4096
LOCK_SECONDS = 2
SHORT = 1500  # a tool output up to this is kept whole; longer ones only when they hold a NEEDLE
LONG_INPUT = 4000

NEEDLE = re.compile(r"\[ADVERSARY-|agentId:|<task-id>|<agent-message|goalspec: broad grounding", re.I)
NAME = re.compile(r"/([A-Za-z0-9_-]+\.[A-Za-z0-9_]{6,})(?=[/\s\"'`:;,)\]]|$)")  # terminal_actions._SEEN_NAME_RE
RESULT_KEYS = ("agentId", "isAsync", "status", "backgroundTaskId", "taskId", "resumedAgentId")
ORIGIN_KEYS = ("kind", "from", "name", "body", "handback", "senderTaskId")
EVENT_KEYS = ("type", "subtype", "timestamp", "entrypoint", "permissionMode", "cwd", "isMeta", "isCompactSummary", "isSidechain",
              "sessionId")
_memo = {}


def _output(content):
    def cut(t):
        if len(t) <= SHORT or NEEDLE.search(t):
            return t
        # Cut at a blank, never inside a word: half a path could pass for another (no blank, no head). The
        # mktemp-shaped names of the whole output stay (terminal_actions.seen_temp_names).
        head = t[:SHORT]
        return head[:max(head.rfind(c) for c in " \t\r\n") + 1] + "\n" + "\n".join("/" + n for n in sorted(set(NAME.findall(t))))
    if isinstance(content, str):
        return cut(content)
    if isinstance(content, list):
        return [dict(b, text=cut(b["text"])) if isinstance(b, dict) and isinstance(b.get("text"), str)
                else {"type": b.get("type")} if isinstance(b, dict) else b for b in content]
    return content


def _input(name, inp):
    if not isinstance(inp, dict) or name == "AskUserQuestion":
        return inp
    path = str(inp.get("file_path") or "")
    whole = name == "Bash" or path.endswith(".md") or ".goalspec" in path
    return {k: v if whole or not isinstance(v, (str, list, dict)) or len(v if isinstance(v, str) else json.dumps(v)) <= LONG_INPUT
            else "" for k, v in inp.items()}


def reduce(ev, last):
    """-> the reduced event, or None when no hook can take anything from it. `last` is the
    (entrypoint, permissionMode, cwd) of the last record kept: those three are read from any record."""
    kind = ev.get("type")
    out = {k: ev[k] for k in EVENT_KEYS if k in ev}
    if isinstance(ev.get("origin"), dict):
        out["origin"] = {k: ev["origin"][k] for k in ORIGIN_KEYS if k in ev["origin"]}
    elif "origin" in ev:
        out["origin"] = ev["origin"]
    # The harness's own records (api-request-blob) hold a second copy of the messages: not read.
    msg = ev.get("message") if kind in ("assistant", "user") else None
    if isinstance(msg, dict):
        content = msg.get("content")
        if isinstance(content, list):
            blocks = []
            for b in content:
                t = b.get("type") if isinstance(b, dict) else None
                if t == "text":
                    blocks.append({"type": t, "text": b.get("text")})
                elif t == "tool_use":
                    blocks.append({"type": t, "id": b.get("id"), "name": b.get("name"), "input": _input(b.get("name"), b.get("input"))})
                elif t == "tool_result":
                    r = {"type": t, "tool_use_id": b.get("tool_use_id"), "content": _output(b.get("content"))}
                    if "is_error" in b:
                        r["is_error"] = b["is_error"]
                    blocks.append(r)
                else:
                    blocks.append({"type": t} if isinstance(b, dict) else b)
            content = blocks
        out["message"] = {"content": content}
    if isinstance(ev.get("toolUseResult"), dict):
        out["toolUseResult"] = {k: ev["toolUseResult"][k] for k in RESULT_KEYS if k in ev["toolUseResult"]}
    att = ev.get("attachment")
    if isinstance(att, dict):
        if att.get("type") == "queued_command" or any(isinstance(att.get(k), str) and NEEDLE.search(att[k]) for k in ("prompt", "content")):
            out["attachment"] = {k: att[k] for k in ("type", "prompt", "content", "origin", "isMeta", "commandMode") if k in att}
    if "message" in out or "attachment" in out or ev.get("subtype") == "stop_hook_summary":
        return out
    return out if tuple(ev.get(k) for k in ("entrypoint", "permissionMode", "cwd")) != last and any(
        ev.get(k) for k in ("entrypoint", "permissionMode", "cwd")) else None


def _edges(fh, upto):
    fh.seek(0)
    head = hashlib.sha256(fh.read(min(EDGE, upto))).hexdigest()
    fh.seek(max(0, upto - EDGE))
    return head, hashlib.sha256(fh.read(min(EDGE, upto))).hexdigest()


def _update(transcript, directory):
    import fcntl
    copy, meta = os.path.join(directory, "slim.jsonl"), os.path.join(directory, "slim.meta")
    lock = os.open(os.path.join(directory, "slim.lock"), os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        end = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > end:
                    return transcript
                time.sleep(0.05)
        with open(transcript, "rb") as src:
            st = os.fstat(src.fileno())
            mine = [FORMAT, os.path.abspath(__file__), transcript, st.st_ino]
            done, kept = 0, 0
            try:
                with open(meta, encoding="utf-8") as fh:
                    m = json.load(fh)
                if m["id"] == mine and m["done"] <= st.st_size and os.path.getsize(copy) >= m["kept"] \
                        and list(_edges(src, m["done"])) == m["edges"]:
                    done, kept = m["done"], m["kept"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
            if not kept:
                # From zero: a new file, so a hook still reading the old copy keeps it whole.
                for stale in (meta, copy):
                    try:
                        os.unlink(stale)
                    except FileNotFoundError:
                        pass
            out = os.open(copy, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(out, "r+b") as dst:
                dst.truncate(kept)  # what a hook that was cut had written past its last save
                dst.seek(kept)
                last = None  # at worst one repeated record per run: it changes nothing
                while done < st.st_size:
                    src.seek(done)
                    lines = src.readlines(STEP)
                    if lines and not lines[-1].endswith(b"\n"):
                        tail = lines.pop()
                        try:
                            json.loads(tail)
                            return transcript  # a whole last record with no newline: only the original has it
                        except ValueError:
                            pass
                    if not lines:
                        break
                    buf = []
                    for raw in lines:
                        try:
                            ev = json.loads(raw)
                        except ValueError:
                            continue
                        if not isinstance(ev, dict):
                            continue
                        small = reduce(ev, last)
                        if small is not None:
                            last = tuple(ev.get(k) for k in ("entrypoint", "permissionMode", "cwd"))
                            buf.append(json.dumps(small, separators=(",", ":")))
                    data = ("\n".join(buf) + "\n").encode("ascii") if buf else b""
                    dst.write(data)
                    dst.flush()
                    done += sum(map(len, lines))
                    kept += len(data)
                    tmp = meta + ".new"
                    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump({"id": mine, "done": done, "kept": kept, "edges": list(_edges(src, done))}, fh)
                    os.replace(tmp, meta)
        return copy if done else transcript
    finally:
        os.close(lock)


def path(transcript):
    if not isinstance(transcript, str) or not transcript:
        return transcript
    if transcript not in _memo:
        found = transcript
        try:
            least = os.environ.get("GOAL_SLIM_MIN", "")
            name = os.path.splitext(os.path.basename(transcript))[0]
            # A subagent's transcript (agent-<id>) has no session end that would remove its copy.
            if os.name != "nt" and not name.startswith("agent-") and os.path.getsize(transcript) >= (int(least) if least.isdigit() else MIN_BYTES):
                import quiet_mark
                directory = quiet_mark._directory(name)
                if directory:
                    found = _update(transcript, directory)
        except Exception:
            found = transcript
        _memo[transcript] = found
    return _memo[transcript]
