#!/usr/bin/env python3
"""Branch suite for the subagent-first gate of the external partner (0.66.0, p-d047a850d6):
plugins/goalspec/hooks/lib/subagent_gate.py, its `record` call in remind-handback-verdict.sh and its
`gate` call in external-adversary.sh.

    python3 test/subagent-gate-branches.py              # the cases
    python3 test/subagent-gate-branches.py --selftest   # break the component, require a case to notice

Every case builds a throwaway git repository with one committed file, records zero or more
goal-adversary subagent rounds the way the harness does (remind-handback-verdict.sh `record` on a
synthetic SubagentStop payload, with a synthetic subagent transcript), optionally changes the tree,
then runs external-adversary.sh with a stub partner (`cat` of a hold). The outcome is `run` when the
partner ran (its verdict is in the output) and `block` when the hook refused (exit 3 and the
unprefixed NOT RUN line, no verdict line). Hermetic: per-case TMPDIR, XDG_STATE_HOME/LOCALAPPDATA
and HOME, no network, no real ~/.claude.

No predecessor exists (new in 0.66.0), so `--selftest` copies the plugin, applies one mutation at a
time, and requires at least one case to notice.
"""
import concurrent.futures, datetime, glob, json, os, re, shutil, subprocess, sys, tempfile, time
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
import suite_env  # the codex sandbox hides root's uid (p-ea81b469fa)
from suite_bash import BASH  # noqa: E402 — Git Bash on Windows, plain "bash" elsewhere

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = suite_env.plugin(os.path.join(REPO, "plugins", "goalspec"))
GATE_REL = os.path.join("hooks", "lib", "subagent_gate.py")
EXT_REL = os.path.join("hooks", "external-adversary.sh")
HBV_REL = os.path.join("hooks", "remind-handback-verdict.sh")
WATCH_REL = os.path.join("hooks", "watch-adversary-writes.sh")

MODEL = "[ADVERSARY-MODEL: Sonnet 5.5 / claude-sonnet-5-5]"
HOLD = "[ADVERSARY-VERDICT: hold ungrounded=0 unfalsified=0 incomplete=0 autonomy-violations=0 unsafe=0]"
BREAK = "[ADVERSARY-VERDICT: break ungrounded=1 unfalsified=0 incomplete=0 autonomy-violations=0 unsafe=0]"
PARTNER_OUT = ("[ADVERSARY-MODEL: GPT-5 / UNKNOWN]\n- re-ran the suite: green\n- pursued and refuted: x\n"
               "[ADVERSARY-VERDICT: hold ungrounded=0 unfalsified=0 incomplete=0 autonomy-violations=0 unsafe=0]\n")
SID, OTHER = "sess-gate-1", "sess-gate-2"


def git(repo, *a):
    subprocess.run(["git", "-C", repo] + list(a), check=True, capture_output=True)


class Case:
    def __init__(self, plugin, tmp):
        self.plugin, self.tmp = plugin, tmp
        self.repo = os.path.join(tmp, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "t@t")
        git(self.repo, "config", "user.name", "t")
        with open(os.path.join(self.repo, "work.py"), "w") as fh:
            fh.write("x = 1\n")
        with open(os.path.join(self.repo, ".gitignore"), "w") as fh:
            fh.write(".goalspec/\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        self.env = dict(os.environ, TMPDIR=tmp, CLAUDE_PLUGIN_ROOT=plugin,
                        XDG_STATE_HOME=os.path.join(tmp, "state"), LOCALAPPDATA=os.path.join(tmp, "state"),
                        HOME=os.path.join(tmp, "home"), CLAUDE_CONFIG_DIR=os.path.join(tmp, "cfg"))
        for k in ("CLAUDE_CODE_SESSION_ID", "GOAL_ADVERSARY_ACTIVE", "GOAL_ADVERSARY_AFTER_SUBAGENT",
                  "GOAL_ADVERSARY_TIMEOUT", "GOAL_CONFIG_PATH"):
            self.env.pop(k, None)
        os.makedirs(self.env["HOME"], exist_ok=True)
        self.n = 0
        self.record_first = False  # the harness runs both SubagentStop hooks at once: either may end first
        self.prompt = ""  # what the running agent was asked: the first user message of its transcript

    def spawn(self, prompt, sid=SID):
        """PreToolUse on the Agent call: the event that carries the prompt, and with it the trees named."""
        self.prompt = prompt
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "session_id": sid, "cwd": self.repo,
                   "tool_input": {"subagent_type": "goalspec:goal-adversary", "prompt": prompt}}
        subprocess.run([BASH, os.path.join(self.plugin, WATCH_REL), "spawn"], input=json.dumps(payload),
                       capture_output=True, text=True, env=self.env, cwd=self.repo)

    def begin(self, sid=SID, cut_at=None):
        """SubagentStart of the next round, through the real adversary-writes rail (which hashes
        the content the round starts from). `cut_at`: a tree; the hook is killed, as the harness does at its timeout, when
        it gets there."""
        payload = {"hook_event_name": "SubagentStart", "session_id": sid, "agent_type": "goalspec:goal-adversary",
                   "agent_id": "a%d" % (self.n + 1), "cwd": self.repo}
        env = self.env
        if cut_at:
            bindir = os.path.join(self.tmp, "cutstart")
            os.makedirs(bindir, exist_ok=True)
            with open(os.path.join(bindir, "git"), "w") as fh:
                fh.write('#!/bin/bash\ncase " $* " in *" -C $CUT_AT rev-parse HEAD "*) kill -9 0 ;; esac\nexec %s "$@"\n'
                         % shutil.which("git"))
            os.chmod(os.path.join(bindir, "git"), 0o755)
            env = dict(env, PATH=bindir + os.pathsep + env["PATH"], CUT_AT=os.path.realpath(cut_at))
        subprocess.run([BASH, os.path.join(self.plugin, WATCH_REL), "start"], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, cwd=self.repo, start_new_session=bool(cut_at))

    def subagent(self, report, sid=SID, cwd=None, stop=False, cut=False):
        """One finished goal-adversary round, recorded as the harness would on SubagentStop (with
        stop=True the rail's own `stop` runs first, as it does beside `record`)."""
        self.n += 1
        tp = os.path.join(self.tmp, "agent-%d.jsonl" % self.n)
        with open(tp, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "message": {"role": "user", "content": self.prompt}}) + "\n")
            fh.write(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "SubagentHandback", "id": "h%d" % self.n,
                 "input": {"message": report}}]}}) + "\n")

        def rail():
            payload = {"hook_event_name": "SubagentStop", "session_id": sid, "agent_type": "goalspec:goal-adversary",
                       "agent_id": "a%d" % self.n, "agent_transcript_path": tp, "cwd": self.repo}
            subprocess.run([BASH, os.path.join(self.plugin, WATCH_REL), "stop"], input=json.dumps(payload),
                           capture_output=True, text=True, env=self.env, cwd=self.repo)
        if stop and not self.record_first:
            rail()
        payload = {"hook_event_name": "SubagentStop", "session_id": sid, "agent_type": "goalspec:goal-adversary",
                   "agent_id": "a%d" % self.n, "agent_transcript_path": tp, "cwd": cwd or self.repo}
        env = self.env
        if cut:
            # The harness killing `record` mid-hash (a hook timeout): a `git` that kills the
            # process that ran it, the moment the content hash starts listing the tree (0.68.3) or
            # adding it (0.68.2 and older, so the case reproduces the bug there).
            bindir = os.path.join(self.tmp, "cutbin")
            os.makedirs(bindir, exist_ok=True)
            with open(os.path.join(bindir, "git"), "w") as fh:
                fh.write('#!/bin/bash\ncase " $* " in *" ls-files -z -m "*|*" add -A "*) kill -9 $PPID; exit 1 ;; esac\n'
                         'exec %s "$@"\n' % shutil.which("git"))
            os.chmod(os.path.join(bindir, "git"), 0o755)
            env = dict(self.env, PATH=bindir + os.pathsep + self.env.get("PATH", ""))
        subprocess.run([BASH, os.path.join(self.plugin, HBV_REL), "record"], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, cwd=self.repo)
        if stop and self.record_first:
            rail()

    def write(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def transcript(self, *calls, sid=SID, sub=False, ago=0, cwd=None):
        """Append tool calls to this session's own transcript (sub=True: a subagent's), stamped now
        minus `ago` seconds, with the cwd the harness records on every entry (default: the repo).
        Each call is (name, input)."""
        base = os.path.join(self.env["CLAUDE_CONFIG_DIR"], "projects", "-tmp-repo")
        d = os.path.join(base, sid, "subagents") if sub else base
        os.makedirs(d, exist_ok=True)
        ts = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=ago)).isoformat()
        with open(os.path.join(d, "w.jsonl" if sub else sid + ".jsonl"), "a", encoding="utf-8") as fh:
            for name, inp in calls:
                self.n += 1
                fh.write(json.dumps({"type": "assistant", "timestamp": ts.replace("+00:00", "Z"), "cwd": cwd or self.repo,
                                     "message": {"content": [{"type": "tool_use", "id": "t%d" % self.n, "name": name,
                                                              "input": inp}]}}) + "\n")

    def partner(self, sid=SID, cwd=None, show=False, **extra):
        """show=True: the stub partner prints the work.py of the tree it reviews first, and the
        outcome says which tree that was (run-in:<its first line>) when the gate moved it."""
        fx = os.path.join(self.tmp, "partner.txt")
        with open(fx, "w") as fh:
            fh.write(PARTNER_OUT)
        cmd = "cat " + fx
        if show:
            stub = os.path.join(self.tmp, "partner.sh")
            with open(stub, "w") as fh:
                fh.write('printf "reviewed: %%s\\n" "$(head -n 1 work.py)"\ncat "%s"\n' % fx.replace("\\", "/"))
            cmd = "bash " + stub.replace("\\", "/")
        env = dict(self.env, GOAL_ADVERSARY_CMD=cmd, GOAL_ADVERSARY_TIMEOUT="0")
        if sid:
            env["CLAUDE_CODE_SESSION_ID"] = sid
        env.update(extra)
        r = subprocess.run([BASH, os.path.join(self.plugin, EXT_REL)], input="pointers: work.py\n",
                           capture_output=True, text=True, env=env, cwd=cwd or self.repo)
        out = r.stdout + r.stderr
        self.last_out = out
        if r.returncode == 3 and "NOT RUN (goalspec external adversary):" in out and "[ADVERSARY-VERDICT:" not in out:
            return "block"
        if "re-ran the suite: green" in out and "so the partner reviews" in r.stderr:
            seen = [l.split("reviewed: ", 1)[1].strip() for l in out.splitlines() if "reviewed: " in l]
            return "run-in:" + (seen[0] if seen else "?")
        if "re-ran the suite: green" in out:
            if "was cut before it finished" in r.stderr:
                return "run+cut"
            return "run+notice" if "so another writer made it" in r.stderr else "run"
        return "other(rc=%d)" % r.returncode


