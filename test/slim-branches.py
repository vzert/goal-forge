#!/usr/bin/env python3
"""Branch suite for the reduced copy of a long transcript (0.77.1): hooks/lib/slim.py, and the clock of
precheck-terminal-push.sh.

    python3 test/slim-branches.py              # the cases
    python3 test/slim-branches.py --selftest   # break the component, require a case to notice

Three questions. Does every hook answer the same on the transcript and on its copy (01-03)? Is the copy
refused when it no longer matches, and does a cut or a crowd leave it whole (04-14)? Does the push
precheck stop the command, instead of letting it through, when it runs out of time (20-23)?
Synthetic transcripts, own state directory per case. GOAL_SLIM_MIN=0 forces the copy on short ones.
Not on Windows: there is no copy there, and the hooks read the transcript.
"""
import json, os, shutil, signal, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
import suite_env  # which cases a sandbox cannot run (p-ea81b469fa)
suite_env.skip_suite()  # every case needs the hooks' state
from suite_bash import BASH  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "goalspec")
SID = "aaaaaaaa-1111-4111-8111-111111111111"
SPEC = ("## Goal-spec\n\nSession name: contar-filas\nObjective: count every row of the export and report the total, with the command used.\n"
        "Success: a second count with another command gives the same number, and no file is skipped in silence.\n"
        "Done when both numbers match and the report lists the skipped files with the reason of each one.\n")
HOLD = "[ADVERSARY-VERDICT: hold ungrounded=0 unfalsified=0 incomplete=0 autonomy-violations=0 unsafe=0]"
BREAK = HOLD.replace("hold", "break").replace("incomplete=0", "incomplete=2")
LONG = "relleno de salida larga\n" * 400


class T:
    """A transcript under construction."""
    def __init__(self, tmp):
        self.tmp, self.n = tmp, 0
        self.path = os.path.join(tmp, SID + ".jsonl")
        self.cwd = os.path.join(tmp, "proyecto ñ")
        os.makedirs(self.cwd, exist_ok=True)

    def ev(self, kind, content=None, **kw):
        self.n += 1
        e = {"type": kind, "uuid": "u%d" % self.n, "timestamp": "2026-12-27T10:%02d:%02d.000Z" % divmod(self.n, 60), "cwd": self.cwd,
             "entrypoint": "cli", "sessionId": SID, "relleno": "x" * 300}
        if content is not None:
            e["message"] = {"role": kind, "id": "m", "usage": {"input_tokens": 1}, "content": content}
        e.update(kw)
        return self.raw(json.dumps(e, ensure_ascii=False) + "\n")

    def raw(self, text):
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(text)
        return self

    def say(self, text):
        return self.ev("assistant", [{"type": "thinking", "thinking": "pensando en voz alta\n" * 300, "signature": "s" * 500}, {"type": "text", "text": text}])

    def human(self, text):
        return self.ev("user", text, origin={"kind": "human"})

    def tool(self, name, inp, tid, result, **kw):
        self.ev("assistant", [{"type": "tool_use", "id": tid, "name": name, "input": inp}])
        extra = {"toolUseResult": dict({"stdout": LONG, "originalFile": LONG}, **kw)}
        return self.ev("user", [{"type": "tool_result", "tool_use_id": tid, "content": result}], **extra)


