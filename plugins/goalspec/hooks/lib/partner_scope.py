"""partner_scope.py -- what the external partner can read, and what leaves this machine (0.74.0).

WHAT IT IS FOR. The partner has to break the work, so it needs what the work rests on. Measured over
about 450 codex reviews on one machine (2026-11-21..12-25): 97% read a Claude transcript, 55% files in /tmp,
27% another project, and of 1,126 blocking findings 187 cite the transcript, 98 a file in /tmp and 79
another project. 0.74.0 closed all of that by default; 0.75.0 opens it again and closes credentials
only, which no review needs. For `codex exec`:

  scope      adversary.scope in goal.config.json, set by the human:
               guarded  (default) everything this user can read except credential files; writes as before
               open     no read limit
               repo     only the review copy, this repository's .git, installed programs, scratch
               files    only the files the payload lists, one `review-file: <path>` line each
             Project file over global file. Of the project files that apply (where the hook was run,
             that repository, the repository reviewed) the strictest wins.
  args       a codex permission profile for that scope, with no network.
  unset-env  the names of the environment variables the partner does not get.
  scan       what looks like a credential in the change and the payload. In guarded it is a notice; in
             repo and files it reads the whole copy, looks for public IPs and emails too, and stops
             the round.
  package    builds the `files` copy.
  record     keeps the commands the partner ran.

guarded never stops a round: a limit that cannot be applied is a notice, and the partner runs as it
did before 0.74.0. repo and files do stop it (NOT RUN, never a hold): there the human asked for a wall.

Declared limits. guarded closes the files listed in closed_credentials() and the .env files found
near the work in a few seconds; a credential pasted in a transcript or a document stays readable. The
scan knows shapes, not secrets, and does not read the git history, binary files or files over 2 MB.
Codex's own web search is not limited.
"""
import glob
import hashlib
import ipaddress
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import time

SCOPES = ("open", "guarded", "repo", "files")  # loosest first
STRICT = ("repo", "files")
PROFILE = "goalspec"
MAX_BYTES = 2_000_000


# --- configuration --------------------------------------------------------------------------------
def _adversary(path):
    """The `adversary` object of one config file; {} when the file does not exist. A file that is there and
    cannot be used raises ValueError: read as empty, a typo turned `files` into `repo` in silence."""
    try:
        with open(path, encoding="utf-8-sig") as fh:
            conf = json.load(fh)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except (OSError, ValueError) as e:
        raise ValueError("%s cannot be read (%s), so what the partner may read is unknown" % (path, e))
    adv = conf.get("adversary", {}) if isinstance(conf, dict) else None
    if not isinstance(adv, dict):
        raise ValueError("%s: \"adversary\" must be an object" % path)
    for key in [k for k in conf if k.lower() in ("scope", "adversary.scope")] + [k for k in adv if k.lower() == "scope" != k] \
            + [k for k in conf if k.lower() == "adversary" != k]:
        raise ValueError("%s has the key %s, which nothing reads; it is \"adversary\": {\"scope\": ...}" % (path, json.dumps(key)))
    return adv


def _project_configs(run_from, repo):
    pinned = os.environ.get("GOAL_CONFIG_PATH")
    out = [os.path.join(run_from, pinned)] if pinned else []
    for r in (run_from, repo):
        if not r:
            continue
        roots = [r, _git(r, "rev-parse", "--show-toplevel").strip(),
                 _git(r, "rev-parse", "--show-superproject-working-tree").strip()]
        # A linked worktree lacks the config when git ignores it: read the main checkout's too.
        common = _git(r, "rev-parse", "--git-common-dir").strip()
        if common:
            common = os.path.realpath(os.path.join(r, common))
            if os.path.basename(common) == ".git":
                roots.append(os.path.dirname(common))
        for root in roots:
            p = os.path.join(root, ".claude", "goal.config.json") if root else ""
            if p and p not in out:
                out.append(p)
    return out


def _global_config():
    return os.path.join(os.path.expanduser("~"), ".claude", "goal.config.json")


def resolve_scope(run_from, repo):
    """-> (scope, was it set by the human). An unknown value raises ValueError."""
    g = _adversary(_global_config())  # read first: a broken one is named here, not later by the scan
    found = [_adversary(p)["scope"] for p in _project_configs(run_from, repo) if "scope" in _adversary(p)]
    if not found:
        found = [g["scope"]] if "scope" in g else []
    for s in found:
        if s not in SCOPES:
            raise ValueError("adversary.scope is %s; it must be \"guarded\", \"open\", \"repo\" or \"files\"" % json.dumps(s))
    scope, was_set = (max(found, key=SCOPES.index), True) if found else ("guarded", False)
    bad = read_paths(run_from, repo)[1]
    if bad and scope in STRICT:
        raise ValueError("adversary.read_paths has %s; name an absolute path that does not hold your home directory" % bad[0])
    return scope, was_set