H = MODEL + "\n- re-ran the suite: green\n" + HOLD
B = MODEL + "\n- figure does not re-derive\n" + BREAK


def c01(c):  # the 97 rounds: no subagent round yet
    return c.partner()


def c02(c):
    c.subagent(H)
    return c.partner()


def c03(c):  # the 161: work changed after the hold
    c.subagent(H)
    c.write("work.py", "x = 2\n")
    return c.partner()


def c04(c):  # refreshing the checkpoint does not undo the hold
    c.subagent(H)
    c.write(".goalspec/checkpoint-%s.md" % SID, "## Goal-spec\nHEAD now\n")
    return c.partner()


def c16(c):  # same, in a project that does not ignore .goalspec/
    os.remove(os.path.join(c.repo, ".gitignore"))
    git(c.repo, "commit", "-qam", "track run state")
    c.write(".goalspec/checkpoint-%s.md" % SID, "v1\n")
    c.subagent(H)
    c.write(".goalspec/checkpoint-%s.md" % SID, "v2\n")
    return c.partner()


def c05(c):  # committing the held content does not undo the hold
    c.write("work.py", "x = 3\n")
    c.subagent(H)
    git(c.repo, "commit", "-qam", "held")
    return c.partner()


def c06(c):  # the 156: right after a subagent break
    c.subagent(B)
    return c.partner()


def c07(c):  # two breaks in a row: the switch SKILL.md step 6 mandates
    c.subagent(B)
    c.subagent(B)
    return c.partner()


def c08(c):  # a hold between the breaks resets the streak
    c.subagent(B)
    c.subagent(H)
    c.subagent(B)
    return c.partner()


def c09(c):  # a new untracked file is a change
    c.subagent(H)
    c.write("new_test.py", "assert True\n")
    return c.partner()


def c10(c):  # no session id: cannot tell sessions apart, fail-open
    return c.partner(sid="")


def c11(c):  # the human's off switch
    return c.partner(GOAL_ADVERSARY_AFTER_SUBAGENT="0")


def c12(c):  # another session's hold does not count here
    c.subagent(H, sid=OTHER)
    return c.partner()


def c13(c):  # a report with no usable verdict neither holds nor breaks
    c.subagent(H)
    c.subagent(MODEL + "\n- ran out of time\n")
    return c.partner()


def c14(c):  # a hold measured on another repository
    other = os.path.join(c.tmp, "elsewhere")
    os.makedirs(other)
    git(other, "init", "-q")
    c.subagent(H, cwd=other)
    return c.partner()


def c15(c):  # a deleted file is a change
    c.subagent(H)
    os.remove(os.path.join(c.repo, "work.py"))
    return c.partner()


def c17(c):  # an executor edit DURING the round: the hold covers content that is gone
    c.begin()
    c.write("work.py", "x = 9\n")
    c.subagent(H, stop=True)
    return c.partner()


def c18(c):  # the real start/stop rail with no change during the round
    c.begin()
    c.subagent(H, stop=True)
    return c.partner()


def c29(c):  # unhashable content appears AFTER the hold: run with that reason, not a crash
    c.subagent(H)
    p = os.path.join(c.repo, "secret2.bin")
    with open(p, "w") as fh:
        fh.write("s\n")
    os.chmod(p, 0)
    try:
        fx = os.path.join(c.tmp, "partner.txt")
        with open(fx, "w") as fh:
            fh.write(PARTNER_OUT)
        env = dict(c.env, GOAL_ADVERSARY_CMD="cat " + fx, GOAL_ADVERSARY_TIMEOUT="0", CLAUDE_CODE_SESSION_ID=SID)
        r = subprocess.run([sys.executable, os.path.join(c.plugin, GATE_REL), "gate", c.repo],
                           capture_output=True, text=True, env=env, cwd=c.repo)
        return "run-unhashable" if r.stdout.startswith("RUN\tthe current content could not be hashed") else r.stdout.strip()[:60]
    finally:
        os.chmod(p, 0o600)


def c19(c):  # content git cannot hash (an unreadable untracked file): run, never block for good
    c.subagent(H)
    p = os.path.join(c.repo, "secret.bin")
    with open(p, "w") as fh:
        fh.write("s\n")
    os.chmod(p, 0)
    try:
        c.subagent(H)
        return c.partner()
    finally:
        os.chmod(p, 0o600)


def c30(c):  # this session only READ the ledger another writer changed (codex round, 0.67.0)
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    c.transcript(("Bash", {"command": "sed -n 1,5p memory/review-stats/ledger.jsonl 2>/dev/null; ls memory/review-stats"}))
    return c.partner()


def c31(c):  # a redirect into the path is not attributed either
    c.subagent(H)
    c.write("work.py", "x = 2\n")
    c.transcript(("Bash", {"command": "echo 'x = 2' > work.py"}))
    return c.partner()


def c32(c):  # this session wrote b/work.py (Write); another writer changed a/work.py (same file name)
    c.subagent(H)
    c.write("a/work.py", "x = 1\n")
    c.write("b/work.py", "x = 2\n")
    git(c.repo, "add", "-A")  # both tracked; the hold measured neither, so both changed
    c.transcript(("Write", {"file_path": os.path.join(c.repo, "b", "work.py"), "content": "x = 2\n"}))
    return "own-only-b" if c.partner() == "block" and _reason_names(c, "b/work.py", "a/work.py") else "other"


def _reason_names(c, want, not_want):
    env = dict(c.env, CLAUDE_CODE_SESSION_ID=SID)
    r = subprocess.run([sys.executable, os.path.join(c.plugin, GATE_REL), "gate", c.repo],
                       capture_output=True, text=True, env=env, cwd=c.repo)
    return want in r.stdout and not_want not in r.stdout


def c33(c):  # an Edit that failed changed nothing: the change is another writer's
    c.subagent(H)
    c.write("work.py", "x = 2\n")
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "zz", "new_string": "2"}))
    base = os.path.join(c.env["CLAUDE_CONFIG_DIR"], "projects", "-tmp-repo", SID + ".jsonl")
    with open(base, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t%d" % c.n, "is_error": True,
             "content": "String to replace not found"}]}}) + "\n")
    return c.partner()


def c34(c):  # a payload heredoc that names the ledger and a git verb is data, not a write or a command
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    c.transcript(("Bash", {"command": "cat > /tmp/payload.txt <<'EOF'\nread memory/review-stats/ledger.jsonl\n"
                                      "after git merge origin/main\nEOF\ngit commit -m \"before git reset\""}))
    return c.partner()


def c28(c):  # an ordinary held run prints no other-writer notice
    c.subagent(H)
    return c.partner()


def c20(c):  # another writer (a shared ledger) changed a file; this session wrote nothing since
    c.transcript(("Read", {"file_path": os.path.join(c.repo, "work.py")}))
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    return c.partner()


def c21(c):  # this session edited the file after the hold
    c.subagent(H)
    c.write("work.py", "x = 2\n")
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "1", "new_string": "2"}))
    return c.partner()


def c22(c):  # a Bash write is not attributed (0.67.0 design): the partner runs, which costs a round
    c.subagent(H)
    c.write("work.py", "x = 2\n")
    c.transcript(("Bash", {"command": "sed -i.bak 's/1/2/' work.py"}))
    return c.partner()


def c23(c):  # a git command that rewrites the tree without naming files: every path is this session's
    c.subagent(H)
    c.write("other.py", "y = 1\n")
    c.transcript(("Bash", {"command": "git " + "merge origin/main"}))
    return c.partner()


def c24(c):  # an edit BEFORE the hold does not make a later change by someone else this session's
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "1", "new_string": "1"}), ago=3600)
    c.subagent(H)
    c.write("work.py", "x = 5\n")
    return c.partner()


def c25(c):  # a subagent of this session wrote it after the hold (its main transcript wrote nothing)
    c.transcript(("Read", {"file_path": os.path.join(c.repo, "work.py")}))
    c.subagent(H)
    c.write("work.py", "x = 2\n")
    c.transcript(("Write", {"file_path": os.path.join(c.repo, "work.py"), "content": "x = 2\n"}), sub=True)
    return c.partner()


def c26(c):  # the ledger changed AND this session edited the work: blocks
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    c.write("work.py", "x = 2\n")
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "1", "new_string": "2"}))
    return c.partner()


def c27(c):  # another session's transcript writing the path does not make it this session's
    c.transcript(("Read", {"file_path": "x"}))
    c.subagent(H)
    c.write("work.py", "x = 2\n")
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "1", "new_string": "2"}), sid=OTHER)
    return c.partner()


def c35(c):  # another writer changed a file DURING the round (0.67.1: 7 of 19 calls on 2026-10-21)
    c.transcript(("Read", {"file_path": os.path.join(c.repo, "work.py")}))
    c.begin()
    c.write("memory/sessions/other.md", "another session\n")
    c.subagent(H, stop=True)
    return c.partner()


def c36(c):  # this session edited the work DURING the round: the hold covers content that is gone
    c.begin()
    c.write("work.py", "x = 2\n")
    n = c.n  # transcript() counts calls; the stop must name the agent begin() started
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "1", "new_string": "2"}))
    c.n = n
    c.subagent(H, stop=True)
    return c.partner()