def full(t):
    """One of everything a hook reads, with the bulk it does not."""
    t.ev("permission-mode", permissionMode="default")
    t.human("/algo")
    t.ev("user", "<command-message>g</command-message>\n<command-name>/goalspec:goalspec</command-name>\n<command-args>cuenta</command-args>", origin={"kind": "human"})
    t.say("empiezo")
    for i in range(18):
        t.tool("Read", {"file_path": "/a/%d" % i}, "r%d" % i, LONG)
    t.tool("Bash", {"command": "mktemp -d"}, "b1", LONG + "/tmp/tmp.AbCdEf1234\n" + LONG)
    t.say(SPEC)
    t.tool("Write", {"file_path": t.cwd + "/.goalspec/checkpoint-%s.md" % SID, "content": SPEC + "| a | done |\n| b | done |\n" + LONG}, "w1", "ok")
    for name in ("checkpoint-%s.md" % SID, "checkpoint-otra.md"):  # one of this session, one of another
        os.makedirs(os.path.join(t.cwd, ".goalspec"), exist_ok=True)
        with open(os.path.join(t.cwd, ".goalspec", name), "w", encoding="utf-8") as fh:
            fh.write(SPEC)
    t.tool("Write", {"file_path": t.cwd + "/src/x.py", "content": LONG}, "w2", "ok")
    t.tool("AskUserQuestion", {"questions": [{"question": "¿Sigo?"}]}, "q1", "¿Sigo? = sí, ñandú")
    t.tool("Agent", {"subagent_type": "goalspec:goal-adversary", "prompt": LONG, "description": "revisa"}, "a1",
           "Async agent launched. agentId: ag77", isAsync=True, agentId="ag77")
    t.ev("attachment", attachment={"type": "file", "content": LONG})
    t.ev("attachment", attachment={"type": "queued_command", "prompt": "apúrate", "origin": {"kind": "human"}})
    t.ev("api-request-blob", [{"type": "text", "text": LONG}])
    report = "[ADVERSARY-MODEL: Sonnet / s-5]\n- x\n" + BREAK
    t.ev("user", "Another Claude session sent a message:\n" + report, origin={
        "kind": "peer", "from": "otro-id",  # known only by its type
         "name": "goalspec:goal-adversary", "handback": True, "body": report, "handbackReportText": LONG})
    t.say("Cito:\n" + BREAK)
    t.ev("system", subtype="stop_hook_summary")
    t.human("sigue")
    t.tool("Bash", {"command": "pytest", "run_in_background": True, "description": "pruebas"}, "b2", "started", backgroundTaskId="bg1")
    return t


CALLS = [
    ("nudge-interview-handoff.sh", {"hook_event_name": "UserPromptSubmit", "prompt": "x"}),
    ("name-session.sh", {"hook_event_name": "UserPromptSubmit", "prompt": "x"}),
    ("gate-goal-close.sh", {"hook_event_name": "Stop"}),
    ("nudge-decompose.sh", {"hook_event_name": "Stop"}),
    ("check-usage-budget.sh", {"hook_event_name": "Stop"}),
    ("precheck-spec-before-work.sh", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}),
    ("precheck-inline-grounding.sh", {"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "/x"}}),
    ("precheck-terminal-push.sh", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "gh pr merge 1"}}),
    ("precheck-terminal-push.sh", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "rm -rf /tmp/tmp.AbCdEf1234"}}),
    ("precheck-subagent-model.sh", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {"subagent_type": "x", "prompt": "y"}}),
    ("nudge-spec-on-entry.sh", {"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_input": {"skill": "goalspec:goalspec"}}),
    ("precheck-checkpoint-overwrite.sh", {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {
        "file_path": ".goalspec/checkpoint-%s.md" % SID, "content": "x"}}),
    ("precheck-checkpoint-overwrite.sh", {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {
        "file_path": ".goalspec/checkpoint-otra.md", "content": "x"}}),
    ("save-before-compact.sh", {"hook_event_name": "PreCompact", "trigger": "manual"}),
]


class Case:
    def __init__(self, plugin, tmp):
        self.plugin, self.tmp, self.state = plugin, tmp, os.path.join(tmp, "st")
        os.makedirs(os.path.join(tmp, "home"))
        self.t = T(tmp)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GOAL_", "CLAUDE_"))}
        self.env.update(HOME=os.path.join(tmp, "home"), XDG_STATE_HOME=self.state, CLAUDE_PLUGIN_ROOT=plugin, GOAL_SLIM_MIN="0")
        self.dir = os.path.join(self.state, "goalspec", "run-" + SID)
        self.copy = os.path.join(self.dir, "slim.jsonl")

    def hook(self, name, payload, **env):
        data = dict(payload, session_id=SID, transcript_path=self.t.path, cwd=self.t.cwd)
        return subprocess.run([BASH, os.path.join(self.plugin, "hooks", name)], input=json.dumps(data), capture_output=True, text=True,
                              env=dict(self.env, **env), cwd=self.t.cwd)

    def lib(self, code, **env):
        """Runs python with the plugin's lib and P = what slim.path() returns."""
        r = subprocess.run([sys.executable, "-B", "-c", "import sys,os,json;sys.path.insert(0,sys.argv[1]);import slim,terminal_actions as ta\n"
                            "F=sys.argv[2];P=slim.path(F)\n" + code, os.path.join(self.plugin, "hooks", "lib"), self.t.path],
                           capture_output=True, text=True, env=dict(self.env, **env))
        return r.stdout.strip() or r.stderr[-300:]

    def same(self, **env):
        """'copy' or 'original' was read, and whether it says what the transcript says."""
        return self.lib("import compact_state as cs\ndef all():\n return [ta.read_transcript_items(F), ta.seen_temp_names(F), "
                        "ta.background_work_in_flight(F, 1798365700), cs.collect(F, %r, None)]\n"
                        "a=all();slim._memo[F]=F;b=all()\n"
                        "print('copy' if P!=F else 'original', 'same' if a==b and b[0] else 'DIFFERENT')" % SID, **env)

    def meta(self):
        with open(os.path.join(self.dir, "slim.meta"), encoding="utf-8") as fh:
            return json.load(fh)