def turned_off(run_from, repo):
    """-> the project config that says `"backend": "subagent"`, or "" (0.80.0). Turning the partner on is the
    permission to share, so a project that turns it off has said no, and this is the one no that does not depend on
    an agent reading it. Absent, or "subagent" in the user's own file, is only the default: it refuses nothing."""
    for p in _project_configs(run_from, repo):
        v = _adversary(p).get("backend")
        if isinstance(v, str) and v.strip().lower() == "subagent":
            return p
    return ""


def read_paths(run_from, repo):
    """-> (usable paths, entries that cannot be used). guarded goes on without the second."""
    home, good, bad = os.path.realpath(os.path.expanduser("~")), [], []
    for p in _list(run_from, repo, "read_paths"):
        full = os.path.expanduser(p)
        if not os.path.isabs(full) or (home + "/").startswith(os.path.realpath(full).rstrip("/") + "/"):
            bad.append(json.dumps(p))
        else:
            good.append(full)
    return good, bad


def _list(run_from, repo, key):
    out = []
    for p in _project_configs(run_from, repo) + [_global_config()]:
        v = _adversary(p).get(key)
        out += [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []
    return out


def _git(cwd, *args, must=False):
    """git's output; '' when it fails, or an exception with must=True (a scan of nothing is no scan)."""
    try:
        r = subprocess.run(["git", "-C", cwd or "."] + list(args), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        if must:
            raise
        return ""
    if r.returncode != 0 and must:
        raise RuntimeError("git %s failed" % args[0])
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else ""


# --- the codex command ----------------------------------------------------------------------------
_MODE = re.compile(r"(^|\s)(-s(\s|=|[a-z])|--sandbox|--full-auto|--approve-for-me|--dangerously-bypass|--yolo|-p|--profile|--add-dir)"
                   r"|sandbox_|default_permissions|permissions\.")


def _codex_home():
    return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")


def _user_toml():
    """The top-level `key = value` lines of the user's codex config (python 3.8 has no tomllib)."""
    top = {}
    try:
        with open(os.path.join(_codex_home(), "config.toml"), encoding="utf-8") as fh:
            for line in fh:
                if line.lstrip().startswith("["):
                    break
                m = re.match(r"\s*([A-Za-z_]+)\s*=\s*(\".*?\"|'.*?')\s*(#.*)?$", line)
                if m:
                    top[m.group(1)] = m.group(2)
    except OSError:
        pass
    return top


def cannot_confine(cmd, scope):
    """-> why this hook cannot limit the reads of this command, or ''."""
    words = cmd.split()
    if not words or os.path.basename(words[0]) != "codex":
        return "only the codex CLI has a read limit this hook can set"
    if "exec" not in words[1:]:
        return "the command is not `codex exec`"
    if _MODE.search(" ".join(words[1:])):
        return "external_cmd sets its own sandbox mode or profile"
    if os.name == "nt":
        return "not measured on Windows"
    if scope not in STRICT:
        return ""  # the user's codex config stays loaded, so nothing in it is lost
    top = _user_toml()
    if top.get("model_provider", '"openai"').strip("\"'") != "openai" or "openai_base_url" in top or "chatgpt_base_url" in top:
        return "~/.codex/config.toml sets where the model runs, which needs that file loaded"
    return ""


def _program_roots(codex):
    """Where the installed programs outside the system directories live. Never HOME, a directory above
    it, or a shared one such as ~/.local: there, only the directory that holds the program."""
    home = os.path.realpath(os.path.expanduser("~"))
    system = ("/usr/", "/bin/", "/sbin/", "/lib", "/System/", "/Library/Developer/")
    roots = set()
    for tool in (codex, "node", "python3", "python", "git", "rg", "jq", "bash", "go", "cargo", "ruby", "php"):
        path = shutil.which(tool)
        if not path:
            continue
        for p in {os.path.abspath(path), os.path.realpath(path)}:
            if p.startswith(system) and not p.startswith("/usr/local/"):
                continue
            d = os.path.dirname(p)
            root = os.path.dirname(d) if os.path.basename(d) == "bin" else d
            if "/node_modules/" in p:
                # .../node_modules/@openai/codex/bin/codex.js: its native binary is a nested package.
                root = p.split("/node_modules/")[0] + "/node_modules"
            shared = root in ("/", "/usr/local", "/opt/homebrew", os.path.join(home, ".local"))
            if shared or home == root or home.startswith(root.rstrip("/") + "/"):
                root = d
            roots.add(root)
    for prefix in ("/opt/homebrew", "/usr/local"):
        for sub in ("bin", "lib", "opt", "Cellar", "share", "Frameworks"):
            if os.path.isdir(os.path.join(prefix, sub)):
                roots.add(os.path.join(prefix, sub))
    # macOS: /usr/bin/git and /usr/bin/python3 are stubs that start the real ones from here.
    for p in ("/Library/Developer/CommandLineTools", "/var/db/xcode_select_link", "/private/var/db/xcode_select_link",
              "/Applications/Xcode.app/Contents/Developer", "/opt/homebrew/etc/gitconfig", "/usr/local/etc/gitconfig"):
        if sys.platform == "darwin" and os.path.lexists(p):
            roots.update((p, os.path.realpath(p)))
    return sorted(roots)


ENV_KEEP = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TZ", "TMPDIR", "TMP", "TEMP",
            "PYTHONUTF8", "PYTHONIOENCODING", "GOAL_ADVERSARY_ACTIVE", "NVM_BIN", "GOROOT", "RUSTUP_HOME"}
# The codex process needs these itself; the commands it runs do not get them.
ENV_CODEX = {"CODEX_HOME", "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
             "http_proxy", "https_proxy", "no_proxy", "ALL_PROXY", "all_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR",
             "CODEX_CA_CERTIFICATE", "XDG_RUNTIME_DIR"}


SECRET_NAME = re.compile(r"TOKEN|JWT|COOKIE|AUTH_CONFIG|SECRET|PASSW|PASSPHRASE|CREDENTIAL|API_?KEY|(ACCESS|PRIVATE|ENCRYPTION|SIGNING|AUTH)_?KEY|_KEY$|^SSH_AUTH_SOCK$", re.I)


def unset_env():
    """repo and files: what the codex process itself does not get."""
    return sorted(k for k in os.environ if k not in ENV_KEEP | ENV_CODEX and not k.startswith("LC_") and k != "_")


def hidden_env():
    """guarded: what the commands codex runs do not get. The codex process keeps it: the key of the
    user's model provider is one of these, and without it the round is lost (review of 0.75.0)."""
    named = {k for k, v in os.environ.items() if SECRET_NAME.search(k) or find(v.encode("utf-8", "replace"), False)}
    return sorted(named | {"OPENAI_API_KEY", "CODEX_API_KEY"})


# What programs need from /etc; every other entry (hosts, cron, the web server) is closed one by one.
# Closing /etc whole and reopening these does not work: codex keeps the closed directory closed, and
# git, node and TLS break (measured with 0.155.1).
ETC = re.compile(r"^(passwd|group|nsswitch\.conf|ld\.so\..*|alternatives|ssl|pki|ca-certificates.*|crypto-policies|locale.*|mime\.types"
                 r"|profile|profile\.d|bash.*|gitconfig|terminfo|inputrc|.*-release|debian_version|timezone|python.*|perl|java.*"
                 r"|fonts|magic.*|login\.defs|shells|php.*|ruby.*|npmrc)$")


def _closed_etc():
    if not sys.platform.startswith("linux"):  # macOS: codex's own :minimal decides
        return []
    try:
        names = sorted(os.listdir("/etc"))
    except OSError:
        return []
    paths = ["/etc/" + n for n in names if not ETC.match(n)]
    # A link cannot be mounted over, and what this user cannot read needs no closing.
    return [p for p in paths if not os.path.islink(p) and os.access(p, os.R_OK)]


def codex_args(cmd, codex, review, common, scratch, extra):
    """-> (arguments for both `codex exec` and `codex sandbox`, arguments for `codex exec` only)."""
    fs = {":minimal": "read"}
    for p in _closed_etc():
        fs[p] = "none"
    for p in _program_roots(codex) + [os.path.expanduser(x) for x in extra]:
        fs[p] = "read"
    if common:
        fs[common] = fs[os.path.realpath(common)] = "read"
    for p in (review, scratch):
        fs[p] = fs[os.path.realpath(p)] = "write"
    table = "{" + ",".join("%s=%s" % (json.dumps(k), json.dumps(v)) for k, v in fs.items()) + "}"
    both = ["-c", "default_permissions=" + json.dumps(PROFILE),
            "-c", "permissions.%s.filesystem=%s" % (PROFILE, table),
            "-c", "permissions.%s.network={enabled=false}" % PROFILE,
            "-c", "shell_environment_policy.include_only=" + json.dumps(sorted(ENV_KEEP) + ["LC_*"], separators=(",", ":")),
            # A __pycache__ it leaves in the copy would count as the partner changing the work.
            "-c", 'shell_environment_policy.set={PYTHONDONTWRITEBYTECODE="1"}']
    # --ignore-rules: an `allow` rule ("don't ask again for commands that start with ...") runs its
    # command outside the sandbox, and `codex sandbox` cannot show it, so the live check would pass.
    only = ["--ignore-user-config", "--ignore-rules"]
    # Tools that run outside the sandbox: ChatGPT connectors, plugins, hooks, a browser, the desktop.
    for f in ("apps", "plugins", "hooks", "browser_use", "browser_use_external", "in_app_browser", "computer_use"):
        only += ["-c", "features.%s=false" % f]
    top = _user_toml()
    if "model" in top and not re.search(r"(^|\s)(-m|--model)|(^|\s|=)model=", cmd):
        only += ["-c", "model=" + top["model"]]
    if "model_reasoning_effort" in top and "model_reasoning_effort" not in cmd:
        only += ["-c", "model_reasoning_effort=" + top["model_reasoning_effort"]]
    return both, only


# Credential files and directories under HOME that no review needs.
HOME_SECRETS = (".ssh", ".secrets", ".gnupg", ".aws", ".azure", ".kube", ".config/gh", ".config/gcloud", ".config/op", ".docker/config.json",
                ".netrc", ".git-credentials", ".npmrc", ".pypirc", ".pgpass", ".vault-token",
                ".config/.wrangler", ".wrangler", ".config/doctl", ".gemini/oauth_creds.json", ".local/share/keyrings", "Library/Keychains",
                "Library/Preferences/.wrangler")
# Settings files that are ordinary reading unless they hold a credential: closed only then.
HOME_MAYBE = (".claude.json", ".claude/settings.json", ".claude/settings.local.json", ".codex/config.toml", ".bashrc", ".bash_profile",
              ".profile", ".zshrc", ".zshenv", ".zprofile", ".envrc", ".bash_history", ".zsh_history", ".python_history")
# Closed by name; the second group only when it holds a credential: a public certificate, a sample or a
# config with no key is part of the work.
ENV_FILE = re.compile(r"^(\.env(\..+)?|\.dev\.vars(\..+)?|id_(rsa|dsa|ecdsa|ed25519)|.+\.(p12|pfx))$")
MAYBE_FILE = re.compile(r"^(.+\.(env|pem|key)|\.mcp\.json|credentials\.json|service[-_]?account.*\.json)$")
ENV_SAMPLE = re.compile(r"example|sample|template|\.dist$|\.pub$", re.I)
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", ".cache", ".nvm", ".npm", "Library", ".Trash", "site-packages"}
CONFIG_FILE = re.compile(r"\.(json|ya?ml|toml|ini|conf|cfg)$|^(config|credentials|token|hosts)$")
WALK_SECONDS = 4
# Each closed path slows every command the partner runs: 0.3 s with 1, 1.25 s with 301, 10.8 s with 1,001
# (codex 0.155.1, Linux). The first ones are the ones that matter most.
MAX_CLOSED = 200


def _holds_credential(path):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return False
        with open(path, "rb") as fh:
            return bool(find(fh.read(), False))
    except OSError:
        return False


def closed_credentials(repo, payload, allowed):
    """-> (paths the partner does not get, a note when the list is not whole). Walks the repository,
    the directories the payload names and the repository's neighbours: that is where a reviewer goes.
    Nothing in the review copy is closed: what git tracks is the work, and its suites may need it."""
    home = os.path.expanduser("~")
    end, out, note = time.time() + WALK_SECONDS, [], ""
    keep = [os.path.realpath(a) for a in allowed]

    def close(p, must_hold=False):
        real = os.path.realpath(p)  # a link cannot be mounted over; its target can
        try:
            mode = os.stat(real).st_mode
        except OSError:
            return
        # Only files and directories: a link to /dev/null closed the device, and a named pipe hung the read.
        if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)) or any(real == k or real.startswith(k + os.sep) for k in keep + out):
            return
        if must_hold and not (stat.S_ISREG(mode) and _holds_credential(real)):
            return
        out.append(real)

    for p in HOME_SECRETS:
        close(os.path.join(home, p))
    close(os.path.join(_codex_home(), "auth.json"))
    close(os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"), ".credentials.json"))
    for p in HOME_MAYBE:
        close(os.path.join(home, p), True)
    roots = [(os.path.join(home, ".config"), 3, True)]  # login files of tools this list does not name
    roots += [(repo, 8, False)] if repo else []
    for m in re.finditer(r"(?<![\w.~/-])(~?/[\w@%+=:,./-]+)", payload):
        p = os.path.expanduser(m.group(1).rstrip(".,:"))
        p = p if os.path.isdir(p) else os.path.dirname(p)
        if p.count(os.sep) >= 2 and os.path.isdir(p):
            roots.append((p, 4, False))
    if repo:
        roots.append((os.path.dirname(repo), 6, False))
    been = set()
    for root, depth, config in roots:
        base = root.rstrip(os.sep).count(os.sep)
        for d, subs, files in os.walk(root):
            if time.time() > end:
                note = "the search was cut at %d s" % WALK_SECONDS
                break
            level = d.count(os.sep) - base
            if (d, level) in been:
                subs[:] = []
                continue
            been.add((d, level))
            subs[:] = [] if level >= depth else sorted(x for x in subs if x not in SKIP_DIRS)
            for f in files:
                if ENV_FILE.match(f) and not ENV_SAMPLE.search(f):
                    close(os.path.join(d, f))
                elif MAYBE_FILE.match(f) or config and CONFIG_FILE.search(f):
                    close(os.path.join(d, f), True)
    if len(out) > MAX_CLOSED:
        note = "%d more were found and are left open" % (len(out) - MAX_CLOSED)
    return out[:MAX_CLOSED], note


def guarded_args(repo, review, scratch, canary, payload, allowed):
    closed, cut = closed_credentials(repo, payload, allowed)
    fs = {":root": "read"}
    if repo:
        fs[os.path.realpath(repo)] = "read"  # also when it lives under /tmp, which is writable below
    for p in (review, scratch, "/tmp"):  # /tmp: codex's workspace-write gives it too
        if os.path.isdir(p):
            fs[os.path.realpath(p)] = "write"
    for p in closed + [os.path.realpath(canary)]:
        fs[p] = "none"
    table = "{" + ",".join("%s=%s" % (json.dumps(k), json.dumps(v)) for k, v in fs.items()) + "}"
    hide = json.dumps(hidden_env(), separators=(",", ":"))
    return ["-c", "default_permissions=" + json.dumps(PROFILE), "-c", "permissions.%s.filesystem=%s" % (PROFILE, table),
            "-c", "permissions.%s.network={enabled=false}" % PROFILE, "-c", "shell_environment_policy.exclude=" + hide], len(closed), cut


# --- the `files` package --------------------------------------------------------------------------
LISTED = re.compile(r"^\s*(?:[-*]\s+)?review-file:\s*(.+?)\s*$", re.M)


def base_commit(repo):
    for ref in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        b = _git(repo, "merge-base", "HEAD", ref).strip()
        if b:
            return b
    return "HEAD"


def package(repo, dest, payload):
    """Copies the listed files into dest, a git repository of its own. Raises ValueError with the
    reason when it cannot: a file left out in silence would be reviewed as if it did not exist."""
    names = [n.strip("`\"'") for n in LISTED.findall(payload)]
    if not names:
        raise ValueError("adversary.scope is \"files\" and the payload lists none. Add one line per file the "
                         "partner may see: `review-file: <path in the repository>` (the goal-spec's file too)")
    root, rels = os.path.realpath(repo), []
    for n in names:
        p = os.path.join(repo, n)
        real = os.path.realpath(p)
        rel = os.path.relpath(real, root)
        if rel.startswith("..") or os.path.isabs(rel) or rel.split(os.sep)[0] == ".git":
            raise ValueError("review-file %s is outside the repository" % n)
        if os.path.islink(p) or not os.path.isfile(real):
            # A deleted file has no content to copy; its diff is enough.
            if not os.path.lexists(p) and _git(repo, "ls-tree", "--name-only", base_commit(repo), "--", rel).strip():
                rels.append(rel)
                continue
            raise ValueError("review-file %s is not a regular file" % n)
        if rel.split(os.sep)[0] != ".goalspec" and _git(repo, "check-ignore", "--", rel).strip():
            raise ValueError("review-file %s is ignored by git, where credentials usually live" % n)
        rels.append(rel)
    os.makedirs(dest)
    for rel in rels:
        src = os.path.join(root, rel)
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(os.path.join(dest, rel)), exist_ok=True)
            shutil.copy2(src, os.path.join(dest, rel))
    work = [r for r in rels if r.split(os.sep)[0] != ".goalspec"]
    if work:
        with open(os.path.join(dest, "goalspec-change.diff"), "w", encoding="utf-8") as fh:
            fh.write(_git(repo, "diff", "--no-ext-diff", "--no-textconv", base_commit(repo), "--", *work))
    ident = ["-c", "user.name=goalspec", "-c", "user.email=goalspec@example.invalid", "-c", "commit.gpgsign=false",
             "-c", "core.hooksPath=" + os.devnull]
    for a in (["init", "-q"], ["add", "-A", "-f"], ident + ["commit", "-q", "-m", "files under review"]):
        if subprocess.run(["git", "-C", dest] + a, capture_output=True, timeout=60).returncode != 0:
            raise ValueError("git %s failed in the package" % a[0])
    return rels