def c37(c):  # another writer AND this session's edit during the round: blocks
    c.begin()
    c.write("memory/sessions/other.md", "another session\n")
    c.write("work.py", "x = 2\n")
    n = c.n  # transcript() counts calls; the stop must name the agent begin() started
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "1", "new_string": "2"}))
    c.n = n
    c.subagent(H, stop=True)
    return c.partner()


def c38(c):  # a start record from 0.67.0 (no time): a change during that round cannot be attributed
    c.transcript(("Read", {"file_path": os.path.join(c.repo, "work.py")}))
    c.begin()
    for p in glob.glob(os.path.join(c.env["XDG_STATE_HOME"], "**", "*.gate-start"), recursive=True):
        with open(p, encoding="utf-8") as fh:
            rec = json.load(fh)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(rec["trees"], fh)
    c.write("memory/sessions/other.md", "another session\n")
    c.subagent(H, stop=True)
    return c.partner()


def c39(c):  # a change during the round with no transcript found: nothing can be attributed
    c.begin()
    c.write("memory/sessions/other.md", "another session\n")
    c.subagent(H, stop=True)
    return c.partner()


def loose_objects(repo):
    # Only real loose objects: .git/objects/<2 hex>/<38 or 62 hex>. Counting every file under
    # .git/objects gave objects+-1 on the macos-26 runner image of 2026-11-30 (two runs of fc1f5ac,
    # 2026-12-11): a file that is not an object was there before the round and gone after it.
    d = os.path.join(repo, ".git", "objects")
    n = 0
    for sub in os.listdir(d):
        if re.fullmatch(r"[0-9a-f]{2}", sub) and os.path.isdir(os.path.join(d, sub)):
            n += sum(1 for f in os.listdir(os.path.join(d, sub))
                     if re.fullmatch(r"[0-9a-f]{38}|[0-9a-f]{62}", f))
    return n


def c41(c):  # 0.68.3: hashing the content stores nothing in the repository's .git
    c.write("big/new.bin", "x" * 100000)
    before = loose_objects(c.repo)
    c.begin()
    c.subagent(H, stop=True)
    got = c.partner()
    return "%s,objects+%d" % (got, loose_objects(c.repo) - before)


def c42(c):  # 0.68.3: `record` cut after the hold (a hook timeout): run, and say why
    c.subagent(H, cut=True)
    return c.partner()


def c43(c):  # the same cut after a break still blocks as a break
    c.subagent(B, cut=True)
    return c.partner()


def c44(c):  # a cut hold, then a full round of a later agent: judged on the full one
    c.subagent(H, cut=True)
    c.subagent(H)
    return c.partner()


def c45(c):  # a commit inside an untracked nested repository after the hold is a change
    sub = os.path.join(c.repo, "sub")
    os.makedirs(sub)
    git(sub, "init", "-q")
    git(sub, "config", "user.email", "t@t")
    git(sub, "config", "user.name", "t")
    with open(os.path.join(sub, "f"), "w") as fh:
        fh.write("1\n")
    git(sub, "add", "-A")
    git(sub, "commit", "-qm", "1")
    c.subagent(H)
    with open(os.path.join(sub, "f"), "w") as fh:
        fh.write("2\n")
    git(sub, "commit", "-qam", "2")
    return c.partner()


def make_repo(path, text):
    os.makedirs(path)
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@t")
    git(path, "config", "user.name", "t")
    with open(os.path.join(path, "work.py"), "w") as fh:
        fh.write(text)
    git(path, "add", "-A")
    git(path, "commit", "-qm", "init")
    return path


def worktree(c, name, text):
    wt = os.path.join(c.tmp, name)
    git(c.repo, "worktree", "add", "-q", "-b", name, wt)
    with open(os.path.join(wt, "work.py"), "w") as fh:
        fh.write(text)
    return wt


def c46(c):  # 0.68.4: the subagent held a worktree of this repository; run from the main checkout
    wt = worktree(c, "wt", "x = 'wt'\n")
    c.subagent(H, cwd=wt)
    return c.partner(show=True)


def c47(c):  # 0.68.4: the subagent held a repository nested in this one (the executor had cd'd in)
    with open(os.path.join(c.repo, ".gitignore"), "a") as fh:
        fh.write("app/\n")
    app = make_repo(os.path.join(c.repo, "app"), "x = 'app'\n")
    c.subagent(H, cwd=app)
    return c.partner(show=True)


def c48(c):  # run from a repository nested INSIDE the held tree: its hold does not cover it
    with open(os.path.join(c.repo, ".gitignore"), "a") as fh:
        fh.write("app/\n")
    app = make_repo(os.path.join(c.repo, "app"), "x = 'app'\n")
    c.subagent(H)
    got = c.partner(cwd=app)
    return got + ("+inside" if "separate repository inside it" in c.last_out else "")


def c49(c):  # two held worktrees: which one the review is of is not known, so it blocks
    wt1 = worktree(c, "wt1", "x = 'wt1'\n")
    wt2 = worktree(c, "wt2", "x = 'wt2'\n")
    payload = {"hook_event_name": "PreToolUse", "session_id": SID, "cwd": c.repo, "tool_name": "Agent",
               "tool_input": {"subagent_type": "goalspec:goal-adversary",
                              "prompt": "review %s and %s" % (os.path.join(wt1, "work.py"), os.path.join(wt2, "work.py"))}}
    subprocess.run([BASH, os.path.join(c.plugin, WATCH_REL), "spawn"], input=json.dumps(payload),
                   capture_output=True, text=True, env=c.env, cwd=c.repo)
    c.begin()
    c.subagent(H, stop=True)
    got = c.partner()
    return got + ("+two" if "wt1" in c.last_out and "wt2" in c.last_out else "")


def c50(c):  # 0.68.4 (VPS hold-moved): a checkout in a clone under /tmp during the round is not this tree's
    other = make_repo(os.path.join(c.tmp, "clone"), "y = 1\n")
    c.begin()
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    n = c.n
    c.transcript(("Bash", {"command": "git -C %s checkout -q -b review" % other}))
    c.n = n  # the transcript's tool ids advance the counter the agent id is read from
    c.subagent(H, stop=True)
    return c.partner()


def c51(c):  # a `cd <other repo> &&` before the git command: it ran there
    other = make_repo(os.path.join(c.tmp, "clone"), "y = 1\n")
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    c.transcript(("Bash", {"command": "cd %s && git stash" % other}), sub=True)
    return c.partner()


def c52(c):  # a variable assigned in the same command names another repository
    other = make_repo(os.path.join(c.tmp, "clone"), "y = 1\n")
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    c.transcript(("Bash", {"command": 'W="%s"; git -C "$W" reset --hard' % other}))
    return c.partner()


def c53(c):  # the same variable naming THIS repository: every path is this session's
    c.subagent(H)
    c.write("other.py", "y = 1\n")
    c.transcript(("Bash", {"command": 'W="%s"; git -C "$W" reset --hard' % c.repo}), cwd=c.tmp)
    return c.partner()


def c54(c):  # a directory that cannot be resolved is not attributed (a Bash write is not either)
    c.subagent(H)
    c.write("other.py", "y = 1\n")
    c.transcript(("Bash", {"command": "git -C $W reset --hard"}))
    return c.partner()


def c55(c):  # a checkout in a repository nested in the tree counts only for paths inside it
    sub = make_repo(os.path.join(c.repo, "sub"), "z = 1\n")
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    c.transcript(("Bash", {"command": "git -C sub checkout -q -b x"}))
    return c.partner()


def c56(c):  # 0.68.4: a refusal names the loaded version and a newer one installed beside it
    with open(os.path.join(c.plugin, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
        ver = json.load(fh)["version"]
    cache = os.path.join(c.tmp, "cache", "goalspec")
    loaded = os.path.join(cache, ver)
    shutil.copytree(c.plugin, loaded, ignore=shutil.ignore_patterns("__pycache__"))
    os.makedirs(os.path.join(cache, "99.0.0", ".claude-plugin"))
    with open(os.path.join(cache, "99.0.0", ".claude-plugin", "plugin.json"), "w") as fh:
        json.dump({"version": "99.0.0"}, fh)
    c.plugin = loaded
    c.env["CLAUDE_PLUGIN_ROOT"] = loaded
    got = c.partner()
    return got + ("+newer" if ("goalspec %s is what this session loaded; 99.0.0 is installed" % ver) in c.last_out else "")


def c57(c):  # adversary round, 0.68.4: the usual quoted form, cd "$(git rev-parse --show-toplevel)"
    c.subagent(H)
    c.write("other.py", "y = 1\n")
    c.transcript(("Bash", {"command": 'cd "$(git rev-parse --show-toplevel)" && git checkout -- .'}))
    return c.partner()


def c58(c):  # a quoted directory with a blank in it is the directory, not `cd` alone (~)
    os.makedirs(os.path.join(c.repo, "my dir"))
    c.subagent(H)
    c.write("other.py", "y = 1\n")
    c.transcript(("Bash", {"command": 'cd "my dir" && git stash'}))
    return c.partner()


def c59(c):  # codex round, 0.68.4: a brace group, { cd OTHER && git checkout; }, ran in OTHER
    other = make_repo(os.path.join(c.tmp, "clone"), "y = 1\n")
    c.subagent(H)
    c.write("memory/review-stats/ledger.jsonl", '{"r": 1}\n')
    c.transcript(("Bash", {"command": "{ cd %s && git checkout -- .; }" % other}))
    return c.partner()


def c60(c):  # codex round, 0.68.4: after RUN-IN the round cap is the project's, where the hook was run
    os.makedirs(os.path.join(c.repo, ".claude"))
    with open(os.path.join(c.repo, ".claude", "goal.config.json"), "w") as fh:
        json.dump({"adversary": {"max_external_rounds": 1}}, fh)
    wt = worktree(c, "wt", "x = 'wt'\n")
    c.subagent(H, cwd=wt)
    first = c.partner(show=True)
    second = c.partner(show=True)
    return first + "," + second + ("+version" if "[goalspec " in c.last_out else "")


def c105(c):  # 0.79.0: called by a relative path, the hook keeps its own libraries after RUN-IN moves it
    with open(os.path.join(c.repo, ".git", "info", "exclude"), "a") as fh:
        fh.write("/plug/\n")
    shutil.copytree(c.plugin, os.path.join(c.repo, "plug"))
    wt = worktree(c, "wt", "x = 'wt'\n")
    lib, mark = os.path.join(wt, "plug", "hooks", "lib"), os.path.join(c.tmp, "loaded")
    os.makedirs(lib)
    for n in ("external_review", "partner_scope", "run_capped"):
        with open(os.path.join(lib, n + ".py"), "w") as fh:
            fh.write("open(%r, 'a').write('%s ')\n" % (mark, n))
    c.subagent(H, cwd=wt)
    c.plugin = "./plug"
    got = c.partner(show=True)
    return got + ("+loaded the reviewed tree's" if os.path.exists(mark) else "")


def c40(c):  # an edit BEFORE the round does not make a change during it this session's
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "memory", "sessions", "other.md"),
                           "old_string": "a", "new_string": "b"}), ago=3600)
    c.begin()
    c.write("memory/sessions/other.md", "another session\n")
    c.subagent(H, stop=True)
    return c.partner()


