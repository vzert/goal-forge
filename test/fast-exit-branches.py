#!/usr/bin/env python3
"""Branch suite for plugins/goalspec/hooks/lib/fast_exit.sh (0.69.0).

    python3 test/fast-exit-branches.py              # the cases
    python3 test/fast-exit-branches.py --selftest   # break the filter, require a case to notice

The filter lets eleven hooks leave before python starts when they certainly have nothing to say. Its one
way to do harm is to leave when the hook would have spoken. So each case drives the same hook twice,
with the filter and from a copy of the plugin without it, and requires the same answer. Cases marked
SPEAKS also require that answer to be non-empty, or the comparison would prove nothing. Cases marked
FAST require the filter to have really skipped python (a python that fails loudly is put first on
PATH). TWO_STEP cases drive the hook twice over a transcript that grows (or is rewritten) in between,
so the second call meets the mark the first one left (lib/quiet_mark.py). Hermetic: synthetic transcripts in a temp dir. The terminal commands are strings in payloads;
nothing here runs them.
"""
import json, os, shutil, subprocess, sys, tempfile
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
from suite_bash import BASH  # noqa: E402 — Git Bash on Windows, plain "bash" elsewhere

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "goalspec")
TMP = tempfile.mkdtemp(prefix="fast-exit-branches-")
WIN = os.name == "nt"

BODY = "Objective: make the thing measurably better, with a source, a baseline and a target. " * 3
SPEC = "## Goal-spec\nSession name: una-prueba\n" + BODY


def ev_text(t):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}}


def ev_tool(name, inp, i="t1"):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": i, "name": name, "input": inp}]}}


def ev_result(i="t1", text="ok"):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": text}]}}


def ev_user(t):
    return {"type": "user", "entrypoint": "cli", "message": {"content": t}}


TYPED = ev_user("<command-message>goalspec</command-message>\n<command-name>/goalspec:goalspec</command-name>")
TYPED_IV = ev_user("<command-name>/goalspec:interview</command-name>")
SKILL = ev_tool("Skill", {"skill": "goalspec:goalspec"}, "s1")
SKILL_IV = ev_tool("Skill", {"skill": "goalspec:interview"}, "s1")
PLAIN = [ev_user("hola"), ev_text("the goalspec plugin and its goal-spec are mentioned here"), ev_result()]
READS = [e for n in range(16) for e in (ev_tool("Read", {"file_path": "/a%d" % n}, "r%d" % n), ev_result("r%d" % n))]


def ws(events, compact):
    sep = (",", ":") if compact else (", ", ": ")
    return "".join(json.dumps(e, ensure_ascii=False, separators=sep) + "\n" for e in events)


def pre(tool, inp):
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": inp, "tool_use_id": "now"}


def bash(c):
    return pre("Bash", {"command": c})


def stop(t):
    return {"hook_event_name": "Stop", "last_assistant_message": t}


UPS = {"hook_event_name": "UserPromptSubmit", "prompt": "sigue"}
ASKED = {"hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion", "tool_input": {}}
CK = {"file_path": "@CWD@/.goalspec/checkpoint-s.md", "content": SPEC}
PUSH, BRAKE, GROUND = "precheck-terminal-push.sh", "precheck-spec-before-work.sh", "precheck-inline-grounding.sh"
SHARED = "watch-shared-checkout.sh"  # its speaking cases need a repository: shared-checkout-branches.py
HANDOFF, NAME, GATE = "nudge-interview-handoff.sh", "name-session.sh", "gate-goal-close.sh"

