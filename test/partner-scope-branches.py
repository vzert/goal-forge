#!/usr/bin/env python3
"""Branch suite for what the external partner can read (0.74.0; guarded, the default, 0.75.0): hooks/lib/partner_scope.py and its
calls in external-adversary.sh.

    python3 test/partner-scope-branches.py              # the cases
    python3 test/partner-scope-branches.py --selftest   # break the component, require a case to notice

Cases 01-62 pin the strict scopes, so a Case starts with a global config that asks for `repo`; cases
70 and up reset it and pin `guarded`, the default: it closes credentials only and never stops a round.

Each case runs the hook in a throwaway repository with a fake `codex` that logs what it was given.
The fake's `sandbox` subcommand answers the hook's live check as told: "holds", "ignored" (an older
codex: runs the command with no limit) or "broken". So these cases show what the hook ASKS for and
when it refuses. That the profile really closes the reads is the last case, `40-real-codex`: it runs
the real `codex sandbox` (no model, no credential, no network) and is skipped, saying so, where codex
is not installed; CI installs it on macOS. Hermetic otherwise: own TMPDIR, HOME and state per case.

New in 0.74.0, no predecessor: `--selftest` applies one mutation at a time to a copy of the plugin.
"""
import json, os, re, shutil, signal, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
import tmp_cleanup  # this run's own TMPDIR, removed at exit (p-1a5a4e9828)
import suite_env  # the codex sandbox hides root's uid (p-ea81b469fa)
from suite_bash import BASH  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(REPO, "plugins", "goalspec")
SID, OTHER = "aaaaaaaa-1111-4111-8111-111111111111", "bbbbbbbb-2222-4222-8222-222222222222"
LOG_ID = "cccccccc-3333-4333-8333-333333333333"
REAL_CODEX = shutil.which("codex")
# Assembled, so this file does not itself trip a scanner. Neither is a credential.
KEY = "ghp" + "_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
HEX = "9f8e7d6c5b4a39281706f5e4d3c2b1a0"
PUBLIC_IP = "93.184." + "216.34"

STUB = r'''#!/bin/bash
here=$(cd "$(dirname "$0")" && pwd); log=$here/log; mkdir -p "$log"
if [ "$1" = sandbox ]; then
  case "$(cat "$here/mode")" in
    holds) echo LIMIT-CHECKED ;;
    ignored) while [ "$1" != -- ]; do shift; done; shift; exec "$@" ;;
    broken) echo "bwrap: setting up uid map: Permission denied"; exit 1 ;;
  esac
  exit 0
fi
cat > "$log/stdin"; printf '%s\n' "$@" > "$log/args"; env | cut -d= -f1 > "$log/env"
find . -path ./.git -prune -o \( -type f -o -type l \) -print | sort > "$log/files"
[ -L link ] && echo "link stays a link" > "$log/link"
[ -f "$here/slow" ] && { touch "$log/started"; sleep 20; }
echo "OpenAI Codex v0"; echo "--------"; echo "session id: SESSION"; echo "--------"
echo "[ADVERSARY-MODEL: GPT / gpt-9]"; echo "- pursued x: refuted"
echo "[ADVERSARY-VERDICT: hold ungrounded=0 unfalsified=0 incomplete=0 autonomy-violations=0 unsafe=0]"
'''.replace("SESSION", LOG_ID)


class Case:
    def __init__(self, plugin, tmp):
        self.plugin, self.tmp = plugin, tmp
        self.repo, self.home, self.bin = (os.path.join(tmp, d) for d in ("repo", "home", "bin"))
        for d in (self.repo, os.path.join(self.home, ".claude", "projects", "p"), self.bin, os.path.join(tmp, "t")):
            os.makedirs(d)
        for s in (SID, OTHER):
            self.put(os.path.join(self.home, ".claude", "projects", "p", s + ".jsonl"), "")
        for name in ("codex", "gemini-stdin"):
            self.put(os.path.join(self.bin, name), STUB)
            os.chmod(os.path.join(self.bin, name), 0o755)
        self.mode("holds")
        self.git("init", "-q", "-b", "main")
        self.put("a.py", "x = 1\n")
        self.put("b.py", "y = 1\n")
        self.put(".gitignore", ".env\n.goalspec/\n")
        self.put(".env", "N=1\n")
        self.commit()
        self.config("global", scope="repo")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GOAL_", "CODEX_", "CLAUDE_"))}
        self.env.update(TMPDIR=os.path.join(tmp, "t"), HOME=self.home, XDG_STATE_HOME=os.path.join(tmp, "state"),
                        CLAUDE_PLUGIN_ROOT=plugin, CLAUDE_CODE_SESSION_ID=SID, GOAL_ADVERSARY_AFTER_SUBAGENT="0",
                        GOAL_ADVERSARY_CMD="codex exec", GOAL_ADVERSARY_SCHEMA="0", SUITE_API_TOKEN="x",
                        PATH=self.bin + os.pathsep + os.environ["PATH"])

    def put(self, path, text):
        path = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def git(self, *a):
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com"] + list(a),
                       check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def mode(self, m):
        self.put(os.path.join(self.bin, "mode"), m)

    def config(self, where="project", **adv):
        root = self.repo if where == "project" else self.home
        self.put(os.path.join(root, ".claude", "goal.config.json"), json.dumps({"adversary": adv}))

    def log(self, name):
        try:
            with open(os.path.join(self.bin, "log", name)) as fh:
                return fh.read()
        except OSError:
            return ""

    def run(self, payload="work: a.py\n"):
        r = subprocess.run([BASH, os.path.join(self.plugin, "hooks", "external-adversary.sh")], input=payload,
                           capture_output=True, text=True, env=self.env, cwd=self.repo)
        self.out, self.err, self.rc = r.stdout, r.stderr, r.returncode
        ran = bool(self.log("args"))
        notrun = r.returncode == 3 and "NOT RUN (goalspec external adversary):" in r.stderr
        if notrun and "ADVERSARY-VERDICT" in r.stdout:
            return "notrun-with-verdict"
        return "ran" if ran and not notrun else "notrun" if notrun and not ran else "mixed rc=%d" % r.returncode

    def has(self, res, *checks):
        return res + "".join("+" + n if ok else "-" + n for n, ok in checks)


