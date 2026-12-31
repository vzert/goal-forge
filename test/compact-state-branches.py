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
import suite_env  # which cases a sandbox cannot run (p-ea81b469fa)
suite_env.skip_suite()  # every case needs the hooks' state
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

    def queued(self, text, kind):
        self.ev("attachment", None)
        self.events[-1].pop("message")
        self.events[-1]["attachment"] = {"type": "queued_command", "prompt": text, "commandMode": "prompt", "origin": {"kind": kind}}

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


def names(text, path):
    """Is this path in the text? On Windows the same file is written with either slash, and with its
    short name (RUNNER~1) or the long one."""
    flat = text.replace("\\", "/").lower()
    return bool(path) and any(p.replace("\\", "/").lower() in flat for p in (path, os.path.realpath(path)))


def marks(*pairs):
    return "".join(("+" if ok else "-") + n for n, ok in pairs)


def spec_only_text(c):
    c.say(SPEC)
    c.compact()
    return marks(("exit0", c.rc == 0), ("spec", "CRITERIO-UNO" in c.copy), ("nocheckpoint", "none written" in c.copy),
                 ("told", names(c.out, c.path)), ("note", names(c.after(), c.path)))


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
    c.human("MENSAJE-VIEJO")
    c.say(CLOSE)
    c.human("PEDIDO-NUEVO")
    c.say(SPEC.replace("CRITERIO-UNO", "CRITERIO-DOS"))
    c.compact()
    return marks(("new", "CRITERIO-DOS" in c.copy), ("OLDSPEC", "CRITERIO-UNO" in c.copy), ("OLDMSG", "MENSAJE-VIEJO" in c.copy), ("request", "PEDIDO-NUEVO" in c.copy))


