"""Shared terminal-action detection + content exemption + operative-verdict reading.

ONE source of truth for THREE enforcement points that must never drift apart:
  * hooks/precheck-terminal-push.sh (PreToolUse) — blocks a push/merge/deploy BEFORE it runs.
  * hooks/gate-goal-close.sh (Stop) — the goal-spec-presence precondition itself, AND a staleness
    backstop for when the PreToolUse hook above is bypassed, disabled, or its content-exemption
    call turns out wrong.
  * hooks/check-usage-budget.sh (Stop, opt-in) — same goal-spec-presence precondition as the gate.

Why this exists as a real shared file instead of N copies of the same regex list: the incident
that motivated it (2026-08-01, worker-cloudflare) was a completion-review declared correctly
BEFORE a merge, silently left standing as "satisfied" through the merge+deploy that followed in
the next turn — nothing re-checked it. If a memory-only-commit exemption is added to one enforcement
point and not the others, a checkpoint push starts tripping (or a real push starts NOT tripping)
only SOME of the consumers, and that asymmetry is invisible until someone hits it live — this
happened TWICE while shipping this very file (a `goal-adversary` round found the goal-spec-via-
checkpoint-file signal missing from gate-goal-close.sh's own precondition and from
check-usage-budget.sh after it had already been added here and to precheck-terminal-push.sh; the
fix was adding the two missing call sites, not duplicating the logic). See CHANGELOG for the
version that added this and the rounds that found the gaps.

Fail-open is a caller responsibility, not this module's: every function here returns None / False /
empty on its own internal errors (git missing, path unreadable, malformed transcript) rather than
raising, so a caller can treat "could not determine" as "do not block" without a try/except at
every call site. What a caller does with an unknown result is a POLICY decision (this module states
in each docstring which direction is safe) — this module only ever reports what it found.
"""
import json
import os
import re
import stat

# --- content exemption ---------------------------------------------------------------------------
# Paths considered low-blast-radius regardless of which terminal command touches them — a
# memory/docs checkpoint commit is not what this gate exists to catch (real transcript evidence:
# /checkpoint-3t pushes session notes to main in repos that also run goalspec on real code).
#
# KNOWN, ACCEPTED GAP — read before widening this list or trusting it for more than it claims:
# this is a PATH exemption, and "routine session checkpoint" vs. "an unconfirmed conclusion
# written into shared/durable state" (SKILL.md's own terminal-action list names the latter
# explicitly) are a CONTENT distinction that commonly share the exact same paths — a wrong
# conclusion lands in memory/learnings/ or memory/_pendientes.md exactly like a routine session
# log does. references/mid-session-retrigger.md documents a real incident of that second shape
# and explains why this project does not believe a matcher can chase it (three prior attempts —
# a model-id string matcher, a verdict-text dedup, a loop-boundary counter — each lost that
# arms race). This module does not attempt to. A push this module exempts is evidence about
# CODE risk only; it is never evidence that a conclusion inside the exempted files was reviewed.
EXEMPT_PREFIXES = ("memory/", "docs/", ".goalspec/")


def is_path_exempt(path):
    path = path.strip()
    if not path:
        return True  # a blank line from a trailing newline carries no content
    if path.startswith(EXEMPT_PREFIXES):
        return True
    if "/" not in path and path.endswith(".md"):
        return True  # root-level CHANGELOG.md, README.md, etc.
    return False


def all_exempt(paths):
    """None/empty input is NOT exempt — 'could not determine what changed' must fall through to
    the terminal-action policy, never silently wave a push through."""
    if not paths:
        return False
    return all(is_path_exempt(p) for p in paths)


# --- terminal command classification --------------------------------------------------------------
FORCE_FLAG_RE = re.compile(r"(^|\s)(-f|--force|--force-with-lease(=\S*)?|--force-if-includes)(\s|$)")
# git's own global options, which sit BETWEEN `git` and the subcommand: `git -C <dir> push`,
# `git -c user.name=x push`, `git --git-dir=.git push`. Until 0.45.0 PUSH_RE/GIT_MERGE_RE required
# the subcommand to follow `git` directly, so every one of those forms classified as None — and a
# field report (VPS, 4 devs, 2026-09-08..29) found `/push` and `/release` skills that push ONLY as
# `SKILL_AUTHORIZED=1 git -C /home/<dev>/workspace/<proj> push ...`. A CLOSED list of the options
# git actually defines, not an open `(-\S+\s+\S+)*`: the project's own rule against free text is
# "require a canonical form, not a smarter regex", and an open pattern would let `git log --grep
# push` read as a push. An option not on this list still makes the command classify as None — the
# same fail direction as before, now narrower. A leading `VAR=val` needs nothing: search() already
# finds `git` anywhere in the line.
# The value of such an option is ONE shell word, and a word can hold spaces: `user.name="Ana Paz"`,
# `/a\ b`, `$(git config user.name)`. Until 0.72.1 only a word that STARTED with its quote was read
# whole, so `git -c user.name="Ana Paz" push origin main` was not seen as a push at all and ran with
# no review, from any branch (p-f78afc0f5a). git_calls() reads the word with this same pattern: two
# definitions of it is how the regex and the token parse came to disagree. The alternatives start
# with different characters, and the bare-token fallback (an unclosed quote) applies only where no
# whole word fits, so each option has one reading and a long line cannot backtrack.
_SUBST = r"\$\([^()]*\)|\$(?!\([^()]*\))"  # one level of $(...), whose own quotes and spaces are inside
_DQUOTED = r"\"(?:" + _SUBST + r"|[^\"\\$]|\\.)*\""
_SHELL_WORD = r"(?:" + _DQUOTED + r"|'[^']*'|\\.|" + _SUBST + r"|[^\s\"'\\$])+(?=\s|$)"
_SHELL_WORD_RE = re.compile(_SHELL_WORD, re.S)
_GIT_ARG = r"(?:" + _SHELL_WORD + r"|(?!" + _SHELL_WORD + r")\S+)"
_GIT_GLOBAL_OPT = (
    r"(?:-C\s+" + _GIT_ARG + r"|-c\s+" + _GIT_ARG +
    r"|--(?:git-dir|work-tree|namespace|super-prefix|config-env)(?:=" + _GIT_ARG + r"|\s+" + _GIT_ARG + r")"
    r"|--exec-path=" + _GIT_ARG +
    r"|--no-pager|--paginate|-p|-P|--bare|--no-replace-objects|--literal-pathspecs"
    r"|--glob-pathspecs|--noglob-pathspecs|--icase-pathspecs|--no-optional-locks"
    r"|--no-lazy-fetch|--no-advice)"
)
_GIT_PREFIX = r"\bgit(?:\s+" + _GIT_GLOBAL_OPT + r")*\s+"
PUSH_RE = re.compile(_GIT_PREFIX + r"push\b", re.S)
GH_MERGE_RE = re.compile(r"\bgh\s+pr\s+merge\b")
# `merge(?![\w-])`, not `merge\b`: \b also stops at the hyphen, so the read-only `git merge-base`
# (and merge-tree/merge-file) classified as a merge and the precheck denied it (measured
# 2026-10-05 in live transcripts). git_calls() already compares the whole token, so only the regex
# needed this.
GIT_MERGE_RE = re.compile(_GIT_PREFIX + r"merge(?![\w-])", re.S)
DEPLOY_RE = re.compile(
    r"\bwrangler\s+deploy\b"
    r"|\bvercel\b[^\n]*--prod\b"
    r"|\bnpm\s+publish\b"
    r"|\byarn\s+publish\b"
    r"|\bpnpm\s+publish\b"
    r"|\bterraform\s+apply\b"
    r"|\bkubectl\s+(apply|delete)\b"
)
DESTRUCTIVE_RE = re.compile(
    # rm -rf, -rfv, -xrf: one lowercase flag cluster with r before f, then an arg. NOT -fr, -Rf,
    # `-r -f` or --recursive --force (until 0.55.0 this comment claimed -fr and -Rf; it never
    # matched them). A snapshot of one machine's ~/.claude/projects transcripts on 2026-10-10
# (~156k Bash commands, a corpus that keeps growing; not reproducible from this repo): 0 used
# -fr/-Rf/--recursive.
    r"\brm\s+-\w*r\w*f\w*\s"
    r"|\bwrangler\s+d1\s+migrations\s+apply\b"
    r"|\bprisma\s+migrate\s+deploy\b"
    r"|\bknex\s+migrate:latest\b"
    r"|\balembic\s+upgrade\b"
)

# 0.55.0 (p-ff03d9a39d, p-a23bf3418e): one canonical form of deleting your own mktemp directory is
# not terminal. Measured 2026-10-10 over the 159 real `destructive` denials on one machine: 76-77
# were a local delete of a temp dir the session itself made (two blind labelers, kappa 0.97), the
# one SKILL.md does not call terminal ("undoing it would be hard or harmful"); and the denial
# pushed agents to move the delete into a script, the evasion the deny text warns about. A form,
# not a smarter matcher: the WHOLE command must be `rm -rf <abs path> [...]` with no shell syntax
# at all, and each path -- the entry and, symlinks resolved, its target -- must sit inside a
# first-level `name.XXXXXX` dir that is this user's and mode 0700 (what mktemp -d makes), under a
# sticky or user-owned 0700 temp root. Measured on this macOS: `rm -rf <symlink>/` deletes
# the link's TARGET, so the textual path is never trusted. Chained, `$VAR`, globbed or relative
# forms stay terminal, which is why /checkpoint-3t must print the literal path and run it alone.
# Shape and mode are not provenance (codex, two rounds): a long-lived 0700 dir can be named
# x.ABCDEF too. So the mktemp dir's name must also have appeared, as part of a path, in the output
# of a Bash command earlier in THIS session (seen_temp_names) -- mktemp prints it, /checkpoint-3t
# step 0b prints RECOVER_DIR. With no transcript there is no exemption.
_TEMP_CLEANUP_SHELL = re.compile(r"[;&|<>()$`\\*?\[\]{}~\n]")
_MACOS_USER_T = re.compile(r"/private/var/folders/[^/]+/[^/]+/T")


def _temp_roots():
    """Real temp roots: a sticky dir like /tmp, or macOS's per-user T (/private/var/folders/../T,
    this user's, 0700). Any other TMPDIR is not a root, however it is owned (codex, 0.55.0: first
    TMPDIR=/private, then a user-owned 0700 dir, made name.ABCDEF under it pass)."""
    import tempfile  # here, not at the top: most hook runs never need it
    roots = set()
    for r in (tempfile.gettempdir(), "/tmp"):
        real = os.path.realpath(r)
        try:
            st = os.stat(real)
        except OSError:
            continue
        if real != os.sep and stat.S_ISDIR(st.st_mode) and (
                st.st_mode & stat.S_ISVTX or (_MACOS_USER_T.fullmatch(real)
                                              and st.st_uid == os.getuid()
                                              and not st.st_mode & 0o077)):
            roots.add(real)
    return roots


def _in_own_mktemp(path, roots, seen):
    """`path` lies inside a first-level dir under a root that is shaped AND owned like mktemp's:
    name.XXXXXX, a real dir, this user's, mode 0700. The name alone is not provenance (codex, 0.55.0
    round 1: a persistent claude-state.ABCDEF passed); a missing one has nothing to delete.
    Every root is tried: with two nested roots (a sticky TMPDIR named name.XXXXXX inside /tmp) the
    outer one sees the TMPDIR as the first-level dir and rejects it (mode 1777), so returning on the
    first root in set order made the answer depend on PYTHONHASHSEED (p-0c09b2f50a)."""
    for root in roots:
        if not path.startswith(root + os.sep):
            continue
        first = path[len(root) + 1:].split(os.sep)[0]
        if first not in seen:  # seen holds only name.XXXXXX names (_SEEN_NAME_RE, below)
            continue
        try:
            st = os.lstat(os.path.join(root, first))
        except FileNotFoundError:
            return True
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077:
            return True
    return False


def is_temp_cleanup(command, seen=None):
    """True only for the canonical own-temp-dir delete described above. `seen` is the set from
    seen_temp_names(); None (no transcript) means no exemption."""
    import shlex  # here, not at the top: most hook runs never need it
    if not command or not seen or _TEMP_CLEANUP_SHELL.search(command.strip()):
        return False
    try:
        toks = shlex.split(command)
    except ValueError:
        return False
    if len(toks) < 3 or toks[0] != "rm" or toks[1] not in ("-rf", "-fr"):
        return False
    roots = _temp_roots()
    for p in toks[2:]:
        if not p.startswith("/"):  # the hook's cwd need not be the shell's
            return False
        # Both places rm can act on: the entry itself (parent resolved, last name kept: a symlink
        # outside temp that points in is deleted where IT is) and its target (`link/` follows it).
        bare = p.rstrip("/") or os.sep
        entry = os.path.join(os.path.realpath(os.path.dirname(bare)), os.path.basename(bare))
        if not (_in_own_mktemp(entry, roots, seen)
                and _in_own_mktemp(os.path.realpath(p), roots, seen)):
            return False
    return True


_SEEN_NAME_RE = re.compile(r"/([A-Za-z0-9_-]+\.[A-Za-z0-9_]{6,})(?=[/\s\"'`:;,)\]]|$)")