def c01(c):
    r, a = c.run(), None
    a = c.log("args")
    table = next((x for x in a.split("\n") if ".filesystem=" in x), "")
    return c.has(r, ("profile", 'default_permissions="goalspec"' in a), ("nonet", "network={enabled=false}" in a),
                 ("nouserconfig", "--ignore-user-config" in a), ("norules", "--ignore-rules" in a), ("noconnectors", "features.apps=false" in a),
                 ("nosflag", "\n-s\n" not in a), ("copy", "goalspec-review-" in table),
                 ("nohome", '"%s"=' % c.home not in table and '"%s"=' % c.repo not in table),
                 ("told", "WHAT YOU CAN READ" in c.log("stdin")))


def c02(c):
    r, e = c.run(), c.log("env").split()
    return c.has(r, ("secretgone", "SUITE_API_TOKEN" not in e), ("path", "PATH" in e), ("tmpdir", "TMPDIR" in e))


def c03(c):
    for n in ("checkpoint-%s.md" % SID, "checkpoint-%s.md" % OTHER):
        c.put(".goalspec/" + n, "s\n")
    r, f = c.run(), c.log("files")
    return c.has(r, ("own", SID in f), ("noother", OTHER not in f), ("noenv", "./.env" not in f), ("work", "./a.py" in f))


def sandbox(mode, word):
    def f(c):
        c.mode(mode)
        r = c.run()
        return c.has(r, ("why", word in c.err))
    return f


def c06(c):
    c.put("k.txt", "one\nkey " + KEY + "\n")
    c.commit()
    r = c.run()
    return c.has(r, ("named", "credential at k.txt:2" in c.err), ("masked", KEY not in c.err + c.out))


def c07(c):
    c.put("k.txt", KEY)
    c.commit()
    c.run()
    mark = re.search(r"sha256:[0-9a-f]{12}", c.err)
    c.config(scan_allow=[mark.group(0) if mark else "none"])
    return c.run()


def allow_path(c):
    """An exception covers one exact value: a path pattern would also cover the next real credential."""
    c.put("fixtures/k.txt", KEY)
    c.commit()
    c.config(scan_allow=["fixtures/*", "fixtures/k.txt"])
    return c.run()


def change_named(name, *config):
    def f(c):
        for kv in config:
            c.git("config", *kv.split("="))
        c.git("update-ref", "refs/remotes/origin/main", "HEAD")
        c.put(name, "x = 1\n++ y\nh = '%s'\n" % PUBLIC_IP)
        c.commit()
        r = c.run()
        return c.has(r, ("line", "public IP at %s:3" % name in c.err))
    return f


def nodiff_attr(c):
    c.put(".gitattributes", "*.csv -diff\n")
    c.put("c.csv", "a\n")
    c.commit()
    c.put("c.csv", "a\n" + PUBLIC_IP + "\n")
    return c.run()


def remote_token(c):
    c.git("config", "remote.origin.url", "https://glpat-" + HEX + "@git.example.com/x")
    return c.run()


def bad_config(text):
    def f(c):
        c.put(".claude/goal.config.json", text)
        return c.run()
    return f


def broken_global(c):
    c.config(scope="files")
    c.put(os.path.join(c.home, ".claude", "goal.config.json"), "{bad")
    r = c.run(L + "a.py\n")
    return c.has(r, ("named", "cannot be read" in c.err), ("blamesdata", "private data" in c.err))


def scan_crashes(c):
    """git fails under the scan: refused, and not called a hit."""
    c.put(os.path.join(c.bin, "git"), '#!/bin/bash\ncase " $* " in *" ls-files -z "*) exit 9 ;; esac\nexec "%s" "$@"\n' % shutil.which("git"))
    os.chmod(os.path.join(c.bin, "git"), 0o755)
    r = c.run()
    return c.has(r, ("said", "could not finish" in c.err), ("blamesdata", "looks like private data" in c.err))


def credential_forms(c):
    """Each form alone is seen; placeholders and code that names a variable are not."""
    sys.path.insert(0, os.path.join(c.plugin, "hooks", "lib"))
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import partner_scope as s; "
            "print(json.dumps([len(s.find(x.encode(), False)) for x in json.loads(sys.argv[2])]))")
    v = "AbCdEfGhIj" + "KlMnOpQrStUvWxYz0123456789"
    seen = ["AWS_SECRET_ACCESS_KEY=" + v, "Authorization: Bearer " + v, "ENCRYPTION_KEY: '%s'" % v, '"api_key": "%s"' % v,
            "postgres://app:s3cr" + "etPass9@db/x", "redis://:s3cr" + "etPass9@cache:6379/0"]
    unseen = ["postgres://user:password@host/db", "https://u:${DB_PASS1}@h", "bearer token_from_the_environment", "access_key = config.get('x')"]
    r = subprocess.run([sys.executable, "-B", "-c", code, os.path.join(c.plugin, "hooks", "lib"), json.dumps(seen + unseen)],
                       capture_output=True, text=True)
    return r.stdout.strip() or r.stderr[-200:]


