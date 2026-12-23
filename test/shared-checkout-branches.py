#!/usr/bin/env python3
"""Branch suite for plugins/goalspec/hooks/watch-shared-checkout.sh (0.73.0).

    python3 test/shared-checkout-branches.py              # the cases
    python3 test/shared-checkout-branches.py --selftest   # break the component, require a case to notice

Writing the spec to the checkpoint while another session was just active in the same git checkout gives a
notice, once per other session. Every case builds a real repository; the transcripts are synthetic and their
file times are set by the case. What it cannot show: that an agent then moves to a worktree.

The hook is new, so there is no earlier version to compare with; --selftest mutates it instead.
"""
import json, os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
from suite_bash import BASH  # noqa: E402 — Git Bash on Windows, plain "bash" elsewhere

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "goalspec")
TMP = tempfile.mkdtemp(prefix="shared-checkout-")
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
ENV.pop("GOAL_SHARED_CHECKOUT", None)
ME, OTHER = "aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222"
THIRD = "cccccccc-3333-4333-8333-333333333333"
SPEC = "## Goal-spec\n\n1. Objective: make the thing better, with a source, a baseline and a target.\n"


class World:
    def __init__(self):
        self.d = tempfile.mkdtemp(prefix="w-", dir=TMP)
        self.repo, self.logs = os.path.join(self.d, "repo"), os.path.join(self.d, "logs")
        os.makedirs(self.repo)
        os.makedirs(self.logs)
        self.git("init", "-q", "-b", "main")
        self.git("commit", "-q", "--allow-empty", "-m", "a")
        self.log(ME, self.repo, 0)

    def git(self, *args):
        subprocess.run(["git"] + list(args), cwd=self.repo, check=True, capture_output=True, env=ENV)

    def log(self, sid, cwd, minutes, sub="", text="hola"):
        """Add a line to a transcript, last written `minutes` ago."""
        p = os.path.join(self.logs, sid + ".jsonl")
        if sub:
            p = os.path.join(self.logs, sid, "subagents", "agent-%s.jsonl" % sub)
            os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "cwd": cwd, "message": {"content": text}}) + "\n")
            fh.write(json.dumps({"type": "summary"}) + "\n")  # some events carry no cwd
        t = time.time() - minutes * 60
        os.utime(p, (t, t))

    def spec(self, plugin, path=None, content=SPEC, tool="Write", event="PostToolUse", env=None, cwd=None, **extra):
        inp = {"file_path": path or os.path.join(self.repo, ".goalspec", "checkpoint-%s.md" % ME),
               "content" if tool == "Write" else "new_string": content}
        payload = {"session_id": ME, "transcript_path": os.path.join(self.logs, ME + ".jsonl"),
                   "cwd": cwd or self.repo, "hook_event_name": event, "tool_name": tool, "tool_input": inp, **extra}
        return fire(plugin, json.dumps(payload), env)


def fire(plugin, stdin, env=None):
    # A forward slash before the name, as hooks.json writes it: the hook finds lib/ from it ("${0%/*}"), and with
    # Windows' own separator the filter was not loaded and python always started.
    r = subprocess.run([BASH, plugin.replace(os.sep, "/") + "/hooks/watch-shared-checkout.sh"], input=stdin,
                       capture_output=True, text=True, encoding="utf-8",
                       env={**ENV, "CLAUDE_PLUGIN_ROOT": plugin, **(env or {})})
    if r.returncode:
        return "exit %d" % r.returncode, ""
    if not r.stdout.strip():
        return "silent", ""
    d = json.loads(r.stdout)
    h = d.get("hookSpecificOutput") or {}
    if h.get("hookEventName") != "PostToolUse" or "permissionDecision" in h or not d.get("systemMessage"):
        return "other output", r.stdout
    return "note", h["additionalContext"] + "\n" + d["systemMessage"]


def other(where="repo", minutes=1, sub=None, **kw):
    """Another session, last in `where`, wrote `minutes` ago (its subagent `sub` minutes ago)."""
    def run(plugin):
        w = World()
        cwd = w.repo
        if where == "worktree":
            cwd = os.path.join(w.d, "wt")
            w.git("worktree", "add", "-q", "-b", "theirs", cwd)
        elif where == "subdir":
            cwd = os.path.join(w.repo, "sub")
            os.makedirs(cwd)
        elif where == "gone":
            cwd = os.path.join(w.d, "deleted")
        w.log(OTHER, cwd, minutes)
        if sub is not None:
            w.log(OTHER, cwd, sub, sub="x1")
        k = dict(kw)
        if "path" in k:
            k["path"] = os.path.join(w.repo, k["path"])
        return w.spec(plugin, **k)
    return run


def says_it_all(plugin):
    got, text = other(minutes=3)(plugin)
    ok = OTHER + " (last wrote 3 min ago)" in text and "git worktree add" in text and ME not in text \
        and text.count(OTHER) == 3  # agent's sentence, its key, the human's sentence
    return (got if ok else "wrong text: " + text), text


