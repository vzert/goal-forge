#!/usr/bin/env python3
"""Branch suite for plugins/goalspec/hooks/lib/fast_exit.sh (0.69.0).

    python3 test/fast-exit-branches.py              # the cases
    python3 test/fast-exit-branches.py --selftest   # break the filter, require a case to notice

The filter lets ten hooks leave before python starts when they certainly have nothing to say. Its one
way to do harm is to leave when the hook would have spoken. So each case drives the same hook twice,
with the filter and from a copy of the plugin without it, and requires the same answer. Cases marked
SPEAKS also require that answer to be non-empty, or the comparison would prove nothing. Cases marked
FAST require the filter to have really skipped python (a python that fails loudly is put first on
PATH). Hermetic: synthetic transcripts in a temp dir. The terminal commands are strings in payloads;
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


def drive(plugin, hook, payload, cwd, path_first=None, mark=None):
    env = dict(os.environ, CLAUDE_PLUGIN_ROOT=plugin, HOME=os.path.join(TMP, "home"),
               CLAUDE_CONFIG_DIR=os.path.join(TMP, "home", ".claude"))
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
            cwd = os.path.join(TMP, "%d-%d-%d" % (len(os.listdir(TMP)), n, compact))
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
    return sorted(set(failed))


MUTATIONS = (
    ("a word missing from the terminal list", "*push*|*merge*", "*push*"),
    ("rm needs a plain space", "*rm[!A-Za-z0-9_]*) return 1", "*'rm -'*) return 1"),
    ("a grep error counts as absent", "-- \"$GS_TP\" 2>/dev/null\n  [ $? -eq 1 ]", "-- \"$GS_TP\" 2>/dev/null\n  [ $? -ne 0 ]"),
    ("an unusable transcript path counts as absent", "gs_transcript || return 1", "gs_transcript || return 0"),
    ("escaped letters not looked for", " -e '\\\\u00[2-7][0-9a-f]'", ""),
    ("typed entry not looked for", "GS_ENTRY='command-name[^ ]{0,16}goalspec|", "GS_ENTRY='"),
    ("Skill entry not looked for", "|\"skill\" *: *\"[^\"]*goalspec'", "'"),
    ("heading case-sensitive", "grep -aqiE -e \"$1\"", "grep -aqE -e \"$1\""),
    ("heading needs one plain space", "#([^A-Za-z0-9]|\\\\[a-z]|\\\\u[0-9a-f]{4})*goal-(s|..)pec", "# goal-spec"),
    ("payload heading not looked for", "  printf '%s' \"$INPUT\" | LC_ALL=C grep -aqiE -e \"$GS_HEADING\" 2>/dev/null\n  [ $? -eq 1 ]", "  return 0"),
    ("the filter never leaves early", "gs_never_entered()     { gs_absent \"$GS_ENTRY\"; }", "gs_never_entered()     { return 1; }"),
)
# A grep status of 2 needs an unreadable file, which gs_transcript already rejects: no case can tell.
UNREACHABLE = {"a grep error counts as absent"}


def selftest():
    bad = []
    for name, old, new in MUTATIONS:
        root = os.path.join(tempfile.mkdtemp(prefix="mut-", dir=TMP), "goalspec")
        shutil.copytree(PLUGIN, root)
        f = os.path.join(root, "hooks", "lib", "fast_exit.sh")
        src = open(f, encoding="utf-8").read()
        if src.count(old) < 1:
            bad.append(name + ": its text is gone from fast_exit.sh")
            continue
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(src.replace(old, new))
        hit = run(root, quiet=True)
        print("%-44s %s" % (name, ", ".join(hit) or "NOT NOTICED"))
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
    print("\n%d case(s) x 2 spacings, %s" % (len(CASES), "FAILED: " + ", ".join(fails) if fails else "all OK"))
    sys.exit(1 if fails else 0)