# 0.77.2 (p-da69e62af2): the prompt names a clone, or another repository. Every round goes through the real
# rail: spawn, start, stop, record.
def cloned(c, prompt="Review {clone}/work.py. Goal-spec: {repo}/.goalspec/checkpoint-x.md", report=H, during=None):
    clone = os.path.join(c.tmp, "clone")
    if not os.path.isdir(clone):
        make_repo(clone, "x = 'clone'\n")
    c.spawn(prompt.format(clone=clone, repo=c.repo))
    c.begin()
    if during:
        during(clone)
    c.subagent(report, stop=True)
    return clone


def own_edit(c, clone, ago=-2):
    """This session's Edit of the clone, on disk and in its transcript (after the last round; ago=60: before
    the round that comes next)."""
    p = os.path.join(clone, "work.py")
    with open(p, "w") as fh:
        fh.write("x = 'edited'\n")
    n = c.n  # transcript() numbers its calls with the same counter that names the running agent
    c.transcript(("Edit", {"file_path": p, "old_string": "a", "new_string": "b"}), ago=ago)
    c.n = n


def c61(c):  # named beside the session's checkpoint: run from the clone
    return c.partner(cwd=cloned(c), show=True)


def c62(c):  # the clone is the only path named
    return c.partner(cwd=cloned(c, "Review {clone}"), show=True)


def c63(c):  # and then the session's own repository is measured too, as before
    cloned(c, "Review {clone}")
    return c.partner()


def c64(c):  # the hold covers the clone's content only
    clone = cloned(c)
    own_edit(c, clone)
    return c.partner(cwd=clone)


def c65(c):  # this session edited the clone during the round
    return c.partner(cwd=cloned(c, during=lambda clone: own_edit(c, clone)))


def c66(c):  # a repository cited in passing changes, during the round and after it: this review stands
    clone = cloned(c, during=lambda clone: own_edit(c, clone))
    with open(os.path.join(clone, "more.py"), "w") as fh:
        fh.write("y = 1\n")
    return c.partner()


def c67(c):  # the session's repository changes after the hold: the clone's review stands
    clone = cloned(c)
    c.write("work.py", "x = 5\n")
    c.transcript(("Edit", {"file_path": os.path.join(c.repo, "work.py"), "old_string": "a", "new_string": "b"}), ago=-2)
    return c.partner(cwd=clone) + "," + c.partner()


def c68(c):  # a break is a break there too
    return c.partner(cwd=cloned(c, report=B))


def c69(c):  # a later round that does not name it: that hold is not of the clone
    clone = cloned(c)
    c.begin()
    c.subagent(H, stop=True)
    return c.partner(cwd=clone)


def c70(c):  # a repository that holds Claude Code's config directory, or sits in it: every prompt names a
    # transcript there
    home = make_repo(os.path.join(c.tmp, "dot"), "x = 'home'\n")
    c.env["CLAUDE_CONFIG_DIR"] = os.path.join(home, ".claude")
    plugin = make_repo(os.path.join(home, ".claude", "plugins", "p"), "x = 'plugin'\n")
    cloned(c, "Review {repo}/work.py. Transcript: %s/work.py, %s/work.py" % (home, plugin))
    return c.partner(cwd=home) + "," + c.partner(cwd=plugin)


def c71(c):  # `record` killed while it hashes the clone: the session's own hold is already written, and the
    # clone's review runs with the notice that its content is not known
    bindir = os.path.join(c.tmp, "cutbin")
    os.makedirs(bindir)
    with open(os.path.join(bindir, "git"), "w") as fh:
        fh.write('#!/bin/bash\ncase " $* " in *"/clone ls-files -z -m "*) kill -9 $PPID; exit 1 ;; esac\n'
                 'exec %s "$@"\n' % shutil.which("git"))
    os.chmod(os.path.join(bindir, "git"), 0o755)

    def cut(clone):
        c.env = dict(c.env, PATH=bindir + os.pathsep + c.env["PATH"])
    path = c.env["PATH"]
    clone = cloned(c, during=cut)
    c.env["PATH"] = path
    told = glob.glob(os.path.join(c.tmp, "state", "**", "handback-verdicts"), recursive=True)
    return c.partner() + "," + c.partner(cwd=clone) + ("" if told else "+no-reminder")


def c72(c):  # the same agent goes on after its first stop (no new start) and ends in a break
    clone = cloned(c)
    c.n -= 1
    c.subagent(B, stop=True)
    return c.partner(cwd=clone)


def resumed(c, clone, report=H):
    """The agent of the last round, resumed with a message: SubagentStart again, no spawn."""
    c.n -= 1
    c.begin()
    c.subagent(report, stop=True)
    return clone


def c73(c):  # break on the clone, fixed, the same agent resumed and holds: the usual delta round
    clone = cloned(c, report=B)
    own_edit(c, clone)
    return c.partner(cwd=resumed(c, clone))


def c74(c):  # and an edit after that second hold still blocks
    clone = resumed(c, cloned(c))
    own_edit(c, clone)
    return c.partner(cwd=clone)


def c75(c):  # a resumed round that no longer knows of the clone: the first round's hold is not reused
    clone = cloned(c)
    own_edit(c, clone, ago=60)
    for fp in glob.glob(os.path.join(c.tmp, "state", "**", "*.fp"), recursive=True):
        os.remove(fp)
    return c.partner(cwd=resumed(c, clone))


def c76(c):  # the prompt names no tree; the session moves to a worktree and resumes the agent there: that is
    # the tree held, not the one of the first round
    wt = worktree(c, "wt", "x = 1\n")
    cloned(c, "Review the work in this directory", report=B)
    with open(os.path.join(wt, "work.py"), "w") as fh:
        fh.write("x = 'fixed'\n")
    c.repo, main = wt, c.repo
    resumed(c, wt)
    c.repo = main
    return c.partner(cwd=wt, show=True)


def c77(c):  # the first round named a worktree, removed since: the resumed hold is of this repository, and an
    # edit after it blocks
    wt = worktree(c, "wt", "x = 'wt'\n")
    cloned(c, "Review " + wt + "/work.py", report=B)
    git(c.repo, "worktree", "remove", "--force", wt)
    resumed(c, wt)
    first = c.partner()
    own_edit(c, c.repo)
    return first + "," + c.partner()


def c78(c, empty=False):  # the clone is removed before the agent is resumed, and another is made at its path afterwards
    clone = cloned(c, report=B)
    os.rename(clone, clone + "-gone")  # not rmtree: git's object files are read-only on Windows
    if empty:
        os.makedirs(clone)
    resumed(c, clone)
    if empty:
        os.rmdir(clone)
    make_repo(clone, "x = 'another'\n")
    return c.partner(cwd=clone) + "," + c.partner()


def nested(c, edit=None):
    """The work is in a repository nested in the project; the session sits in it and its prompt also names the
    project's goal-spec. The partner is run from the project."""
    with open(os.path.join(c.repo, ".gitignore"), "a") as fh:
        fh.write("app/\n")
    app, project = make_repo(os.path.join(c.repo, "app"), "x = 'app'\n"), c.repo
    c.repo = app
    c.spawn("Review %s/work.py. Goal-spec: %s/.goalspec/checkpoint-x.md" % (app, project))
    c.begin()
    c.subagent(H, stop=True)
    c.repo = project
    if edit:
        own_edit(c, os.path.join(project, edit) if edit != "." else project)
    return c.partner(show=True)


def c80(c):  # the nested repository is what was held, so it is what the partner reviews
    return nested(c)


def c81(c):  # the work edited after the hold blocks
    return nested(c, "app")


def c82(c):  # the project edited after it does not
    return nested(c, ".")


def c83(c):  # and a nested repository the prompt names is held when the session sits in the project
    with open(os.path.join(c.repo, ".gitignore"), "a") as fh:
        fh.write("app/\n")
    app = make_repo(os.path.join(c.repo, "app"), "x = 'app'\n")
    c.spawn("Review %s/work.py" % app)
    c.begin()
    c.subagent(H, stop=True)
    return c.partner(cwd=app)


def c84(c):  # over random histories, the clones on record change no answer but "not this repository"
    out = subprocess.run([sys.executable, "-c", INVARIANT, os.path.join(c.plugin, "hooks", "lib"), c.tmp],
                         capture_output=True, text=True, env=dict(c.env, PYTHONUTF8="1"))
    return out.stdout.strip() or "error: " + out.stderr[-200:]