def answers(c, least):
    out = []
    shutil.rmtree(c.state, ignore_errors=True)
    for name, payload in CALLS:
        r = c.hook(name, payload, GOAL_SLIM_MIN=least)
        text = r.stdout
        saved = os.path.join(c.dir, "before-compact.md")
        if name.startswith("save") and os.path.exists(saved):
            with open(saved, encoding="utf-8") as fh:
                text += fh.read()
        out.append(text)
    return out


def parity(setup):
    def f(c):
        setup(c.t)
        whole, small = answers(c, str(10 ** 12)), answers(c, "0")
        used = os.path.exists(c.copy)
        bad = [n for (n, _), a, b in zip(CALLS, whole, small) if a != b]
        return "used=%s spoke=%d differ=%s" % (used, sum(bool(a.strip()) for a in whole), ",".join(bad) or "none")
    return f


def smaller(c):
    full(c.t)
    c.lib("")
    a, b = os.path.getsize(c.t.path), os.path.getsize(c.copy)
    return "private=%s small=%s bulk=%s" % (os.stat(c.copy).st_mode & 0o777 == 0o600, b * 5 < a, "pensando" in open(c.copy).read())


def grows(c):
    full(c.t)
    a = c.same()
    first = c.meta()["done"]
    c.t.say("más").human("otra ñ")
    b = c.same()
    return "%s | %s | read-on=%s" % (a, b, c.meta()["done"] > first)


def only_new(c):
    """The part already read is not read again: a mark put in the copy survives a growth."""
    full(c.t)
    c.lib("")
    with open(c.copy, "r+b") as fh:
        data = fh.read().replace(b"empiezo", b"EMPIEZO")
        fh.seek(0)
        fh.write(data)
    c.t.say("más")
    c.lib("")
    return "kept=%s" % ("EMPIEZO" in open(c.copy).read())


def rewritten(how):
    def f(c):
        full(c.t)
        c.lib("")
        with open(c.t.path, encoding="utf-8") as fh:
            lines = fh.readlines()
        lines = how(lines)
        with open(c.t.path, "r+", encoding="utf-8") as fh:  # same inode
            fh.write("".join(lines))
            fh.truncate()
        return c.same()
    return f


def shorter_then_longer(c):
    """Old history removed and more added than was removed: the size alone says nothing."""
    full(c.t)
    c.lib("")
    with open(c.t.path, encoding="utf-8") as fh:
        lines = fh.readlines()
    with open(c.t.path, "r+", encoding="utf-8") as fh:
        fh.write("".join(lines[20:]))
        fh.truncate()
    while os.path.getsize(c.t.path) <= sum(len(x.encode()) for x in lines):
        c.t.say("nuevo")
    return c.same()


def every_reader(c):
    """The library readers one by one: temp names, tasks in flight and the compaction copy are not empty here."""
    full(c.t)
    return c.same() + " " + c.lib("import compact_state as cs\nx=cs.collect(F,%r,None)\n"
                                  "print(sorted(ta.seen_temp_names(F)), len(x['answers']), len(x['tasks']), bool(x['spec']))" % SID)


def replaced(c):
    """Another file under the same name, same ends and same length."""
    full(c.t)
    c.lib("")
    with open(c.t.path, encoding="utf-8") as fh:
        s = fh.read()
    i = s.index("empiezo")
    with open(c.t.path + ".n", "w", encoding="utf-8") as fh:
        fh.write(s[:i] + "ACABADO" + s[i + 7:])
    os.replace(c.t.path + ".n", c.t.path)
    return c.same()