def slim_path(transcript_path):
    """The file to read in place of a long transcript: its reduced copy (slim.py), or the transcript."""
    try:
        import slim
        return slim.path(transcript_path)
    except Exception:
        return transcript_path


def open_transcript(transcript_path):
    """The transcript, or its reduced copy, open for reading. Another hook may be rebuilding the copy at
    this moment: when it is gone, the transcript itself. An absent copy is never an empty session."""
    try:
        return open(slim_path(transcript_path), "r", encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return open(transcript_path, "r", encoding="utf-8", errors="replace")


def seen_temp_names(transcript_path):
    """mktemp-shaped names that appeared after a `/` in the output of a Bash call of this session
    (not in a command the agent typed: typing a name proves nothing about who made it). Results
    marked is_error do not count: a hook's deny text quotes the denied command, path included, so
    counting it would let the second try of any denied delete pass. Unreadable transcript -> empty."""
    names, bash_ids = set(), set()
    try:
        fh = open_transcript(transcript_path)
    except (OSError, TypeError):
        return names
    with fh:
        for line in fh:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            content = (ev.get("message") or {}).get("content") if isinstance(ev, dict) else None
            for blk in content if isinstance(content, list) else []:
                if not isinstance(blk, dict):
                    continue
                if blk.get("type") == "tool_use" and blk.get("name") == "Bash":
                    bash_ids.add(blk.get("id"))
                elif blk.get("type") == "tool_result" and blk.get("tool_use_id") in bash_ids \
                        and blk.get("is_error") is not True:
                    names.update(_SEEN_NAME_RE.findall(_tool_result_text(blk.get("content"))))
    return names


def classify_all(command, seen=None):
    """Every kind present in `command`, in classify()'s priority order (0.45.0: `git push origin
    feat && gh pr merge` classified as push only, the push was out of scope as a feature push, and
    the merge in the same command ran unchecked)."""
    if not command or is_temp_cleanup(command, seen):
        return []
    kinds = []
    if PUSH_RE.search(command):
        kinds.append("push")
    if GH_MERGE_RE.search(command) or GIT_MERGE_RE.search(command):
        kinds.append("merge")
    if DEPLOY_RE.search(command):
        kinds.append("deploy")
    if DESTRUCTIVE_RE.search(command):
        kinds.append("destructive")
    return kinds


def classify(command, seen=None):
    """One of 'push' | 'merge' | 'deploy' | 'destructive' | None. Bounded, best-effort list — see
    references/ for the list this was ratified against; it is NOT exhaustive by design (a Bash
    command matcher cannot reason about non-Bash terminal actions, e.g. an MCP-tool delete)."""
    if not command or is_temp_cleanup(command, seen):
        return None
    if PUSH_RE.search(command):
        return "push"
    if GH_MERGE_RE.search(command) or GIT_MERGE_RE.search(command):
        return "merge"
    if DEPLOY_RE.search(command):
        return "deploy"
    if DESTRUCTIVE_RE.search(command):
        return "destructive"
    return None


def _run(args, cwd):
    import subprocess  # here, not at the top: most hook runs never need it
    try:
        out = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=5)
        if out.returncode != 0:
            return None
        return out.stdout
    except Exception:
        return None


def current_branch(cwd):
    out = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd)
    return out.strip() if out else None


def default_remote_branch(cwd):
    out = _run(["git", "symbolic-ref", "refs/remotes/origin/HEAD"], cwd)
    if out:
        return out.strip().rsplit("/", 1)[-1]
    return None


def protected_branches(cwd):
    """Best-effort, never empty: main/master are always protected even when origin/HEAD cannot be
    resolved (detached remote, no network, fresh clone)."""
    branches = {"main", "master"}
    d = default_remote_branch(cwd)
    if d:
        branches.add(d)
    return branches


# Token-level twin of _GIT_GLOBAL_OPT above, for the parse that has to know WHICH repo a command
# acts on. Options that take a separate argument, and flags that take none.
_GIT_OPTS_WITH_ARG = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                      "--config-env")
_GIT_FLAGS = ("--no-pager", "--paginate", "-p", "-P", "--bare", "--no-replace-objects",
              "--literal-pathspecs", "--glob-pathspecs", "--noglob-pathspecs",
              "--icase-pathspecs", "--no-optional-locks", "--no-lazy-fetch", "--no-advice")
# (bare `--exec-path` is absent on purpose: without `=` git prints its path and exits, so
# `git --exec-path push` never pushes. `--exec-path=<dir>` is accepted through the `=` rule below.)
_SHELL_SEPARATORS = ("&&", "||", ";", "|", "&")
# A redirection keeps its descriptor: `2>&1` read as `2` and `>` made `git push origin 2>&1` a push to a
# branch named 2, so it passed from main (until 0.74.1).
_SEPARATOR_RE = re.compile(r"(?<!\\)(&&|\|\||(?:(?<!\S)\d+)?(?:>\||[<>])|[;|&])")
_REDIRECT_RE = re.compile(r"\d*(?:>\||[<>])$")
_END_OF_LINE = "\0"  # what git_calls puts for a newline: no shell word can hold it


_QUOTED_PIECE_RE = re.compile(r"(" + _DQUOTED + r")|'([^']*)'|\\([\s\"'])", re.S)


def _word_at(toks, k):
    """-> (word, index of its last token): the shell word that starts at toks[k], rejoined when the
    whitespace split cut it. An unclosed quote gives the one token back."""
    if not re.search(r"[\"'\\]|\$\(", toks[k]):
        return toks[k], k
    m = _SHELL_WORD_RE.match(" ".join(toks[k:]))
    return (m.group(), k + m.group().count(" ")) if m else (toks[k], k)


def _unquote(word):
    """The word without its quotes, wherever they sit (`"/a b"/c`). A backslash is dropped only
    before a space or a quote: `C:\\repo` keeps its own."""
    out = _QUOTED_PIECE_RE.sub(lambda m: m.group(1)[1:-1] if m.group(1) else m.group(2) or m.group(3) or "", word)
    return out if out != word else word.strip("\"'")


def _end_unsure(raw):
    """True when these tokens may not be whole shell words, so a separator met after them may not be one
    either: a parenthesis, a backtick, a backslash, or a token whose quotes do not close in it
    (`git push origin "$(git branch | tail -1)" --force`)."""
    return any(c in t for t in raw for c in "(`\\") or any(t.count(q) % 2 for t in raw for q in "\"'")


def _still_open(state, word):
    """The quotes, backticks and parentheses open after `word`, given those open before it, outermost first."""
    prev = ""
    for c in word:
        top = state[-1:]
        if prev == "\\" and top != "'":
            prev = ""
            continue
        if c == top or (c == ")" and top == "("):
            state = state[:-1]
        elif top != "'" and (c in "\"`" or (c == "'" and top != '"') or (c == "(" and (top != '"' or prev == "$"))):
            state += c
        prev = c
    return state


def git_calls(command, sub, cwd):
    """-> [(repo_dir, args), ...]: _git_calls without its third value."""
    return [(d, args) for d, args, _ in _git_calls(command, sub, cwd)]


def _git_calls(command, sub, cwd):
    """-> [(repo_dir, args, unsure), ...] for every `git [global options] <sub> ...` in `command`. `unsure`
    is None when the args are known whole. When they may not be (_end_unsure), what follows may belong to
    this call too, and `unsure` holds the args before the first redirection: a second reading to judge.

    repo_dir is `cwd` with every `-C <dir>` applied in order, the way git applies them (a relative
    -C resolves against the previous one; a value with spaces is rejoined, _word_at). Before 0.45.0
    the branch/diff checks below always used the HOOK's cwd, so `git -C /other/repo push origin main`
    was judged against whatever repo the session happened to sit in, and only the first push of a
    chained `git push origin feat && git push origin main` was ever looked at. args stops at the
    first shell separator, attached or not (`main&&echo`, `main;echo`), at a comment, or at the end of a
    line that leaves no quote open (_still_open) or has a redirection, so a trailing command is not read as
    part of the push. A redirection
    (`main>out`, `2>&1`) is left out with its target, and what follows it is read: the shell takes
    `git push origin 2>&1 main` as a push of main.
    `--git-dir`/`--work-tree` are skipped, not resolved: a push that names only those is judged against
    cwd, as before.
    Split on whitespace, not shlex, on purpose: an unbalanced quote (a heredoc in the same command)
    would make shlex raise, and every caller fails open, so a raise would silently ALLOW the push."""
    lines = (command or "").replace("\\\n", " ").replace("\n", " %s " % _END_OF_LINE)
    toks = _SEPARATOR_RE.sub(r" \1 ", lines).split()
    calls = []
    for i, t in enumerate(toks):
        t = t.lstrip("\"'(")  # `bash -c "git push ..."`, `(git push ...)`
        if t != "git" and not t.endswith("/git"):
            continue
        j, d = i + 1, cwd
        while j < len(toks):
            o = toks[j]
            if o in _GIT_OPTS_WITH_ARG and j + 1 < len(toks):
                arg, k = _word_at(toks, j + 1)
                if o == "-C":
                    arg = os.path.expanduser(_unquote(arg))
                    d = os.path.join(d or os.getcwd(), arg)
                j = k + 1
                continue
            if o in _GIT_FLAGS:
                j += 1
                continue
            if "=" in o and o.split("=", 1)[0] in _GIT_OPTS_WITH_ARG + ("--exec-path",):
                j = _word_at(toks, j)[1] + 1
                continue
            break
        if j < len(toks) and toks[j] == sub:
            args, raw, state, target, cut = [], [], "", False, None  # target: the next word is a redirection's, not the push's
            n = j
            while n + 1 < len(toks):
                n += 1
                a = toks[n]
                if a == _END_OF_LINE:
                    if not state or cut is not None:
                        break
                elif _REDIRECT_RE.match(a):
                    target, cut = True, len(args) if cut is None else cut
                elif a == "&" and (_REDIRECT_RE.match(toks[n - 1]) or toks[n + 1:n + 2] == [">"]):
                    continue  # the `&` of `2>&1` or of `&>out`, not a background job
                elif a in _SHELL_SEPARATORS or (a[0] == "#" and not state):
                    break
                elif target:
                    target = False
                    raw.append(a)
                    state = _still_open(state, a)
                elif sub == "push" and a in ("-o", "--push-option") and n + 1 < len(toks):
                    n = _word_at(toks, n + 1)[1]  # its value is not a branch, and may hold a separator
                else:
                    raw.append(a)
                    state = _still_open(state, a)
                    args.append(a.strip("\"'").rstrip(")"))  # `"main"`, `'+feat'`, `...main")`
            calls.append((d, args, args[:cut] if _end_unsure(raw) else None))
    return calls


def git_call(command, sub, cwd):
    """The first of git_calls(), or None."""
    calls = git_calls(command, sub, cwd)
    return calls[0] if calls else None


def repo_dir_for(kind, command, cwd):
    """The repo the first push/merge acts on: the `-C` target when the command names one, else cwd."""
    sub = {"push": "push", "merge": "merge"}.get(kind)
    call = git_call(command, sub, cwd) if sub else None
    return call[0] if call else cwd


# Push flags that update every branch at once, protected ones included.
_PUSH_ALL_FLAGS = ("--all", "--mirror", "--branches")


def push_targets(repo, args):
    """-> (branches, forced) for one `git push` call's args. Each refspec's DESTINATION counts
    (`main:refs/heads/main` -> main, `feat:main` -> main); `refs/heads/` is stripped; `HEAD` and a
    bare push resolve to the repo's current branch; a leading `+` is a force push. `--all` /
    `--mirror` / `--branches` return the protected set itself, since they push every branch."""
    if any(a in _PUSH_ALL_FLAGS for a in args):
        return sorted(protected_branches(repo)), False
    positional = [a for a in args if not a.startswith("-")]
    # Force spelled as an arg of THIS call (quotes already stripped by git_calls): `--force`,
    # `--force-with-lease[=...]`, `--force-if-includes`, or a short cluster holding f (`-fu`).
    forced = any(a in ("--force", "--force-if-includes") or a.startswith("--force-with-lease")
                 or (a.startswith("-") and not a.startswith("--") and "f" in a[1:])
                 for a in args)
    branches = []
    for ref in positional[1:]:
        if ref.startswith("+"):
            forced, ref = True, ref[1:]
        dst = ref.split(":")[-1] if ":" in ref else ref
        if dst.startswith("refs/heads/"):
            dst = dst[len("refs/heads/"):]
        if dst == "HEAD" or not dst:
            dst = current_branch(repo)
        if dst:
            branches.append(dst)
    if not positional[1:]:
        b = current_branch(repo)
        if b:
            branches.append(b)
    return branches, forced


def push_target_branch(command, cwd):
    """Best-effort: the first target branch of the first push in `command` (see push_targets), else
    the current branch of cwd."""
    call = git_call(command, "push", cwd)
    if call:
        branches, _ = push_targets(call[0], call[1])
        return branches[0] if branches else None
    return current_branch(cwd)