def c85(c, first="A", ends=("B", "A"), make=None, asked=lambda p: p, cut=None):
    """Two adversaries spawned in one message, one per clone, before either starts: a hold counts for no clone but
    the one its own prompt named. The reviewer of A holds, the reviewer of B breaks."""
    make = make or (lambda n: make_repo(os.path.join(c.tmp, n), "x = '%s'\n" % n))
    A, B_ = make("A"), make("B")
    ask = {"A": "Review %s/work.py" % A, "B": "Review %s/work.py" % B_}
    c.spawn(ask["A"])
    c.spawn(ask["B"])
    order = [first, "B" if first == "A" else "A"]
    for i in range(2):  # the first to start takes the record of the second spawn
        c.n = i
        c.begin(cut_at={"A": A, "B": B_}[cut] if cut and order[i] == "A" else None)
    for who in ends:
        c.n, c.prompt = order.index(who), asked(ask[who])
        c.subagent(H if who == "A" else B, stop=True)
    out = "A:%s B:%s own:%s" % tuple(c.partner(cwd=d, show=True) for d in (A, B_, c.repo))
    return out + (" reported" if cut and glob.glob(os.path.join(c.tmp, "state", "**", "findings"), recursive=True) else "")


def c87(c, long=("A1", "A2")):
    """The two spawn hooks at the same moment: both have the file they write open before either writes. The first
    prompt names `long`, the second B1. The reviewer of B1 starts, and holds: nothing of the first prompt may be
    in its record, and the session's own repository is still held."""
    bindir, sync = os.path.join(c.tmp, "syncbin"), os.path.join(c.tmp, "sync")
    os.makedirs(bindir)
    os.makedirs(sync)
    with open(os.path.join(bindir, "grep"), "w") as fh:  # `grep .` is what writes the record
        fh.write('#!/bin/bash\n[ "$*" = "." ] || exec %s "$@"\ndata=$(cat); : > "$SYNC/$WHO.open"\n'
                 'for _ in $(seq 200); do [ -e "$SYNC/$WAIT" ] && break; sleep .05; done\n'
                 'printf "%%s\\n" "$data"\n' % shutil.which("grep"))
    os.chmod(os.path.join(bindir, "grep"), 0o755)
    where = {n: make_repo(os.path.join(c.tmp, n), "x = '%s'\n" % n) for n in long + ("B1",)}
    ask = [" ".join("Review %s/work.py" % where[n] for n in names) for names in (long, ("B1",))]
    procs = []
    for who, wait, prompt in (("first", "second.open", ask[0]), ("second", "first.done", ask[1])):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "session_id": SID, "cwd": c.repo,
                   "tool_input": {"subagent_type": "goalspec:goal-adversary", "prompt": prompt}}
        procs.append(subprocess.Popen(
            [BASH, os.path.join(c.plugin, WATCH_REL), "spawn"], stdin=subprocess.PIPE, text=True, cwd=c.repo,
            env=dict(c.env, PATH=bindir + os.pathsep + c.env["PATH"], SYNC=sync, WHO=who, WAIT=wait)))
        procs[-1].stdin.write(json.dumps(payload))
        procs[-1].stdin.close()
    procs[0].wait()
    open(os.path.join(sync, "first.done"), "w").close()
    procs[1].wait()
    c.prompt = ask[1]
    c.begin()
    c.subagent(H, stop=True)
    return " ".join("%s:%s" % (n, c.partner(cwd=where[n])) for n in long + ("B1",)) + " own:" + c.partner()


# 0.77.3: several adversaries at once, on worktrees of one repository. Each is measured on the trees of its own prompt.
def c89(c, **kw):
    return c85(c, make=lambda n: worktree(c, n, "x = '%s'\n" % n), **kw)


def c97(c, case=c89, **kw):
    c.record_first = True
    return case(c, **kw)


def c91(c):
    """The reviewer of a clone is resumed while another, spawned on a worktree, has not started: both keep theirs."""
    clone, wt = cloned(c), worktree(c, "wt", "x = 'wt'\n")
    asked = c.prompt
    c.spawn("Review %s/work.py" % wt)
    waiting, c.prompt = c.prompt, asked
    resumed(c, clone)
    first = c.partner(cwd=clone)
    c.prompt = waiting
    c.begin()
    c.subagent(H, stop=True)
    return "%s,%s" % (first, c.partner(cwd=wt, show=True))


def c92(c, age=0, wrap=""):
    """A spawn that was denied never starts: the next review is of its own worktree. After an hour (`age`) its record is
    gone, so a prompt that cannot be read is not in doubt either."""
    A, B_ = worktree(c, "A", "x = 'A'\n"), worktree(c, "B", "x = 'B'\n")
    c.spawn("Review %s/work.py" % A)
    for p in glob.glob(os.path.join(c.tmp, "state", "**", "target-trees*"), recursive=True):
        os.utime(p, (time.time() - age, time.time() - age))
    c.spawn("Review %s/work.py" % B_)
    c.prompt = wrap + c.prompt
    c.begin()
    c.subagent(H, stop=True)
    return "A:%s B:%s" % (c.partner(cwd=A, show=True), c.partner(cwd=B_, show=True))


def c96(c):
    """The same prompt sent twice in one message: both reviewers are of the worktree it names."""
    wt = worktree(c, "wt", "x = 'wt'\n")
    for _ in range(2):
        c.spawn("Review %s/work.py" % wt)
    for i in range(2):
        c.n = i
        c.begin()
    out = []
    for i in range(2):
        c.n = i
        c.subagent(H, stop=True)
        out.append(c.partner(cwd=wt, show=True))
    left = glob.glob(os.path.join(c.tmp, "state", "**", "target-trees*"), recursive=True)
    return ",".join(out) + (" left:%d" % len(left) if left else "")


# 0.79.1: an agent started again (it stopped with work of its own in the background, or got a message) is still
# measured on the worktree its prompt named.
def again(c, prompt="Review {wt}/work.py", report=H):
    wt = worktree(c, "wt", "x = 'wt'\n")
    cloned(c, prompt.format(wt=wt, repo=c.repo), report=report)
    return wt


def c106(c):  # seen 2026-12-31: the prompt names the worktree and a file of the main checkout; two holds
    wt = again(c, "Review {wt}/work.py. Figures: {repo}/work.py")
    return c.partner(cwd=resumed(c, wt), show=True)


def c107(c):  # break, fixed in the worktree, resumed and held; run from the main checkout
    wt = again(c, report=B)
    with open(os.path.join(wt, "work.py"), "w") as fh:
        fh.write("x = 'fixed'\n")
    resumed(c, wt)
    return c.partner(show=True)


def c108(c):  # an edit of the worktree after the second hold blocks
    wt = resumed(c, again(c))
    own_edit(c, wt)
    return c.partner(cwd=wt)


def c109(c):  # the prompt named only the main checkout, the session moved to a worktree and resumes the agent there
    wt = worktree(c, "wt", "x = 'wt'\n")
    cloned(c, "Review %s/work.py" % c.repo, report=B)
    c.repo, main = wt, c.repo
    resumed(c, wt)
    c.repo = main
    return c.partner(cwd=wt, show=True) + "," + c.partner(show=True)


def left(c, tree, main):
    """Spawned from inside `tree`, the only one its prompt names; the session goes back to `main`, fixes the work and
    resumes the agent. Run from main and from the tree, and again after an edit that follows the second hold."""
    c.repo = tree
    cloned(c, "Review %s/work.py" % tree, report=B)
    c.repo = main
    with open(os.path.join(tree, "work.py"), "w") as fh:
        fh.write("x = 'fixed'\n")
    resumed(c, tree)
    out = c.partner(show=True) + "," + c.partner(cwd=tree, show=True)
    own_edit(c, tree)
    return out + "," + c.partner() + "," + c.partner(cwd=tree)


def c111(c):  # adversary round, 0.79.1: the session was inside the worktree when it spawned the agent
    return left(c, worktree(c, "wt", "x = 'wt'\n"), c.repo)


def c112(c):  # the same with a repository nested in the project
    with open(os.path.join(c.repo, ".gitignore"), "a") as fh:
        fh.write("app/\n")
    return left(c, make_repo(os.path.join(c.repo, "app"), "x = 'app'\n"), c.repo)


def c110(c):
    """Two at once on worktrees; both start again after both first stops. Each keeps its own."""
    A, B_ = (worktree(c, n, "x = '%s'\n" % n) for n in "AB")
    ask = ["Review %s/work.py" % d for d in (A, B_)]
    for a in ask:
        c.spawn(a)
    for again_ in range(2):
        for i in range(2):
            c.n = i
            c.begin()
        for i in (1, 0):
            c.n, c.prompt = i, ask[i]
            c.subagent(B if i else H, stop=True)
    return "A:%s B:%s own:%s" % tuple(c.partner(cwd=d, show=True) for d in (A, B_, c.repo))


def c93(c, first="B"):
    """Two at once, and the second's prompt names no tree: its hold is of this repository, not of the first's worktree."""
    wt = worktree(c, "wt", "x = 'wt'\n")
    ask = {"A": "Review %s/work.py" % wt, "B": "Review the work in this directory"}
    c.spawn(ask["A"])
    c.spawn(ask["B"])
    order = [first, "B" if first == "A" else "A"]
    for i in range(2):
        c.n = i
        c.begin()
    for who, report in (("A", B), ("B", H)):
        c.n, c.prompt = order.index(who), ask[who]
        c.subagent(report, stop=True)
    return "wt:%s own:%s" % (c.partner(cwd=wt, show=True), c.partner(show=True))


