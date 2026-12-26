#!/usr/bin/env python3
"""Branch suite for what an open goalspec run keeps through a compaction (0.76.0):
hooks/save-before-compact.sh, hooks/lib/compact_state.py and the line announce-checkpoint-name.sh adds.

    python3 test/compact-state-branches.py              # the cases
    python3 test/compact-state-branches.py --selftest   # break the component, require a case to notice

Each case writes a synthetic transcript, runs the PreCompact hook with it, reads the copy it left and
runs the SessionStart hook with source "compact". Hermetic: own HOME, state directory and project per
case. It shows what the hooks write and say, never that the agent then reads it.
"""
import json, os, re, shutil, stat, subprocess, sys, tempfile, time
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
from suite_bash import BASH  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "goalspec")
SID = "aaaaaaaa-1111-4111-8111-111111111111"
SPEC = ("## Goal-spec\n\nObjective: count every file of the export and report the total with its command. CRITERIO-UNO\n"
        "Success: the total equals a second count made with another command, and no file is skipped without a reason.\n"
        "Done when both counts match and the list of skipped files is in the report, with the reason of each one.\n")
CLOSE = "[COMPLETION-REVIEW: adversary model=different (claude-sonnet-5)]"


class Case:
    def __init__(self, plugin, tmp):
        self.plugin, self.tmp, self.n = plugin, tmp, 0
        self.project = os.path.join(tmp, "proyecto")
        os.makedirs(os.path.join(tmp, "home"))
        os.makedirs(self.project)
        self.events = []
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GOAL_", "CLAUDE_"))}
        state = os.path.join(tmp, "home", "state")
        self.env.update(HOME=os.path.join(tmp, "home"), XDG_STATE_HOME=state, LOCALAPPDATA=state, CLAUDE_PLUGIN_ROOT=plugin)

    def ev(self, kind, content, **kw):
        self.n += 1
        e = {"type": kind, "timestamp": "2026-12-26T10:%02d:%02d.000Z" % divmod(self.n, 60), "cwd": self.project,
             "sessionId": SID, "message": {"role": kind, "content": content}}
        e.update(kw)
        self.events.append(e)

    def say(self, text):
        self.ev("assistant", [{"type": "text", "text": text}])

    def human(self, text, **kw):
        self.ev("user", text, **kw)

    def tool(self, name, inp, tid, result=None, **kw):
        self.ev("assistant", [{"type": "tool_use", "id": tid, "name": name, "input": inp}])
        if result is not None:
            self.ev("user", [{"type": "tool_result", "tool_use_id": tid, "content": result}], **kw)

    def checkpoint(self, age=0):
        p = os.path.join(self.project, ".goalspec", "checkpoint-%s.md" % SID)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(SPEC)
        os.utime(p, (time.time() - age, time.time() - age))
        return p

    def compact(self, trigger="auto", raw=None):
        t = os.path.join(self.tmp, SID + ".jsonl")
        with open(t, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.events))
        payload = {"session_id": SID, "transcript_path": t, "cwd": self.project, "hook_event_name": "PreCompact", "trigger": trigger}
        r = self.hook("save-before-compact.sh", raw if raw is not None else json.dumps(payload, ensure_ascii=False))
        self.out, self.rc = r.stdout, r.returncode
        self.path = next((os.path.join(d, "before-compact.md") for d, _, fs in os.walk(self.env["XDG_STATE_HOME"])
                          if "before-compact.md" in fs), "")
        self.copy = open(self.path, encoding="utf-8").read() if self.path else ""

    def hook(self, name, data):
        return subprocess.run([BASH, os.path.join(self.plugin, "hooks", name)], input=data, capture_output=True, text=True,
                              encoding="utf-8", env=self.env, cwd=self.project)

    def after(self, source="compact"):
        r = self.hook("announce-checkpoint-name.sh", json.dumps({"session_id": SID, "source": source, "cwd": self.project}))
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

    def part(self, title):
        m = re.search(r"^## %s[^\n]*\n(.*?)(?=^## |\Z)" % re.escape(title), self.copy, re.M | re.S)
        return m.group(1) if m else ""


def marks(*pairs):
    return "".join(("+" if ok else "-") + n for n, ok in pairs)


def spec_only_text(c):
    c.say(SPEC)
    c.compact()
    return marks(("exit0", c.rc == 0), ("spec", "CRITERIO-UNO" in c.copy), ("nocheckpoint", "none written" in c.copy),
                 ("told", c.path and c.path in c.out), ("note", c.path and c.path in c.after()))


def last_spec_wins(c):
    c.say(SPEC)
    c.say(SPEC.replace("CRITERIO-UNO", "CRITERIO-DOS"))
    c.compact()
    return marks(("new", "CRITERIO-DOS" in c.copy), ("OLD", "CRITERIO-UNO" in c.copy))