# --- the scan -------------------------------------------------------------------------------------
KEY = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:\\n|\s)*[A-Za-z0-9+/=]{40}"
    rb"|\bsk-[A-Za-z0-9_-]{24,}|\bgh[pousr]_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}"
    rb"|\bAKIA[A-Z0-9]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{20,}|\bAIza[A-Za-z0-9_-]{35}"
    rb"|\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{20,}|\b[sr]k_live_[A-Za-z0-9]{20,}")
# Run over the lowercased text: with re.I it has no literal prefix to jump to and is many times slower.
ASSIGN = re.compile(rb"(?:(?:token|secret|passw(?:or)?d|(?:api|access|secret|private|encryption|signing|auth)[_-]?key)[\"']?\s{0,3}[:=]\s{0,3}"
                    rb"|\bbearer\s{1,3})[\"']?([a-z0-9+/_=-]{20,})")
URL_PASS = re.compile(rb"://[^/\s:@\"'<>{}$]{0,64}:([^@\s/\"'<>{}$*]{8,128})@")  # postgres://user:pass@host, redis://:pass@host
KEY_HINTS = (b"-----BEGIN", b"sk-", b"gh", b"AKIA", b"xox", b"AIza", b"eyJ", b"k_live_")
IP = re.compile(rb"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?!\w|\.\w)")
IP6 = re.compile(rb"(?<![\w:.])[23][0-9A-Fa-f]{3}:(?:[0-9A-Fa-f]{0,4}:){1,6}[0-9A-Fa-f]{0,4}(?![\w:])")  # 2000::/3
# Anchored on the @: a pattern that starts with the name part took 17 s on a 2,200-file repository.
MAIL = re.compile(rb"@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,}\b")
MAIL_NAME = re.compile(rb"[A-Za-z0-9_.+-]+$")
KNOWN_IP = {"1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9"}
NOT_MAIL = re.compile(r"^(git|noreply|no-reply)@|@(.*\.)?(example\.(com|org|net)|users\.noreply\.github\.com)$"
                      r"|\.(invalid|test|example|localhost|local|png|jpg|svg|js|css)$", re.I)