def moved_away(plugin):
    """It began here and now works in its own worktree: the last directory counts."""
    w = World()
    wt = os.path.join(w.d, "wt")
    w.git("worktree", "add", "-q", "-b", "theirs", wt)
    w.log(OTHER, w.repo, 5)
    w.log(OTHER, wt, 1)
    return w.spec(plugin)


def me_in_worktree(plugin):
    w = World()
    wt = os.path.join(w.d, "wt")
    w.git("worktree", "add", "-q", "-b", "mine", wt)
    w.log(OTHER, w.repo, 1)
    return w.spec(plugin, cwd=wt)


def no_repo(plugin):
    w = World()
    d = os.path.join(w.d, "plain")
    os.makedirs(d)
    w.log(OTHER, d, 1)
    return w.spec(plugin, cwd=d)


def again(third):
    def run(plugin):
        w = World()
        w.log(OTHER, w.repo, 1)
        got, text = w.spec(plugin)
        if got != "note":
            return "first: " + got, text
        w.log(ME, w.repo, 0, text=text)
        if third:
            w.log(THIRD, w.repo, 1)
        got, text = w.spec(plugin)
        return ("named the first again" if OTHER in text else got), text
    return run


def starts(content, path=None, escape=False):
    """Does the filter of lib/fast_exit.sh let python start? The module python loads is a stub that always
    answers, so `note` means python ran and `silent` that the hook left before it."""
    def run(plugin):
        w = World()
        stub = os.path.join(w.d, "stub")
        os.makedirs(os.path.join(stub, "hooks", "lib"))
        with open(os.path.join(stub, "hooks", "lib", "shared_checkout.py"), "w", encoding="utf-8") as fh:
            fh.write('def answer(data):\n    return {"systemMessage": "ran", "hookSpecificOutput":'
                     ' {"hookEventName": "PostToolUse", "additionalContext": "ran"}}\n')
        body = json.dumps({"tool_name": "Write", "tool_input": {
            "file_path": path or "/p/.goalspec/checkpoint-x.md", "content": content}})
        if escape:
            body = body.replace("G", "\\u0047")
        return fire(plugin, body, {"CLAUDE_PLUGIN_ROOT": stub})
    return run


CASES = [
    ("01-other-session-note", says_it_all, "note"),
    ("02-alone-silent", lambda p: World().spec(p), "silent"),
    ("03-other-14-min-ago-note", other(minutes=14), "note"),
    ("04-other-16-min-ago-silent", other(minutes=16), "silent"),
    ("05-idle-but-its-subagent-works-note", other(minutes=60, sub=1), "note"),
    ("06-idle-and-its-subagent-too-silent", other(minutes=60, sub=60), "silent"),
    ("07-other-in-a-worktree-silent", other("worktree"), "silent"),
    ("08-other-moved-to-a-worktree-silent", moved_away, "silent"),
    ("09-me-in-a-worktree-silent", me_in_worktree, "silent"),
    ("10-other-in-a-subdirectory-note", other("subdir"), "note"),
    ("11-other-directory-gone-silent", other("gone"), "silent"),
    ("12-no-repository-silent", no_repo, "silent"),
    ("13-edit-note", other(tool="Edit"), "note"),
    ("14-not-a-checkpoint-silent", other(path=os.path.join("docs", ".goalspec", "checkpoint.md.bak")), "silent"),
    ("15-checkpoint-without-spec-silent", other(content="progress on the Goal-spec"), "silent"),
    ("16-inside-a-subagent-silent", other(agent_id="x"), "silent"),
    ("17-before-the-write-silent", other(event="PreToolUse"), "silent"),
    ("18-said-once-silent", again(False), "silent"),
    ("19-a-third-session-note", again(True), "note"),
    ("20-turned-off-silent", other(env={"GOAL_SHARED_CHECKOUT": "0"}), "silent"),
    ("21-malformed-stdin-silent", lambda p: fire(p, "not json checkpoint {{{"), "silent"),
    ("22-no-transcript-silent", other(transcript_path="/nope/x.jsonl"), "silent"),
    ("23-spec-in-other-case-note", other(content=SPEC.replace("Goal-spec", "GOAL-SPEC")), "note"),
    # What starts python: 24 to 26b are `note` with the filter that looked only for the word checkpoint.
    ("24-text-says-checkpoint-no-python-silent", starts("the checkpoint of a Goal-spec", "/p/a.md"), "silent"),
    ("25-progress-in-checkpoint-no-python-silent", starts("progress"), "silent"),
    ("26-goalspec-dir-other-file-no-python-silent", starts("checkpoint of a Goal-spec", "/p/.goalspec/note.md"), "silent"),
    ("26b-spec-elsewhere-names-one-no-python-silent", starts(SPEC + ".goalspec/checkpoint-x.md", "/p/a.md"), "silent"),
    ("27-spec-in-checkpoint-python-note", starts(SPEC), "note"),
    ("28-windows-path-python-note", starts(SPEC, "C:\\p\\.goalspec\\checkpoint-x.md"), "note"),
    ("29-escaped-letters-python-note", starts(SPEC, escape=True), "note"),
]