def no_run(c):
    c.human("hola")
    c.say("listo")
    c.compact()
    return marks(("OUT", bool(c.out)), ("FILE", bool(c.path)), ("NOTE", "right before" in c.after().lower()))


def closed_run(c):
    c.say(SPEC)
    c.say(CLOSE)
    c.compact()
    return marks(("OUT", bool(c.out)), ("FILE", bool(c.path)))


def reopened(c):
    c.say(SPEC)
    c.say(CLOSE)
    c.human("MENSAJE-VIEJO")
    c.say(SPEC.replace("CRITERIO-UNO", "CRITERIO-DOS"))
    c.compact()
    return marks(("new", "CRITERIO-DOS" in c.copy), ("OLDSPEC", "CRITERIO-UNO" in c.copy), ("OLDMSG", "MENSAJE-VIEJO" in c.copy))


def with_checkpoint(c):
    c.say(SPEC)
    p = c.checkpoint(age=1800)
    c.compact()
    real = os.path.realpath(p)
    return marks(("path", real in c.copy), ("age", "30 min before" in c.copy), ("both", real in c.out and c.path in c.out),
                 ("reread", "has a checkpoint" in c.after()))


def humans(c):
    c.say(SPEC)
    c.human("Víctor pidió: no toques producción")
    c.human([{"type": "text", "text": "segundo mensaje"}], origin={"kind": "human"})
    c.human("PAR", origin={"kind": "peer", "from": "x"})
    c.human("Another Claude session sent a message: PAR2")
    c.human("<task-notification>TAREA</task-notification>", origin={"kind": "task-notification"})
    c.human("META", isMeta=True)
    c.human("RESUMEN", isCompactSummary=True)
    c.tool("Bash", {"command": "ls"}, "t1", "SALIDA")
    c.compact()
    p = c.part("The human's last messages")
    return marks(("accents", "Víctor pidió: no toques producción" in p), ("blocks", "segundo mensaje" in p),
                 ("OTHERS", any(w in p for w in ("PAR", "TAREA", "META", "RESUMEN", "SALIDA"))))


def questions(c):
    c.say(SPEC)
    c.tool("AskUserQuestion", {"questions": [{"question": "¿Publico hoy?"}]}, "q1", "User has answered: ¿Publico hoy? = mañana")
    c.tool("AskUserQuestion", {"questions": [{"question": "¿Borro la tabla?"}]}, "q2")
    c.compact()
    return marks(("answer", "= mañana" in c.part("What the human answered")), ("open", "¿Borro la tabla?" in c.part("Questions to the human")),
                 ("ANSWEREDASOPEN", "Publico" in c.part("Questions to the human")), ("count", "unanswered (1 found)" in c.out))


def tasks(c):
    c.say(SPEC)
    c.tool("Bash", {"command": "sleep 9", "description": "espera larga", "run_in_background": True}, "b1", "started", toolUseResult={"backgroundTaskId": "bg-viva"})
    c.tool("Bash", {"command": "sleep 1", "run_in_background": True}, "b2", "started", toolUseResult={"backgroundTaskId": "bg-lista"})
    c.human("<task-notification>\n<task-id>bg-lista</task-id></task-notification>", origin={"kind": "task-notification"})
    c.tool("Agent", {"prompt": "x", "description": "revisor", "subagent_type": "goalspec:goal-adversary"}, "a1", "Async agent launched",
           toolUseResult={"isAsync": True, "agentId": "ag-vivo"})
    c.compact()
    p = c.part("Background tasks")
    return marks(("bash", "`bg-viva`: espera larga" in p), ("agent", "`ag-vivo`: revisor" in p), ("BACK", "bg-lista" in p), ("count", "(2 found)" in c.out))


def private(c):
    c.say(SPEC)
    c.compact()
    return marks(("mode", os.name == "nt" or stat.S_IMODE(os.stat(c.path).st_mode) == 0o600), ("PROJECT", os.listdir(c.project) != []))


def old_copy(c):
    c.say(SPEC)
    c.compact()
    os.utime(c.path, (time.time() - 7200,) * 2)
    return marks(("NOTE", "right before" in c.after().lower()))


def other_sources(c):
    c.say(SPEC)
    c.compact()
    return marks(("NOTE", any("right before" in c.after(s).lower() for s in ("startup", "resume", "clear"))))