def _random(v):
    """A generated value, not a name: letters and digits, and close to random."""
    if not (re.search(rb"[0-9]", v) and re.search(rb"[A-Za-z]", v)) or len(set(v)) < 10:
        return False
    return -sum(v.count(c) / len(v) * math.log2(v.count(c) / len(v)) for c in set(v)) >= 3.4


def find(data, people):
    """-> [(kind, offset, value)]. people: also public IPs and emails."""
    out = []
    if any(h in data for h in KEY_HINTS):
        out += [("credential", m.start(), m.group(0)) for m in KEY.finditer(data)]
    for m in ASSIGN.finditer(data.lower()):  # bytes.lower() keeps every offset
        if _random(data[m.start(1):m.end(1)]):
            out.append(("credential", m.start(1), data[m.start(1):m.end(1)]))
    for m in URL_PASS.finditer(data) if b"://" in data else ():
        if re.search(rb"[0-9]", m.group(1)) and re.search(rb"[A-Za-z]", m.group(1)):
            out.append(("credential", m.start(1), m.group(1)))
    if people:
        for m in list(IP.finditer(data)) + list(IP6.finditer(data)):
            s = m.group(0).decode()
            try:
                ip = ipaddress.ip_address(s)
                # No host part: a version (Chrome/120.0.0.0) or the name of a block (2000::/3), not a machine.
                block = int(ip) % (1 << (24 if ip.version == 4 else 64)) == 0
                if ip.is_global and s not in KNOWN_IP and not block:
                    out.append(("public IP", m.start(), m.group(0)))
            except ValueError:
                pass
        for m in MAIL.finditer(data):
            name = MAIL_NAME.search(data[max(0, m.start() - 64):m.start()])
            if name and not NOT_MAIL.search((name.group(0) + m.group(0)).decode()):
                out.append(("email", m.start(), name.group(0) + m.group(0)))
    return out