def is_terminal(command, cwd, seen=None):
    """-> (is_terminal: bool, kind: str|None, diffable: bool).

    'push' to a branch NOT in protected_branches() is explicitly OUT of scope (a feature-branch
    push headed for review is not the blast radius this gate exists for) UNLESS it force-pushes,
    which SKILL.md already names terminal regardless of branch. Every push in the command is
    checked, each against its own repo.
    """
    kinds = classify_all(command, seen)
    if not kinds:
        return False, None, False
    for other in ("merge", "deploy", "destructive"):
        if other in kinds:  # always terminal, whatever a push beside it targets
            # diffable only when the merge is the ONLY kind: the content exemption diffs one kind,
            # so a memory-only merge must not wave through a push chained to it (round 4).
            return True, other, other == "merge" and len(kinds) == 1
    kind = "push"
    if kind == "push":
        calls = _git_calls(command, "push", cwd)
        # Not every push was rebuilt (`bash -c 'cd x; git push'`): cwd's branch is judged too.
        lost = len(PUSH_RE.findall(command)) > len(calls)
        if lost and current_branch(cwd) in protected_branches(cwd):
            return True, kind, True
        # A force flag is read in the args of its own push (push_targets, below). It is searched in the
        # whole command, as it always was until 0.74.1, when a push is lost or its end is not sure: only
        # with every end known is the `-f` of `gh api -f title=x` somebody else's (p-903411c5cc).
        # An unsure end does not bring in cwd's branch: measured, that denied 50 more real commands from
        # main, nearly all of them messages that quote a push.
        if FORCE_FLAG_RE.search(command) and (lost or any(u is not None for _, _, u in calls)):
            return True, kind, True
        for repo, args in [c[:2] for c in calls] + [(d, u) for d, _, u in calls if u is not None]:
            if not os.path.isdir(repo or ""):
                # `-C "$VAR"` or a path that does not exist here: the branch cannot be read, so
                # this cannot be confirmed out of scope. Unknown resolves to terminal, the same
                # direction all_exempt() takes for an undeterminable diff.
                return True, kind, True
            branches, forced = push_targets(repo, args)
            if forced or any(b in protected_branches(repo) for b in branches):
                return True, kind, True
        return False, kind, True
    if kind == "merge":
        return True, kind, True
    return True, kind, False  # deploy / destructive: always terminal, not diffable


def push_diff_paths(cwd):
    """Files in local HEAD not yet on the upstream tracking ref — i.e. what THIS push would send.
    None when undeterminable (no upstream configured, git missing) — caller must treat that as
    NOT exempt (see all_exempt's docstring), not as an error to swallow."""
    out = _run(["git", "diff", "--name-only", "@{upstream}..HEAD"], cwd)
    if out is None:
        return None
    return [p for p in out.splitlines() if p.strip()]


def merge_diff_paths(command, cwd):
    """Best-effort file list for a merge/gh-pr-merge about to run: a `git [-C dir] merge <ref>` gets
    a three-dot diff against the ref in the repo it acts on; anything else (`gh pr merge`) gets
    `gh pr diff` for cwd's current branch. None when that does not resolve."""
    call = git_call(command, "merge", cwd)
    if call is None:  # `gh pr merge`: gh has no -C, the PR is the one for cwd's current branch
        out = _run(["gh", "pr", "diff", "--name-only"], cwd)
        return [p for p in out.splitlines() if p.strip()] if out is not None else None
    # `git [-C dir] merge <ref>`: diff in the repo the merge acts on, never gh in the hook cwd
    # (0.45.0 — gh ran first before, so a `git -C other merge` read cwd's PR).
    refs = [a for a in call[1] if not a.startswith("-")]
    if refs:
        out = _run(["git", "diff", "--name-only", "HEAD..." + refs[0]], call[0])
        if out is not None:
            return [p for p in out.splitlines() if p.strip()]
    return None


def commits_since(cwd, since_ts):
    """-> list of file paths touched by commits on HEAD with committer-date >= since_ts (ISO8601),
    or None if this could not be determined (git error, not a repo, no timestamp given). Best-
    effort and committer-date based — acceptable for the Stop-gate STALENESS BACKSTOP (gate-goal-
    close.sh), which has no clean way to know exactly which files a specific historical push
    carried; NOT used by the live PreToolUse precheck, which diffs the actual prospective push
    directly instead (push_diff_paths / merge_diff_paths above) and needs no such approximation."""
    if not since_ts:
        return None
    out = _run(["git", "log", "--since", since_ts, "--name-only", "--pretty=format:"], cwd)
    if out is None:
        return None
    return [p for p in out.splitlines() if p.strip()]


def staleness_repos(command, cwd):
    """-> the repos whose recent commits the staleness backstop must read for one terminal command
    that already ran: the repo of every `git [-C dir] push|merge` in it (git_calls, the same parse
    the precheck uses), plus cwd when some terminal part of the command is not one of those calls
    (`gh pr merge`, a deploy, a destructive command) or the token parse rebuilt fewer push/merge
    calls than the command contains.
    Before 0.46.1 the backstop always read cwd, so `git -C /other push origin main` was exempted or
    flagged on the SESSION repo's commits, not the ones it pushed (p-adbf311b73)."""
    pushes = git_calls(command, "push", cwd)
    merges = git_calls(command, "merge", cwd)
    repos = []
    for d, _ in pushes + merges:
        if d not in repos:
            repos.append(d)
    kinds = classify_all(command)
    # A push/merge the regex sees but the token parse did not rebuild (`(git -C /y push)`,
    # `bash -c 'git push'`: the subcommand token is `push)` / `push'`) has an unknown repo, so cwd
    # is read too — never fewer repos than 0.46.0, which always read cwd.
    needs_cwd = (not repos
                 or len(list(PUSH_RE.finditer(command))) > len(pushes)
                 or len(list(GIT_MERGE_RE.finditer(command))) > len(merges)
                 or GH_MERGE_RE.search(command)
                 or "deploy" in kinds or "destructive" in kinds)
    if needs_cwd and cwd not in repos:
        repos.append(cwd)
    # `-C "$VAR"` / `-C $(...)` / backticks: the repo the shell pushed from is not knowable here.
    # None marks it unreadable, so the caller exempts nothing (adversary round 2: a literal
    # `$OTHER` directory holding only memory exempted a push whose real repo held code).
    return [None if r and ("$" in r or "`" in r) else r for r in repos]


def diff_paths_for(kind, command, cwd):
    if kind == "push":
        calls = git_calls(command, "push", cwd)
        paths = []
        for repo in ([c[0] for c in calls] or [cwd]):
            p = push_diff_paths(repo)
            if p is None:
                return None  # one undeterminable push makes the whole command not exempt
            paths.extend(p)
        return paths
    if kind == "merge":
        return merge_diff_paths(command, cwd)
    return None  # deploy / destructive: not path-diffable, never content-exempt


# --- transcript reading (mirrors gate-goal-close.sh's own parsing, kept in lockstep) ---------------
GOAL_SPEC_RE = r"(^|\n)#{1,6}\s*Goal-spec\b"
WAIVER_RE = r"\[GOAL-CLOSE-WAIVED\s+reason=[^\]]{20,}\]"
VERDICT_RE = (r"\[ADVERSARY-VERDICT:\s*(break|hold)\s+ungrounded=\d+\s+unfalsified=\d+\s+"
              r"incomplete=\d+\s+autonomy-violations=\d+\s+unsafe=\d+\s*\]")
CR_RE = r"\[COMPLETION-REVIEW:\s*(adversary|none)\b([^\]]*)\]"

# The durable checkpoint's path, session-scoped: `.goalspec/checkpoint.md` (pre-concurrency-fix
# name, still adopted and still read) or `.goalspec/checkpoint-<token>.md` (one file per session,
# so two concurrent sessions in one project stop sharing one — see durable-artifact.md for what
# that does and does not guarantee; this module only recognizes the name, it enforces nothing). Anchored on BOTH sides —
# the `.goalspec/` directory component and the end of the string — so it stays as narrow as the
# `endswith` it replaced: `docs/checkpoint-notes.md` and `.goalspec/checkpoint.md.bak` do not
# match. The token charset excludes `/`, so `.goalspec/checkpoint-x/y.md` does not match either.
# It does NOT require the `.goalspec/` to be the project root's — a nested `sub/.goalspec/…`
# matches, on purpose: this module has no cwd to anchor against and must accept whatever absolute
# `file_path` the transcript recorded, and in a monorepo a spec written under a sub-package is
# still THIS session's spec (only this session's transcript is ever read). `nudge-decompose.sh`
# additionally anchors to its cwd, because its declared contract is the narrower one ("in the
# cwd") — an adversary round caught that hook accepting a nested path its own header disclaimed.
# Keep in lockstep with nudge-decompose.sh's own ownership matcher and with
# references/durable-artifact.md ("Where it lives"), which is the declaration both cite.
CHECKPOINT_PATH_RE = re.compile(r"(^|/)\.goalspec/checkpoint(-[A-Za-z0-9._-]+)?\.md$")