# (label, hook, transcript events or None for a missing file, payload, expectation)
CASES = [
    ("push:plain-command", PUSH, PLAIN, bash("ls -la"), "FAST"),
    ("push:push-to-main", PUSH, [TYPED, ev_text(SPEC)], bash("git push origin main"), "SPEAKS"),
    ("push:git-merge", PUSH, [TYPED, ev_text(SPEC)], bash("git merge feature"), "SPEAKS"),
    ("push:gh-merge", PUSH, [TYPED, ev_text(SPEC)], bash("gh pr merge 3"), "SPEAKS"),
    ("push:wrangler", PUSH, [TYPED, ev_text(SPEC)], bash("npx wrangler deploy"), "SPEAKS"),
    ("push:vercel", PUSH, [TYPED, ev_text(SPEC)], bash("vercel --prod"), "SPEAKS"),
    ("push:npm", PUSH, [TYPED, ev_text(SPEC)], bash("npm publish"), "SPEAKS"),
    ("push:terraform", PUSH, [TYPED, ev_text(SPEC)], bash("terraform apply"), "SPEAKS"),
    ("push:kubectl-delete", PUSH, [TYPED, ev_text(SPEC)], bash("kubectl delete pod x"), "SPEAKS"),
    ("push:knex", PUSH, [TYPED, ev_text(SPEC)], bash("knex migrate:latest"), "SPEAKS"),
    ("push:alembic", PUSH, [TYPED, ev_text(SPEC)], bash("alembic upgrade head"), "SPEAKS"),
    ("push:rm", PUSH, [TYPED, ev_text(SPEC)], bash("rm -rf build"), "SPEAKS"),
    ("push:rm-tab", PUSH, [TYPED, ev_text(SPEC)], bash("rm\t-rf build"), "SPEAKS"),
    ("push:rm-nbsp", PUSH, [TYPED, ev_text(SPEC)], bash("rm\u00a0-rf build"), "SPEAKS"),
    ("brake:never-entered", BRAKE, PLAIN, bash("ls"), "FAST"),
    ("brake:typed-entry", BRAKE, [TYPED], bash("ls"), "SPEAKS"),
    ("brake:skill-entry", BRAKE, [SKILL, ev_result("s1")], bash("ls"), "SPEAKS"),
    ("brake:skill-entry-padded", BRAKE, [ev_tool("Skill", {"skill": " goalspec "}, "s1")], bash("ls"), "SPEAKS"),
    ("brake:entry-after-long-session", BRAKE, PLAIN * 400 + [TYPED], bash("ls"), "SPEAKS"),
    ("brake:unratified", BRAKE, [TYPED, ev_text(SPEC)], bash("ls"), "SPEAKS"),
    # A path with an escaped character (every Windows path): the filter must not read it half-way.
    ("brake:escaped-path", BRAKE, [TYPED], bash("ls"), "SPEAKS"),
    ("brake:escaped-letters", BRAKE, [TYPED], bash("ls"), "SPEAKS"),
    ("brake:no-transcript", BRAKE, None, bash("ls"), "SAME"),
    ("ground:never-entered", GROUND, PLAIN + READS, pre("Read", {"file_path": "/x"}), "FAST"),
    ("ground:many-reads", GROUND, [TYPED] + READS, pre("Read", {"file_path": "/x"}), "SPEAKS"),
    ("ground:interview-reads", GROUND, [SKILL_IV] + READS, pre("Read", {"file_path": "/x"}), "SPEAKS"),
    ("show:other-file", "show-checkpoint-spec.sh", PLAIN,
     {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {"file_path": "/a.py", "content": "x"}}, "FAST"),
    ("show:checkpoint", "show-checkpoint-spec.sh", [TYPED],
     {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": CK}, "SPEAKS"),
    ("shared:plain-command", SHARED, [TYPED], bash("ls -la"), "FAST"),
    ("shared:no-goalspec", SHARED, PLAIN, bash("git commit -m x"), "FAST"),
    ("shared:other-file", SHARED, [TYPED],
     {"hook_event_name": "PostToolUse", "tool_name": "Write", "tool_input": {"file_path": "/a.py", "content": "x"}}, "FAST"),
    ("shared:words-elsewhere", SHARED, [TYPED], {**bash("git log --oneline -3; ls"), "tool_input": {
        "command": "git log --oneline -3; ls", "description": "Show recent commits before the push"}}, "FAST"),
    ("shared:other-command-says-commit", SHARED, [TYPED], bash("git status && echo commit"), "FAST"),
    ("shared:checkpoint-in-a-command", SHARED, [TYPED], bash("cat .goalspec/checkpoint-s.md"), "FAST"),
    ("shared:commit", SHARED, [TYPED], bash("git commit -m x"), "SAME"),
    ("overwrite:other-file", "precheck-checkpoint-overwrite.sh", PLAIN, pre("Write", {"file_path": "/a.py", "content": "x"}), "FAST"),
    ("overwrite:foreign-checkpoint", "precheck-checkpoint-overwrite.sh", PLAIN,
     pre("Write", {"file_path": "@CWD@/.goalspec/checkpoint-ajeno.md", "content": "x"}), "SPEAKS"),
    ("handoff:loop-only", HANDOFF, [TYPED], ASKED, "FAST"),
    ("handoff:skill", HANDOFF, [SKILL_IV, ev_result("s1")], ASKED, "SPEAKS"),
    ("handoff:typed-then-work", HANDOFF, [TYPED_IV, ev_tool("Bash", {"command": "ls"})], UPS, "SPEAKS"),
    ("name:none", NAME, PLAIN, UPS, "FAST"),
    ("name:spec", NAME, [TYPED, ev_text(SPEC)], UPS, "SPEAKS"),
    ("name:bold", NAME, [TYPED, ev_text("## Goal-spec\n- **Session name:** `otra-prueba`\n" + BODY)], UPS, "SPEAKS"),
    ("decompose:no-checkpoint", "nudge-decompose.sh", PLAIN, stop("fin"), "FAST"),
    ("decompose:table", "nudge-decompose.sh",
     [TYPED, ev_tool("Write", {"file_path": "@CWD@/.goalspec/checkpoint-tabla.md", "content": "x"}, "w1"), ev_result("w1")],
     stop("fin"), "SPEAKS"),
    ("budget:no-spec", "check-usage-budget.sh", PLAIN, stop("fin"), "FAST"),
    ("gate:no-spec", GATE, PLAIN, stop("fin"), "FAST"),
    ("gate:entered-no-spec", GATE, [TYPED, ev_text("listo")], stop("listo"), "SPEAKS"),
    ("gate:spec-in-text", GATE, [ev_text(SPEC)], stop("listo"), "SPEAKS"),
    ("gate:spec-only-in-payload", GATE, PLAIN, stop(SPEC), "SPEAKS"),
    ("gate:heading-tight", GATE, [ev_text("###Goal-spec\n" + BODY)], stop("listo"), "SPEAKS"),
    ("gate:heading-nbsp", GATE, [ev_text("##\u00a0goal-spec\n" + BODY)], stop("listo"), "SPEAKS"),
    ("gate:heading-long-s", GATE, [ev_text("## Goal-\u017fpec\n" + BODY)], stop("listo"), "SPEAKS"),
    ("gate:heading-newlines", GATE, [ev_text("##\n\n Goal-Spec\n" + BODY)], stop("listo"), "SPEAKS"),
]

ANSWERED = [ev_tool("AskUserQuestion", {}, "q1"), ev_result("q1", "Approve & execute")]
CLOSE = ev_text("Listo.\n[COMPLETION-REVIEW: none reason=nada que verificar]")
QUOTED = ev_result("t9", "[COMPLETION-REVIEW: none]\n" + SPEC)
HEADLESS = dict(ev_user("hola"), entrypoint="sdk-cli")
START = {"type": "user", "entrypoint": "cli", "cwd": "@CWD@", "message": {"content": "hola"}}
OWN = [ev_tool("Write", CK, "w1")]
DENIED = {"type": "user", "message": {"content": [
    {"type": "tool_result", "tool_use_id": "w1", "is_error": True, "content": "PreToolUse:Write hook error: denied"}]}}
SPAWN = ev_tool("Agent", {"subagent_type": "goalspec:explorer", "prompt": "p"}, "w1")
READ = pre("Read", {"file_path": "/x"})
# (label, hook, events before the first call, events added before the second, payload, expectation of
# the second call). A first element "REWRITE" in the added events replaces the whole transcript.
TWO_STEP = [
    ("mark:brake-entry", BRAKE, PLAIN + [TYPED_IV], [TYPED], bash("ls"), "SPEAKS"),
    ("mark:brake-entry-quiet", BRAKE, PLAIN + [TYPED_IV], PLAIN, bash("ls"), "FAST"),
    ("mark:brake-new-cycle", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED, [CLOSE, ev_text(SPEC)], bash("ls"), "SPEAKS"),
    ("mark:brake-ratified-quiet", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED, PLAIN + [QUOTED], bash("ls"), "FAST"),
    ("mark:brake-spec-after-close", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED + [CLOSE], [ev_text(SPEC)], bash("ls"), "SPEAKS"),
    ("mark:brake-closed-quiet", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED + [CLOSE], PLAIN + [QUOTED], bash("ls"), "FAST"),
    ("mark:brake-headless-quiet", BRAKE, [HEADLESS, TYPED, ev_text(SPEC)], [CLOSE, ev_text(SPEC)], bash("ls"), "FAST"),
    ("mark:brake-write-fails-later", BRAKE, [START, TYPED] + OWN + [ev_user("sigue")], [DENIED], bash("ls"), "SPEAKS"),
    ("mark:brake-write-landed-quiet", BRAKE, [START, TYPED] + OWN + [ev_result("w1"), ev_user("sigue")], PLAIN, bash("ls"), "FAST"),
    ("mark:brake-escaped-close", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED, [CLOSE, ev_text(SPEC)], bash("ls"), "SPEAKS"),
    ("mark:brake-escaped-long-s", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED + [CLOSE], [ev_text(SPEC)], bash("ls"), "SPEAKS"),
    ("mark:brake-escaped-dotless-i", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED, [CLOSE, ev_text(SPEC)], bash("ls"), "SPEAKS"),
    ("mark:brake-tabs", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED + [CLOSE], [ev_text(SPEC)], bash("ls"), "SPEAKS"),
    ("mark:ground-tabs", GROUND, [TYPED] + READS[:20], READS[20:], READ, "SPEAKS"),
    ("mark:brake-rewritten-shorter", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED + PLAIN, ["REWRITE", TYPED], bash("ls"), "SPEAKS"),
    ("mark:brake-rewritten-longer", BRAKE, [TYPED, ev_text(SPEC)] + ANSWERED, ["REWRITE", TYPED] + PLAIN * 20, bash("ls"), "SPEAKS"),
    ("mark:ground-entry", GROUND, PLAIN + [ev_text('"skill":"goalspec"')] + READS, [TYPED] + READS, READ, "SPEAKS"),
    ("mark:ground-count-reached", GROUND, [TYPED] + READS[:20], READS[20:], READ, "SPEAKS"),
    ("mark:ground-count-quiet", GROUND, [TYPED] + READS[:10], READS[10:16], READ, "FAST"),
    ("mark:ground-spec-quiet", GROUND, [TYPED, ev_text(SPEC)], READS, READ, "FAST"),
    ("mark:ground-spawn-denied-later", GROUND, [TYPED, SPAWN], [DENIED] + READS, READ, "SPEAKS"),
    ("mark:ground-spawned-quiet", GROUND, [TYPED, SPAWN, ev_result("w1")], READS, READ, "FAST"),
    # A subagent's call carries agent_id before tool_input; the text of a command never passes for it.
    ("mark:subagent-call", BRAKE, [TYPED], [], dict({"agent_id": "a1"}, **bash("ls")), "FAST"),
    ("mark:agent-id-in-command", BRAKE, [TYPED], [], bash('echo {"agent_id":"a1"}'), "SPEAKS"),
]


def build(plugin):
    """-> a copy of `plugin` whose filter never exits, i.e. every hook runs its python."""
    slow = os.path.join(tempfile.mkdtemp(prefix="slow-", dir=TMP), "goalspec")
    shutil.copytree(plugin, slow)
    os.remove(os.path.join(slow, "hooks", "lib", "fast_exit.sh"))
    return slow


def no_python_dir():
    d = tempfile.mkdtemp(prefix="nopy-", dir=TMP)
    for n in ("python3", "python"):
        p = os.path.join(d, n)
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\necho PYTHON-RAN\n: > \"$NOPY_MARK\"\n")
        os.chmod(p, 0o755)
    return d


def drive(plugin, hook, payload, cwd, path_first=None, mark=None, state=None):
    env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plugin, HOME=os.path.join(TMP, "home"),
               CLAUDE_CONFIG_DIR=os.path.join(TMP, "home", ".claude"),
               XDG_STATE_HOME=state or tempfile.mkdtemp(prefix="state-", dir=TMP))
    for k in list(env):
        if k.startswith("GOAL_"):
            del env[k]
    if path_first:
        env["PATH"] = path_first + os.pathsep + env["PATH"]
        env["NOPY_MARK"] = mark
    r = subprocess.run([BASH, os.path.join(plugin, "hooks", hook)], cwd=cwd, env=env,
                       input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), capture_output=True)
    return r.returncode, r.stdout.decode("utf-8", "replace").replace("\r\n", "\n").strip()