def _mark(value):
    return "sha256:" + hashlib.sha256(value).hexdigest()[:12]


def scan(scope, review, common, payload, allow):
    """-> (findings, files not read). A finding is (kind, where, mark); it never carries the value."""
    found, unread = [], 0

    def add(data, name, people, line_of=None):
        for kind, at, value in find(data, people):
            if _mark(value) not in allow:
                line = line_of(at) if line_of else data.count(b"\n", 0, at) + 1
                found.append((kind, "%s:%s" % (name, line), _mark(value)))

    strict = scope in STRICT
    add(payload.encode("utf-8", "replace"), "(payload)", strict)
    if common and strict:
        for path in [os.path.join(common, "config")] + glob.glob(os.path.join(common, "modules", "**", "config"), recursive=True):
            try:
                with open(path, "rb") as fh:
                    cfg = fh.read()
            except OSError:
                continue
            name = ".git/" + os.path.relpath(path, common)
            add(cfg, name, False)
            # A remote's password, or a token in the place of the user.
            for m in re.finditer(rb"://(?:[^/\s:@]*:([^@\s/]+)|([^/\s:@]{20,}))@", cfg):
                mark = _mark(m.group(1) or m.group(2))
                if mark not in allow:
                    found.append(("credential", name, mark))
    names = _git(review, "ls-files", "-z", "-c", "-o", "--exclude-standard", must=True).split("\0")
    names += [os.path.relpath(p, review) for p in glob.glob(os.path.join(review, ".goalspec", "*"))]
    untracked = set(_git(review, "ls-files", "-z", "-o", "--exclude-standard", must=True).split("\0"))
    for n in sorted(set(filter(None, names))):
        p = os.path.join(review, n)
        if os.path.islink(p) or not os.path.isfile(p) or not (strict or n in untracked):
            continue
        try:
            if os.path.getsize(p) > MAX_BYTES:
                unread += 1
                continue
            with open(p, "rb") as fh:
                data = fh.read()
        except OSError:
            unread += 1
            continue
        if b"\0" in data[:8000]:
            unread += 1
            continue
        add(data, n, strict and (scope == "files" or n in untracked or n.startswith(".goalspec")))
    if scope != "files":
        # The rest of the repository may be full of addresses; the change is what this round adds.
        # The user's git config can drop or rename the a/ b/ prefixes and quote accented names: pinned here.
        diff = _git(review, "-c", "core.quotepath=false", "-c", "diff.noprefix=false", "-c", "diff.mnemonicprefix=false",
                    "diff", "-U0", "--no-ext-diff", "--no-textconv", "--no-color", "--src-prefix=a/", "--dst-prefix=b/",
                    "--ignore-submodules", "--inter-hunk-context=0", base_commit(review), must=True)
        name, line, left, added = "", 0, 0, {}
        for row in diff.split("\n"):
            if left and row.startswith("+"):
                added.setdefault(name, []).append((line, row[1:]))
                line, left = line + 1, left - 1
            elif row.startswith("+++ "):
                name = row[4:].rstrip("\t").strip('"')[2:]
            elif row.startswith("@@"):
                m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", row)
                line, left = int(m.group(1)), int(m.group(2) or 1)
            elif row.startswith("Binary files "):
                # A text file marked `-diff` in .gitattributes has no lines here: read it whole.
                n = re.sub(r'^.* and "?b/(.*?)"? differ$', r"\1", row)
                if row.endswith('" differ'):  # git escapes a quote, a tab or a backslash in the name
                    n = re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n"}.get(m.group(1), m.group(1)), n)
                p = os.path.join(review, n)
                if os.path.isfile(p) and not os.path.islink(p) and os.path.getsize(p) <= MAX_BYTES:
                    with open(p, "rb") as fh:
                        data = fh.read()
                    if b"\0" not in data[:8000]:
                        add(data, n, strict)
        for name, rows in added.items():
            text = "\n".join(r for _, r in rows).encode("utf-8", "replace")
            add(text, name, strict, lambda at, t=text, r=rows: r[t.count(b"\n", 0, at)][0])
    return sorted(set(found)), unread