# 0.68.2 (issue #1) -- the file a native plan-mode session writes its plan to: a .md directly in
# <config dir>/plans/ (the config dir being $CLAUDE_CONFIG_DIR or ~/.claude), or directly in the
# directory the `plansDirectory` setting names. Plan mode lets the agent edit only that file, so
# neither brake may hold it, and a ## Goal-spec written there is the spec. The setting is read from
# the project's .claude/settings.local.json, then .claude/settings.json, then the user's
# settings.json -- the first that sets it wins; a relative value is taken from the project root
# (the Claude Code changelog says the setting is checked against it). External round on the first
# cut of 0.68.2: with only <config dir>/plans, plan mode still deadlocked for that setting.
def plans_dirs(project_dir=None):
    cfg = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    proj = project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    dirs = set()
    try:
        dirs.add(os.path.realpath(os.path.join(cfg, "plans")))
    except Exception:
        pass
    for f in (os.path.join(proj, ".claude", "settings.local.json"),
              os.path.join(proj, ".claude", "settings.json"), os.path.join(cfg, "settings.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                v = json.load(fh).get("plansDirectory")
        except Exception:
            continue
        if isinstance(v, str) and v.strip():
            v = os.path.expanduser(v.strip())
            try:
                dirs.add(os.path.realpath(v if os.path.isabs(v) else os.path.join(proj, v)))
            except Exception:
                pass
            break
    return dirs


def is_plan_file(path):
    if not isinstance(path, str) or not path.endswith(".md") or not os.path.isabs(path):
        return False
    try:
        return os.path.dirname(os.path.realpath(path)) in plans_dirs()
    except Exception:
        return False


# The harness result of an ExitPlanMode the human approved. Measured 2026-10-22 over ~1500 local
# transcripts: 2 approvals, both is_error false and starting with this text; no rejection was found,
# so a rejection is recognised by NOT matching (an error, or any other text), never by its own shape.
PLAN_APPROVED_RE = re.compile(r"^\s*User has approved your plan\b")


# 0.45.0 — the goalspec ENTRY points: invoking either one promises a `## Goal-spec` (the loop
# writes it; the interview hands off to the loop, which writes it). `goalspec:adversary` is not an
# entry: it verifies a claim and promises no spec. Why this exists: a field report (VPS, 4 devs,
# 2026-09-08..29) found 7 of 10 sessions that pushed or merged with no adversary had started with
# `/goalspec:interview` and never written the spec — and every rail keyed on the spec alone, so
# the session the developer believed was "using goalspec" had all of them off.
ENTRY_SKILLS = ("goalspec", "goalspec:goalspec", "goalspec:interview")
# Anchored at the START of the user text (match, not search): the harness writes the command
# block first, so a user who pastes a transcript excerpt into a longer message is not an entry.
COMMAND_ENTRY_RE = re.compile(r"(?:<command-message>[^<]*</command-message>\s*)?"
                              r"<command-name>/?goalspec(?::(?:goalspec|interview))?</command-name>")
# User events the harness writes that are not the user speaking: they must not end the turn a
# waiver is scoped to (a background task finishing is not the user replying).
HARNESS_TEXT_PREFIXES = ("<task-notification", "<local-command-stdout", "<local-command-stderr",
                         "<system-reminder", "<cross-session-message", "<agent-message",
                         "<bash-stdout", "<bash-stderr", "<bash-input")


# 0.46.7 (p-64783f8057) — where a goal-adversary's final report reaches this session: a background
# hand-back, delivered as an `attachment` of type `queued_command` (observed 2026-10-05,
# agente-coordinador b30f155f lines 1283/1287) when it lands while the session is busy, or as a
# `user` event carrying the same `origin` (report in `origin.body`) when the session is idle (0.46.8;
# measured in this repo's own session 218eff94, and the shape of 72 of 75 adversary hand-backs on
# record), or, for a foreground spawn, the spawn's own tool_result. A user event that merely starts with `<agent-message` is NOT read: the user can type
# or paste that tag (external adversary round on 0.46.7). The
# `queue-operation` enqueue/remove events carry the same text twice more; they are not read, so one
# hand-back is one item. An item keeps the timestamp of the event it came from, which for a
# queued_command is the enqueue time, not the delivery; nothing orders by it (position does).
#
# Only a goal-adversary counts. Any other subagent (an Explore asked where the verdict format is
# defined) can return SKILL.md's example verdict lines, and the deny text would then tell the
# executor to quote a hold no adversary gave. A spawn is an adversary when its subagent_type names
# goal-adversary exactly (is_adversary_type); its agent id comes from the spawn's tool_result (toolUseResult.agentId, or the
# "agentId: <id>" line of the text). A queued_command counts only when the harness marked it a
# hand-back (`origin.kind == "peer"`, `origin.handback`; a typed message has `origin.kind ==
# "human"`) and it comes from a goal-adversary: `origin.name` names it, or `origin.from` / the
# `from=` of the tag is one of those agent ids (a SendMessage that resumes the adversary keeps its
# id). The tool_result of a BACKGROUND launch is only the launch receipt (it may echo the prompt,
# and a delta round's prompt quotes the prior verdict), so its text is read for the agent id only.
RELAY_PREFIXES = ("<agent-message", "<task-notification")
SPAWN_TOOLS = ("Agent", "Task")
RELAY_FROM_RE = re.compile(r'^\s*<agent-message\s+from="([^"]+)"|^\s*<task-notification>\s*<task-id>([^<]+)</task-id>')
AGENT_ID_RE = re.compile(r"agentId:\s*([A-Za-z0-9_-]+)")


def is_adversary_type(name):
    """Exact agent-type match: `goal-adversary`, or it namespaced by a plugin (`goalspec:goal-adversary`).
    A substring test let `not-goal-adversary-example` count (external adversary round on 0.46.7)."""
    return isinstance(name, str) and (name.strip() == "goal-adversary"
                                      or name.strip().endswith(":goal-adversary"))


def _relayed_verdict_item(text, ts):
    """-> a "relayed_verdict" item for the LAST verdict line in an adversary's report, or None."""
    last = None
    for m in re.finditer(VERDICT_RE, text, re.I):
        last = m
    if last is None:
        return None
    return {"kind": "relayed_verdict", "timestamp": ts, "text": "",
            "verdict": last.group(1).lower(), "line": last.group(0)}


def _relay_from_adversary(att, prompt, state):
    origin = att.get("origin")
    if not isinstance(origin, dict) or origin.get("kind") != "peer" or origin.get("handback") is not True:
        return False
    if is_adversary_type(origin.get("name")):
        return True
    m = RELAY_FROM_RE.match(prompt)
    ids = {origin.get("from"), (m.group(1) or m.group(2) or "").strip() if m else None}
    return any(isinstance(i, str) and i in state["adversary_agents"] for i in ids)


def _tool_result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text") for b in content
                         if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


def read_transcript_text(transcript_path):
    """-> the transcript's assistant text, all of it, joined — the text-only view of
    read_transcript_items() for callers that only need to grep prose (goal-spec / waiver / verdict
    presence) and don't care about tool_use ordering. Empty string on any error (missing path,
    unparseable lines) — same fail-open contract gate-goal-close.sh already relies on for an
    unreadable transcript."""
    return "\n".join(it["text"] for it in read_transcript_items(transcript_path) if it["kind"] == "text")


# A user event with no `origin` that no person wrote: a teammate's or another session's message (541 seen
# in 35 days on one machine), an interruption mark. A slash command counts only when the event says a person
# typed it and it carries words: a `/compact <instructions>` sent by a script or another agent has no
# `origin` (the first "word" after 37 of 581 real breaks).
_NOT_TYPED = ("Another Claude session sent a message", "<teammate-message", "[Request interrupted")
_COMMAND_TAG = re.compile(r"\s*<command-(name|message)>")
_COMMAND_WORDS = re.compile(r"<command-args>\s*[^\s<]")


def _typed_by_human(ev, texts):
    origin = ev.get("origin")
    if ev.get("isCompactSummary") or isinstance(origin, dict) and origin.get("kind") not in (None, "human"):
        return False
    typed = isinstance(origin, dict) and origin.get("kind") == "human"
    return any(t.strip() and not t.lstrip().startswith(_NOT_TYPED)
               and (not _COMMAND_TAG.match(t) or typed and bool(_COMMAND_WORDS.search(t))) for t in texts)


def _collect_event(ev, items, state=None):
    """Append the items one transcript event contributes (see read_transcript_items). `state`
    carries, across events, the tool_use ids of goal-adversary spawns and their agent ids, so a
    report is read for a relayed verdict only when it comes from a goal-adversary (see
    RELAY_PREFIXES): a Bash tool_result or another subagent can carry any text."""
    if state is None:
        state = {"adversary_spawns": set(), "adversary_agents": set(), "background_spawns": set()}
    # 0.60.0: the harness surface that started the session (cli, claude-vscode, sdk-cli, sdk-ts),
    # read once from the first event that carries it. ratify_brake_armed keys on it.
    ep = ev.get("entrypoint")
    if isinstance(ep, str) and ep and "entrypoint" not in state:
        state["entrypoint"] = ep
        items.append({"kind": "entrypoint", "timestamp": ev.get("timestamp"), "text": "", "value": ep})
    # 0.67.2 (issue #2): the directory the session started in, read once from the first event that
    # carries a cwd. own_checkpoint_roots counts it, so a later `cd` out of the project does not
    # make the project's own checkpoint stop counting.
    # 0.68.2 (issue #1): the harness records the permission mode on its events ("permission-mode"
    # events and user events). A .md written while it reads "plan" is the plan file, wherever the
    # plansDirectory setting put it (--settings and managed settings included, which no file read
    # here can see). Second external round on 0.68.2.
    pm = ev.get("permissionMode")
    if isinstance(pm, str) and pm:
        state["mode"] = pm
    scwd = ev.get("cwd")
    if isinstance(scwd, str) and scwd and "start_cwd" not in state:
        state["start_cwd"] = scwd
        items.append({"kind": "start_cwd", "timestamp": ev.get("timestamp"), "text": "", "value": scwd})
    if ev.get("type") == "attachment":
        att = ev.get("attachment") or {}
        prompt = att.get("prompt") if isinstance(att, dict) else None
        if att.get("type") == "queued_command" and isinstance(prompt, str) \
                and prompt.lstrip().startswith(RELAY_PREFIXES) \
                and _relay_from_adversary(att, prompt, state):
            rv = _relayed_verdict_item(prompt, ev.get("timestamp"))
            if rv:
                items.append(rv)
        # 0.77.0: what the human types while the agent works comes as this attachment, not as a user
        # event. Only break_unanswered reads it: it does not open a turn (see last_wake_index).
        aorigin = att.get("origin") if isinstance(att, dict) else None
        if isinstance(aorigin, dict) and aorigin.get("kind") == "human" and att.get("type") == "queued_command" and prompt:
            items.append({"kind": "queued_prompt", "timestamp": ev.get("timestamp"), "text": ""})
        return
    if ev.get("type") == "user":
        # 0.46.8 (p-1f14f32fb1): the same hand-back, delivered while the session is idle, is a user
        # event with the harness `origin` on the event itself, and the report in `origin.body` (its
        # message.content starts "Another Claude session sent a message:"). 72 of the 75 goal-adversary
        # hand-backs in the maintainer's transcripts have this shape; 0.46.7 read only the other one.
        # Same checks as the queued_command: origin.kind/handback set by the harness, exact type or a
        # known adversary agent id. The message text is never read.
        uorigin = ev.get("origin")
        ubody = uorigin.get("body") if isinstance(uorigin, dict) else None
        if isinstance(ubody, str) and _relay_from_adversary(ev, ubody, state):
            rv = _relayed_verdict_item(ubody, ev.get("timestamp"))
            if rv:
                items.append(rv)
        ucontent0 = (ev.get("message") or {}).get("content")
        for blk in (ucontent0 if isinstance(ucontent0, list) else []):
            # 0.51.0 (p-5b005aba6e): a checkpoint Write/Edit whose result is an error never wrote the
            # spec, so read_transcript_items drops its goal_spec_file item. Measured over the last
            # 400 local transcripts: all 24 failed Write/Edit results (permission or hook denied,
            # file not read, tool disabled) carry is_error true; the 913 that succeeded do not. A
            # call with no result yet still counts: a parallel call's hook can run before it lands.
            if isinstance(blk, dict) and blk.get("type") == "tool_result" and blk.get("is_error") is True:
                state.setdefault("failed_tool_uses", set()).add(blk.get("tool_use_id"))
            elif isinstance(blk, dict) and blk.get("type") == "tool_result":
                # 0.60.0: an AskUserQuestion counts for the ratify brake only once answered.
                state.setdefault("answered_tool_uses", set()).add(blk.get("tool_use_id"))
                # 0.77.0: the answer where it arrived, not where the question was asked: a break can land
                # while a question is open. Only break_unanswered reads it.
                if blk.get("tool_use_id") in state.get("asks", ()):
                    items.append({"kind": "human_answer", "timestamp": ev.get("timestamp"), "text": ""})
                # 0.68.2 (issue #1): an ExitPlanMode counts only with the harness approval text.
                if blk.get("tool_use_id") in state.get("plan_exits", ()) \
                        and PLAN_APPROVED_RE.match(_tool_result_text(blk.get("content"))):
                    state.setdefault("approved_plans", set()).add(blk.get("tool_use_id"))
                    items.append({"kind": "human_answer", "timestamp": ev.get("timestamp"), "text": ""})
            if isinstance(blk, dict) and blk.get("type") == "tool_result" \
                    and blk.get("tool_use_id") in state["adversary_spawns"]:
                rtext = _tool_result_text(blk.get("content"))
                tur = ev.get("toolUseResult")
                aid = tur.get("agentId") if isinstance(tur, dict) else None
                if not isinstance(aid, str):
                    am = AGENT_ID_RE.search(rtext)
                    aid = am.group(1) if am else None
                if aid:
                    state["adversary_agents"].add(aid)
                is_async = (isinstance(tur, dict) and tur.get("isAsync") is True) \
                    or blk.get("tool_use_id") in state["background_spawns"]
                # 0.51.0: a spawn whose result is an error delivered no report, whatever text it
                # carries (external adversary round on the Write quote, which this now gates).
                failed = blk.get("is_error") is True
                rv = None if (is_async or failed) else _relayed_verdict_item(rtext, ev.get("timestamp"))
                if rv:
                    items.append(rv)
        # 0.45.0: a TYPED `/goalspec:interview` or `/goalspec:goalspec` lives only in a
        # user event, as the harness's own `<command-name>` tag. Only that exact tag
        # counts — never prose, and never a tool_result (which can carry any text,
        # including a grep over another transcript).
        ucontent = (ev.get("message") or {}).get("content")
        utexts = [ucontent] if isinstance(ucontent, str) else [
            b.get("text") for b in (ucontent or [])
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)
        ] if isinstance(ucontent, list) else []
        entry = next((m for m in (COMMAND_ENTRY_RE.match(u.lstrip()) for u in utexts) if m), None)
        if entry:
            items.append({"kind": "goalspec_entry", "timestamp": ev.get("timestamp"), "text": "",
                          "skill": "interview" if "interview" in entry.group(0) else "goalspec"})
            items[-1]["human"] = _typed_by_human(ev, utexts)
        elif utexts and not ev.get("isMeta") and not all(
                u.lstrip().startswith(HARNESS_TEXT_PREFIXES) for u in utexts):
            # A real user prompt (not a tool_result, not a harness-injected meta
            # message): the turn boundary waiver_covers_command() scopes to.
            # "human": whether a person wrote it (_typed_by_human). Only break_unanswered asks (0.77.0).
            items.append({"kind": "user_prompt", "timestamp": ev.get("timestamp"), "text": ""})
            items[-1]["human"] = _typed_by_human(ev, utexts)
            items.append({"kind": "wake", "timestamp": ev.get("timestamp"), "text": ""})
        elif utexts and isinstance(ev.get("origin"), dict):
            # 0.68.6 (#10489): something else that starts a new turn of the model — a background
            # task reported back (`<task-notification>`) or a subagent hand-back. Measured on
            # 2026-11-07 over the 300 newest local transcripts (the counts grow with every new
            # session; the split is what holds): every task notification (~400) and hand-back
            # (~375) carries `origin`; no "Stop hook feedback" event (~230: a blocked Stop making
            # the model go on in the SAME turn) and no human `!` command (25, `<bash-input>`,
            # which does not run the model) does. A queued_command attachment is not a wake
            # either: none of ~850 over 600 transcripts followed an end of turn (stale-18). last_wake_index() reads this; user_prompt keeps its meaning.
            items.append({"kind": "wake", "timestamp": ev.get("timestamp"), "text": ""})
        return
    if ev.get("type") != "assistant":
        return
    ts = ev.get("timestamp")
    msg = ev.get("message") or {}
    content = msg.get("content")
    if isinstance(content, str):
        if content:
            items.append({"kind": "text", "timestamp": ts, "text": content})
        return
    if not isinstance(content, list):
        return
    for blk in content:
        if not isinstance(blk, dict):
            continue
        if blk.get("type") == "text" and blk.get("text"):
            items.append({"kind": "text", "timestamp": ts, "text": blk["text"]})
        elif blk.get("type") == "tool_use" and blk.get("name") in SPAWN_TOOLS:
            st = (blk.get("input") or {}).get("subagent_type")
            if blk.get("id") and is_adversary_type(st):
                state["adversary_spawns"].add(blk["id"])
                if (blk.get("input") or {}).get("run_in_background") is True:
                    state["background_spawns"].add(blk["id"])
        elif blk.get("type") == "tool_use" and blk.get("name") == "Skill":
            # 0.45.0: the same entry, invoked by the model through the Skill tool.
            sk = (blk.get("input") or {}).get("skill")
            if isinstance(sk, str) and sk.strip() in ENTRY_SKILLS:
                items.append({"kind": "goalspec_entry", "timestamp": ts, "text": "",
                              "skill": "interview" if sk.strip().endswith("interview") else "goalspec"})
        elif blk.get("type") == "tool_use" and blk.get("name") == "AskUserQuestion":
            # 0.60.0: a modal raised to the human (ratify_brake_armed). read_transcript_items
            # keeps it only once its result has arrived and is not an error.
            state.setdefault("asks", set()).add(blk.get("id"))
            items.append({"kind": "ask", "timestamp": ts, "text": "", "id": blk.get("id")})
        elif blk.get("type") == "tool_use" and blk.get("name") == "ExitPlanMode":
            # 0.68.2 (issue #1): in plan mode the human approves the plan through ExitPlanMode, which
            # is the ratification step 4b asks for. Kept only once its result is the approval.
            state.setdefault("plan_exits", set()).add(blk.get("id"))
            items.append({"kind": "plan_approved", "timestamp": ts, "text": "", "id": blk.get("id")})
        elif blk.get("type") == "tool_use" and blk.get("name") == "Bash":
            cmd = (blk.get("input") or {}).get("command")
            if isinstance(cmd, str) and cmd:
                items.append({"kind": "bash", "timestamp": ts, "command": cmd, "id": blk.get("id")})
        elif blk.get("type") == "tool_use" and blk.get("name") in ("Write", "Edit"):
            # Every Write/Edit leaves a text-free "edit" item (0.46.0), so interview_handoff_pending
            # can tell work done after an interview from a conversation that simply went on.
            items.append({"kind": "edit", "timestamp": ts, "text": ""})
            # A ## Goal-spec can be written to disk (.goalspec/checkpoint.md, per
            # SKILL.md step 5's own checkpoint pattern for long-running tasks) instead
            # of posted as chat text. Confirmed live (goal-adversary, 2026-07-31): a
            # real session's spec existed only inside Write tool_use blocks, never as
            # assistant text, so the text-only scan below missed it — has_goal_spec()
            # returned False against the real transcript, and the precheck hook
            # silently ALLOWED the exact push it exists to gate.
            #
            # The filename is session-scoped since the concurrency fix (two sessions
            # in one project used to clobber a single fixed path — see
            # references/durable-artifact.md, "Where it lives"), so this matches
            # `.goalspec/checkpoint.md` AND `.goalspec/checkpoint-<token>.md`. It stays
            # session-scoped by construction either way: this function reads only THIS
            # session's transcript, so another session's checkpoint can never reach it
            # — the widening admits no foreign file, only this session's own new name.
            #
            # NARROWLY scoped to that one path and that one marker on purpose — a
            # first attempt captured ANY Write/Edit content as text and broke
            # immediately: SKILL.md and CHANGELOG.md are FULL of literal example
            # marker text (`[GOAL-CLOSE-WAIVED reason=…]`, sample verdicts) written
            # as documentation, and editing either file made has_waiver()/
            # operative_verdict() see those examples as genuine declarations — a
            # false positive far worse than the gap being closed. Only a Write/Edit
            # whose `file_path` ends in `.goalspec/checkpoint.md` contributes text
            # here (`checkpoint.md` or `checkpoint-<token>.md`, and only directly
            # inside a `.goalspec/` directory) — and only for the goal-spec-presence
            # check below (has_goal_spec) —
            # NOT tagged into the general text-marker scan, so it can never satisfy
            # has_waiver/operative_verdict/completion-review, which SKILL.md itself
            # requires to be authored in the executor's OWN turn text, not a file.
            ti = blk.get("input") or {}
            fp = ti.get("file_path")
            # Backslashes normalized before matching: on Windows the transcript
            # records `...\.goalspec\checkpoint.md` and the POSIX-separator pattern
            # would never match, leaving the gate blind to a spec written to disk on
            # that platform — the same blindness this whole signal exists to fix,
            # just platform-shaped. Inherited from the `endswith` this replaced, found
            # by the decision-log sweep on this change, fixed here on the user-s call.
            # Synthetic: the Windows CI job runs the suites since 0.65.2, but the path is a fixture.
            # 0.68.2 (issue #1): in plan mode the plan file is the only file the agent may write, so a
            # spec written there counts as one written to the checkpoint (for the spec and ratify
            # brakes and for "a spec exists"). Never a verdict or waiver line: those stay checkpoint-only.
            if isinstance(fp, str) and (is_plan_file(fp) or (state.get("mode") == "plan"
                                                             and fp.endswith(".md"))):
                for key in ("content", "new_string"):
                    v = ti.get(key)
                    if isinstance(v, str) and re.search(GOAL_SPEC_RE, v, re.I):
                        items.append({"kind": "goal_spec_file", "timestamp": ts, "text": v,
                                      "path": fp.replace("\\", "/"), "id": blk.get("id"), "plan": True})
            if isinstance(fp, str) and CHECKPOINT_PATH_RE.search(fp.replace("\\", "/")):
                for key in ("content", "new_string"):
                    v = ti.get(key)
                    if isinstance(v, str) and re.search(GOAL_SPEC_RE, v, re.I):
                        items.append({"kind": "goal_spec_file", "timestamp": ts, "text": v,
                                      "path": fp.replace("\\", "/"), "id": blk.get("id")})
                # 0.51.0: the executor quoting a hand-back verdict with a tool call, into its own
                # checkpoint (file_quoted_hold). The LAST verdict line of what it wrote is the quote;
                # earlier lines are history. Never tagged as text: has_waiver, operative_verdict and
                # the Stop gate still read only visible text.
                for key in ("content", "new_string"):
                    v = ti.get(key)
                    last_v = None
                    for mv in re.finditer(VERDICT_RE, v if isinstance(v, str) else "", re.I):
                        last_v = mv
                    if last_v:
                        items.append({"kind": "verdict_file", "timestamp": ts, "text": "",
                                      "path": fp.replace("\\", "/"), "id": blk.get("id"),
                                      "verdict": last_v.group(1).lower(), "line": last_v.group(0)})
                # 0.57.0 (p-83e65d6b6f): a waiver written with a tool call into the checkpoint
                # (file_waiver_line). An Edit counts only the waiver lines its old_string did not
                # already hold; a Write that re-writes an old one is filtered there. Never tagged
                # as text: the Stop gate's has_waiver still reads only visible text.
                old = ti.get("old_string") if isinstance(ti.get("old_string"), str) else ""
                for key in ("content", "new_string"):
                    v = ti.get(key)
                    for mw in re.finditer(WAIVER_RE, v if isinstance(v, str) else "", re.I):
                        if mw.group(0) not in old:
                            items.append({"kind": "waiver_file", "timestamp": ts, "text": "",
                                          "path": fp.replace("\\", "/"), "id": blk.get("id"),
                                          "line": mw.group(0)})


def read_transcript_items(transcript_path, state=None):
    """-> list of {"kind": "text"|"bash", "timestamp": str|None, "text"|"command": str}, in the
    SAME order the content blocks appear (file order, and within a message, block order) — a text
    block and a tool_use block from the same assistant turn are NOT collapsed into one event, so
    'did a terminal Bash call happen after the completion-review text in this same turn' is
    answerable, not just 'in a later turn'. Empty list on any error (missing path, unparseable
    lines) — the staleness check must treat that the same way gate-goal-close.sh already treats an
    unreadable transcript: fail open, do not flag. A caller that passes its own `state` dict gets
    back in it what _collect_event kept across events (which tool calls were answered or failed).
    """
    items = []
    state = {} if state is None else state
    state.update(adversary_spawns=set(), adversary_agents=set(), background_spawns=set())
    try:
        if not transcript_path or not os.path.isfile(transcript_path):
            return items
        with open_transcript(transcript_path) as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                # One malformed event is skipped, not allowed to wipe every signal read so far (0.45.0 —
                # an external adversary round showed a single odd event emptied the list, and the precheck
                # then allowed a merge in a session that had a spec).
                try:
                    _collect_event(ev, items, state)
                except Exception:
                    continue
    except Exception:
        return []
    failed = state.get("failed_tool_uses") or set()
    answered = state.get("answered_tool_uses") or set()
    approved = state.get("approved_plans") or set()
    return [it for it in items
            if not (it["kind"] in ("goal_spec_file", "verdict_file", "waiver_file")
                    and it.get("id") is not None and it["id"] in failed)
            and not (it["kind"] == "ask" and it.get("id") not in answered)
            and not (it["kind"] == "plan_approved" and it.get("id") not in approved)]


def last_completion_review_index(items):
    """Index (into `items`) of the LAST text item containing a completion-review marker, or None."""
    idx = None
    for i, it in enumerate(items):
        if it["kind"] == "text" and re.search(CR_RE, it["text"], re.I):
            idx = i
    return idx


def last_wake_index(items, floor=None):
    """0.68.6 (#10489) — index of the last item that started a turn of the model (a real user
    prompt, a task notification, a subagent hand-back; see the "wake" items in _collect_event), or
    `floor` when none comes after it. The Stop gate's staleness backstop reads terminal commands only
    after max(last completion-review, last wake): it warns in the turn the command ran, not in every
    later turn until a new close. Field report: a session got the warning on every turn after one
    command, including "give me the message URL" turns, and wrote itself a memory to ignore the hook.
    A blocked Stop is not a wake, so under GOAL_GATE_ENFORCE=1 the re-entrant Stop still sees it."""
    idx = floor
    for i, it in enumerate(items):
        if it["kind"] == "wake" and (floor is None or i > floor):
            idx = i
    return idx


def terminal_bash_after(items, index, seen=None):
    """-> list of {"timestamp", "command", "kind"} for every Bash item AFTER `items[index]` that
    classifies as terminal — using classify() only (no cwd/branch check: at Stop time we are
    looking back at commands that already ran, not deciding whether to allow one; a push that
    landed on a feature branch never reaches origin's protected branch either way, so this
    deliberately over-includes relative to is_terminal()'s live branch check — a caller applying
    the content exemption on top is the intended narrowing, not a branch re-check here)."""
    out = []
    for it in items[index + 1:]:
        if it["kind"] != "bash":
            continue
        kind = classify(it["command"], seen)
        if kind is not None:
            out.append({"timestamp": it.get("timestamp"), "command": it["command"], "kind": kind})
    return out


def has_goal_spec(text):
    return bool(re.search(GOAL_SPEC_RE, text, re.I))


def has_waiver(text):
    return bool(re.search(WAIVER_RE, text, re.I))


def interview_handoff_pending(items, require_work=False):
    """0.46.0 — True when the session's most recent `/goalspec:interview` has not yet been followed
    by the goalspec loop being invoked or a `## Goal-spec` being written (chat text or the
    checkpoint file). Field numbers behind it: on the VPS, 11 of 23 interview sessions never wrote a
    spec, and in all 11 the loop was never invoked; on the maintainer machine, 10 of 70, 8 of which
    never invoked the loop and went on to run Bash or edit files. The interview told the agent to rely on the loop auto-triggering, and it often did
    not. False on any doubt (no interview, or anything after it that starts the spec).

    require_work=True (the UserPromptSubmit path) also requires a Bash, Write or Edit call after the
    interview: an interview that concluded "nothing to do" and a conversation that just goes on is
    not the failure, and nudging on every later message there is noise (external adversary round on
    0.46.0). The PostToolUse(AskUserQuestion) path does not require it: that is the handoff moment.

    What counts as starting the spec is the plugin-wide signal (has_goal_spec on assistant text, a
    checkpoint Write, a Skill call to the loop), read from the transcript as written: a Skill call
    that then failed still counts; a checkpoint Write whose result is an error does not (0.51.0).
    For an advisory nudge that errs toward silence."""
    last_iv = None
    for i, it in enumerate(items):
        if it["kind"] == "goalspec_entry" and it.get("skill") == "interview":
            last_iv = i
    if last_iv is None:
        return False
    worked = False
    for it in items[last_iv + 1:]:
        if it["kind"] in ("bash", "edit"):
            worked = True
        if it["kind"] == "goalspec_entry" and it.get("skill") == "goalspec":
            return False
        if it["kind"] == "goal_spec_file":
            return False
        if it["kind"] == "text" and has_goal_spec(it["text"]):
            return False
    return worked or not require_work


# Agent-facing text for hooks/nudge-interview-handoff.sh. Kept here, not in the hook, because that
# hook runs python inside a single-quoted bash string, where one apostrophe breaks it silently.
INTERVIEW_HANDOFF_NUDGE = (
    "goalspec: this session ran /goalspec:interview and no ## Goal-spec exists yet. The interview "
    "does not end at the last answer: when it is done, invoke the Skill tool with "
    "goalspec:goalspec (pass the settled decisions as args), or, if the goalspec loop is what "
    "routed you into the interview, continue that loop, and write the ## Goal-spec BEFORE any "
    "other work. Until it exists, a push to a protected branch, a merge or a deploy is denied by "
    "the terminal-push precheck. If the interview concluded that nothing should be done, say so "
    "plainly and do no work; this reminder only returns once work starts without a spec."
)

# 0.48.0 — emitted by hooks/nudge-spec-on-entry.sh right after the goalspec loop is loaded through
# the Skill tool in a session with no spec yet. Measured: 25 of 275 real sessions loaded the loop
# and never posted a visible spec; one wrote it only in its thinking, another went straight to tools.
# 0.59.0 offers the checkpoint Write first: text in the middle of a turn can be stored as a narration
# summary without the heading (memory research 2026-10-14), and a tool call is stored as written.
# 0.59.1 — "a tool call is stored as written" reads as if a Bash call counted too. In VPS session
# 6b577287 (2026-10-14) an agent denied for an unquoted hand-back hold wrote the line with
# printf >> into its checkpoint; read_transcript_items reads only Write and Edit tool_use blocks.
BASH_WRITE_NOTE = (
    "A Bash command that writes the file (printf, echo, tee, a >> redirect) does not count: the goalspec hooks read only Edit and Write tool calls."
)

SPEC_ON_ENTRY_NUDGE = (
    "goalspec: the loop is loaded and this session has no ## Goal-spec yet. Before your next tool "
    "call, write the ## Goal-spec (Asked line, then the six answers) with the Write tool into this "
    "session's .goalspec checkpoint (the path announced at session start; it is shown to the human "
    "as you write it), or post it as visible text -- but text you write in the middle of a turn can "
    "be stored as a summary without the ## Goal-spec heading, and a hook then does not see it; a "
    "tool call is stored as written. A spec you only plan in your thinking does not count: thinking "
    "is not read, even when your screen shows it like a message. " + BASH_WRITE_NOTE + " A brief or ticket that already "
    "lists criteria is input to the spec, not the spec. If you ask clarifying questions first, "
    "write the spec right after the answers."
)


# 0.49.0 (p-718231fa66) — the brake behind SPEC_ON_ENTRY_NUDGE. Measured 2026-10-07 with an
# isolated `claude -p` replica (fresh copy per run, no MCP, N=6 per arm): with a shell available
# the agent posted no visible spec before its first Bash in 0 of 6 runs on 0.47.0 and on 0.44.0,
# and in 1 of 6 on 0.48.0 — the nudge above fired in all 6 and changed nothing at entry. Two of
# those agents then wrote "I already posted the Goal-spec at the start; the hook does not see it":
# false, no visible text held one (where they wrote it cannot be seen: thinking is redacted in
# those transcripts). Without a shell the same agents posted it 6 of 6. Re-read 2026-10-14: in those
# runs some specs were stored as a narration summary of text the agent did write in the middle of a
# turn, so "I already posted it" was not always a false belief (0.59.0 says so in the reason).
# A reminder cannot fix an agent that believes it already complied; holding the work can.
SPEC_BRAKE_REASON = (
    "goalspec: the loop is loaded and this session has no ## Goal-spec yet, so this tool call is "
    "held until it has one. Do ONE of these, then call the tool again in a LATER message (a "
    "message reaches the transcript only after its tool calls run): (1) use the Write tool to "
    "create {path} with the ## Goal-spec in it (Asked line, then the six answers) -- it is shown "
    "to the human as soon as you write it (in plan mode, where only the plan file can be written, "
    "put the ## Goal-spec at the top of the plan file instead); or (2) post the ## Goal-spec as a text block in your "
    "reply -- less sure: text you write in the middle of a turn can be stored as a summary without "
    "the ## Goal-spec heading, while a tool call is stored as written. " + BASH_WRITE_NOTE + " A spec you wrote or planned "
    "only in your thinking does not count, even if you believe "
    "you already posted it: this hook reads your visible text and your Write calls, and neither "
    "has a spec. Read, Grep and Glob are not held -- use them if you need to ground the spec first."
)


SPEC_BRAKE_MIN_BODY = 100  # non-whitespace characters under the heading; a real spec has six answers
SESSION_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")


def spec_has_body(text):
    """A `## Goal-spec` heading followed by at least SPEC_BRAKE_MIN_BODY non-whitespace characters
    before the next same-or-higher heading. 0.49.0 release round (external adversary): the brake
    released on a bare heading. The gate and precheck keep their heading-only detector; only the
    brake, which exists to make the plan exist, asks for a body."""
    for m in re.finditer(GOAL_SPEC_RE, text or "", re.I):
        rest = text[m.end():]
        nxt = re.search(r"\n#{1,2}\s", rest)
        body = rest[:nxt.start()] if nxt else rest
        if len(re.sub(r"\s", "", body)) >= SPEC_BRAKE_MIN_BODY:
            return True
    return False


def own_checkpoint_re(session_id):
    """The checkpoint paths this session may release the brake with: checkpoint-<its id>.md, or the
    plain checkpoint.md. Another session's checkpoint never counts (release round: a Write to a
    foreign checkpoint, denied by the overwrite precheck, still released the brake)."""
    sid = session_id if isinstance(session_id, str) and SESSION_ID_RE.fullmatch(session_id) else None
    tail = r"(-%s)?" % re.escape(sid) if sid else ""
    return re.compile(r"(^|/)\.goalspec/checkpoint%s\.md$" % tail)


def session_start_cwd(items):
    """The directory the session started in (the first transcript event's cwd), or None."""
    return next((it.get("value") for it in items or () if it["kind"] == "start_cwd"), None)


def own_checkpoint_roots(cwd, items=None):
    """The directories whose .goalspec/ may hold this session's checkpoint: the directory the
    session started in (from `items`) and the git top level above it; with no start directory on
    record, the working directory and its git top level. Release round 3 (external adversary): a
    Write to `../../elsewhere/.goalspec/checkpoint-<id>.md` or `/tmp/.goalspec/...` released the
    brake, because the path regex matched any directory.
    0.67.2 (issue #2): the payload cwd follows a `cd` in Bash. Keyed on it alone, a session that
    moved out of the project stopped counting the checkpoint it wrote there, the spec brake re-armed,
    and Bash -- the way back -- was held with it. 0.68.1 (external adversary on 0.67.2): counting the
    payload cwd next to the start directory still let a `cd` into another git repository make a
    checkpoint there count, so with a start directory on record the payload cwd is not a root."""
    base = session_start_cwd(items) or (cwd if isinstance(cwd, str) and cwd else os.getcwd())
    roots = set()
    try:
        roots.add(os.path.realpath(base))
    except Exception:
        return roots
    top = _run(["git", "rev-parse", "--show-toplevel"], base)
    if top and top.strip():
        roots.add(os.path.realpath(top.strip()))
    return roots


def _in_own_root(path, cwd, roots):
    try:
        full = os.path.realpath(path if os.path.isabs(path) else os.path.join(cwd or os.getcwd(), path))
    except Exception:
        return False
    return os.path.dirname(os.path.dirname(full)) in roots


def spec_brake_armed(items, session_id=None, cwd=None):
    """True when this session entered the goalspec LOOP (the Skill tool or a typed
    /goalspec[:goalspec]) and has no `## Goal-spec` with a body yet, neither in the assistant's
    visible text nor in a Write/Edit to THIS session's .goalspec/ checkpoint, under one of
    own_checkpoint_roots (the directory the session started in, or its git top level).

    v3 (ronda 6 of p-718231fa66): v1 and v2 accepted only visible text, and 2 of 6 agents stayed
    stuck in both -- they believed they had posted a spec that existed nowhere visible, and no
    deny wording moved them. A Write call is a tool call, not a claim about their own output, so
    it is accepted; hooks/show-checkpoint-spec.sh puts what they wrote in front of the human.
    The interview alone does not arm it (it hands off to the loop, and the loop arms it), and
    neither does goalspec:adversary, which is not an entry. Since 0.51.0 a Write whose result is
    an error does not count (read_transcript_items drops it); one with no result yet still does.
    Limiting it to this session's own path stays: a Write to another session's file that succeeds
    is still not this session's spec."""
    if not any(it["kind"] == "goalspec_entry" and it.get("skill") == "goalspec" for it in items):
        return False
    own = own_checkpoint_re(session_id)
    roots = own_checkpoint_roots(cwd, items)
    if any(it["kind"] == "goal_spec_file"
           and (it.get("plan") or (own.search(it.get("path") or "")
                                   and _in_own_root(it.get("path") or "", cwd, roots)))
           and spec_has_body(it["text"]) for it in items):
        return False
    return not spec_has_body("\n".join(it["text"] for it in items if it["kind"] == "text"))


def spec_brake_evidence(items):
    """What the agent actually posted, quoted back in the deny. Measured 2026-10-07 (ronda 4 of
    p-718231fa66): with the reason alone, 2 of 6 agents answered every deny with "the spec is
    already posted above, the hook must be broken" -- it never was. An assertion about their own
    output did not move them; this shows them the output instead."""
    texts = [it["text"] for it in items if it["kind"] == "text" and it["text"].strip()]
    if not texts:
        return (" Evidence: this session has no visible text from you at all -- everything you "
                "wrote so far was thinking or tool calls.")
    last = " ".join(texts[-1].split())[:160]
    return (" Evidence: you have posted %d visible text block(s) in this session, and none has a "
            "line that starts with `## Goal-spec`. The most recent one begins: \"%s\"."
            % (len(texts), last))


# 0.60.0 — the ratify brake. SKILL.md step 4b asks the agent to show the spec back in an
# AskUserQuestion before it executes; it was written as a conditional, and agents skipped it.
# Measured 2026-10-15 over the maintainer's local transcripts: of the interactive sessions with a
# spec and a later Bash, Write or Edit, 59 of 188 raised any AskUserQuestion between the spec and
# that call -- 54 of 119 before 0.49.0, 5 of 67 since, 0 of 2 with no version (an upper bound:
# any modal counted). The
# sdk-cli and sdk-ts sessions (679 and 3876) never got an AskUserQuestion through (0 answered), so
# they are never braked: there a deny would loop deny -> failed ask -> deny.
RATIFY_ENTRYPOINTS = ("cli", "claude-vscode")
RATIFY_BRAKE_REASON = (
    "goalspec: this session posted its ## Goal-spec and has not shown it back to the human yet, so "
    "this tool call is held until it does (SKILL.md step 4b, 'Ratify the spec before you execute'). "
    "Raise ONE AskUserQuestion that summarizes the spec in plain words -- the objective, what it "
    "touches and how many things, and any action that is hard to undo -- with these options: "
    "Approve & execute, Narrow the scope, Only the minimal fix, Stop. When the spec carries a push, "
    "merge, deploy, delete or send, the recommended option is NOT execute-now: it is the reversible "
    "path with that step confirmed separately. Then follow the answer (step 4b, 'Where each answer "
    "goes'; Stop means execute nothing) and call the tool again in a LATER message. If "
    "AskUserQuestion is not available here, end your turn with the same question as text; the "
    "human's reply releases this. Only an answered AskUserQuestion or a message typed in this "
    "session releases it -- an approval relayed by another session does not. In plan mode, write the "
    "plan (with the ## Goal-spec) to the plan file and call ExitPlanMode: the human approving it "
    "there releases this too. Read, Grep and Glob "
    "are not held. Only the human can turn this "
    "off (GOAL_RATIFY_BRAKE=0 in the environment Claude Code runs in)."
)


# A close that starts a new ratify cycle: a completion-review marker the way the Stop gate reads
# one (CR_RE, any formatting), except inside the spec's own text block or a code fence (``` or
# ~~~; an unclosed fence runs to the end of the block). Release rounds 2 and 3: the gate's plain
# CR_RE inside the spec disarmed the brake (round 2), and a line-anchored form then missed real
# closes written in bold or backticks, which the project's own sessions contain (round 3). The
# residual error leans toward asking: a marker quoted in prose after the modal starts a cycle, so
# a re-emitted spec asks once more. The one way it reads less than the gate: a close written
# inside a code fence is not a close here (round 4 note; none in the project's real sessions).
FENCE_RE = re.compile(r"^[ \t]*(```|~~~).*?(^[ \t]*\1|\Z)", re.M | re.S)


def _last_close_index(items):
    idx = None
    for i, it in enumerate(items):
        if it["kind"] != "text" or has_goal_spec(it["text"]):
            continue
        if re.search(CR_RE, FENCE_RE.sub("", it["text"]), re.I):
            idx = i
    return idx


def _first_spec_index(items, session_id=None, cwd=None, start=0):
    own = roots = None
    for i, it in enumerate(items):
        if i < start:
            continue
        if it["kind"] == "text" and spec_has_body(it["text"]):
            return i
        if it["kind"] == "goal_spec_file" and spec_has_body(it["text"]):
            if own is None:
                own, roots = own_checkpoint_re(session_id), own_checkpoint_roots(cwd, items)
            p = it.get("path") or ""
            if it.get("plan") or (own.search(p) and _in_own_root(p, cwd, roots)):
                return i
    return None


def ratify_brake_armed(items, session_id=None, cwd=None):
    """True when an interactive session (entrypoint cli or claude-vscode) entered the goalspec loop,
    has a `## Goal-spec` with a body (visible text, or a Write/Edit to its own checkpoint, as
    spec_brake_armed reads it), and since the first such spec of the current cycle has neither
    raised an AskUserQuestion that was answered (a result that is not an error), nor received a
    typed user prompt, nor had an ExitPlanMode approved (0.68.2, issue #1: in plan mode that
    approval is the human ratifying the plan they see).

    The current cycle starts after the last `[COMPLETION-REVIEW: ...]` in visible text (outside a
    code fence and outside the spec's own text block -- _last_close_index): its first
    spec is the anchor. A spec re-emitted after a 'Narrow' answer, and every checkpoint update
    during the run, must not ask again (step 4b says no second modal), so a later spec in the same
    cycle does not re-arm it; a spec written after a close does (release round 1, external
    adversary: keyed on the session's first spec, a re-entered cycle was never held). A run that
    closed and wrote no new spec is not held. A typed
    prompt releases it because the human then has seen the spec and answered in words. It checks
    that the human was asked, never what they answered: 'Stop' is the written rule's to honour.
    An unknown entrypoint (none in the transcript, or a surface not listed) is not braked."""
    ep = next((it.get("value") for it in items if it["kind"] == "entrypoint"), None)
    if ep not in RATIFY_ENTRYPOINTS:
        return False
    if not any(it["kind"] == "goalspec_entry" and it.get("skill") == "goalspec" for it in items):
        return False
    cr = _last_close_index(items)
    i0 = _first_spec_index(items, session_id, cwd, 0 if cr is None else cr + 1)
    if i0 is None:
        return False
    return not any(it["kind"] in ("ask", "user_prompt", "plan_approved") for it in items[i0 + 1:])


# v3 — what hooks/show-checkpoint-spec.sh shows the human when the spec reaches them only through
# the checkpoint file. Bounded: the reader needs the plan, not a wall.
def checkpoint_spec_excerpt(content, limit=1800):
    m = re.search(GOAL_SPEC_RE, content or "", re.I)
    if not m:
        return None
    body = content[m.start():].lstrip("\n")
    nxt = re.search(r"\n#{1,2}\s+(?!Goal-spec)\S", body[3:])
    if nxt:
        body = body[:nxt.start() + 3]
    body = body.rstrip()
    return body if len(body) <= limit else body[:limit].rstrip() + "\n[...]"


def waiver_covers_command(items, command, tool_use_id=None):
    """0.45.0 — the PreToolUse precheck's waiver: honored only if a `[GOAL-CLOSE-WAIVED ...]` was
    written AFTER the last terminal Bash call on record AND after the last user prompt, so one
    waiver lets ONE terminal command through, in the same turn — not every one after it. Before
    0.45.0 the precheck used has_waiver() — anywhere in the transcript — and a field session
    (0.41.1) got its `gh pr merge` denied, wrote a waiver in the same minute, then ran three more
    merges over the next four hours with no adversary. The turn bound matters for that very
    session: its first merge after the waiver came three hours later, so "next command" alone would
    still have let it through. Cost: a user reply between the waiver and the retry voids it.

    The call being decided is dropped first if the harness already logged it, so it does not consume
    the waiver written for it. With the PreToolUse payload's tool_use_id that drop is exact. Without
    one, the fallback drops a final item carrying the same command, and then an identical command
    re-run right after it executed, with no text between, is indistinguishable and passes twice.
    "Terminal" here is classify(), which over-includes (a feature-branch push also consumes the
    waiver): the strict direction, costing at most one more waiver.

    The Stop gate's waiver (has_waiver, below) is a DIFFERENT contract — close the goal over a
    residual break — and stays transcript-wide. Do not route it through this."""
    return text_waiver_line(items, command, tool_use_id) is not None


def text_waiver_line(items, command, tool_use_id=None):
    """The waiver waiver_covers_command() honors, as written, or None: the precheck shows it."""
    seq, start = _waiver_window(items, command, tool_use_id)
    found = [m.group(0) for it in seq[start:] if it["kind"] == "text" for m in re.finditer(WAIVER_RE, it["text"], re.I)]
    return found[-1] if found else None


def break_unanswered(items):
    """0.77.0 -- True when the verdict on record is a break and, since that break arrived, an interactive
    session has had no word from the human: no typed prompt, no message typed while the agent worked,
    no answered question, no approved plan. A waiver then claims an authorization nobody gave.

    Measured over 35 days on one machine (56 waivers in 33 sessions, nearly all naming the human):
    each of the 8 that let a command through over a break had the human's word after it, so
    asking for it denies none of them. It checks that the human spoke, never what they said. A break
    quoted again, an older one included, is not a new break, until a hold. A completion-review does not
    clear it: the agent writes that marker. Text that another program types into the terminal looks
    like the human's. An entrypoint that is not interactive (or not known) is not held."""
    ep = next((it.get("value") for it in items if it["kind"] == "entrypoint"), None)
    if ep not in RATIFY_ENTRYPOINTS:
        return False
    since, seen = None, set()
    for i, it in enumerate(items):
        if it["kind"] == "relayed_verdict":
            word, now = it.get("verdict"), it.get("line")
        elif it["kind"] == "text":
            ms = list(re.finditer(VERDICT_RE, it["text"], re.I))
            if not ms:
                continue
            word, now = ms[-1].group(1).lower(), ms[-1].group(0)
        else:
            continue
        now = re.sub(r"\s+", " ", now or "").lower()
        if word != "break":
            since, seen = None, set()
        elif now not in seen:
            since = i
            seen.add(now)
    return since is not None and not any(
        it["kind"] in ("human_answer", "queued_prompt") 
        or it["kind"] in ("user_prompt", "goalspec_entry") and it.get("human", it["kind"] == "user_prompt") for it in items[since + 1:])


def _waiver_window(items, command, tool_use_id):
    """-> (seq, start): the items with the call being decided dropped, and the index after the last
    terminal Bash call or user prompt. The one scope both waiver paths share."""
    seq = list(items)
    if tool_use_id:
        seq = [it for it in seq if not (it["kind"] == "bash" and it.get("id") == tool_use_id)]
    elif seq and seq[-1]["kind"] == "bash" and seq[-1]["command"].strip() == (command or "").strip():
        seq.pop()
    last_terminal = -1
    for i, it in enumerate(seq):
        if it["kind"] == "user_prompt" or (it["kind"] == "bash" and classify(it["command"]) is not None):
            last_terminal = i
    return seq, last_terminal + 1


def file_waiver_line(items, command, tool_use_id=None, session_id=None, cwd=None):
    """0.57.0 (p-83e65d6b6f) — a `[GOAL-CLOSE-WAIVED ...]` written with a Write/Edit to THIS
    session's checkpoint, in place of visible text. -> the waiver line, or None. Same scope as
    waiver_covers_command: one terminal command, in the same turn.

    Why: text the agent writes in the middle of a turn (followed by a tool call in the same
    response) is sometimes stored as a thinking block signed `narration`, a paraphrase without the
    marker line. Field case: session 6fd1cbfa (claude-vzert, 2026-10) wrote its waiver that way and
    the precheck denied the same merge three times in a row. A tool call's input is stored as
    written, so a waiver in the checkpoint survives where the text did not.

    Counts only when all hold:
      * a waiver_file in this session's checkpoint (own_checkpoint_re, under own_checkpoint_roots
        -- as file_quoted_hold), from a Write/Edit whose result was not an error;
      * written after the last terminal Bash call and the last user prompt (_waiver_window);
      * its line is new: not in any earlier waiver_file or visible text of the session. A Write
        re-writes the whole checkpoint, so an old waiver kept in it would otherwise pass again on
        every later rewrite -- the session-wide waiver 0.45.0 removed. Case and runs of whitespace
        do not make a line new (_waiver_key). Cost: a new waiver needs a reason worded differently
        from every earlier one."""
    seq, start = _waiver_window(items, command, tool_use_id)
    own = own_checkpoint_re(session_id)
    roots = None
    seen = set()
    for i, it in enumerate(seq):
        if it["kind"] == "text":
            seen.update(_waiver_key(m.group(0)) for m in re.finditer(WAIVER_RE, it["text"], re.I))
            continue
        if it["kind"] != "waiver_file":
            continue
        line, key = it["line"], _waiver_key(it["line"])
        if i >= start and key not in seen:
            if roots is None:
                roots = own_checkpoint_roots(cwd, items)
            path = it.get("path") or ""
            if own.search(path) and _in_own_root(path, cwd, roots):
                return line
        seen.add(key)
    return None


def _waiver_key(line):
    """What makes two waiver lines the same waiver: WAIVER_RE matches without case, so case and
    runs of whitespace do not make a spent waiver new (codex round 1 on 0.57.0 passed a second push
    with the marker in lower case, and with a doubled space)."""
    return " ".join(line.lower().split())


def operative_verdict(text):
    verdicts = re.findall(VERDICT_RE, text, re.I)
    return verdicts[-1].lower() if verdicts else None


def transcript_signals(transcript_path):
    """One parse, the signals a caller like precheck-terminal-push.sh needs together:
    goal_spec (bool), goalspec_entered (bool), verdict (str|None), text (str, the plain
    assistant-authored prose only), items (the parsed list, for waiver_covers_command). Deliberately the ONE place that combines the checkpoint-file goal-spec signal
    (kind="goal_spec_file", scoped narrowly in read_transcript_items — see its docstring for why)
    with the ordinary text scan: goal_spec is the union of both, but waiver/verdict are checked
    ONLY against `text` — a file write can prove a spec exists, but per SKILL.md a waiver or a
    verdict must be authored in the executor's own turn text, never merely present in a file."""
    items = read_transcript_items(transcript_path)
    text = "\n".join(it["text"] for it in items if it["kind"] == "text")
    goal_spec = has_goal_spec(text) or any(it["kind"] == "goal_spec_file" for it in items)
    # goalspec_entered (0.45.0) is kept SEPARATE from goal_spec on purpose: "the method was
    # entered" and "a spec exists" are different facts, and the Stop gate / usage-budget hook read
    # only goal_spec. `items` is returned so a caller can scope a waiver (waiver_covers_command).
    entered = any(it["kind"] == "goalspec_entry" for it in items)
    # No "waiver" key since 0.45.0: its one consumer (the precheck) now scopes the waiver per
    # command through waiver_covers_command(items, ...); a transcript-wide flag here would invite
    # the next caller to reintroduce the session-wide waiver. The Stop gate has its own scan.
    return {"goal_spec": goal_spec, "goalspec_entered": entered,
            "verdict": operative_verdict(text), "text": text, "items": items,
            "relayed_hold": relayed_hold_line(items)}


def relayed_hold_line(items):
    """0.46.7 (p-64783f8057) — the verdict line of a hold that reached this session as a
    subagent's report and was never quoted as the executor's own text after it; None otherwise.
    It never makes `verdict` a hold: per SKILL.md the executor quotes the verdict in its own text,
    where the user sees it. Its one use is the deny text, which then gives the exact line to quote.
    Field case (agente-coordinador b30f155f, 2026-10-05): two holds arrived as background hand-backs
    while an AskUserQuestion was open, the executor believed it had quoted them, four pushes were
    denied, and it told the user the transcript was dropping its quotes. Re-read 2026-10-14: at L1322
    the transcript holds a narration summary ("lo cito de nuevo") where the agent wrote the quote in
    the middle of a turn -- not thinking, as this docstring said until 0.58."""
    last_relay = last_text = None
    for i, it in enumerate(items):
        if it["kind"] == "relayed_verdict":
            last_relay = i
        elif it["kind"] == "text" and re.search(VERDICT_RE, it["text"], re.I):
            last_text = i
    if last_relay is None or items[last_relay]["verdict"] != "hold":
        return None
    if last_text is not None and last_text > last_relay:
        return None
    return items[last_relay]["line"]


def _is_verdict_item(it):
    return it["kind"] in ("relayed_verdict", "verdict_file") or (
        it["kind"] == "text" and re.search(VERDICT_RE, it["text"], re.I))


def file_quoted_hold(items, session_id=None, cwd=None):
    """0.51.0 — a goal-adversary hold that reached this session as a subagent result, quoted by the
    executor with a Write/Edit to its own checkpoint instead of in visible text. -> the verdict line,
    or None. It counts as the quote does on the visible-text path, no more: any command, no check of
    later changes (operative_verdict does neither).

    Field case (2026-10-08, VPS session f8f10a20, 0.50.0): four holds arrived as hand-backs, the
    executor believed it had quoted them (in thinking, or in mid-turn text stored as a narration
    summary -- research 2026-10-14), the precheck denied ten `gh pr merge` calls with a
    deny text that already said thinking does not count, and the executor concluded the tool was
    deleting its messages; the PRs were merged by hand, outside the gate. Precedent for the way out:
    the spec brake (0.49.0 v3) stopped trapping agents that believed they had posted a spec once a
    Write to the checkpoint counted -- a tool call is on record, a belief about one's own text is not.
    Not measured for verdicts; the field case had no such Write.

    An earlier cut of 0.51.0 accepted the hand-back with no quote at all, deciding from the command
    text and the git commands after the hold; four adversary rounds kept finding commands that read
    one way to it and another to bash. This path reads no command text.

    Counts only when all hold, mirroring the visible-text quote (which passes while the most recent
    verdict is not a break):
      * a verdict_file in THIS session's checkpoint (own_checkpoint_re, under own_checkpoint_roots
        -- as the spec brake), from a Write/Edit whose result was not an error
        (read_transcript_items), whose last verdict line is a hold;
      * that line is the same line as the most recent hand-back verdict before the Write, and that
        verdict is a hold: a hold written with no adversary behind it, or an old hold left in the
        file's history after a later break, does not count. Two all-zero holds are the same string,
        so this ties the quote to "the latest report was this hold", not to one report;
      * no verdict after that hand-back hold (hand-back, visible text, or another such Write) is a
        break -- including a break quoted in text between the hold and the Write, which the
        visible-text path would also stop at (external adversary round on this design)."""
    own = own_checkpoint_re(session_id)
    roots = own_checkpoint_roots(cwd, items)
    seq = [it for it in items if _is_verdict_item(it) and (
        it["kind"] != "verdict_file"
        or (own.search(it.get("path") or "") and _in_own_root(it.get("path") or "", cwd, roots)))]
    verdict_of = lambda it: it["verdict"] if it["kind"] != "text" else operative_verdict(it["text"])
    quote = None
    for i, it in enumerate(seq):
        if it["kind"] != "verdict_file" or it["verdict"] != "hold":
            continue
        relays = [j for j in range(i) if seq[j]["kind"] == "relayed_verdict"]
        if relays and seq[relays[-1]]["verdict"] == "hold" and seq[relays[-1]]["line"] == it["line"]:
            quote = (relays[-1], i)
    if quote is None or any(verdict_of(it) == "break" for it in seq[quote[0] + 1:]):
        return None
    return seq[quote[1]]["line"]


def relayed_break_after_text_hold(items):
    """0.51.0 — True when the most recent verdict on record is a break that came back as a
    goal-adversary's report, after a hold the executor quoted. Before, the quoted hold passed the
    precheck over it (external adversary round on the first cut of 0.51.0)."""
    seq = [it for it in items if _is_verdict_item(it) and it["kind"] != "verdict_file"]
    return bool(seq and seq[-1]["kind"] == "relayed_verdict" and seq[-1]["verdict"] == "break")


def checkpoint_name_for(session_id):
    sid = session_id if isinstance(session_id, str) and SESSION_ID_RE.fullmatch(session_id) else None
    return ".goalspec/checkpoint-%s.md" % sid if sid else ".goalspec/checkpoint.md"


# What the human sees when the precheck passes on a file-quoted hold (systemMessage): the quote went
# to a file, so the hook puts the line in front of them.
FILE_QUOTE_ALLOW = (
    "goalspec terminal-push precheck: proceeding on a goal-adversary hold that reached this session "
    "as a subagent result and that the agent quoted into its checkpoint ({path}): {line}"
)

# 0.57.0 — what the human sees when the precheck passes on a waiver written into the checkpoint
# (file_waiver_line): the waiver went to a file, so the hook puts the line in front of them.
FILE_WAIVER_ALLOW = (
    "goalspec terminal-push precheck: proceeding on a waiver the agent wrote into its checkpoint "
    "({path}) in this turn, after the last terminal command: {line} -- it covers this one command "
    "only; the next terminal command needs an adversary hold or a new waiver."
)

# 0.57.0 — the waiver sentence of the precheck deny, kept here for the apostrophe reason above.
# It names the checkpoint route because text written in the middle of a turn can be stored as a
# narration paraphrase without the marker (file_waiver_line).
# Deny text of the push precheck when it could not finish in time (0.77.1).
OUT_OF_TIME = (
    "goalspec terminal-action precheck: this looks like a push, merge, deploy or delete, and the transcript of this session "
    "could not be read in {seconds} s, so whether it was reviewed is not known. Nothing is wrong with the command. Run it "
    "again in a moment: what was read is kept, and the next try has less to read. If it happens again, the machine is very "
    "busy or the transcript is very long: tell the human."
)

# Deny text for a waiver over a break the human has not answered (break_unanswered).
WAIVER_UNANSWERED = (
    "goalspec terminal-action precheck: a waiver is written, but the last adversary verdict on record is a break and the "
    "human has not said anything since it arrived. Accepting a break before a push, merge, deploy or delete is their "
    "decision. First check every BLOCKING finding of that verdict: one that nobody checked allows no waiver. Then raise an "
    "AskUserQuestion with the verdict as it is and each finding with its state (false; fixed; fixed and not reviewed again; "
    "true and left as it is), its evidence and, for one left as it is, who it affects. If they accept, put a new waiver, worded differently, in {path} with the Edit tool and retry the command in a later message. "
    "Do not ask for a skip of the review: ask about these findings."
)

WAIVER_DENY_NOTE = (
    " The waiver is not the default way past this: use [GOAL-CLOSE-WAIVED reason=<>=20 chars>] "
    "only in two cases: the user explicitly authorized running this command with no review, or the last verdict is a break "
    "whose every BLOCKING finding was checked and the user accepted what is left (steps/close.md, Waiver). It "
    "covers this one command in this turn, not the rest of the session. Put that line in {path} "
    "with the Edit tool (append it; a Write replaces the whole file), worded differently from any "
    "earlier waiver, then retry the command in a later message: a tool call is stored as written, "
    "while text you write in the middle of a turn can be stored as a summary without the marker line. "
    + BASH_WRITE_NOTE
)

# Agent-facing deny text for an unquoted hand-back hold. Kept here, not in the hook, for the same
# apostrophe reason as INTERVIEW_HANDOFF_NUDGE. 0.51.0 adds way (1): the field executor read the
# visible-text way ten times and never took it.
RELAYED_HOLD_NOTE = (
    "A goal-adversary hold DID reach this session, but as a subagent result, not as your own "
    "text: {line} -- a subagent result is not a quote. "
    "Thinking does not count either: thinking is not read, even when your screen shows it like a "
    "message. Your own visible text has no hold after it. Use the Edit tool to append that exact "
    "line, on a line of its own, to {path} (after any older verdict line in it; a Write replaces "
    "the whole file), then run this command again in a LATER message: a tool call is stored as "
    "written, while text you write in the middle of a turn can be stored as a summary without the "
    "marker line. " + BASH_WRITE_NOTE + " Quoting it as visible text works for this hook only in the text that ends your "
    "turn, and then the command waits for the next prompt. You do not need a new adversary round, "
    "unless the change moved after that hold."
)


# 0.56.0 — the session name a `## Goal-spec` asks for (hooks/name-session.sh). The spec carries one
# line `Session name: <slug>`; the hook hands it to Claude Code as `sessionTitle`, which has the same
# effect as /rename (the Skill tool refuses /rename as a UI command, measured 2026-10-14). Only a clean slug counts: anything else on
# the line and the line is ignored, never repaired, so a malformed name renames nothing.
SESSION_NAME_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?\**[ \t]*Session name[ \t]*\**[ \t]*:[ \t]*\**[ \t]*`?"
    r"([a-z0-9][a-z0-9-]{0,59})`?[ \t]*\**[ \t]*$", re.M)


def spec_session_names(items):
    """Every `Session name:` slug written after a `## Goal-spec` heading, in transcript order, from
    visible text and from this session's checkpoint writes (the two places a spec lives). A spec
    whose text is split across several text blocks of one turn still counts: once a heading is seen
    in visible text, later text blocks are read too, until the next real user prompt."""
    names = []
    open_spec = False
    for it in items:
        if it["kind"] == "user_prompt":
            open_spec = False
            continue
        if it["kind"] not in ("text", "goal_spec_file"):
            continue
        text = it.get("text") or ""
        m = re.search(GOAL_SPEC_RE, text, re.I)
        if m:
            names.extend(SESSION_NAME_LINE_RE.findall(text[m.end():]))
            open_spec = it["kind"] == "text"
        elif open_spec and it["kind"] == "text":
            names.extend(SESSION_NAME_LINE_RE.findall(text))
    return names


def session_title_to_set(items, current_title):
    """-> the title to set, or None. The newest spec's name wins. A title already on the session is
    left alone unless it is one an earlier spec of this session asked for (goalspec put it there), so
    a name the user, lookout or --name set is never overwritten. Measured 2026-10-14 (claude -p, also
    one live multi-turn process): the hook input carries `session_title` when a hook, --name or a
    typed /rename set one, from the next message on, and omits it when the session has none."""
    names = spec_session_names(items)
    if not names:
        return None
    want = names[-1]
    cur = current_title.strip().lower() if isinstance(current_title, str) else ""
    if not cur:
        return want
    if cur == want or cur not in names:
        return None
    return want


# 0.63.0 (p-c6f0719a23) — work this session left running in the background, which the harness
# will report back on its own: a subagent launched async (its tool_result is the launch receipt
# "Async agent launched ... agentId: <id>", toolUseResult.isAsync) or a background Bash that runs
# the external adversary (toolUseResult.backgroundTaskId). It is back once any later user or
# attachment event names its id in a hand-back or a task-notification (`<agent-message from="<id>"`,
# `<task-id><id></task-id>`, or origin.from). A Stop while one is out is a wait, not an ending, so
# the Stop gate stays quiet about a missing spec or close. Leniency runs one way on purpose: a
# return seen where there was none only makes the gate speak, as before 0.63.0; a missed return
# would keep it quiet, so a launch older than IN_FLIGHT_MAX_SECONDS no longer counts (a background
# agent dies with its session and a resumed session gets no notification).
IN_FLIGHT_MAX_SECONDS = 2 * 3600
EXTERNAL_ADVERSARY_CMD_RE = re.compile(r"external-adversary\.sh")
_RETURN_ID_RE = re.compile(r'<agent-message\s+from="([^"]+)"|<task-id>\s*([^<\s]+)\s*</task-id>')


def _ts_seconds(ts):
    import datetime
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _event_texts(ev):
    """Every string a user/attachment event carries where a hand-back or notification can sit."""
    out = []
    att = ev.get("attachment")
    if isinstance(att, dict):
        for k in ("prompt", "content"):
            if isinstance(att.get(k), str):
                out.append(att[k])
    origin = ev.get("origin")
    if isinstance(origin, dict) and isinstance(origin.get("body"), str):
        out.append(origin["body"])
    content = (ev.get("message") or {}).get("content")
    if isinstance(content, str):
        out.append(content)
    elif isinstance(content, list):
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str):
                out.append(b["text"])
    return out


