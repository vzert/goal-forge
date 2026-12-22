#!/usr/bin/env python3
"""Branch suite for plugins/goalspec/hooks/watch-shared-checkout.sh (0.73.0).

    python3 test/shared-checkout-branches.py              # the cases
    python3 test/shared-checkout-branches.py --selftest   # break the component, require a case to notice

Two sessions in one git checkout. PreToolUse(Bash): a commit, or a push of the current branch, is denied
once per switch when somebody else switched the branch. PostToolUse(Write|Edit): writing the spec to the
checkpoint while another session is active in the same checkout gives a note. Every case builds a real
repository and switches branches for real; the transcripts are synthetic, with their times placed around
the time git wrote in the reflog. The git commands under test are strings in payloads: nothing runs them.

What it cannot show: that an agent then does the right thing with the notice.

The hook is new, so there is no earlier version to compare with; --selftest mutates it instead.
"""
import datetime, json, os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
from suite_bash import BASH  # noqa: E402 — Git Bash on Windows, plain "bash" elsewhere

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "goalspec")
TMP = tempfile.mkdtemp(prefix="shared-checkout-")
GIT = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
ME, OTHER = "aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222"
SPEC = "## Goal-spec\n\n1. Objective: make the thing better, with a source, a baseline and a target.\n"
NOW = int(time.time())
COMMIT = "git commit -m x"