def linked_worktree(c):
    c.put(".gitignore", ".env\n.goalspec/\n.claude/\n")
    c.commit()
    c.config(scope="files")
    main, c.repo = c.repo, os.path.join(c.tmp, "linked")
    subprocess.run(["git", "-C", main, "worktree", "add", "-q", "--detach", c.repo], check=True, capture_output=True)
    r = c.run()
    return c.has(r, ("files", "lists none" in c.err))


def nested(c):
    d = os.path.join(c.repo, "inner")
    os.makedirs(d)
    for a in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "i"]):
        subprocess.run(["git", "-C", d] + a, check=True, capture_output=True)
    c.put("inner/f.txt", "x")
    r = c.run()
    return c.has(r, ("said", "inner/ is another repository" in c.err), ("absent", "inner" not in c.log("files")))


def assigned(c):
    c.put("snap.txt", "CLOUD_API_TOKEN=%s\n" % HEX)
    c.commit()
    return c.run()


def not_a_key(c):
    c.put("code.py", "token = os.environ.get('SOME_LONG_VARIABLE_NAME')\napi_key: your_api_key_goes_right_here\n")
    c.commit()
    return c.run()


def ip_old(c):
    c.put("hosts.txt", PUBLIC_IP + "\n")
    c.commit()
    c.git("update-ref", "refs/remotes/origin/main", "HEAD")
    c.put("a.py", "x = 2\n")
    return c.run()


def ip_change(c):
    c.put("a.py", "x = 1\nh = '%s'\n" % PUBLIC_IP)
    r = c.run()
    return c.has(r, ("line", "public IP at a.py:2" in c.err))


def files(payload, setup=None, expect=None):
    def f(c):
        c.config(scope="files")
        if setup:
            setup(c)
        r = c.run(payload)
        got = [x for x in c.log("files").split() if x]
        return r + ("" if expect is None else "+only" if got == expect else "+got:" + ",".join(got))
    return f


def explicit(**cfg):
    def f(c):
        c.config("global")
        c.env["GOAL_ADVERSARY_CMD"] = "codex exec -s read-only"
        if cfg:
            c.config(**cfg)
        r = c.run()
        return c.has(r, ("said", "NOT limited" in c.err or "cannot limit" in c.err))
    return f


def other_cli(**cfg):
    def f(c):
        c.config("global")
        c.env["GOAL_ADVERSARY_CMD"] = "gemini-stdin"
        if cfg:
            c.config(**cfg)
        return c.run()
    return f


def opened(c):
    c.config(scope="open")
    r = c.run()
    return c.has(r, ("sflag", "-s\nworkspace-write" in c.log("args")), ("said", 'scope is "open"' in c.err))


def invalid(c):
    c.config(scope="file")
    return c.run()


def layers(glob_scope, project_scope):
    def f(c):
        c.config("global", scope=glob_scope)
        if project_scope:
            c.config(scope=project_scope)
        c.run()
        return "files" if "lists none" in c.err else "repo" if c.log("args") and "-s" not in c.log("args").split() else "open"
    return f


def reviewed_repo_is_stricter(c):
    """Run from a repository with no scope over a held tree (RUN-IN) that declares `files`."""
    sys.path.insert(0, os.path.join(c.plugin, "hooks", "lib"))
    c.config(scope="files")
    other = os.path.join(c.tmp, "other")
    os.makedirs(other)
    r = subprocess.run([sys.executable, os.path.join(c.plugin, "hooks", "lib", "partner_scope.py"), "decide", other,
                        c.repo, "codex exec"], capture_output=True, text=True, env=c.env)
    return r.stdout.split("\t")[0]


def unborn(c):
    shutil.rmtree(os.path.join(c.repo, ".git"))
    c.git("init", "-q")
    return c.run()


def no_copy(c):
    """The copy cannot be made in a repository that is otherwise fine: never the live tree instead."""
    c.put(".git/worktrees", "in the way")
    return c.run()


def recorded(c):
    d = os.path.join(c.home, ".codex", "sessions", "2026", "01", "01")
    c.put(os.path.join(d, "rollout-x-%s.jsonl" % LOG_ID),
          json.dumps({"payload": {"type": "custom_tool_call", "input": "cat a.py"}}) + "\n")
    r = c.run()
    d = os.path.join(c.tmp, "state", "goalspec", "external-log")
    rec = {}
    for n in os.listdir(d) if os.path.isdir(d) else []:
        with open(os.path.join(d, n)) as fh:
            rec = json.load(fh)
        private = os.stat(os.path.join(d, n)).st_mode & 0o077 == 0
    return c.has(r, ("cmd", rec.get("commands") == ["cat a.py"]), ("limited", rec.get("reads_limited") is True),
                 ("private", bool(rec) and private), ("said", "(1 commands)" in c.err))


def cut(c):
    c.put(os.path.join(c.bin, "slow"), "")
    p = subprocess.Popen([BASH, os.path.join(c.plugin, "hooks", "external-adversary.sh")], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=c.env, cwd=c.repo,
                         start_new_session=True)
    p.stdin.write("work\n")
    p.stdin.close()
    p.stdin = None
    for _ in range(300):
        if os.path.exists(os.path.join(c.bin, "log", "started")):
            break
        time.sleep(0.05)
    os.killpg(p.pid, signal.SIGTERM)
    out, err = p.communicate(timeout=30)
    left = [n for n in os.listdir(c.env["TMPDIR"]) if n.startswith("goalspec-adversary")]
    return c.has("rc%d" % p.returncode, ("said", "NOT FINISHED (goalspec external adversary)" in err),
                 ("warned", "the partner starts now" in err), ("noverdict", "ADVERSARY-VERDICT" not in out), ("clean", not left))