def broken(c):
    out = []
    for raw in ("", "{", "[]", json.dumps({"session_id": SID}), json.dumps({"session_id": SID, "transcript_path": "/no/such", "cwd": 3})):
        c.compact(raw=raw)
        out.append(c.rc == 0 and not c.out)
    c.say(SPEC)
    c.events.insert(0, "una línea que no es un evento")
    c.events.insert(1, {"type": "user", "message": None})
    c.compact()
    return marks(("quiet", all(out)), ("goeson", "CRITERIO-UNO" in c.copy))


def long_things(c):
    c.say(SPEC + "x" * 30000)
    for i in range(12):
        c.human("mensaje %02d " % i + "y" * 5000)
    c.compact()
    p = c.part("The human's last messages")
    return marks(("bounded", len(c.copy) < 40000), ("last", "mensaje 11" in p), ("FIRST", "mensaje 00" in p), ("saysso", "cut here" in p))


CASES = [
    ("01-spec-only-as-text", spec_only_text, "+exit0+spec+nocheckpoint+told+note"),
    ("02-the-last-spec-wins", last_spec_wins, "+new-OLD"),
    ("03-no-run-open", no_run, "-OUT-FILE-NOTE"),
    ("04-run-already-closed", closed_run, "-OUT-FILE"),
    ("05-a-new-run-after-a-close", reopened, "+new-OLDSPEC-OLDMSG"),
    ("06-with-a-checkpoint", with_checkpoint, "+path+age+both+reread"),
    ("07-only-the-human-s-words", humans, "+accents+blocks-OTHERS"),
    ("08-questions", questions, "+answer+open-ANSWEREDASOPEN+count"),
    ("09-background-tasks", tasks, "+bash+agent-BACK+count"),
    ("10-private-and-out-of-the-project", private, "+mode-PROJECT"),
    ("11-an-old-copy-is-not-announced", old_copy, "-NOTE"),
    ("12-only-after-a-compaction", other_sources, "-NOTE"),
    ("13-broken-input", broken, "+quiet+goeson"),
    ("14-long-texts", long_things, "+bounded+last-FIRST+saysso"),
]


def run_all(plugin, only=None):
    rows = []
    for name, fn, want in CASES:
        if only and name[:2] not in only:
            continue
        try:
            got = fn(Case(plugin, tempfile.mkdtemp(prefix="cs-")))
        except Exception as e:
            got = "%s: %s" % (type(e).__name__, e)
        rows.append((name, got, want))
    return rows


LIB, ANN = "hooks/lib/compact_state.py", "hooks/announce-checkpoint-name.sh"
MUTATIONS = [
    ("a closed run counts as open", LIB, "0 if close is None else close + 1)", "0)", ("04",)),
    ("the first spec is kept", LIB, 'out["spec"] = it["text"]', 'out["spec"] = out["spec"] or it["text"]', ("02",)),
    ("other sessions' messages pass as the human's", LIB, 'and ev["origin"].get("kind") != "human"', "and False", ("07",)),
    ("a summary passes as the human's words", LIB, 'ev.get("isMeta") or ev.get("isCompactSummary") or', "", ("07",)),
    ("answered questions stay open", LIB, "                    del asked[tid]\n", "", ("08",)),
    ("finished tasks are listed", LIB, "if i and i not in back]", "if i]", ("09",)),
    ("the copy is world-readable", LIB, "0o600", "0o644", ("10",)),
    ("an old copy is announced", LIB, "> FRESH_SECONDS", "> FRESH_SECONDS * 99", ("11",)),
    ("the agent is not sent to the copy", ANN, "if saved:", "if False:", ("01",)),
    ("texts are not cut", LIB, "if len(text) <= n else", "if True else", ("14",)),
]


def main():
    if "--selftest" in sys.argv:
        bad = 0
        for name, rel, old, new, only in MUTATIONS:
            if os.name == "nt" and only == ("10",):
                continue
            plug = os.path.join(tempfile.mkdtemp(prefix="cs-mut-"), "goalspec")
            shutil.copytree(PLUGIN, plug)
            p = os.path.join(plug, rel)
            with open(p, encoding="utf-8") as fh:
                s = fh.read()
            assert s.count(old) == 1, "mutation %r matches %d times" % (name, s.count(old))
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(s.replace(old, new))
            red = [n[:2] for n, got, want in run_all(plug, only) if got != want]
            print("%-46s %s" % (name, "noticed by " + ", ".join(red) if red else "NOT NOTICED"))
            bad += not red
        print("\n%s" % ("OK — every mutation noticed" if not bad else "%d not noticed" % bad))
        return 1 if bad else 0
    bad = 0
    for name, got, want in run_all(PLUGIN):
        bad += got != want
        print("%-36s %s%s" % (name, got, "" if got == want else "   <-- EXPECT FAILED: wanted " + want))
    print("\n%s" % ("OK — %d cases" % len(CASES) if not bad else "%d case(s) failed" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