class World:
    """One checkout, one transcripts directory. Times are seconds before NOW."""

    def __init__(self):
        self.d = tempfile.mkdtemp(prefix="w-", dir=TMP)
        self.repo, self.logs = os.path.join(self.d, "repo"), os.path.join(self.d, "logs")
        os.makedirs(self.repo)
        os.makedirs(self.logs)
        self.git("init", "-q", "-b", "main", at=5000)
        self.git("commit", "-q", "--allow-empty", "-m", "a", at=5000)
        for b in ("mine", "theirs"):
            self.git("branch", b, at=5000)
        self.ev, self.n = {}, 0
        self.user(ME, 1000, "<command-name>/goalspec:goalspec</command-name>")

    def git(self, *args, at=0, cwd=None):
        when = "%d +0000" % (NOW - at)
        subprocess.run(["git"] + list(args), cwd=cwd or self.repo, check=True, capture_output=True,
                       env={**GIT, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when})

    def switch(self, branch, at):
        self.git("checkout", "-q", branch, at=at)

    def add(self, sid, at, typ, content, sub=""):
        t = datetime.datetime.fromtimestamp(NOW - at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.ev.setdefault((sid, sub), []).append(
            {"type": typ, "timestamp": t, "cwd": getattr(self, "cwd_" + sid[:1], self.repo), "message": {"content": content}})

    def user(self, sid, at, text):
        self.add(sid, at, "user", text)

    def call(self, sid, at, until, command, sub="", tool="Bash", **extra):
        self.n += 1
        i = "t%d" % self.n
        self.add(sid, at, "assistant", [{"type": "tool_use", "id": i, "name": tool,
                                         "input": {"command": command, **extra}}], sub)
        if until is not None:
            self.add(sid, until, "user", [{"type": "tool_result", "tool_use_id": i, "content": "ok"}], sub)

    def path(self, sid):
        return os.path.join(self.logs, sid + ".jsonl")

    def flush(self, idle=0):
        for (sid, sub), evs in self.ev.items():
            p = self.path(sid)
            if sub:
                p = os.path.join(self.logs, sid, "subagents", "agent-%s.jsonl" % sub)
                os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                fh.writelines(json.dumps(e, separators=(",", ":")) + "\n" for e in evs)
            if sid == OTHER and not (sub and idle):
                os.utime(p, (NOW - idle, NOW - idle))

    def fire(self, plugin, payload, env=None):
        out = subprocess.run([BASH, os.path.join(plugin, "hooks", "watch-shared-checkout.sh")],
                             input=json.dumps({"session_id": ME, "transcript_path": self.path(ME),
                                               "cwd": self.repo, **payload}, separators=(",", ":")),
                             capture_output=True, text=True, encoding="utf-8",
                             env={**GIT, "CLAUDE_PLUGIN_ROOT": plugin, **(env or {})}).stdout.strip()
        if not out:
            return "silent", ""
        d = json.loads(out)
        h = d["hookSpecificOutput"]
        if h.get("permissionDecision") == "deny":
            return "deny", h["permissionDecisionReason"]
        return "note", h["additionalContext"] + "\n" + d.get("systemMessage", "")

    def bash(self, plugin, command=COMMIT, **kw):
        self.flush()
        return self.fire(plugin, {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                  "tool_input": {"command": command}}, **kw)

    def spec(self, plugin, idle=0, path=None, content=SPEC, tool="Write", env=None, **extra):
        self.flush(idle)
        path = path or os.path.join(self.repo, ".goalspec", "checkpoint-%s.md" % ME)
        inp = {"file_path": path, "content" if tool == "Write" else "new_string": content}
        return self.fire(plugin, {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": inp, **extra}, env)


# --- the branch ---------------------------------------------------------------------------------------
def foreign(w):
    """I moved to `mine`; later somebody else moved the checkout to `theirs`."""
    w.switch("mine", 900)
    w.call(ME, 901, 899, "git checkout mine")
    w.switch("theirs", 500)


def branch(command=COMMIT, setup=foreign, **kw):
    def run(plugin):
        w = World()
        setup(w)
        return w.bash(plugin, command, **kw)
    return run


def names_both(plugin):
    got, text = branch()(plugin)
    return (got if "is on `theirs`" in text and "last had it on `mine`" in text else "wrong text: " + text), text


def own_after(w):
    foreign(w)
    w.switch("mine", 300)
    w.call(ME, 301, 299, "git switch mine")


def back(w):
    foreign(w)
    w.switch("mine", 400)


def from_start(w):
    w.switch("theirs", 500)


def before_start(w):
    w.switch("theirs", 2000)


def own_script(w):
    w.switch("mine", 500)
    w.call(ME, 510, 490, "bash release.sh")


def theirs_during_mine(w):
    w.switch("theirs", 500)
    w.call(ME, 510, 490, "python3 long-test.py")
    w.call(OTHER, 501, 499, "git checkout theirs")


def other_unrelated(w):
    own_script(w)
    w.call(OTHER, 505, 495, "ls")


def own_subagent(w):
    w.switch("mine", 500)
    w.call(ME, 501, 499, "git checkout mine", sub="x1")


def own_background(w):
    w.switch("mine", 500)
    w.call(ME, 520, 519, "sleep 15; git checkout mine", run_in_background=True)


def own_running(w):
    w.switch("mine", 500)
    w.call(ME, 501, None, "git checkout mine && sleep 900")


def typed_by_human(w):
    w.switch("mine", 500)
    w.user(ME, 503, "<bash-input>git checkout mine</bash-input>")
    w.user(ME, 499, "<bash-stdout></bash-stdout>")


def typed_earlier(w):
    w.user(ME, 700, "<bash-input>git log</bash-input>")
    w.user(ME, 698, "<bash-stdout></bash-stdout>")
    w.switch("theirs", 500)


def mentions(setup_call):
    """A call of mine that only mentions the words is open, or runs, while somebody else switches."""
    def setup(w):
        w.switch("theirs", 500)
        setup_call(w)
    return setup


def start_point(w):
    """A server left running by the command that made my branch from origin/theirs."""
    w.switch("mine", 900)
    w.call(ME, 901, 899, "git checkout -b mine origin/theirs && npm run dev", run_in_background=True)
    w.switch("theirs", 500)


def subagent_retry(plugin):
    w = World()
    foreign(w)
    w.call(ME, 210, 209, "ls", sub="s1")
    w.flush()
    pay = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "agent_id": "s1", "tool_input": {"command": COMMIT}}
    got, text = w.fire(plugin, pay)
    if got != "deny":
        return "first call: " + got, text
    w.call(ME, 200, 199, COMMIT, sub="s1")
    w.ev[(ME, "s1")][-1]["message"]["content"][0].update(is_error=True, content=text)
    w.flush()
    return w.fire(plugin, pay)


def parent_after_subagent(plugin):
    """The subagent was told; the parent was not, and gets its own notice."""
    w = World()
    foreign(w)
    w.add(ME, 199, "user", [{"type": "tool_result", "tool_use_id": "z", "content": "[branch-moved %d]" % (NOW - 500)}], "s1")
    return w.bash(plugin)


def told_then_back(plugin):
    """Told, did not go on; then the checkout is back on this session's own branch: nothing to say."""
    w = World()
    foreign(w)
    got, text = w.bash(plugin)
    if got != "deny":
        return "first call: " + got, text
    w.user(ME, 200, text)
    w.switch("mine", 100)
    return w.bash(plugin)


def rebase(*steps):
    """I am on `mine`; then somebody else runs `steps`. `main` has a commit the other branches lack."""
    def setup(w):
        w.git("commit", "-q", "--allow-empty", "-m", "m", at=4000)
        w.git("branch", "up", at=4000)
        w.switch("mine", 900)
        w.call(ME, 901, 899, "git checkout mine")
        for n, step in enumerate(steps):
            w.git(*step.split(), at=500 - n)
    return setup


def own_rebase(w):
    rebase()(w)
    w.git("rebase", "main", "theirs", at=500)
    w.call(ME, 501, 499, "git rebase main theirs")


def powershell(w):
    w.switch("mine", 500)
    w.call(ME, 501, 499, "git checkout mine", tool="PowerShell")


def own_other_tool(w):
    w.switch("mine", 500)
    w.call(ME, 501, 499, "git checkout mine", tool="mcp__shell__run")


def reading_tool(w):
    w.switch("theirs", 500)
    w.call(ME, 510, 490, "", tool="Read", file_path="/x")


def not_goalspec(w):
    w.ev.clear()
    w.user(ME, 1000, "hola")
    foreign(w)


def spec_only(w):
    w.ev.clear()
    w.user(ME, 1000, "hola")
    w.add(ME, 990, "assistant", [{"type": "text", "text": SPEC}])
    foreign(w)


def detached(w):
    w.switch("mine", 900)
    w.call(ME, 901, 899, "git checkout mine")
    w.git("checkout", "-q", "--detach", "main", at=500)


def retry(second_switch):
    def run(plugin):
        w = World()
        foreign(w)
        got, text = w.bash(plugin)
        if got != "deny":
            return "first call: " + got, text
        w.call(ME, 200, 199, COMMIT)
        w.ev[(ME, "")][-1]["message"]["content"][0].update(is_error=True, content=text)
        if second_switch:
            w.switch("main", 100)
        return w.bash(plugin)
    return run


def worktree(form):
    """The checkout was switched, but the commit goes to a worktree of its own."""
    def run(plugin):
        w = World()
        foreign(w)
        wt = os.path.join(w.d, "wt dir")
        w.git("worktree", "add", "-q", wt, "mine", at=450)
        return w.bash(plugin, form.format(wt=wt.replace("\\", "/")))
    return run


def from_worktree(plugin):
    """The session sits in its worktree and commits in the shared checkout, which was switched."""
    w = World()
    foreign(w)
    os.makedirs(os.path.join(w.d, "elsewhere"))
    w.flush()
    return w.fire(plugin, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": os.path.join(w.d, "elsewhere"),
                           "tool_input": {"command": "cd %s && git add -A && %s" % (w.repo.replace("\\", "/"), COMMIT)}})


# --- the other session --------------------------------------------------------------------------------
def sibling(cwd=None, sub=False, **kw):
    def run(plugin):
        w = World()
        if cwd == "worktree":
            w.cwd_b = os.path.join(w.d, "wt")
            w.git("worktree", "add", "-q", w.cwd_b, "theirs", at=450)
        elif cwd == "subdir":
            w.cwd_b = os.path.join(w.repo, "sub")
            os.makedirs(w.cwd_b)
        elif cwd == "gone":
            w.cwd_b = os.path.join(w.d, "deleted")
        w.call(OTHER, 60, 59, "ls")
        if sub:
            w.call(OTHER, 60, 59, "ls", sub="x2")
        k = dict(kw)
        if k.pop("other_path", None):
            k["path"] = os.path.join(w.repo, "docs", "checkpoint-notes.md")
        return w.spec(plugin, **k)
    return run


def alone(plugin):
    return World().spec(plugin)


def names_other(plugin):
    got, text = sibling()(plugin)
    return (got if OTHER in text and "goalspec --" in text and ME not in text else "wrong text: " + text), text


def note_once(third):
    def run(plugin):
        w = World()
        w.call(OTHER, 60, 59, "ls")
        got, text = w.spec(plugin)
        if got != "note":
            return "first call: " + got, text
        w.user(ME, 30, text)
        if third:
            w.call("cccccccc-3333-4333-8333-333333333333", 20, 19, "ls")
        return w.spec(plugin)
    return run


def raw(payload):
    def run(plugin):
        out = subprocess.run([BASH, os.path.join(plugin, "hooks", "watch-shared-checkout.sh")], input=payload,
                             capture_output=True, text=True, env={**GIT, "CLAUDE_PLUGIN_ROOT": plugin})
        return ("silent" if not out.stdout and out.returncode == 0 else "spoke"), out.stdout
    return run


CASES = [
    ("01-foreign-switch-denied", names_both, "deny"),
    ("02-push-of-current-branch-denied", branch("git push"), "deny"),
    ("03-push-HEAD-denied", branch("git push -u origin HEAD"), "deny"),
    ("04-push-named-branch-silent", branch("git push -u origin mine"), "silent"),
    ("05-other-command-silent", branch("git status"), "silent"),
    ("06-own-switch-silent", branch(setup=own_after), "silent"),
    ("07-switched-and-back-silent", branch(setup=back), "silent"),
    ("08-foreign-since-start-denied", branch(setup=from_start), "deny"),
    ("09-before-this-session-silent", branch(setup=before_start), "silent"),
    ("10-own-script-silent", branch(setup=own_script), "silent"),
    ("11-theirs-while-my-call-ran-silent", branch(setup=theirs_during_mine), "silent"),
    ("12-own-script-other-unrelated-silent", branch(setup=other_unrelated), "silent"),
    ("13-own-subagent-silent", branch(setup=own_subagent), "silent"),
    ("14-own-background-denied-once", branch(setup=own_background), "deny"),
    ("15-own-with-no-result-denied-once", branch(setup=own_running), "deny"),
    ("16-typed-by-human-silent", branch(setup=typed_by_human), "silent"),
    ("1a-typed-by-human-earlier-denied", branch(setup=typed_earlier), "deny"),
    ("17-own-other-tool-silent", branch(setup=own_other_tool), "silent"),
    ("18-during-a-read-denied", branch(setup=reading_tool), "deny"),
    ("19-not-goalspec-silent", branch(setup=not_goalspec), "silent"),
    ("20-spec-without-entry-denied", branch(setup=spec_only), "deny"),
    ("21-detached-by-other-denied", branch(setup=detached), "deny"),
    ("22-retry-passes", retry(False), "silent"),
    ("23-second-switch-denied-again", retry(True), "deny"),
    ("31-branch-name-mentions-word-denied", branch(setup=mentions(lambda w: w.call(
        ME, 520, 519, "python3 wait.py feature/checkout-3ds", run_in_background=True))), "deny"),
    ("32-file-name-mentions-word-denied", branch(setup=mentions(lambda w: w.call(
        ME, 520, None, "", tool="Read", file_path="/src/checkout/page.tsx"))), "deny"),
    ("33-background-switch-elsewhere-denied", branch(setup=mentions(lambda w: w.call(
        ME, 800, 799, "git checkout mine; npm start", run_in_background=True))), "deny"),
    ("34-write-of-a-switch-denied", branch(setup=mentions(lambda w: w.call(
        ME, 501, 499, "", tool="Write", content="run git checkout theirs"))), "deny"),
    ("35-server-from-origin-branch-denied", branch(setup=start_point), "deny"),
    ("38-subagent-retry-passes", subagent_retry, "silent"),
    ("39-parent-told-too-denied", parent_after_subagent, "deny"),
    ("3a-told-then-back-silent", told_then_back, "silent"),
    ("3e-foreign-rebase-denied", branch(setup=rebase("rebase main theirs")), "deny"),
    ("3f-foreign-rebase-nothing-to-do-denied", branch(setup=rebase("rebase main up")), "deny"),
    ("3g-foreign-switch-then-rebase-denied", branch(setup=rebase("checkout -q up", "rebase main theirs")), "deny"),
    ("3h-foreign-rebase-of-my-branch-silent", branch(setup=rebase("rebase main")), "silent"),
    ("3i-own-rebase-silent", branch(setup=own_rebase), "silent"),
    ("3j-foreign-rename-denied", branch(setup=rebase("branch -m mine renamed")), "deny"),
    ("3k-foreign-rebase-and-back-silent", branch(setup=rebase("rebase main theirs", "checkout -q mine")), "silent"),
    ("3l-only-rebase-since-start-denied", branch(setup=lambda w: (
        w.git("checkout", "-q", "mine", at=2000), w.git("commit", "-q", "--allow-empty", "-m", "n", at=1900),
        w.git("rebase", "main", "theirs", at=500))), "deny"),
    ("2a-commit-in-worktree-pushd-silent", worktree('pushd "{wt}" && git commit -m x'), "silent"),
    ("2b-commit-word-before-cd-silent", worktree('git log --grep commit && cd "{wt}" && git commit -m x'), "silent"),
    ("2c-git-with-options-denied", branch("git -c user.name=x commit -m x"), "deny"),
    ("2d-commit-on-its-own-line-denied", branch("ls\n\tgit\tcommit -m x"), "deny"),
    ("3d-powershell-silent", branch(setup=powershell), "silent"),
    ("24-commit-in-worktree-cd-silent", worktree('cd "{wt}" && git commit -m x'), "silent"),
    ("25-commit-in-worktree-C-silent", worktree('git -C "{wt}" commit -m x'), "silent"),
    ("26-cd-to-the-switched-checkout-denied", from_worktree, "deny"),
    ("27-command-picks-branch-silent", branch("git switch mine && git commit -m x"), "silent"),
    ("28-restores-a-file-denied", branch("git checkout -- a.txt && git commit -m x"), "deny"),
    ("29-cd-to-variable-silent", branch('cd "$WT" && git commit -m x'), "silent"),
    ("30-turned-off-silent", branch(env={"GOAL_SHARED_CHECKOUT": "0"}), "silent"),
    ("40-other-session-note", names_other, "note"),
    ("41-alone-silent", alone, "silent"),
    ("42-other-idle-silent", sibling(idle=3600), "silent"),
    ("43-other-idle-its-subagent-works-note", sibling(idle=3600, sub=True), "note"),
    ("44-other-in-its-worktree-silent", sibling(cwd="worktree"), "silent"),
    ("45-other-in-subdir-note", sibling(cwd="subdir"), "note"),
    ("46-other-dir-gone-silent", sibling(cwd="gone"), "silent"),
    ("47-not-a-checkpoint-silent", sibling(other_path=True), "silent"),
    ("48-checkpoint-without-spec-silent", sibling(content="progress"), "silent"),
    ("49-edit-note", sibling(tool="Edit"), "note"),
    ("50-inside-subagent-silent", sibling(agent_id="x"), "silent"),
    ("51-said-once-silent", note_once(False), "silent"),
    ("52-a-third-session-note", note_once(True), "note"),
    ("53-turned-off-silent", sibling(env={"GOAL_SHARED_CHECKOUT": "0"}), "silent"),
    ("60-malformed-stdin-silent", raw("not json commit {{{"), "silent"),
    ("61-no-transcript-silent", raw('{"hook_event_name":"PreToolUse","tool_name":"Bash",'
                                    '"tool_input":{"command":"git commit"}}'), "silent"),
]

LIB, HOOK = os.path.join("hooks", "lib", "shared_checkout.py"), os.path.join("hooks", "watch-shared-checkout.sh")
MUTATIONS = [
    ("own switches count as foreign", LIB, "if any(a <= t <= b for a, b in commands):", "if False:"),
    ("every switch is own", LIB, "if any(a <= t <= b for a, b in commands):", "if True:"),
    ("a command owns what comes after it", LIB, "if any(a <= t <= b for", "if any(a <= t for"),
    ("a command owns what came before it", LIB, "if any(a <= t <= b for", "if any(t <= b for"),
    ("a subagent's notice looked for in the parent", LIB, "    if agent_id:\n", "    if False:\n"),
    ("a subagent's notice counts for the parent", LIB, "    if agent_id:\n", "    if True:\n"),
    ("being told moves the expectation", LIB, "for a, b in commands):", "for a, b in commands) or t in told:"),
    ("PowerShell is not a shell", LIB, '"PowerShell", ', ""),
    ("an MCP tool is not a shell", LIB, ', "mcp__")', ")"),
    ("any tool is a shell", LIB, ".startswith(SHELLS)", ' != ""'),
    ("subagents not read", LIB, "return [transcript] + [f for f in subs", "return [transcript] + [f for f in []"),
    ("human ! commands ignored", LIB, 'startswith("<bash-input>")', 'startswith("<nothing>")'),
    ("switches before the session count", LIB, "and m[0] >= int(start)]", "]"),
    ("back on the same branch still denied", LIB, "or now == expected ", ""),
    ("the end of a rebase not read", LIB, "finish|abort", "abort"),
    ("a rebase with nothing to do not read", LIB, "(?:^rebase|", "(?:"),
    ("a rename not read", LIB, "^Branch: renamed", "^Nothing: renamed"),
    ("a rebase does not know where it came from", LIB, 'or last or new, new))', 'or new, new))'),
    ("pushd ignored", LIB, "(?:cd|pushd)", "(?:cd)"),
    ("the first word commit is the commit", LIB, "if ta.git_calls(m.group(), m.group(1), cwd)", "if True"),
    ("never remembered", LIB, "out.update(SAID_RE.findall(line))", "pass"),
    ("one notice for all switches", LIB, "foreign in told or", "told or"),
    ("cd ignored", LIB, "for c in CD_RE.finditer(command[:m.start() + 1]):", "for c in ():"),
    ("a named push depends on HEAD", LIB, "if not refs or any(", "if True or any("),
    ("push of HEAD ignored", LIB, '== "HEAD" for r in refs', '== "" for r in refs'),
    ("a switch in the command ignored", LIB, 'for sub in ("checkout", "switch"):', "for sub in ():"),
    ("restoring a file reads as a switch", LIB, 'if any("--" not in args for', "if any(True for"),
    ("idle sessions count", LIB, "if age > LIVE_SECONDS:", "if False:"),
    ("other checkouts count", LIB, "if other and _same(other, top):", "if True:"),
    ("any file counts", LIB, "if not ta.CHECKPOINT_PATH_RE.search(path) \\\n                or not", "if not"),
    ("no spec needed", LIB, '\\\n                or not ta.has_goal_spec(str(inp.get("content") or inp.get("new_string") or ""))', ""),
    ("subagent writes count", LIB, ' and not data.get("agent_id")', ""),
    ("every session is tracked", HOOK, "|| gs_no_spec_nor_entry", ""),
    ("a spec without the entry not tracked", LIB, 'sig.get("goal_spec") or ', ""),
    ("off switch dead", HOOK, '= "0" ] && exit 0', '= "0" ] && true'),
]
# Each session gate is in bash and again in python; the mutation has to remove both.
ALSO = {"every session is tracked": (LIB, "not repo or not tracked(tp)", "not repo")}


def suite(plugin, workers):
    def one(case):
        try:
            return case[1](plugin)
        except Exception as exc:
            return "error: %r" % exc, ""
    with ThreadPoolExecutor(workers) as ex:
        return [(n, want, got[0]) for (n, _, want), got in zip(CASES, ex.map(one, CASES))]


def main():
    workers = min(4, os.cpu_count() or 1)
    if "--selftest" in sys.argv:
        failed = []
        for desc, rel, old, new in MUTATIONS:
            mp = os.path.join(tempfile.mkdtemp(prefix="mut-", dir=TMP), "goalspec")
            shutil.copytree(PLUGIN, mp)
            missing = False
            for rel_, old_, new_ in [(rel, old, new)] + ([ALSO[desc]] if desc in ALSO else []):
                f = os.path.join(mp, rel_)
                with open(f, encoding="utf-8", newline="") as fh:
                    s = fh.read()
                missing = missing or old_ not in s
                with open(f, "w", encoding="utf-8", newline="") as fh:
                    fh.write(s.replace(old_, new_, 1))
            caught = [] if missing else [n for n, want, got in suite(mp, workers) if want != got]
            print("%-42s %s" % (desc, "TARGET NOT FOUND" if missing else "caught by " + ", ".join(
                n[:2] for n in caught) if caught else "NOT CAUGHT"), flush=True)
            if not caught:
                failed.append(desc)
        if failed:
            print("\nSELFTEST FAILURES: %d\n  %s" % (len(failed), "\n  ".join(failed)))
            return 1
        print("\nOK — %d mutations, each caught by at least one case" % len(MUTATIONS))
        return 0
    rows = suite(PLUGIN, workers)
    bad = [r for r in rows if r[1] != r[2]]
    for n, want, got in rows:
        print("%-42s %-8s %s" % (n, got, "" if want == got else "<-- FAILS (want %s)" % want))
    print("\nFAILURES: %d" % len(bad) if bad else "\nOK — %d cases, all as expected" % len(rows))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