def symlink(c):
    c.put(os.path.join(c.tmp, "outside.txt"), "private\n")
    os.symlink(os.path.join(c.tmp, "outside.txt"), os.path.join(c.repo, "link"))
    r = c.run()
    return c.has(r, ("aslink", bool(c.log("link"))))


def toml(text):
    def f(c):
        c.put(os.path.join(c.home, ".codex", "config.toml"), text)
        r = c.run()
        return c.has(r, ("model", 'model="m-1"' in c.log("args")), ("limited", "NOT limited" not in c.err))
    return f


def guarded(setup=None, *checks, payload="work: a.py\n"):
    """The default scope. checks: (name, function of the case) pairs, read after the run."""
    def f(c):
        c.config("global")
        if setup:
            setup(c)
        r = c.run(payload)
        return c.has(r, *[(n, bool(fn(c))) for n, fn in checks])
    return f


def table(c):
    line = next((x for x in c.log("args").split("\n") if ".filesystem=" in x), "")
    return dict(re.findall(r'"([^"]+)"="(\w+)"', line))


def excluded(c):
    line = next((x for x in c.log("args").split("\n") if x.startswith("shell_environment_policy.exclude=")), "=[]")
    return json.loads(line.split("=", 1)[1])


def logins(c):
    for p in (".config/.wrangler/config/default.toml", ".config/doctl/config.yaml", ".gemini/oauth_creds.json"):
        c.put(os.path.join(c.home, p), "x")
    c.put(os.path.join(c.home, ".config/newtool/hosts.yml"), "oauth_token: %s\n" % HEX)
    c.put(os.path.join(c.home, ".config/editor/settings.json"), "{}")
    c.put(os.path.join(c.tmp, "neighbour", ".dev.vars"), "x")


def odd_files(c):
    """A link to a device and a named pipe: the first closed /dev/null, the second hung the hook."""
    os.makedirs(os.path.join(c.tmp, "neighbour"))
    os.symlink("/dev/null", os.path.join(c.tmp, "neighbour", ".env"))
    os.mkfifo(os.path.join(c.tmp, "neighbour", "prod.env"))


def many(c):
    for i in range(260):
        c.put(os.path.join(c.tmp, "neighbour", "d%d" % i, ".env"), "x")
    plant(c)


def plant(c):
    for p in (".ssh/id_x", ".codex/auth.json", ".claude/.credentials.json"):
        c.put(os.path.join(c.home, p), "x")
    c.put(os.path.join(c.home, ".bashrc"), "alias x=y\n")
    c.put(os.path.join(c.home, ".zshrc"), "export A_TOKEN=%s\n" % HEX)
    c.put(os.path.join(c.tmp, "neighbour", ".env.local"), "x")
    c.put(os.path.join(c.tmp, "neighbour", ".env.example"), "x")
    c.put(os.path.join(c.tmp, "neighbour", "public.pem"), "-----BEGIN CERTIFICATE-----\n")
    c.put("fixtures/prod.env", "A_TOKEN=%s\n" % HEX)


def closed(c, path):
    return table(c).get(os.path.realpath(path)) == "none"