def cut_midway(c):
    """A hook killed after writing past its last save: the leftover never reaches a reader."""
    full(c.t)
    c.lib("")
    with open(c.copy, "ab") as fh:
        fh.write(b'{"type":"assistant","message":{"content":[{"type":"text","text":"FANTASMA"}]}}\n' * 200 + b'{"type":"assi')
    c.t.say("más")
    return "%s ghost=%s" % (c.same(), "FANTASMA" in open(c.copy).read())


def lost_copy(c):
    full(c.t)
    c.lib("")
    with open(c.copy, "r+b") as fh:
        fh.truncate(100)
    return c.same()


def crowd(c):
    full(c.t)
    for _ in range(150):
        c.t.say("vuelta")
    with ThreadPoolExecutor(8) as ex:
        return " ".join(sorted(set(ex.map(lambda _: c.same(), range(8)))))


def busy_lock(c):
    full(c.t)
    c.lib("")
    c.t.say("más")
    return c.lib("import fcntl\nh=open(os.path.join(os.path.dirname(P),'slim.lock'),'w');fcntl.flock(h,fcntl.LOCK_EX)\nslim._memo.clear();slim.LOCK_SECONDS=0.2\n"
                 "print('original' if slim.path(F)==F else 'copy')")


def no_newline(c):
    full(c.t)
    c.t.raw(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "última sin salto"}]}}))
    return c.same()


def half_line(c):
    full(c.t)
    c.t.raw('{"type":"assistant","message":{"content":[{"type":"te')
    a = c.same()
    c.t.raw('xt","text":"completa"}]}}\n')
    return "%s | %s seen=%s" % (a, c.same(), "completa" in open(c.copy).read())


def steps(c):
    """The work is saved as it goes: stopped after the first step, the next call goes on from there."""
    full(c.t)
    first = c.lib("import shutil;shutil.rmtree(os.path.dirname(P));slim._memo.clear();slim.STEP=3000;n=[0];o=slim.reduce\n"
                  "def r(e,l):\n n[0]+=1\n if n[0]>12: os._exit(7)\n return o(e,l)\nslim.reduce=r\nslim.path(F)") or "cut"
    done = c.meta()["done"]
    return "%s saved=%s then %s" % (first, 0 < done < os.path.getsize(c.t.path), c.same())


def short(c):
    full(c.t)
    return "%s made=%s" % (c.same(GOAL_SLIM_MIN=""), os.path.exists(c.copy))


def no_state(c):
    full(c.t)
    with open(os.path.join(c.tmp, "archivo"), "w") as fh:
        fh.write("x")
    return c.same(XDG_STATE_HOME=os.path.join(c.tmp, "archivo"), HOME=os.path.join(c.tmp, "archivo"))


def no_blank(c):
    """A long output with no blank in it: half a name at the cut must not pass for a name."""
    full(c.t)
    c.t.tool("Bash", {"command": "x"}, "nb", "a" * (1500 - 14) + "/data.production2026/" + "b" * 3000)
    return c.same()


def gone_in_between(c):
    """The copy is removed after the hook was told to read it: the transcript is read, not an empty session."""
    full(c.t)
    return c.lib("os.unlink(P)\nprint(ta.transcript_signals(F)['goal_spec'], len(ta.seen_temp_names(F)))")


def nobody_opens_it(c):
    """Every hook goes through the copy: none opens the session's transcript by itself. route-external-adversary.sh
    does, on purpose: it only parses the lines that name the adversary."""
    import re
    bad = []
    for n in sorted(os.listdir(os.path.join(c.plugin, "hooks"))):
        if n.endswith(".sh"):
            with open(os.path.join(c.plugin, "hooks", n), encoding="utf-8") as fh:
                if re.search(r"open\((tpath|tp|transcript_path|data\.get\(.transcript_path)", fh.read()):
                    bad.append(n)
    return "raw=%s" % (",".join(bad) or "none")


def subagent_file(c):
    full(c.t)
    new = os.path.join(c.tmp, "agent-abc.jsonl")
    os.rename(c.t.path, new)
    c.t.path = new
    return "%s dirs=%s" % (c.same(), os.path.isdir(os.path.join(c.state, "goalspec", "run-agent-abc")))