# gate() on the same history with and without its `foreign` lines; git and the transcript are stubbed.
INVARIANT = r"""
import json, os, random, sys
sys.path.insert(0, sys.argv[1])
import subagent_gate as g
D = os.path.join(sys.argv[2], "inv")
P = {k: os.path.join(D, *k.split("/")) for k in ("repo", "wt", "repo/app", "clone", "other")}
for p in P.values():
    os.makedirs(p, exist_ok=True)
P = list(P.values())
COMMON = dict(zip(P, "RRACO"))
now, own = {}, [None]
g.repo_root = lambda p: p if p in COMMON else None
g._common_dir = COMMON.get
g.content_hash = lambda r, store=None: now[r]
g.changed_paths = lambda *a: ["work.py"]
g.own_changes = lambda *a: own[0]
g.run_dir.ensure = lambda *a: D
g._store = lambda snap: None
rnd = random.Random(7)


def ask(lines, here):
    with open(os.path.join(D, g.ROUNDS), "w") as fh:
        fh.write("".join(json.dumps(l) + "\n" for l in lines))
    return g.gate("s", here)


opened, bad = 0, []
for _ in range(1500):
    lines = []
    for i in range(rnd.randint(1, 2)):
        a, v = "a%d" % rnd.randint(1, 2), rnd.choice(["hold", "hold", "hold", "break", "hold-moved"])
        trees = [rnd.choice(P)] if rnd.random() < .6 else rnd.sample(P[:2], rnd.randint(1, 2))
        also = [p for p in rnd.sample(P, rnd.randint(1, 3)) if COMMON[p] != COMMON[trees[0]]] if v != "break" else []
        lines.append({"ts": "t", "agent": a, "verdict": "break" if v == "break" else "hold", "pending": True})
        if also:
            lines.append({"agent": a, "foreign": {p: {"cut": True} for p in also}})
        if rnd.random() < .08:
            continue
        lines.append({"ts": "t", "agent": a, "verdict": v, "trees": {t: rnd.choice(["1", "1", "2", None]) for t in trees}})
        if also and rnd.random() < .9:
            lines.append({"agent": a, "foreign": {p: rnd.choice([{"held": "1"}, {"held": "2"}, {"held": "1", "moved": True}]) for p in also}})
    now.update({p: rnd.choice(["1", "1", "2"]) for p in P})
    own[0] = rnd.choice([{"x"}, set(), None])
    here = rnd.choice(P)
    without, got = ask([l for l in lines if "foreign" not in l], here), ask(lines, here)
    if without == got:
        continue
    if without[0] or len(without) > 2 or "with a path in" not in without[1] and "absolute path in" not in without[1]:
        bad.append((lines, here, without, got))
    opened += got[0]
print("same but for %s refusals" % ("some" if opened else "no") if not bad else "%d other answers changed" % len(bad))
"""