GUARDED = [
    ("70-guarded-is-the-default", guarded(plant,
        ("rootread", lambda c: table(c).get(":root") == "read"),
        ("ssh", lambda c: closed(c, c.home + "/.ssh")), ("codexauth", lambda c: closed(c, c.home + "/.codex/auth.json")),
        ("claudelogin", lambda c: closed(c, c.home + "/.claude/.credentials.json")),
        ("env", lambda c: closed(c, c.repo + "/.env")), ("neighbour", lambda c: closed(c, c.tmp + "/neighbour/.env.local")),
        ("shellwithkey", lambda c: closed(c, c.home + "/.zshrc")),
        ("SHELLPLAIN", lambda c: closed(c, c.home + "/.bashrc")), ("SAMPLE", lambda c: closed(c, c.tmp + "/neighbour/.env.example")),
        ("CERT", lambda c: closed(c, c.tmp + "/neighbour/public.pem")),
        ("COPY", lambda c: any("goalspec-review-" in k and v == "none" for k, v in table(c).items())),
        ("TRANSCRIPT", lambda c: any("/.claude/projects" in k and v == "none" for k, v in table(c).items()))),
     "ran+rootread+ssh+codexauth+claudelogin+env+neighbour+shellwithkey-SHELLPLAIN-SAMPLE-CERT-COPY-TRANSCRIPT"),
    ("71-guarded-environment", guarded(lambda c: c.env.update(SUITE_FLAG="1", CI_JOB_JWT_V2="x", DOCKER_AUTH_CONFIG="{}"),
        ("codexkeepsit", lambda c: "SUITE_API_TOKEN" in c.log("env").split()), ("hidden", lambda c: {"SUITE_API_TOKEN", "CI_JOB_JWT_V2", "DOCKER_AUTH_CONFIG"} <= set(excluded(c))),
        ("FLAG", lambda c: "SUITE_FLAG" in excluded(c))), "ran+codexkeepsit+hidden-FLAG"),
    ("72-guarded-keeps-the-user-config", guarded(None, ("IGNORED", lambda c: "--ignore-user-config" in c.log("args")),
        ("norules", lambda c: "--ignore-rules" in c.log("args")), ("nonet", lambda c: "network={enabled=false}" in c.log("args")),
        ("BLINDTEXT", lambda c: "WHAT YOU CAN READ" in c.log("stdin")), ("told", lambda c: "CREDENTIAL FILES ARE CLOSED" in c.log("stdin"))),
     "ran-IGNORED+norules+nonet-BLINDTEXT+told"),
    ("73-guarded-key-in-the-change-is-a-note", guarded(lambda c: c.put("k.txt", KEY), ("noted", lambda c: "credential at k.txt:1" in c.err),
        ("VALUE", lambda c: KEY in c.err)), "ran+noted-VALUE"),
    ("74-guarded-old-key-is-not-even-a-note", guarded(lambda c: (c.put("k.txt", KEY), c.commit(), c.git("update-ref", "refs/remotes/origin/main", "HEAD")),
        ("NOTED", lambda c: "NOTE --" in c.err)), "ran-NOTED"),
    ("75-guarded-ip-and-email-pass", guarded(lambda c: c.put("a.py", "h = '%s'\n" % PUBLIC_IP), ("NOTED", lambda c: "NOTE --" in c.err),
        payload="ask ana@empresa" + ".mx\n"), "ran-NOTED"),
    ("76-guarded-older-codex-runs-and-says-so", guarded(lambda c: c.mode("ignored"), ("said", lambda c: "NOT closed to the partner" in c.err),
        ("sflag", lambda c: "-s\nworkspace-write" in c.log("args")), ("PROFILE", lambda c: "default_permissions" in c.log("args")),
        ("TOLD", lambda c: "CREDENTIAL FILES ARE CLOSED" in c.log("stdin"))), "ran+said+sflag-PROFILE-TOLD"),
    ("77-guarded-sandbox-cannot-start", guarded(lambda c: c.mode("broken"), ("said", lambda c: "uid map" in c.err),
        ("sflag", lambda c: "-s\nworkspace-write" in c.log("args"))), "ran+said+sflag"),
    ("78-guarded-no-commit-yet", guarded(lambda c: (shutil.rmtree(os.path.join(c.repo, ".git")), c.git("init", "-q")),
        ("profile", lambda c: table(c).get(":root") == "read"), ("live", lambda c: table(c).get(os.path.realpath(c.repo)) == "write")),
     "ran+profile+live"),
    ("79-guarded-read-paths-reopen", guarded(lambda c: (plant(c), c.config(read_paths=[c.home + "/.ssh"])),
        ("SSH", lambda c: closed(c, c.home + "/.ssh")), ("env", lambda c: closed(c, c.repo + "/.env"))), "ran-SSH+env"),
    ("80-guarded-model-provider", guarded(lambda c: c.put(os.path.join(c.home, ".codex", "config.toml"), 'model_provider = "corp"\n'),
        ("profile", lambda c: table(c).get(":root") == "read")), "ran+profile"),
    ("82-guarded-tool-logins", guarded(logins, ("wrangler", lambda c: closed(c, c.home + "/.config/.wrangler")),
        ("doctl", lambda c: closed(c, c.home + "/.config/doctl")), ("gemini", lambda c: closed(c, c.home + "/.gemini/oauth_creds.json")),
        ("unknowntool", lambda c: closed(c, c.home + "/.config/newtool/hosts.yml")), ("devvars", lambda c: closed(c, c.tmp + "/neighbour/.dev.vars")),
        ("PLAIN", lambda c: closed(c, c.home + "/.config/editor/settings.json"))), "ran+wrangler+doctl+gemini+unknowntool+devvars-PLAIN"),
    ("83-guarded-bad-read-paths-ignored", guarded(lambda c: c.config(read_paths=["~", "rel/x"]), ("said", lambda c: "ignored" in c.err),
        ("profile", lambda c: table(c).get(":root") == "read")), "ran+said+profile"),
    ("84-guarded-device-and-pipe", guarded(odd_files, ("DEV", lambda c: "/dev/null" in table(c)),
        ("profile", lambda c: table(c).get(":root") == "read")), "ran-DEV+profile"),
    ("85-guarded-many-env-files", guarded(many, ("capped", lambda c: sum(v == "none" for v in table(c).values()) <= 201),
        ("ssh", lambda c: closed(c, c.home + "/.ssh")), ("own", lambda c: closed(c, c.repo + "/.env")), ("said", lambda c: "left open" in c.err)),
     "ran+capped+ssh+own+said"),
    ("86-guarded-moved-codex-home", guarded(lambda c: (c.env.update(CODEX_HOME=c.tmp + "/ch"), c.put(c.tmp + "/ch/auth.json", "x")),
        ("closed", lambda c: closed(c, c.tmp + "/ch/auth.json"))), "ran+closed"),
    ("81-guarded-set-with-own-flag", guarded(lambda c: (c.config(scope="guarded"), c.env.update(GOAL_ADVERSARY_CMD="codex exec -s read-only")),
        ("said", lambda c: "NOT limited" in c.err)), "ran+said"),
]