def slow_first_read(c):
    """A delete reads the transcript before anything else: the clock is already running."""
    full(c.t)
    plug = os.path.join(c.tmp, "plug")
    shutil.copytree(c.plugin, plug)
    with open(os.path.join(plug, "hooks", "lib", "terminal_actions.py"), "a", encoding="utf-8") as fh:
        fh.write("\n_first = seen_temp_names\ndef seen_temp_names(p):\n    import time; time.sleep(2); return _first(p)\n")
    c.plugin, c.env["CLAUDE_PLUGIN_ROOT"] = plug, plug
    t = time.time()
    r = c.hook(PUSH[0], dict(PUSH[1], tool_input={"command": "rm -rf /srv/datos"}), GOAL_PRECHECK_SECONDS="0.7")
    return "%s quick=%s" % (verdict(r), time.time() - t < 1.9)


PUSH = ("precheck-terminal-push.sh", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "gh pr merge 1"}})


def verdict(r):
    if not r.stdout.strip():
        return "allow"
    if r.stdout.count("\n") != 1:
        return "TWO ANSWERS"
    h = json.loads(r.stdout).get("hookSpecificOutput") or {}
    return "%s time=%s" % (h.get("permissionDecision", "message"), "could not be read" in h.get("permissionDecisionReason", ""))


def slow(limit, command=None):
    """The transcript read is made to take 2 s."""
    def f(c):
        full(c.t)
        plug = os.path.join(c.tmp, "plug")
        shutil.copytree(c.plugin, plug)
        with open(os.path.join(plug, "hooks", "lib", "terminal_actions.py"), "a", encoding="utf-8") as fh:
            fh.write("\n_slow = transcript_signals\ndef transcript_signals(p):\n    import time; time.sleep(2); return _slow(p)\n")
        c.plugin, c.env["CLAUDE_PLUGIN_ROOT"] = plug, plug
        payload = dict(PUSH[1], tool_input={"command": command}) if command else PUSH[1]
        t = time.time()
        r = c.hook(PUSH[0], payload, **({"GOAL_PRECHECK_SECONDS": limit} if limit else {}))
        return "%s quick=%s" % (verdict(r), time.time() - t < 1.9)
    return f


def timeout_leaves_room(c):
    with open(os.path.join(c.plugin, "hooks", "hooks.json"), encoding="utf-8") as fh:
        given = [h["timeout"] for m in json.load(fh)["hooks"]["PreToolUse"] for h in m["hooks"] if "precheck-terminal-push" in h["command"]]
    with open(os.path.join(c.plugin, "hooks", PUSH[0]), encoding="utf-8") as fh:
        own = float(fh.read().split("LIMIT = ")[2].split()[0])
    return "room=%s" % (given[0] - own >= 5)


CASES = [
    ("01-every-hook-same-answer", parity(full), "used=True spoke=6 differ=none"),
    ("02-session-with-no-goalspec", parity(lambda t: t.human("hola").say("listo").tool("Bash", {"command": "ls"}, "b", LONG)), None),
    ("03-the-copy-is-small-and-private", smaller, "private=True small=True bulk=False"),
    ("04-the-transcript-grows", grows, "copy same | copy same | read-on=True"),
    ("05-only-the-new-part-is-read", only_new, "kept=True"),
    ("06-transcript-cut-short", rewritten(lambda x: x[:-9]), "copy same"),
    ("07-old-history-removed", rewritten(lambda x: x[20:]), "copy same"),
    ("08-another-file-same-name", replaced, "copy same"),
    ("09-a-hook-killed-while-writing", cut_midway, "copy same ghost=False"),
    ("10-the-copy-lost-its-end", lost_copy, "copy same"),
    ("11-eight-hooks-at-once", crowd, "copy same"),
    ("12-lock-taken", busy_lock, "original"),
    ("13-last-line-without-newline", no_newline, "original same"),
    ("14-half-a-line-then-the-rest", half_line, "copy same | copy same seen=True"),
    ("15-stopped-and-continued", steps, "cut saved=True then copy same"),
    ("16-short-transcript", short, "original same made=False"),
    ("17-no-private-directory", no_state, "original same"),
    ("18-old-history-removed-and-more-added", shorter_then_longer, "copy same"),
    ("19-every-reader", every_reader, "copy same ['tmp.AbCdEf1234'] 1 2 True"),
    ("24-output-with-no-blank", no_blank, "copy same"),
    ("25-no-hook-opens-the-transcript", nobody_opens_it, "raw=none"),
    ("28-the-copy-vanishes-before-the-read", gone_in_between, "True 1"),
    ("26-subagent-transcript", subagent_file, "original same dirs=False"),
    ("27-out-of-time-on-the-first-read", slow_first_read, "deny time=True quick=True"),
    ("20-out-of-time-stops-the-command", slow("0.7"), "deny time=True quick=True"),
    ("21-in-time-answers-as-before", slow(None), "deny time=False quick=False"),
    ("22-a-command-that-is-not-terminal", slow("0.7", "ls -la"), "allow quick=True"),
    ("23-the-clock-ends-before-the-harness", timeout_leaves_room, "room=True"),
]