CASES = [
    ("01-no-subagent-round-blocks", c01, "block"),
    ("02-hold-same-tree-runs", c02, "run"),
    ("03-work-changed-after-hold-blocks", c03, "block"),
    ("04-checkpoint-only-change-runs", c04, "run"),
    ("05-commit-of-held-content-runs", c05, "run"),
    ("06-after-one-break-blocks", c06, "block"),
    ("07-two-breaks-in-a-row-run", c07, "run"),
    ("08-hold-resets-break-streak", c08, "block"),
    ("09-new-untracked-file-blocks", c09, "block"),
    ("10-no-session-id-runs", c10, "run"),
    ("11-off-switch-runs", c11, "run"),
    ("12-other-session-hold-blocks", c12, "block"),
    ("13-malformed-report-keeps-hold", c13, "run"),
    ("14-hold-on-another-repo-blocks", c14, "block"),
    ("15-deleted-file-blocks", c15, "block"),
    ("16-tracked-checkpoint-change-runs", c16, "run"),
    ("17-edit-during-round-blocks", c17, "block"),
    ("18-real-rail-no-change-runs", c18, "run"),
    ("19-unhashable-content-runs", c19, "run"),
    ("20-other-writer-change-runs", c20, "run+notice"),
    ("21-own-edit-after-hold-blocks", c21, "block"),
    ("22-own-bash-write-not-attributed-runs", c22, "run+notice"),
    ("23-own-git-rewrite-blocks", c23, "block"),
    ("24-own-edit-before-hold-runs", c24, "run+notice"),
    ("25-own-subagent-write-blocks", c25, "block"),
    ("26-ledger-plus-own-edit-blocks", c26, "block"),
    ("27-other-session-edit-runs", c27, "run+notice"),
    ("28-held-run-prints-no-notice", c28, "run"),
    ("29-unhashable-after-hold-runs", c29, "run-unhashable"),
    ("30-own-bash-read-of-ledger-runs", c30, "run+notice"),
    ("31-own-redirect-not-attributed-runs", c31, "run+notice"),
    ("32-same-file-name-elsewhere-not-own", c32, "own-only-b"),
    ("33-failed-edit-not-own-runs", c33, "run+notice"),
    ("34-heredoc-and-quoted-are-data-runs", c34, "run+notice"),
    ("35-other-writer-during-round-runs", c35, "run+notice"),
    ("36-own-edit-during-round-blocks", c36, "block"),
    ("37-other-plus-own-during-round-blocks", c37, "block"),
    ("38-old-start-record-stays-moved", c38, "block"),
    ("39-during-round-no-transcript-blocks", c39, "block"),
    ("40-own-edit-before-round-runs", c40, "run+notice"),
    ("41-hash-writes-no-objects", c41, "run,objects+0"),
    ("42-cut-record-after-hold-runs", c42, "run+cut"),
    ("43-cut-record-after-break-blocks", c43, "block"),
    ("44-full-round-after-cut-one-runs", c44, "run"),
    ("45-commit-in-nested-repo-blocks", c45, "block"),
    ("46-held-worktree-runs-there", c46, "run-in:x = 'wt'"),
    ("47-held-nested-repo-runs-there", c47, "run-in:x = 'app'"),
    ("48-cwd-nested-in-held-blocks", c48, "block+inside"),
    ("49-two-held-worktrees-block", c49, "block+two"),
    ("50-git-in-other-clone-during-round-runs", c50, "run+notice"),
    ("51-cd-other-repo-git-not-own-runs", c51, "run+notice"),
    ("52-var-other-repo-git-not-own-runs", c52, "run+notice"),
    ("53-var-this-repo-git-blocks", c53, "block"),
    ("54-unresolved-git-dir-not-own-runs", c54, "run+notice"),
    ("55-nested-repo-checkout-not-root-runs", c55, "run+notice"),
    ("56-refusal-names-newer-version", c56, "block+newer"),
    ("57-quoted-toplevel-cd-git-blocks", c57, "block"),
    ("58-quoted-dir-with-blank-blocks", c58, "block"),
    ("59-brace-group-cd-other-repo-runs", c59, "run+notice"),
    ("60-run-in-keeps-project-round-cap", c60, "run-in:x = 'wt',block+version"),
    ("61-named-clone-runs", c61, "run"),
    ("62-only-the-clone-named-runs", c62, "run"),
    ("63-only-the-clone-named-own-repo-runs", c63, "run"),
    ("64-clone-edited-after-hold-blocks", c64, "block"),
    ("65-clone-edited-during-round-blocks", c65, "block"),
    ("66-cited-repo-changes-own-review-runs", c66, "run"),
    ("67-own-repo-changes-clone-review-runs", c67, "run,block"),
    ("68-break-on-clone-blocks", c68, "block"),
    ("69-later-round-not-naming-it-blocks", c69, "block"),
    ("70-config-dir-repo-not-recorded-blocks", c70, "block,block"),
    ("71-cut-on-the-clone-keeps-own-hold", c71, "run,run+cut"),
    ("72-second-stop-with-a-break-blocks", c72, "block"),
    ("73-resumed-after-break-on-clone-runs", c73, "run"),
    ("74-edit-after-resumed-hold-blocks", c74, "block"),
    ("75-older-hold-on-clone-not-reused-blocks", c75, "block"),
    ("76-resumed-in-another-tree-runs-there", c76, "run"),
    ("77-resumed-after-worktree-removed", c77, "run,block"),
    ("78-clone-gone-at-resume-not-held", c78, "block,run"),
    ("79-empty-dir-at-resume-not-held", lambda c: c78(c, empty=True), "block,run"),
    ("80-held-nested-repo-project-named-runs-there", c80, "run-in:x = 'app'"),
    ("81-nested-work-edited-project-named-blocks", c81, "block"),
    ("82-project-edited-nested-held-runs-there", c82, "run-in:x = 'app'"),
    ("83-named-nested-repo-runs", c83, "run"),
    ("84-clones-change-only-that-refusal", c84, "same but for some refusals"),
    ("85-two-at-once-hold-not-crossed", c85, "A:run B:block own:run"),
    ("86-two-at-once-other-start-order", lambda c: c85(c, first="B"), "A:run B:block own:run"),
    ("87-spawned-at-the-same-moment", c87, "A1:block A2:block B1:run own:run"),
    ("88-same-moment-longer-name", lambda c: c87(c, ("a-clone-with-a-longer-name",)),
     "a-clone-with-a-longer-name:block B1:run own:run"),
    ("89-two-at-once-on-worktrees", c89, "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("90-two-at-once-on-worktrees-other-order", lambda c: c89(c, first="B"), "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("91-resumed-while-another-waits", c91, "run,run"),
    ("92-denied-spawn-not-taken-for-the-next", c92, "A:run-in:x = 'B' B:run"),
    ("93-two-at-once-one-names-no-tree", c93, "wt:run-in:x = 1 own:run"),
    ("94-two-at-once-prompt-not-readable", lambda c: c89(c, asked=lambda p: "<teammate>" + p),
     "A:block B:block own:block"),
    ("95-record-of-a-denied-spawn-expires", lambda c: c92(c, age=7200, wrap="<teammate>"), "A:run-in:x = 'B' B:run"),
    ("96-same-prompt-sent-twice", c96, "run,run"),
    ("97-two-at-once-recorded-before-the-rail", c97, "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("100-start-cut-at-the-other-ones-tree", lambda c: c89(c, cut="B"), "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("101-start-cut-at-its-own-tree", lambda c: c89(c, cut="A"), "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("102-start-cut-recorded-before-the-rail", lambda c: c97(c, cut="B"), "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("103-start-cut-at-its-own-before-the-rail", lambda c: c97(c, cut="A"), "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("104-break-finishes-after-the-hold", lambda c: c89(c, ends=("A", "B")), "A:block B:block own:block"),
    ("105-relative-path-keeps-its-libraries", c105, "run-in:x = 'wt'"),
    ("106-started-again-keeps-the-worktree", c106, "run"),
    ("107-fixed-and-resumed-runs-in-the-worktree", c107, "run-in:x = 'fixed'"),
    ("108-worktree-edited-after-second-hold-blocks", c108, "block"),
    ("109-session-moved-since-runs-there", c109, "run,run-in:x = 'wt'"),
    ("110-two-at-once-both-started-again", c110, "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
    ("111-spawned-inside-the-worktree-and-left", c111, "run-in:x = 'fixed',run,block,block"),
    ("112-spawned-inside-a-nested-repo-and-left", c112, "run-in:x = 'fixed',run,block,block"),
    ("99-clones-recorded-before-the-rail", lambda c: c97(c, c85), "A:run B:block own:run"),
    ("98-the-same-other-order", lambda c: c97(c, first="B"), "A:run B:run-in:x = 'A' own:run-in:x = 'A'"),
]

MUTATIONS = [
    ("gate always runs", GATE_REL, '        return False, ("no goal-adversary subagent round',
     '        return True, ("no goal-adversary subagent round'),
    ("streak of one switches", GATE_REL, "    if streak >= 2:", "    if streak >= 1:"),
    ("checkpoint counts as a change", GATE_REL, '"--ignore-unmatch", "--", ".goalspec"',
     '"--ignore-unmatch", "--", ".goalspec-none"'),
    ("hash is HEAD's tree", GATE_REL, '        return _git(root, "write-tree", "--missing-ok", env=env)',
     '        return _git(root, "rev-parse", "HEAD^{tree}")'),
    ("hash stores objects in the repo", GATE_REL, "GIT_OBJECT_DIRECTORY=store, ", ""),
    ("verdict not written before hashing", GATE_REL, '"verdict": verdict, "pending": True}) + "\\n")',
     '"verdict": verdict, "pending": True}) + "\\n") if False else None'),
    ("cut hold blocks", GATE_REL, "    if last.get(\"pending\"):\n        return True, cut", "    if False:\n        return True, cut"),
    ("full line does not supersede pending", GATE_REL, "                else:\n                    # The full",
     "                elif False:\n                    # The full"),
    ("nested repository not added", GATE_REL, '        nested = any(p.endswith(b"/")', '        nested = False and any(p.endswith(b"/")'),
    ("off switch ignored", GATE_REL, 'os.environ.get("GOAL_ADVERSARY_AFTER_SUBAGENT", "1") == "0"', "False"),
    ("malformed recorded as break", GATE_REL, '    if verdict not in ("hold", "break"):\n        return',
     '    if verdict not in ("hold", "break"):\n        verdict = "break"'),
    ("repo membership not checked", GATE_REL, "    if here not in trees:", "    if False:"),
    ("hook ignores the gate", EXT_REL, "      exit 3\n", "      :\n"),
    ("start hash ignored", GATE_REL, '        verdict = "hold-moved"', '        pass'),
    ("start never recorded", WATCH_REL, '"$PY" "$GATE_PY" start "$SNAP_DIR"', '"$PY" "$GATE_PY" nostart "$SNAP_DIR"'),
    ("unhashable blocks for good", GATE_REL, '        return True, "the content of the held tree could not be hashed',
     '        return False, "the content of the held tree could not be hashed'),
    ("own writes ignored", GATE_REL, "                if real == fp:\n                    own.add(abs_p)",
     "                if real == fp:\n                    pass"),
    ("git rewrite not counted", GATE_REL, '                    elif name == "Bash":\n', '                    elif False:\n'),
    ("hold time ignored", GATE_REL, "                    if t is None or t < int(start):", "                    if t is None:"),
    ("subagent transcripts skipped", GATE_REL, '"subagents", "*.jsonl"))\n    return found',
     '"nosubagents", "*.jsonl"))\n    return found'),
    ("other writer never attributed", GATE_REL, "        if own is not None and not own and all(", "        if False and all("),
    ("other-writer notice dropped", EXT_REL, '      echo "external-adversary: ${GATE_OUT#RUN', '      : "external-adversary: ${GATE_OUT#RUN'),
    ("current content unhashable crashes", GATE_REL, '        return True, "the current content could not be hashed (git add failed)"',
     '        pass'),
    ("failed edits counted", GATE_REL, "            if tid in failed:\n                continue", "            pass"),
    ("heredoc not stripped", GATE_REL, "    return _QUOTED.sub(keep, _HEREDOC.sub(\" \", cmd))", "    return _QUOTED.sub(keep, cmd)"),
    ("quoted not stripped", GATE_REL, "    return _QUOTED.sub(keep, _HEREDOC.sub(\" \", cmd))", "    return _HEREDOC.sub(\" \", cmd)"),
    ("record never called", HBV_REL, "        finish = subagent_gate.record(", "        finish = (lambda *a: None)("),
    ("during-round never attributed", GATE_REL, "    if own is None or own:\n        return []", "    if True:\n        return []"),
    ("during-round own writes ignored", GATE_REL, "    if own is None or own:\n        return []",
     "    if own is None:\n        return []"),
    ("round start time ignored", GATE_REL, "by_other = moved_by_other(session_id, began_ts,",
     'by_other = moved_by_other(session_id, "1970-01-01T00:00:00Z",'),
    ("old start record attributed", GATE_REL, 'began_ts = began.get("ts") if isinstance(began.get("trees"), dict) else None',
     'began_ts = began.get("ts") if isinstance(began.get("trees"), dict) else "1970-01-01T00:00:00Z"'),
    ("during-round notice dropped", GATE_REL, '    if last.get("moved_by_other"):', "    if False:"),
    ("held tree never moved to", GATE_REL, "    return found[0] if len(found) == 1 else None", "    return None"),
    ("ambiguous held trees pick one", GATE_REL, "    return found[0] if len(found) == 1 else None",
     "    return found[0] if found else None"),
    ("nested-inside message dropped", GATE_REL, "    if inside:\n        return (", "    if False:\n        return ("),
    ("hook ignores the held tree", EXT_REL, '      if ! cd "$GATE_ROOT" 2>/dev/null; then', "      if ! cd . 2>/dev/null; then"),
    ("git target ignored", GATE_REL, "own.update(a for a, real in want_real.items() if (real + os.sep).startswith(top))",
     "own.update(want_real)"),
    ("unresolved git dir counted", GATE_REL, "                            if not top:\n                                continue",
     "                            if not top:\n                                own.update(want_real)\n                                continue"),
    ("cd ignored", GATE_REL, '        if words[i] in ("cd", "pushd"):', '        if False:'),
    ("assignment ignored", GATE_REL, "            names[n] = v if n not in names", "            names[n] = None if n not in names"),
    ("entry cwd ignored", GATE_REL, 'str(inp.get("command") or ""), e.get("cwd"))', 'str(inp.get("command") or ""), None)'),
    ("toplevel substitution unread", GATE_REL, "    if _TOPLEVEL.fullmatch(word.strip()):", "    if False:"),
    ("quoted directory text dropped", GATE_REL, "        word = _PLACEHOLDER.sub(lambda m: quoted[int(m.group(1))], word)",
     "        word = _PLACEHOLDER.sub(\"\", word)"),
    ("brace group hides cd", GATE_REL, '        while i < len(words) and words[i] in ("{", "}", "!",',
     '        while i < len(words) and words[i] in ("}", "!",'),
    ("cap read where RUN-IN moved", EXT_REL, 'cap "$RUN_FROM" "$REVIEW_REPO"', 'cap "$(pwd)" "$REVIEW_REPO"'),
    ("own folder read again after the move", EXT_REL, '*) HOOK_DIR="$(pwd)/$(dirname "$0")" ;;', '*) HOOK_DIR=$(dirname "$0") ;;'),
    ("cap refusal names no version", EXT_REL, '      [ -f "$GATE_PY" ] && CAP_WHY="$CAP_WHY [$(', '      false && CAP_WHY="$CAP_WHY [$('),
    ("clone not recorded", WATCH_REL, "        ALSO_N=$((ALSO_N + 1))\n", "        ALSO=\"\"\n"),
    ("clone counts as an own tree", WATCH_REL, '= "$MINE" ]; then', '= "$MINE" ] && false; then'),
    ("clone lost at stop", WATCH_REL, "\nALSO=$(printf '%s\\n' \"$BEFORE\" | grep '^also ' || true)", '\nALSO=""'),
    ("config dir recorded", WATCH_REL, '        case "$CFG/" in "$_real"/*) continue ;; esac\n', ""),
    ("repo inside config dir recorded", WATCH_REL, '        [ -n "$CFG" ] && case "$_real/" in "$CFG"/*) continue ;; esac\n', ""),
    ("resumed agent forgets the clone", WATCH_REL, '        "also own "*|"also done"|"") continue ;;', '        *) continue ;;'),
    ("resumed agent forgets the worktree", WATCH_REL, '"cwd $REPO_ROOT" "$ROOTS" >', '"cwd $REPO_ROOT" >'),
    ("resumed agent keeps a removed tree", WATCH_REL, '      *) [ "$(git -C "$_t" rev-parse --show-toplevel 2>/dev/null)" = "$_t" ] || continue', '      *)'),
    ("session that moved not measured", WATCH_REL, '         [ "$_t" = "$_was" ] && [ -d', '         false && [ -d'),
    ("worktree the session was in dropped", WATCH_REL, ' && [ -d "$_t/.git" ]', ""),
    ("nested repository it was in dropped", WATCH_REL, ' && [ "$(_gs_common "$_t")" = "$(_gs_common "$REPO_ROOT")" ]', ""),
    ("hold counted for another prompt's clone", GATE_REL,
     "    named = _groups(_snapshot(snap, agent_id)).get(prompt_mark(transcript), ([], []))[1]\n",
     "    named = [r for g in _groups(_snapshot(snap, agent_id)).values() for r in g[1]]\n"),
    ("hold counted for another prompt's worktree", GATE_REL, "    if len(groups) > 1:\n", "    if False:\n"),
    ("unreadable prompt takes every tree", GATE_REL, "for own, _ in groups.values()}) > 1:", "for own, _ in groups.values()}) > 99:"),
    ("whose trees they are not said", WATCH_REL, "  [ -z \"$ALSO\" ] || printf '%s\\n' \"$ALSO\"\n  while", "  while"),
    ("a cut start is reported", WATCH_REL, '[ -z "$CUT" ] || exit 0\n', ""),
    ("resumed agent takes the record waiting", WATCH_REL, '  if [ -f "$SNAP" ]; then\n    # The same agent', '  if false; then\n    # The same agent'),
    ("records of one prompt share a file", WATCH_REL, '"$TARGETS.$MARK.$$"', '"$TARGETS.$MARK"'),
    ("own record left behind", GATE_REL, "            os.remove(left)\n            break\n", "            break\n"),
    ("a record never expires", WATCH_REL, "-mmin +60", "-mmin +60000"),
    ("a spawn that names no tree leaves no record", WATCH_REL, '  printf \'%s\\n\' "also for $MARK" "$ROOTS" "$ALSO" | grep . >',
     '  [ -n "$ROOTS$ALSO" ] && printf \'%s\\n\' "also for $MARK" "$ROOTS" "$ALSO" | grep . >'),
    ("spawn records share a temp file", WATCH_REL, '> "$SNAP_DIR/target-tmp.$$" 2>/dev/null \\\n    && mv -f "$SNAP_DIR/target-tmp.$$"',
     '> "$SNAP_DIR/target-tmp" 2>/dev/null \\\n    && mv -f "$SNAP_DIR/target-tmp"'),
    ("missing clone held", GATE_REL, "    return [r for r in named if tops[r] and", "    return named\n    return [r for r in named if tops[r] and"),
    ("clone judged before the held tree", GATE_REL, "        held = held_elsewhere(here, trees)\n",
     "        held = None if here in foreign.get(last.get(\"agent\"), {}) else held_elsewhere(here, trees)\n"),
    ("reminder written after the clones", HBV_REL, "        finish = subagent_gate.record(sid, data.get(\"agent_id\"), rec[\"verdict\"], data.get(\"cwd\") or \"\", tp)\n",
     "        finish = subagent_gate.record(sid, data.get(\"agent_id\"), rec[\"verdict\"], data.get(\"cwd\") or \"\", tp)\n        finish and finish()\n"),
    ("cut clone record not told", GATE_REL, '        if f.get("cut"):', "        if False:"),
    ("older hold on a clone reused", GATE_REL, '                    foreign.pop(r.get("agent"), None)', "                    pass"),
    ("clone moved during round ignored", GATE_REL, '        if f.get("moved"):', "        if False:"),
    ("clone judged on the own trees", GATE_REL, '                      {here: f.get("held")}, snap)', '                      last.get("trees") or {}, snap)'),
    ("clone hashed before the own record", GATE_REL, "    trees = {r: content_hash(r, store) for r in roots}\n",
     "    [content_hash(r, store) for r in also]\n    trees = {r: content_hash(r, store) for r in roots}\n"),
    ("version note dropped", GATE_REL, '            why += " [%s]" % version_note()', "            pass"),
]


# case -> the mutations it catches. The selftest tries that case first: in list order a mutation that only a late
# case catches costs a hundred cases, and the run passed the 30-minute cap of temp-leak-check.py on macOS CI again
# (0.79.1, 78 mutations by 112 cases). Only an order: a mutation its case misses, or one not listed, runs them all.
TRY_FIRST = {
    "01": ["gate always runs", "hook ignores the gate"],
    "02": ["record never called"],
    "03": ["hash is HEAD's tree"],
    "06": ["streak of one switches", "full line does not supersede pending"],
    "11": ["off switch ignored"],
    "13": ["malformed recorded as break"],
    "14": ["repo membership not checked"],
    "16": ["checkpoint counts as a change"],
    "17": ["start hash ignored", "start never recorded"],
    "19": ["unhashable blocks for good"],
    "20": ["other writer never attributed", "other-writer notice dropped"],
    "21": ["own writes ignored"],
    "23": ["git rewrite not counted", "entry cwd ignored"],
    "24": ["hold time ignored"],
    "25": ["subagent transcripts skipped"],
    "29": ["current content unhashable crashes"],
    "33": ["failed edits counted"],
    "34": ["heredoc not stripped", "quoted not stripped"],
    "35": ["during-round never attributed", "during-round notice dropped"],
    "36": ["during-round own writes ignored"],
    "38": ["round start time ignored", "old start record attributed"],
    "41": ["hash stores objects in the repo"],
    "42": ["verdict not written before hashing", "cut hold blocks"],
    "45": ["nested repository not added"],
    "46": ["held tree never moved to", "hook ignores the held tree"],
    "48": ["nested-inside message dropped"],
    "49": ["ambiguous held trees pick one"],
    "50": ["git target ignored"],
    "51": ["cd ignored"],
    "53": ["assignment ignored", "quoted directory text dropped"],
    "54": ["unresolved git dir counted"],
    "56": ["version note dropped"],
    "57": ["toplevel substitution unread"],
    "59": ["brace group hides cd"],
    "60": ["cap read where RUN-IN moved", "cap refusal names no version"],
    "61": ["clone not recorded", "clone lost at stop", "whose trees they are not said"],
    "63": ["clone counts as an own tree"],
    "64": ["clone judged on the own trees"],
    "65": ["clone moved during round ignored"],
    "70": ["config dir recorded", "repo inside config dir recorded"],
    "71": ["reminder written after the clones", "cut clone record not told", "clone hashed before the own record"],
    "73": ["resumed agent forgets the clone", "resumed agent takes the record waiting"],
    "75": ["older hold on a clone reused"],
    "77": ["resumed agent keeps a removed tree"],
    "78": ["missing clone held"],
    "80": ["clone judged before the held tree"],
    "87": ["spawn records share a temp file"],
    "93": ["a spawn that names no tree leaves no record"],
    "94": ["hold counted for another prompt's worktree", "unreadable prompt takes every tree"],
    "95": ["a record never expires"],
    "96": ["records of one prompt share a file", "own record left behind"],
    "99": ["hold counted for another prompt's clone"],
    "100": ["a cut start is reported"],
    "105": ["own folder read again after the move"],
    "106": ["resumed agent forgets the worktree"],
    "109": ["session that moved not measured"],
    "111": ["worktree the session was in dropped"],
    "112": ["nested repository it was in dropped"],
}


def suite(plugin, first_miss=False, first=None):
    """-> (name, want, got) per case. first_miss=True (the selftest): stop at the first case whose
    outcome differs, since one is enough to catch a mutation. With 47 mutations by 60 full runs
    the selftest passed the 30-minute cap of temp-leak-check.py on macOS CI (0.68.4).
    first: the number of the case to run before the others."""
    rows = []
    # Windows has no mode bits: a chmod 000 file is still readable there. Shown, never dropped.
    nt_skip = {"19": "mode bits", "29": "mode bits", "42": "a bash git on PATH",
               "43": "a bash git on PATH", "44": "a bash git on PATH",
               "71": "a bash git on PATH", "87": "a bash grep on PATH", "88": "a bash grep on PATH",
               "100": "a bash git on PATH", "101": "a bash git on PATH", "102": "a bash git on PATH",
               "103": "a bash git on PATH"} if os.name == "nt" else {}
    for name, fn, want in sorted(CASES, key=lambda c: c[0].split("-")[0] != first):
        num = name.split("-")[0]
        if num in nt_skip:
            rows.append((name, "skipped (windows): " + nt_skip[num], "skipped (windows): " + nt_skip[num]))
            continue
        tmp = tempfile.mkdtemp(prefix="gate-")
        try:
            got = fn(Case(plugin, tmp))
        except Exception as e:
            got = "error:" + e.__class__.__name__
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        rows.append((name, want, got))
        if first_miss and want != got:
            break
    return rows


def main():
    if "--selftest" in sys.argv:
        failed = []
        first = {desc: num for num, descs in TRY_FIRST.items() for desc in descs}

        def one(mutation):
            # -> (description, the first case that caught it, or None; or "TARGET NOT FOUND")
            desc, rel, old, new = mutation
            d = tempfile.mkdtemp(prefix="gate-mut-")
            try:
                mp = os.path.join(d, "goalspec")
                shutil.copytree(PLUGIN, mp)
                f = os.path.join(mp, rel)
                s = open(f, encoding="utf-8").read()
                if old not in s:
                    return desc, "TARGET NOT FOUND"
                open(f, "w", encoding="utf-8").write(s.replace(old, new, 1))
                caught = [n for n, want, got in suite(mp, first_miss=True, first=first.get(desc)) if want != got]
                return desc, caught[0] if caught else None
            finally:
                shutil.rmtree(d, ignore_errors=True)
        # Each mutation has its own plugin copy and each case its own temp dir, so they run side by
        # side: one after another they passed the 30-minute cap of temp-leak-check.py on macOS CI.
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
            results = list(pool.map(one, MUTATIONS))
        for desc, caught in results:
            if caught == "TARGET NOT FOUND":
                failed.append("%s: mutation target not found (suite drifted from the code)" % desc)
                print("%-34s TARGET NOT FOUND" % desc)
                continue
            print("%-34s %s" % (desc, ("caught by " + caught) if caught else "NOT CAUGHT"))
            if not caught:
                failed.append(desc)
        if failed:
            print("\nSELFTEST FAILURES: %d\n  %s" % (len(failed), "\n  ".join(failed)))
            return 1
        print("\nOK — %d mutations, each caught by at least one case" % len(MUTATIONS))
        return 0
    rows = suite(PLUGIN)
    bad = [r for r in rows if r[1] != r[2]]
    for n, w, g in rows:
        print("%-40s %-12s %s" % (n, g, "" if w == g else "<-- FAILS (want %s)" % w))
    print("\n%d case(s) failed" % len(bad) if bad else "\nOK — %d cases" % len(rows))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