def with_checkpoint(c):
    c.say(SPEC)
    p = c.checkpoint(age=1800)
    c.compact()
    return marks(("path", names(c.copy, p)), ("age", "30 min before" in c.copy), ("both", names(c.out, p) and names(c.out, c.path)),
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
    c.human([{"type": "text", "text": "[Request interrupted by user for tool use] INTERRUPCION"}])
    c.human("<command-name>/model</command-name>\n<command-message>model</command-message>\n<command-args></command-args> MODELO")
    c.human("<command-name>/goalspec</command-name>\n<command-message>g</command-message>\n<command-args>audita el pago</command-args>")
    c.queued("ALTO: no hagas merge", "human")
    c.queued("PAR3", "peer")
    c.human("Caveat: esto sí lo escribí yo", origin={"kind": "human"})
    c.tool("Bash", {"command": "ls"}, "t1", "SALIDA")
    c.compact()
    p = c.part("The human's last messages")
    return marks(("accents", "Víctor pidió: no toques producción" in p), ("blocks", "segundo mensaje" in p),
                 ("OTHERS", any(w in p for w in ("PAR", "TAREA", "META", "RESUMEN", "SALIDA", "INTERRUPCION", "MODELO"))),
                 ("queued", "ALTO: no hagas merge" in p), ("anyprefix", "esto sí lo escribí yo" in p), ("command", "/goalspec audita el pago" in p), ("RAWXML", "<command" in p))


def questions(c):
    c.say(SPEC)
    c.tool("AskUserQuestion", {"questions": [{"question": "¿Publico hoy?"}]}, "q1", "User has answered: ¿Publico hoy? = mañana")
    c.tool("AskUserQuestion", {"questions": [{"question": "¿Borro la tabla?"}]}, "q2")
    c.compact()
    return marks(("answer", "= mañana" in c.part("What the human answered")), ("open", "¿Borro la tabla?" in c.part("Questions to the human")),
                 ("ANSWEREDASOPEN", "Publico" in c.part("Questions to the human")), ("count", "unanswered (1 found)" in c.out))


def rejected(c):
    """A question the human dismissed, or a hook denied, is not an answer; asked again and answered, it is."""
    c.say(SPEC)
    for tid, q in (("q1", "¿Borro la tabla?"), ("q2", "¿Publico hoy?")):
        c.tool("AskUserQuestion", {"questions": [{"question": q}]}, tid)
        c.ev("user", [{"type": "tool_result", "tool_use_id": tid, "is_error": True, "content": "The user doesn't want to proceed with this tool use"}])
    c.tool("AskUserQuestion", {"questions": [{"question": "¿Publico hoy?"}]}, "q3", "¿Publico hoy? = sí")
    c.compact()
    o = c.part("Questions to the human")
    return marks(("open", "¿Borro la tabla?" in o), ("ANSWEREDLATER", "Publico" in o), ("REFUSALASANSWER", "want to proceed" in c.copy),
                 ("count", "unanswered (1 found)" in c.out))


def request_first(c):
    """What the human asked for comes before the spec, and stays when many messages follow."""
    c.human("PEDIDO: audita X, no toques producción")
    c.tool("AskUserQuestion", {"questions": [{"question": "¿Alcance?"}]}, "q0", "¿Alcance? = solo X")
    c.say(SPEC)
    c.compact()
    few = "PEDIDO" in c.part("The human's last messages")
    for i in range(9):
        c.human("mensaje %d" % i)
    c.compact()
    return marks(("few", few), ("many", "PEDIDO" in c.part("What the human asked for first")), ("answer", "solo X" in c.copy))


def second_compaction(c):
    c.say(SPEC)
    c.tool("AskUserQuestion", {"questions": [{"question": "¿Borro?"}]}, "q1")
    c.compact()
    had = bool(c.path)
    c.say(CLOSE)
    c.compact()
    return marks(("had", had), ("FILE", bool(c.path)), ("OUT", bool(c.out)), ("NOTE", "right before" in c.after().lower()))


def written_spec(c):
    p = os.path.join(c.project, ".goalspec", "checkpoint-%s.md" % SID)
    c.tool("Write", {"file_path": p, "content": SPEC}, "w1", "ok")
    other = os.path.join(c.tmp, "otro", ".goalspec", os.path.basename(p))
    c.tool("Write", {"file_path": other, "content": SPEC.replace("CRITERIO-UNO", "CRITERIO-AJENO")}, "w2", "ok")
    c.compact()
    return marks(("copied", "CRITERIO-UNO" in c.copy), ("where", names(c.copy, p) and "(to " in c.copy), ("ELSEWHERE", "AJENO" in c.copy))


def moved_tasks(c):
    """Sent to the background by its timeout, stopped, and an agent sent on again after it came back."""
    c.say(SPEC)
    c.tool("Bash", {"command": "make largo"}, "b1", "timed out", toolUseResult={"backgroundTaskId": "bg-tiempo", "timedOutAfterMs": 120000})
    c.tool("Bash", {"command": "x", "run_in_background": True}, "b2", "started", toolUseResult={"backgroundTaskId": "bg-parada"})
    c.tool("TaskStop", {"task_id": "bg-parada"}, "s1", "stopped")
    for a in ("ag-sigue", "ag-listo"):
        c.tool("Agent", {"description": a, "subagent_type": "x"}, a, "Async agent launched", toolUseResult={"isAsync": True, "agentId": a})
        c.queued("<task-notification>\n<task-id>%s</task-id>\n<status>completed</status></task-notification>" % a, "task-notification")
    c.tool("SendMessage", {"to": "ag-sigue", "message": "otra"}, "m1", "sent", toolUseResult={"resumedAgentId": "ag-sigue"})
    c.compact()
    p = c.part("Background tasks")
    return marks(("timeout", "bg-tiempo" in p), ("STOPPED", "bg-parada" in p), ("again", "ag-sigue" in p), ("DONE", "ag-listo" in p))


def not_over_yet(c):
    """What looks like an end and is not: a monitor's event, an agent's message midway. And two ends
    and launches seen in real transcripts: a final hand-back, a workflow, an agent resumed by its name."""
    c.say(SPEC)
    c.tool("Monitor", {"command": "tail -f x", "description": "vigila"}, "o1", "ok", toolUseResult={"taskId": "mon-1"})
    c.queued("<task-notification>\n<task-id>mon-1</task-id>\n<event>linea</event></task-notification>", "task-notification")
    c.tool("Workflow", {"name": "flujo"}, "w1", "ok", toolUseResult={"status": "async_launched", "taskId": "wf-1", "runId": "r"})
    c.tool("TaskCreate", {"subject": "pendiente"}, "tc", "ok", toolUseResult={"taskId": "todo-1"})
    for a in ("ag-habla", "ag-entrega", "ag-nombre"):
        c.tool("Agent", {"description": a, "subagent_type": "x"}, a, "ok", toolUseResult={"isAsync": True, "agentId": a})
    c.human("<agent-message from=\"ag-habla\">voy a la mitad</agent-message>", origin={"kind": "peer", "from": "ag-habla"})
    for a in ("ag-entrega", "ag-nombre"):
        c.human("<agent-message from=\"%s\">listo</agent-message>" % a, origin={"kind": "peer", "from": a, "handback": True})
    c.tool("SendMessage", {"to": "obrero", "message": "sigue"}, "m1", "ok", toolUseResult={"resumedAgentId": "ag-nombre"})
    c.compact()
    p = c.part("Background tasks")
    return marks(("monitor", "mon-1" in p), ("workflow", "wf-1" in p), ("midway", "ag-habla" in p), ("byname", "ag-nombre" in p),
                 ("HANDEDBACK", "ag-entrega" in p), ("TODO", "todo-1" in p))


def tasks(c):
    c.say(SPEC)
    c.tool("Bash", {"command": "sleep 9", "description": "espera larga", "run_in_background": True}, "b1", "started", toolUseResult={"backgroundTaskId": "bg-viva"})
    c.tool("Bash", {"command": "sleep 1", "run_in_background": True}, "b2", "started", toolUseResult={"backgroundTaskId": "bg-lista"})
    c.human("<task-notification>\n<task-id>bg-lista</task-id>\n<status>completed</status></task-notification>", origin={"kind": "task-notification"})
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
    ("05-a-new-run-after-a-close", reopened, "+new-OLDSPEC-OLDMSG+request"),
    ("06-with-a-checkpoint", with_checkpoint, "+path+age+both+reread"),
    ("07-only-the-human-s-words", humans, "+accents+blocks-OTHERS+queued+anyprefix+command-RAWXML"),
    ("08-questions", questions, "+answer+open-ANSWEREDASOPEN+count"),
    ("09-background-tasks", tasks, "+bash+agent-BACK+count"),
    ("10-private-and-out-of-the-project", private, "+mode-PROJECT"),
    ("11-an-old-copy-is-not-announced", old_copy, "-NOTE"),
    ("12-only-after-a-compaction", other_sources, "-NOTE"),
    ("13-broken-input", broken, "+quiet+goeson"),
    ("15-rejected-questions", rejected, "+open-ANSWEREDLATER-REFUSALASANSWER+count"),
    ("16-the-request-comes-first", request_first, "+few+many+answer"),
    ("17-second-compaction-after-the-close", second_compaction, "+had-FILE-OUT-NOTE"),
    ("18-spec-written-to-a-file", written_spec, "+copied+where-ELSEWHERE"),
    ("19-tasks-that-changed-state", moved_tasks, "+timeout-STOPPED+again-DONE"),
    ("20-not-over-yet", not_over_yet, "+monitor+workflow+midway+byname-HANDEDBACK-TODO"),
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
    ("a closed run counts as open", LIB, "0 if close is None else close + 1", "0", ("04",)),
    ("the first spec is kept", LIB, 'spec, where = it["text"],', 'spec, where = spec or it["text"],', ("02",)),
    ("other sessions' messages pass as the human's", LIB, 'and origin.get("kind") != "human"', "and False", ("07",)),
    ("a summary passes as the human's words", LIB, 'ev.get("isMeta") or ev.get("isCompactSummary") or', "", ("07",)),
    ("answered questions stay open", LIB, "if q not in answered]", "]", ("08", "15")),
    ("finished tasks are listed", LIB, "if running]", "]", ("09", "19")),
    ("the copy is world-readable", LIB, "0o600", "0o644", ("10",)),
    ("an old copy is announced", LIB, "> FRESH_SECONDS", "> FRESH_SECONDS * 99", ("11",)),
    ("the agent is not sent to the copy", ANN, "if saved:", "if False:", ("01",)),
    ("a refusal passes as an answer", LIB, "in asked and not failed:", "in asked:", ("15",)),
    ("queued messages are lost", LIB, 'ev.get("type") == "attachment" and', "False and", ("07",)),
    ("the window starts at the spec", LIB, 'since = "" if close is None else', 'since = items[first].get("timestamp") if close is None else', ("16",)),
    ("the old copy stays", LIB, "        os.remove(os.path.join(old, NAME))", "        pass", ("17",)),
    ("an event ends a task", LIB, "and STATUS.search(text[:4000])", "", ("20",)),
    ("any message ends an agent", LIB, 'if origin.get("handback"):', 'if origin.get("from"):', ("20",)),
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