def run(plugin, quiet=False):
    slow, nopy, failed = build(plugin), no_python_dir(), []
    for n, (label, hook, events, payload, want) in enumerate(CASES):
        for compact in (True, False):
            cwd = tempfile.mkdtemp(prefix="%d-%d-" % (n, compact), dir=TMP)
            os.makedirs(os.path.join(cwd, ".goalspec"))
            subprocess.run(["git", "init", "-q", "-b", "main", cwd], check=True)
            with open(os.path.join(cwd, ".goalspec", "checkpoint-ajeno.md"), "w") as fh:
                fh.write("de otra sesion\n")
            with open(os.path.join(cwd, ".goalspec", "checkpoint-tabla.md"), "w") as fh:
                fh.write("## Coverage floor table\n| a | b |\n|---|---|\n| 1 | x |\n| 2 | y |\n| 3 | z |\n")
            fix = lambda o: json.loads(json.dumps(o).replace("@CWD@", cwd.replace("\\", "/")))
            tp = os.path.join(cwd, "t\\x.jsonl" if label == "brake:escaped-path" and not WIN else "t.jsonl")
            if events is not None:
                with open(tp, "w", encoding="utf-8") as fh:
                    raw = ws(fix(events), compact)
                    if label == "brake:escaped-letters":
                        raw = raw.replace("goalspec", "\\u0067oalspec")
                    fh.write(raw)
            p = dict(fix(payload), session_id="s", transcript_path=tp, cwd=cwd, permission_mode="default")
            a, b = drive(plugin, hook, p, cwd), drive(slow, hook, p, cwd)
            why = ""
            if a != b:
                why = "with the filter %r, without it %r" % (a[1][:80], b[1][:80])
            elif want == "SPEAKS" and not b[1]:
                why = "the hook said nothing, so the case compares nothing"
            elif want == "FAST" and not WIN:
                mark = os.path.join(cwd, "python-ran")
                drive(plugin, hook, p, cwd, nopy, mark)
                if os.path.exists(mark):
                    why = "python started"
            if why:
                failed.append(label)
            if not quiet:
                print("%-34s %-7s %s" % (label, "compact" if compact else "spaced", "FAIL " + why if why else "ok"))
    for n, (label, hook, before, after, payload, want) in enumerate(TWO_STEP):
        for compact in (True, False):
            cwd = tempfile.mkdtemp(prefix="m%d-%d-" % (n, compact), dir=TMP)
            state, tp = os.path.join(cwd, "state"), os.path.join(cwd, "t.jsonl")
            fix = lambda o: json.loads(json.dumps(o).replace("@CWD@", cwd.replace("\\", "/")))
            p = dict({"session_id": "s", "transcript_path": tp, "cwd": cwd, "permission_mode": "default"}, **fix(payload))
            rewrite = after[:1] == ["REWRITE"]
            with open(tp, "w", encoding="utf-8") as fh:
                fh.write(ws(fix(before), compact))
            drive(plugin, hook, p, cwd, state=state)
            raw = ws(fix(after[1:] if rewrite else after), compact)
            if label == "mark:brake-escaped-close":
                raw = raw.replace("COMPLETION", "\\u0043OMPLETION")
            elif label == "mark:brake-escaped-long-s":
                raw = raw.replace("Goal-spec", "Goal-\\u017fpec")
            elif label == "mark:brake-escaped-dotless-i":
                raw = raw.replace("COMPLETION", "COMPLET\\u0131ON")
            elif label.endswith("-tabs"):
                raw = raw.replace('"type":', '"type"\t:\t')
            with open(tp, "w" if rewrite else "a", encoding="utf-8") as fh:
                fh.write(raw)
            why = ""
            if want == "FAST" and not WIN:  # no mark is written on Windows
                ran = os.path.join(cwd, "python-ran")
                drive(plugin, hook, p, cwd, nopy, ran, state=state)
                if os.path.exists(ran):
                    why = "python started"
            a, b = drive(plugin, hook, p, cwd, state=state), drive(slow, hook, p, cwd)
            if a != b:
                why = "with the mark %r, without it %r" % (a[1][:80], b[1][:80])
            elif bool(b[1]) != (want == "SPEAKS"):
                why = "expected %s, the hook without the filter said %r" % (want, b[1][:80])
            if why:
                failed.append(label)
            if not quiet:
                print("%-34s %-7s %s" % (label, "compact" if compact else "spaced", "FAIL " + why if why else "ok"))
    return sorted(set(failed))