FAST = os.path.join("hooks", "lib", "fast_exit.sh")
LIB, HOOK = os.path.join("hooks", "lib", "shared_checkout.py"), os.path.join("hooks", "watch-shared-checkout.sh")
MUTATIONS = [
    ("idle sessions count", LIB, "age <= LIVE_SECONDS and", ""),
    ("a shorter window", LIB, "15 * 60", "10 * 60"),
    ("other checkouts count", LIB, " and _top(_last_cwd(path)) == top", ""),
    ("the first directory counts", LIB, "for line in reversed(lines):", "for line in lines:"),
    ("subagents not read", LIB, "[transcript] + subs)", "[transcript])"),
    ("this session counts as another", LIB, "            continue\n        age", "            pass\n        age"),
    ("outside a repository too", LIB, "if top else []", "if True else []"),
    ("any file counts", LIB, 'if not ta.CHECKPOINT_PATH_RE.search(str(inp.get("file_path") or "").replace("\\\\", "/")) \\\n            or not', "if not"),
    ("no spec needed", LIB, 'or not ta.has_goal_spec(str(inp.get("content") or inp.get("new_string") or ""))', "or False"),
    ("subagent writes count", LIB, 'or data.get("agent_id") ', ""),
    ("any event", LIB, 'data.get("hook_event_name") != "PostToolUse" or ', ""),
    ("Edit ignored", LIB, 'not in ("Write", "Edit")', 'not in ("Write",)'),
    ("never remembered", LIB, "if sid not in told]", "]"),
    ("told about one, told about all", LIB, "if sid not in told]", "if not told]"),
    ("the human is not told", LIB, '"systemMessage":', '"message":'),
    ("filter: the word is enough", HOOK, "gs_payload_without_checkpoint_spec", "gs_payload_without_checkpoint"),
    ("filter: no spec asked", FAST, "[Gg][Oo][Aa][Ll]-[Ss][Pp][Ee][Cc]", ""),
    ("filter: any file written", FAST, '    *) return 0 ;;\n  esac\n  case "$INPUT" in *[Gg]', '    *) return 1 ;;\n  esac\n  case "$INPUT" in *[Gg]'),
    ("filter: the path is not read", FAST, "gs_field file_path || return 1", "return 1"),
    ("filter: one case only", FAST, "[Gg][Oo][Aa][Ll]-[Ss][Pp][Ee][Cc]", "Goal-spec"),
    ("filter: one separator only", FAST, "*.goalspec[/\\\\]*checkpoint*", "*.goalspec/*checkpoint*"),
    ("filter: escapes ignored", FAST, "    ''|*'\\u00'*) return 1 ;;\n    *.goal", "    *.goal"),
    ("off switch dead", HOOK, '= "0" ] && exit 0', '= "0" ] && true'),
]


def suite(plugin):
    def one(case):
        try:
            return case[1](plugin)[0]
        except Exception as exc:
            return "error: %r" % exc
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as ex:
        return [(n, want, got) for (n, _, want), got in zip(CASES, ex.map(one, CASES))]


def main():
    if "--selftest" in sys.argv:
        failed = []
        for desc, rel, old, new in MUTATIONS:
            mp = os.path.join(tempfile.mkdtemp(prefix="mut-", dir=TMP), "goalspec")
            shutil.copytree(PLUGIN, mp)
            f = os.path.join(mp, rel)
            with open(f, encoding="utf-8", newline="") as fh:
                s = fh.read()
            found = old in s
            with open(f, "w", encoding="utf-8", newline="") as fh:
                fh.write(s.replace(old, new, 1))
            caught = [n[:2] for n, want, got in suite(mp) if want != got] if found else []
            print("%-34s %s" % (desc, "caught by " + ", ".join(caught) if caught else
                                "NOT CAUGHT" if found else "TARGET NOT FOUND"), flush=True)
            if not caught:
                failed.append(desc)
        print("\nSELFTEST FAILURES: %s" % ", ".join(failed) if failed else
              "\nOK — %d mutations, each caught by at least one case" % len(MUTATIONS))
        return 1 if failed else 0
    rows = suite(PLUGIN)
    bad = [r for r in rows if r[1] != r[2]]
    for n, want, got in rows:
        print("%-38s %-8s %s" % (n, got, "" if want == got else "<-- FAILS (want %s)" % want))
    print("\nFAILURES: %d" % len(bad) if bad else "\nOK — %d cases, all as expected" % len(rows))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