# --- the record of the round ----------------------------------------------------------------------
def _state_dir():
    base = os.environ.get("LOCALAPPDATA") if os.name == "nt" else os.environ.get("XDG_STATE_HOME")
    if not base or not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "goalspec", "external-log")


def commands(session_id):
    """-> (codex's own log of that run, the commands in it), or (None, [])."""
    if not re.match(r"^[0-9a-f-]{36}$", session_id or ""):
        return None, []
    hits = glob.glob(os.path.join(_codex_home(), "sessions", "*", "*", "*", "*" + session_id + ".jsonl"))
    if not hits:
        return None, []
    out = []
    with open(hits[0], encoding="utf-8", errors="replace") as fh:
        for row in fh:
            try:
                p = json.loads(row).get("payload") or {}
            except (ValueError, AttributeError):
                continue
            if isinstance(p, dict) and p.get("type") in ("custom_tool_call", "function_call", "local_shell_call"):
                out.append(str(p.get("input") or p.get("arguments") or p.get("action") or ""))
    return hits[0], out


def record(output, scope, confined, repo, rc, listed):
    m = re.search(r"^session id: ([0-9a-f-]{36})\s*$", output, re.M)
    log, cmds = commands(m.group(1) if m else "")
    d = _state_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    path = os.path.join(d, "%s-%d.json" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), os.getpid()))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"repo": repo, "scope": scope, "reads_limited": confined, "exit": rc, "files_given": listed,
                   "codex_log": log, "commands": cmds}, fh, ensure_ascii=False, indent=1)
    return path, len(cmds), log