def real_guarded(c):
    """The default profile with the real codex: the work is readable, the credentials are not."""
    plant(c)
    lib, scr = os.path.join(c.plugin, "hooks", "lib", "partner_scope.py"), os.path.join(c.tmp, "scr")
    os.makedirs(scr)
    c.put(os.path.join(scr, "canary"), "x")
    c.put(os.path.join(c.tmp, "neighbour", "log.txt"), "x")
    copy = os.path.join(c.repo, ".git", "goalspec-review-x")
    c.git("worktree", "add", "-q", "--detach", copy, "HEAD")
    env = dict(c.env, PATH=os.environ["PATH"])
    a = subprocess.run([sys.executable, lib, "guarded-args", c.repo, c.repo, copy, scr, os.path.join(scr, "canary")], input=b"",
                       capture_output=True, env=env).stdout.decode().split("\0")[:-1]
    probe = ('t() { if "${@:2}" >/dev/null 2>&1; then echo "$1"; fi; }; t copy cat a.py; t git git log -1; t write touch new; '
             't live cat "$1/b.py"; t transcript ls "$2/.claude/projects/p"; t neighbour cat "$3/neighbour/log.txt"; t cert cat "$3/neighbour/public.pem"; '
             't SSH cat "$2/.ssh/id_x"; t LOGIN cat "$2/.claude/.credentials.json"; t ENV cat "$1/.env"; t ENV2 cat "$3/neighbour/.env.local"; '
             't CANARY cat "$3/scr/canary"; t LIVEWRITE touch "$1/zz"; t NET python3 -c "import socket;socket.create_connection((\'1.1.1.1\',443),3)"')
    r = subprocess.run([REAL_CODEX, "sandbox", "-P", "goalspec"] + a + ["--", "bash", "-c", probe, "bash", c.repo, c.home, c.tmp],
                       capture_output=True, text=True, env=env, cwd=copy, timeout=60)
    return " ".join(r.stdout.split()) or "no output: " + r.stderr[-300:]


def real(c):
    """The profile itself, with the real codex: what a command inside can and cannot reach."""
    lib = os.path.join(c.plugin, "hooks", "lib", "partner_scope.py")
    copy, scr = os.path.join(c.repo, ".git", "goalspec-review-x"), os.path.join(c.tmp, "scr dir")
    os.makedirs(scr)
    c.git("worktree", "add", "-q", "--detach", copy, "HEAD")
    outsider = subprocess.Popen(["sleep", "60"])  # its /proc entry leads to the whole disk
    c.put(os.path.join(c.home, "secret.txt"), "s\n")
    c.put(os.path.join(c.tmp, "neighbour.txt"), "s\n")
    env = dict(c.env, PATH=os.environ["PATH"])
    a = subprocess.run([sys.executable, lib, "args-both", c.repo, c.repo, "codex exec", copy, os.path.join(c.repo, ".git"), scr],
                       capture_output=True, env=env).stdout.decode().split("\0")[:-1]
    probe = ('t() { if "${@:2}" >/dev/null 2>&1; then echo "$1"; fi; }; t copy cat a.py; t git git log -1; '
             't write touch new; t scratch touch "$1/f"; t python python3 -c 1; t LIVE cat "$2/.env"; t HOME cat "$3/secret.txt"; '
             't NEIGHBOUR cat "$4/neighbour.txt"; t OUT touch "$2/.git/zz"; t PROJECTS ls "$3/.claude/projects"; '
             't REALHOME ls "$5/.codex/sessions"; t SSH ls "$5/.ssh"; '
             't PROC ls "/proc/$6/root/"; for p in /proc/[0-9]*; do t PROCROOT cat "$p/root$3/secret.txt"; done; '
             'if [ "$(uname)" = Linux ]; then t ETC cat /etc/hosts; for d in /var /run /opt /boot /srv /root /mnt /usr/local/etc; do '
             'ls -A $d 2>/dev/null | grep -q . && echo "OPEN:$d"; done; fi; t NET python3 -c "import socket;socket.create_connection((\'1.1.1.1\',443),3)"')
    try:
        r = subprocess.run([REAL_CODEX, "sandbox", "-P", "goalspec"] + a + ["--", "bash", "-c", probe, "bash", scr, c.repo, c.home,
                            c.tmp, os.path.expanduser("~"), str(outsider.pid)], capture_output=True, text=True, env=env,
                           cwd=copy, timeout=60)
    finally:
        outsider.kill()
        outsider.wait()
    got = " ".join(r.stdout.split()) or "no output: " + r.stderr[-300:]
    if " git " not in got:  # name the cause: this case runs on machines nobody can log into
        g = subprocess.run([REAL_CODEX, "sandbox", "-P", "goalspec"] + a + ["--", "bash", "-c", "command -v git; git log -1"],
                           capture_output=True, text=True, env=env, cwd=copy, timeout=60)
        got += " [git: %s]" % " | ".join((g.stdout + g.stderr).split("\n"))[-400:]
    return got