MUTATIONS = (
    ("a word missing from the terminal list", "*push*|*merge*", "*push*"),
    ("rm needs a plain space", "*rm[!A-Za-z0-9_]*) return 1", "*'rm -'*) return 1"),
    ("a grep error counts as absent", "-- \"$GS_TP\" 2>/dev/null\n  [ $? -eq 1 ]", "-- \"$GS_TP\" 2>/dev/null\n  [ $? -ne 0 ]"),
    ("an unusable transcript path counts as absent", "gs_transcript || return 1", "gs_transcript || return 0"),
    ("escaped letters not looked for", "GS_ESCAPED='\\\\u(00[2-7][0-9a-f]|013[01]|017f)'", "GS_ESCAPED='nunca-escapado'"),
    ("the i and s lookalikes not looked for", "|013[01]|017f)", ")"),
    ("typed entry not looked for", "GS_ENTRY='command-name[^ ]{0,16}goalspec|", "GS_ENTRY='"),
    ("Skill entry not looked for", "|\"skill\"[[:space:]]*:[[:space:]]*\"[^\"]*goalspec'", "'"),
    ("heading case-sensitive", "grep -aqiE -e \"$1\"", "grep -aqE -e \"$1\""),
    ("heading needs one plain space", "#([^A-Za-z0-9]|\\\\[a-z]|\\\\u[0-9a-f]{4})*goal-(s|..)pec", "# goal-spec"),
    ("payload heading not looked for", "  printf '%s' \"$INPUT\" | LC_ALL=C grep -aqiE -e \"$GS_HEADING\" -e \"$GS_ESCAPED\" 2>/dev/null\n  [ $? -eq 1 ]", "  return 0"),
    ("the filter never leaves early", "gs_never_entered()     { gs_absent \"$GS_ENTRY\"; }", "gs_never_entered()     { return 1; }"),
    ("mark: the kept line not compared", '[ "$v" = "$tail" ] || exit 1', ':'),
    ("mark: close not looked for", "GS_CLOSE='\\[complet", "GS_CLOSE='nunca\\[complet"),
    ("mark: a quoted marker counts", "GS_ASSISTANT='\"type\"[[:space:]]*:[[:space:]]*\"assistant\"'", "GS_ASSISTANT=''"),
    ("mark: tabs around the colon not taken", "[[:space:]]*:[[:space:]]*", " *: *"),
    ("mark: reads not counted", 'v=$((v + 1))', ':'),
    ("mark: agent_id looked for in the whole payload", "case \"${INPUT%%'\"tool_input\"'*}\" in\n    *'\"agent_id\":\"'", "case \"$INPUT\" in\n    *'agent_id\\\":\\\"'"),
    ("mark: a write with no result is settled", 'and it.get("id") in answered and', "and", "quiet_mark.py"),
    ("mark: a ratified cycle is final", 'return "close"', 'return "done"', "quiet_mark.py"),
    ("mark: a closed cycle is final", 'for it in cycle) else "spec"', 'for it in cycle) else "done"', "quiet_mark.py"),
    ("mark: no entry is final", 'return "entry"', 'return "done"', "quiet_mark.py"),
    ("mark: never written", 'if not snap or not kind:', 'if True:', "quiet_mark.py"),
    ("mark: a spawn with no result is settled", 'any(k in answered and k not in denied for k in spawns)', 'spawned', "../precheck-inline-grounding.sh"),
)
# A grep status of 2 needs an unreadable file, which gs_transcript already rejects: no case can tell.
UNREACHABLE = {"a grep error counts as absent"}


def selftest():
    from concurrent.futures import ThreadPoolExecutor

    def one(mutation):
        name, old, new, fname = (mutation + ("fast_exit.sh",))[:4]
        root = os.path.join(tempfile.mkdtemp(prefix="mut-", dir=TMP), "goalspec")
        shutil.copytree(PLUGIN, root)
        f = os.path.join(root, "hooks", "lib", fname)
        src = open(f, encoding="utf-8").read()
        if src.count(old) < 1:
            return name, None
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(src.replace(old, new))
        return name, run(root, quiet=True)

    bad = []
    with ThreadPoolExecutor(4) as pool:
        for name, hit in pool.map(one, MUTATIONS):
            if hit is None:
                bad.append(name + ": its text is gone")
                continue
            print("%-48s %s" % (name, ", ".join(hit) or "NOT NOTICED"))
            if not hit and name not in UNREACHABLE:
                bad.append(name)
    if bad:
        print("\nselftest FAILED: " + "; ".join(bad))
        return 1
    print("\nselftest OK")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    fails = run(PLUGIN)
    print("\n%d case(s) x 2 spacings, %s" % (len(CASES) + len(TWO_STEP), "FAILED: " + ", ".join(fails) if fails else "all OK"))
    sys.exit(1 if fails else 0)