def background_work_in_flight(transcript_path, now=None):
    """-> True when a background subagent, or a background run of the external adversary, that this
    session launched has not come back yet (see the comment above). False on any error."""
    import time
    now = time.time() if now is None else now
    spawn_ids, bash_ids, launched, returned = set(), set(), {}, set()
    try:
        if not transcript_path or not os.path.isfile(transcript_path):
            return False
        with open_transcript(transcript_path) as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("type") == "assistant":
                    for blk in ((ev.get("message") or {}).get("content") or []):
                        if not isinstance(blk, dict) or blk.get("type") != "tool_use":
                            continue
                        if blk.get("name") in SPAWN_TOOLS:
                            spawn_ids.add(blk.get("id"))
                        elif blk.get("name") == "Bash":
                            inp = blk.get("input") or {}
                            if inp.get("run_in_background") is True and isinstance(inp.get("command"), str) \
                                    and EXTERNAL_ADVERSARY_CMD_RE.search(inp["command"]):
                                bash_ids.add(blk.get("id"))
                    continue
                if ev.get("type") not in ("user", "attachment"):
                    continue
                origin = ev.get("origin")
                if isinstance(origin, dict) and isinstance(origin.get("from"), str):
                    returned.add(origin["from"])
                for t in _event_texts(ev):
                    for m in _RETURN_ID_RE.finditer(t):
                        returned.add((m.group(1) or m.group(2)).strip())
                tur = ev.get("toolUseResult")
                content = (ev.get("message") or {}).get("content")
                for blk in (content if isinstance(content, list) else []):
                    if not isinstance(blk, dict) or blk.get("type") != "tool_result" or blk.get("is_error") is True:
                        continue
                    tid = blk.get("tool_use_id")
                    bid = None
                    if tid in spawn_ids:
                        text = _tool_result_text(blk.get("content"))
                        is_async = (isinstance(tur, dict) and tur.get("isAsync") is True) \
                            or text.lstrip().startswith("Async agent launched")
                        if is_async:
                            bid = tur.get("agentId") if isinstance(tur, dict) else None
                            if not isinstance(bid, str):
                                am = AGENT_ID_RE.search(text)
                                bid = am.group(1) if am else None
                    elif tid in bash_ids and isinstance(tur, dict):
                        bid = tur.get("backgroundTaskId")
                    if isinstance(bid, str) and bid:
                        launched[bid] = _ts_seconds(ev.get("timestamp"))
    except Exception:
        return False
    return any(ts is not None and now - ts <= IN_FLIGHT_MAX_SECONDS
               for bid, ts in launched.items() if bid not in returned)