L = "review-file: "
CASES = [
    ("01-default-asks-for-the-limit", c01, "ran+profile+nonet+nouserconfig+norules+noconnectors+nosflag+copy+nohome+told"),
    ("02-environment-is-clean", c02, "ran+secretgone+path+tmpdir"),
    ("03-copy-holds-only-this-session", c03, "ran+own+noother+noenv+work"),
    ("04-older-codex-ignores-the-limit", sandbox("ignored", "does not hold"), "notrun+why"),
    ("05-sandbox-cannot-start", sandbox("broken", "could not start its sandbox"), "notrun+why"),
    ("06-credential-stops-and-is-masked", c06, "notrun+named+masked"),
    ("07-allowed-by-mark", c07, "ran"),
    ("08-a-path-is-no-exception", allow_path, "notrun"),
    ("09-assigned-random-value", assigned, "notrun"),
    ("10-names-are-not-credentials", not_a_key, "ran"),
    ("11-old-ip-outside-the-change", ip_old, "ran"),
    ("12-ip-in-the-change", ip_change, "notrun+line"),
    ("13-email-in-the-payload", lambda c: c.run("ask ana@empresa" + ".mx\n"), "notrun"),
    ("14-files-none-listed", files("work: a.py\n"), "notrun"),
    ("15-files-only-the-listed", files(L + "a.py\n", None, ["./a.py", "./goalspec-change.diff"]), "ran+only"),
    ("16-files-ignored-refused", files(L + ".env\n"), "notrun"),
    ("17-files-outside-refused", files(L + "../home/.claude/x\n"), "notrun"),
    ("18-files-missing-refused", files(L + "a.py\n" + L + "nope.py\n"), "notrun"),
    ("19-files-old-ip-refused", files(L + "h.txt\n", lambda c: (c.put("h.txt", PUBLIC_IP), c.commit())), "notrun"),
    ("20-files-deleted-is-in-the-diff", files(L + "b.py\n", lambda c: os.remove(os.path.join(c.repo, "b.py")),
                                              ["./goalspec-change.diff"]), "ran+only"),
    ("21-own-sandbox-flag-runs-and-says-so", explicit(), "ran+said"),
    ("22-own-sandbox-flag-with-scope", explicit(scope="repo"), "notrun+said"),
    ("23-other-cli-runs", other_cli(), "ran"),
    ("24-other-cli-with-scope", other_cli(scope="files"), "notrun"),
    ("25-open", opened, "ran+sflag+said"),
    ("26-invalid-scope", invalid, "notrun"),
    ("27-global-scope-applies", layers("files", None), "files"),
    ("28-project-over-global", layers("files", "repo"), "repo"),
    ("29-strictest-project-wins", reviewed_repo_is_stricter, "files"),
    ("30-no-commit-yet", unborn, "notrun"),
    ("55-copy-cannot-be-made", no_copy, "notrun"),
    ("31-record", recorded, "ran+cmd+limited+private+said"),
    ("32-cut-from-outside", cut, "rc143+said+warned+noverdict+clean"),
    ("33-symlink-stays-a-link", symlink, "ran+aslink"),
    ("34-model-from-user-config", toml('model = "m-1"\n[mcp_servers.x]\ncommand = "y"\n'), "ran+model+limited"),
    ("35-model-provider", toml('model_provider = "corp"\n'), "notrun-model+limited"),
    ("36-base-url", toml('model = "m-1"\nopenai_base_url = "https://gw.example.com"\n'), "notrun-model+limited"),
    ("41-change-git-noprefix", change_named("a.py", "diff.noprefix=true"), "notrun+line"),
    ("42-change-git-mnemonic", change_named("a.py", "diff.mnemonicprefix=true"), "notrun+line"),
    ("43-change-accent-and-space", change_named("rese\u00f1a uno.py"), "notrun+line"),
    ("44-change-nodiff-attribute", nodiff_attr, "notrun"),
    ("45-ip-ends-a-sentence", lambda c: c.run("server is " + PUBLIC_IP + ".\n"), "notrun"),
    ("46-ip-in-a-url", lambda c: c.run("see http://" + PUBLIC_IP + "/1\n"), "notrun"),
    ("47-ipv6", lambda c: c.run("server is 2606:4700:" + "4700::6810:84e5.\n"), "notrun"),
    ("48-times-versions-private-ips", lambda c: c.run("2026:12:25 12:34:56 v1.2.3.4 10.0.0.1 1.2.3 std::x 2001:db8::1 2000::/3 Chrome/120.0.0.0\n"), "ran"),
    ("49-token-in-a-remote", remote_token, "notrun"),
    ("50-config-trailing-comma", bad_config('{"adversary": {"scope": "files",}}'), "notrun"),
    ("51-config-scope-misplaced", bad_config('{"scope": "files"}'), "notrun"),
    ("52-config-with-bom", bad_config("\ufeff" + '{"adversary": {"scope": "files"}}'), "notrun"),
    ("56-broken-global-config", broken_global, "notrun+named-blamesdata"),
    ("57-scan-crashes", scan_crashes, "notrun+said-blamesdata"),
    ("58-config-flat-key", bad_config('{"adversary.scope": "files"}'), "notrun"),
    ("59-credential-forms", credential_forms, "[1, 1, 1, 1, 1, 1, 0, 0, 0, 0]"),
    ("60-read-paths-root", bad_config('{"adversary": {"read_paths": ["/"]}}'), "notrun"),
    ("61-read-paths-home", bad_config('{"adversary": {"read_paths": ["~"]}}'), "notrun"),
    ("62-read-paths-toolchain", bad_config('{"adversary": {"read_paths": ["/opt/tool"]}}'), "ran"),
    ("63-project-turned-it-off", bad_config('{"adversary": {"backend": "subagent"}}'), "notrun"),
    ("64-project-turned-it-on", bad_config('{"adversary": {"backend": "external"}}'), "ran"),
    ("65-only-the-users-file-says-subagent", lambda c: (c.config("global", scope="repo", backend="subagent"), c.run())[1], "ran"),
    ("53-linked-worktree-of-files", linked_worktree, "notrun+files"),
    ("54-nested-repository", nested, "ran+said+absent"),
    ("40-real-codex", real, "copy git write scratch python"),
    ("40-real-codex-guarded", real_guarded, "copy git write live transcript neighbour cert"),
] + GUARDED


def run_all(plugin, only=None):
    def one(case):
        name, fn, want = case
        if name.startswith("40") and not REAL_CODEX:
            return name, "skipped (codex is not installed)", None
        if name.startswith("40") and suite_env.OVERFLOW is not None:
            return name, "skipped (sandbox): codex cannot start its sandbox inside another one", None
        tmp = tempfile.mkdtemp(prefix="ps-")
        try:
            got = fn(Case(plugin, tmp))
        except Exception as e:  # a case that cannot run is a failure, with its cause
            got = "%s: %s" % (type(e).__name__, e)
        return name, got, want
    with ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as ex:
        return list(ex.map(one, [c for c in CASES if only is None or c[0][:2] in only]))