def _emit(items):
    sys.stdout.buffer.write(b"".join(i.encode("utf-8", "surrogateescape") + b"\0" for i in items))


def main(argv):
    op, a = argv[1], argv[2:]
    if op == "decide":  # <run_from> <repo> <cmd>  -> "<scope>\t<set|unset>\t<why it cannot be limited>"
        try:
            scope, was_set = resolve_scope(a[0], a[1])
            off = turned_off(a[0], a[1])
            if off:
                raise ValueError("%s sets adversary.backend to \"subagent\": this project turned the external partner off, so its "
                                 "data is not sent. Only the human changes that; say in the close that it did not run" % off)
        except ValueError as e:
            print("invalid\tset\t%s" % e)
            return 0
        print("%s\t%s\t%s" % (scope, "set" if was_set else "unset", cannot_confine(a[2], scope)))
    elif op in ("args-both", "args-exec"):  # <run_from> <repo> <cmd> <review> <common> <scratch>
        both, only = codex_args(a[2], a[2].split()[0], a[3], a[4], a[5], _list(a[0], a[1], "read_paths"))
        _emit(both if op == "args-both" else only)
    elif op == "unset-env":
        _emit(unset_env())
    elif op == "guarded-args":  # <run_from> <repo> <review> <scratch> <canary>, payload on stdin
        good, bad = read_paths(a[0], a[1])
        args, n, cut = guarded_args(a[1], a[2], a[3], a[4], sys.stdin.read(), good)
        sys.stderr.write("external-adversary: the partner reads everything you can except %d credential file(s) or folder(s)%s.\n"
                         % (n, "; " + cut + ", so some may stay readable" if cut else ""))
        if bad:
            sys.stderr.write("external-adversary: adversary.read_paths %s ignored: name an absolute path that does not hold your "
                             "home directory.\n" % ", ".join(bad))
        _emit(args)
    elif op == "package":  # <repo> <dest>, payload on stdin
        try:
            print("\n".join(package(a[0], a[1], sys.stdin.read())))
        except ValueError as e:
            print(e)
            return 1
    elif op == "scan":  # <scope> <run_from> <repo> <review> <common>, payload on stdin
        found, unread = scan(a[0], a[3], a[4], sys.stdin.read(), _list(a[1], a[2], "scan_allow"))
        for kind, where, mark in found[:20]:
            print("%s at %s (%s)" % (kind, where, mark))
        if len(found) > 20:
            print("and %d more" % (len(found) - 20))
        if unread:
            sys.stderr.write("external-adversary: the scan did not read %d binary, unreadable or over-2-MB file(s).\n" % unread)
        return 1 if found else 0
    elif op == "record":  # <scope> <0|1 limited> <repo> <exit> <listed files>, output on stdin
        path, n, log = record(sys.stdin.read(), a[0], a[1] == "1", a[2], int(a[3]), [x for x in a[4].split("\n") if x])
        print("%s\t%d\t%s" % (path, n, "yes" if log else "no"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