def run_all(plugin, only=None):
    def one(case):
        name, fn, want = case
        try:
            got = fn(Case(plugin, tempfile.mkdtemp(prefix="sl-")))
        except Exception as e:
            got = "%s: %s" % (type(e).__name__, e)
        ok = got == want if want is not None else "differ=none" in got
        return name, got, want, ok
    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, [c for c in CASES if not only or c[0][:2] in only]))


LIB, PRE = "hooks/lib/slim.py", "hooks/precheck-terminal-push.sh"
MUTATIONS = [
    ("the ends are not compared", LIB, '\\\n                        and list(_edges(src, m["done"])) == m["edges"]:', ":", ("18",)),
    ("the file's identity is not compared", LIB, "transcript, st.st_ino]", "transcript, 0]", ("08",)),
    ("what a killed hook wrote stays", LIB, "dst.truncate(kept)", "pass", ("09",)),
    ("a short copy is trusted", LIB, 'and os.path.getsize(copy) >= m["kept"] ', "", ("10",)),
    ("it starts over every time", LIB, 'done, kept = m["done"], m["kept"]', "pass", ("05",)),
    ("a whole last line is dropped", LIB, "return transcript  # a whole", "pass  # a whole", ("13",)),
    ("the sender's type is dropped", LIB, '"from", "name",', '"from",', ("19",)),
    ("long outputs lose the temp names", LIB, 'sorted(set(NAME.findall(t)))', "[]", ("19",)),
    ("questions lose their answers", LIB, '"content": _output(b.get("content"))}', '"content": ""}', ("19",)),
    ("thinking is kept", LIB, 'blocks.append({"type": t} if isinstance(b, dict) else b)', "blocks.append(b)", ("03",)),
    ("half a name stays at the cut", LIB, 'head[:max(head.rfind(c) for c in " \\t\\r\\n") + 1]', "head", ("24",)),
    ("a hook opens it by itself", "hooks/precheck-checkpoint-overwrite.sh", "with open(spath,", "with open(tpath,", ("25",)),
    ("a vanished copy is an empty session", "hooks/lib/terminal_actions.py", "        return open(transcript_path, \"r\"", "        raise\n        return open(transcript_path, \"r\"", ("28",)),
    ("the clock never rings", PRE, "_clock.start()", "pass", ("20",)),
    ("the clock lets it through", PRE, '"hookEventName": "PreToolUse", "permissionDecision": "deny",\n        "permissionDecisionReason": ta.OUT', '"hookEventName": "PreToolUse", "permissionDecision": "allow",\n        "permissionDecisionReason": ta.OUT', ("20",)),
]


def main():
    if os.name == "nt":
        print("skipped (windows): no copy is made there; the hooks read the transcript")
        return 0
    if "--selftest" in sys.argv:
        bad = 0
        for name, rel, old, new, only in MUTATIONS:
            plug = os.path.join(tempfile.mkdtemp(prefix="sl-mut-"), "goalspec")
            shutil.copytree(PLUGIN, plug)
            p = os.path.join(plug, rel)
            with open(p, encoding="utf-8") as fh:
                s = fh.read()
            assert s.count(old) == 1, "mutation %r matches %d times" % (name, s.count(old))
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(s.replace(old, new))
            red = [n[:2] for n, _, _, ok in run_all(plug, only) if not ok]
            print("%-38s %s" % (name, "noticed by " + ", ".join(red) if red else "NOT NOTICED"))
            bad += not red
        print("\n%s" % ("OK — every mutation noticed" if not bad else "%d not noticed" % bad))
        return 1 if bad else 0
    bad = 0
    for name, got, want, ok in run_all(PLUGIN):
        bad += not ok
        print("%-38s %s%s" % (name, got, "" if ok else "   <-- EXPECT FAILED: wanted %s" % want))
    print("\n%s" % ("OK — %d cases" % len(CASES) if not bad else "%d case(s) failed" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