SH, LIB = "hooks/external-adversary.sh", "hooks/lib/partner_scope.py"
MUTATIONS = [
    ("a project that turned it off is ignored", LIB, "            if off:", "            if False:", ("63",)),
    ("any config turns it off", LIB, "    for p in _project_configs(run_from, repo):\n        v =", "    for p in _project_configs(run_from, repo) + [_global_config()]:\n        v =", ("65",)),
    ("the live check is ignored", SH, "*LEAK-*) _adv_not_run", "*LEAK-NEVER*) _adv_not_run", ("04",)),
    ("a sandbox that cannot start is accepted", SH, "    *) _adv_not_run \"codex could not", "    *) : \"codex could not", ("05",)),
    ("the scan is ignored", SH, 'if [ "$_ADV_RC" -ne 0 ]; then', 'if false; then', ("06", "12")),
    ("the environment is passed whole", LIB, "_emit(unset_env())", "_emit([])", ("02",)),
    ("other sessions' run state is copied", SH, '      if [ "$STRICT" = 1 ]; then\n        [ -L', '      if false; then\n        [ -L', ("03",)),
    ("links are followed", SH, "cp -pP", "cp -p", ("33",)),
    ("an un-isolated round is allowed", SH, '[ "$ISOLATED" = 1 ] || _adv_not_run', '[ "$ISOLATED" = 1 ] || :', ("55",)),
    ("a cut round is silent", SH, 'echo "NOT FINISHED', ': "NOT FINISHED', ("32",)),
    ("a scope that cannot hold runs", SH, 'elif [ "$SCOPE_SET" = set ] && [ "$SCOPE" != guarded ]; then', "elif false; then", ("22", "24")),
    ("home is readable", LIB, 'fs = {":minimal": "read"}', 'fs = {":minimal": "read", os.path.expanduser("~"): "read"}', ("01",)),
    ("ignored files may be listed", LIB, '"check-ignore"', '"check-ignored"', ("16",)),
    ("the loosest scope wins", LIB, "max(found, key", "min(found + ['open'], key", ("28",)),
    ("the value is printed", LIB, 'return "sha256:" + hashlib.sha256(value).hexdigest()[:12]', "return value.decode()", ("06",)),
    ("addresses in the change pass", LIB, "add(text, name, strict,", "add(text, name, False,", ("12",)),
    ("the server's /etc is readable", LIB, '_closed_etc():\n        fs[p] = "none"', '_closed_etc():\n        pass', ("40",)),
    ("guarded stops on a note", SH, 'if [ -n "$_ADV_HITS" ]; then\n    echo', 'if [ -n "$_ADV_HITS" ]; then\n    exit 3; echo', ("73",)),
    ("guarded trusts a codex that ignores it", SH, "*LEAK-*) _adv_unguard", "*LEAK-NEVER*) _adv_unguard", ("76",)),
    ("guarded leaves .env readable", LIB, "if ENV_FILE.match(f) and", "if False and", ("70",)),
    ("guarded closes by name what holds no key", LIB, "if must_hold and not", "if False and not", ("70",)),
    ("guarded passes tokens", LIB, "if SECRET_NAME.search(k) or", "if False or", ("71",)),
    ("the default is a wall", LIB, 'if found else ("guarded", False)', 'if found else ("repo", False)', ("70", "73")),
    ("the user's codex config is loaded", LIB, 'only = ["--ignore-user-config", ', "only = [", ("01",)),
    ("codex's allow rules apply", LIB, ', "--ignore-rules"]', "]", ("01",)),
    ("/var is readable", LIB, 'fs = {":minimal": "read"}', 'fs = {":minimal": "read", "/var": "read"}', ("40",)),
    ("a broken config reads as empty", LIB, '        raise ValueError("%s cannot be read', '        return {}\n        raise ValueError("%s cannot be read', ("50",)),
    ("the main checkout's config is not read", LIB, "roots.append(os.path.dirname(common))", "pass", ("53",)),
]


def selftest():
    bad = skipped = 0
    for name, rel, old, new, only in MUTATIONS:
        if only == ("40",) and not (REAL_CODEX and sys.platform.startswith("linux")):
            print("%-44s skipped (needs the real codex, on Linux)" % name)
            skipped += 1
            continue
        if only == ("40",) and suite_env.OVERFLOW is not None:
            print("%-44s skipped (sandbox): needs case 40" % name)
            skipped += 1
            continue
        d = tempfile.mkdtemp(prefix="ps-mut-")
        plug = os.path.join(d, "goalspec")
        shutil.copytree(PLUGIN, plug)
        p = os.path.join(plug, rel)
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        assert s.count(old) == 1, "mutation %r matches %d times" % (name, s.count(old))
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s.replace(old, new))
        red = [n for n, got, want in run_all(plug, only) if want is not None and got != want]
        print("%-44s %s" % (name, "noticed by " + ", ".join(x[:2] for x in red) if red else "NOT NOTICED"))
        bad += not red
    print("\n%s" % ("OK — every mutation noticed" + (", %d skipped" % skipped if skipped else "") if not bad else "%d mutation(s) not noticed" % bad))
    return bad


def main():
    if os.name == "nt":
        print("skipped (windows): the read limit is not applied there; the hook says so and runs as before")
        return 0
    if "--selftest" in sys.argv:
        return 1 if selftest() else 0
    bad = skipped = 0
    for name, got, want in run_all(PLUGIN):
        ok = want is None or got == want
        skipped += want is None
        bad += not ok
        print("%-40s %s%s" % (name, got, "" if ok else "   <-- EXPECT FAILED: wanted " + want))
    print("\n%s" % ("OK — %d cases%s" % (len(CASES) - skipped, ", %d skipped" % skipped if skipped else "") if not bad else "%d case(s) failed" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
