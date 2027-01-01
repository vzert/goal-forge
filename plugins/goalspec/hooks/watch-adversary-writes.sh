#!/usr/bin/env bash
# watch-adversary-writes.sh — SubagentStart/SubagentStop hook. The MEASURING half of the read-only
# rail for the SUBAGENT backend; the rule itself is a paragraph in agents/goal-adversary.md.
#
# The problem it fixes: the goal-adversary subagent holds `Bash` (it needs it — re-deriving a figure
# means running the query, the suite, the git command). Nothing stopped it from also WRITING, and
# some adversary runs take the initiative to fix what they find. An adversary that repairs the work
# then verifies a state it created — principle 1 turned on the verifier — and the resulting clean
# `hold` is indistinguishable from an honest one. The external backend got the same rail in
# hooks/external-adversary.sh; this is the subagent half, so the rule exists on BOTH carriers with a
# consumer on each rather than as prose on one of them.
#
# WHY THESE TWO EVENTS AND NOT THE Task HOOKS. The obvious seam looked like the PreToolUse/PostToolUse
# pair already registered on `Task|Agent` (route-external-adversary.sh, remind-quote-verdict.sh). It
# does not work: since Claude Code v2.1.198 subagents run in the BACKGROUND by default, so the Task
# tool result is a handle and PostToolUse fires at LAUNCH, not at completion — measured and documented
# at length in remind-quote-verdict.sh. A snapshot pair around the Task call would bracket the spawn,
# not the run: an instrument that measures nothing, which is the exact defect this rail exists to
# catch. SubagentStart/SubagentStop bracket the actual run and carry `agent_type` + `agent_id`, so the
# attribution is structural rather than guessed.
#
# What it does:
#   start -> fingerprint the repository CONTENT, stash it keyed by agent_id in this session's own
#            run directory, ${XDG_STATE_HOME:-~/.local/state}/goalspec/run-<session_id>/ (%LOCALAPPDATA% on Windows)
#            (hooks/lib/run_dir.py).
#   stop  -> fingerprint again, diff, RE-ARM the snapshot, and if anything changed RECORD the paths
#            to a per-session findings file. It emits NOTHING.
#
# IT EMITS NOTHING, AND THAT IS THE POINT (0.44.1). A SubagentStop hook's output goes to the subagent
# that just stopped, never to the executor — measured, see the long note at the bottom of this file.
# 0.44.0 emitted here, so the warning reached only the party it was about, written in the second
# person, and one goal-adversary read it as a role change and started editing. The reporting half now
# lives in hooks/report-adversary-writes.sh, on `Stop`, whose output does reach the executor.
#
# Deliberately NOT a revert and NOT a block: SubagentStop cannot un-write anything, undoing a change
# the human may have made themselves is precisely the no-harm violation this checks for, and the
# external half already refuses remove-verbs on artifacts it does not own. Naming the paths is the
# whole job.
#
# Fail-open everywhere: no git, no repo, no session id, unparseable payload, missing snapshot ->
# exit 0, silent. A run directory that cannot be used (someone else's, a symlink, wrong mode,
# state directory not writable) -> exit 0 too, but run_dir.py leaves a note that report-adversary-writes.sh
# reports on Stop: until 0.62.0 that failure was silent, and on a shared Linux /tmp it disabled this
# rail for every user but the first (361 of 361 runs, measured; see hooks/lib/run_dir.py). It never
# blocks a subagent and never blocks a close.
#
# Registered by hooks/hooks.json on SubagentStart and SubagentStop, matcher "(^|:)goal-adversary$".
# The matcher is belt; the agent_type re-check below is braces — a harness that passes the matcher
# loosely must not turn this into a fingerprint of every subagent in the session.
#
# WHICH TREE (0.64.0, p-4258624faf). Until 0.63.1 this measured the repository of the session's cwd.
# An executor that works in a separate git worktree (another session edits the main checkout) keeps
# its cwd in the main checkout and hands the adversary paths inside the worktree, so the rail
# measured the wrong tree: on 2026-10-17 five Stop notices named only other sessions' writes in the
# main checkout, and a write by the adversary in the worktree would have gone unseen. Neither
# SubagentStart nor SubagentStop carries the spawn prompt; PreToolUse on Task|Agent does
# (tool_input.prompt, read by route-external-adversary.sh and precheck-subagent-model.sh too). So a
# third mode, `spawn`, runs there: every absolute path in the prompt that sits in a worktree of the
# session's repository (same git common directory, main checkout included) names a tree to measure,
# recorded in this session's run directory, one record per prompt. `start` writes the roots into the
# snapshot so `stop` measures the same trees. No such path, and the cwd's repository is measured, as before.
# SEVERAL AT ONCE (0.77.3). Until then there was one record: of two adversaries spawned in one message the
# first to start took the second's, and a resumed one took that of an adversary about to start. 81 of 1301
# messages that spawn one spawn two or more (one machine). `start` cannot tell which record is its agent's:
# the agent's transcript, which holds the prompt, does not exist yet (73 of 73). So it measures the trees of
# every record waiting, and `stop` and the gate keep those of the prompt found in the transcript by then.
# STARTED AGAIN (0.79.1). The harness starts an agent again when it stopped with work of its own in the
# background, and when it gets a message: SubagentStart fires with no spawn before it. Until then such a round
# was measured on the session's repository alone, so the hold lost the worktree the prompt named and the
# partner was started in the main checkout (2026-12-31). Now `spawn` also leaves what each prompt named in
# `prompt-trees.<its hash>`, and a start that finds this agent's snapshot reads it back (_gs_prompt_trees).
# ANOTHER REPOSITORY (0.77.2, p-da69e62af2). A clone, or any other repository the prompt names, was
# dropped here, so the hold named the session's repository and the external partner refused to run from
# the clone, whatever the prompt said (3 of 3 tries in one session, 2026-12-24). Up to 3 such trees are now
# recorded on `also` lines, for the gate only (hooks/lib/subagent_gate.py): they are never added to the
# trees whose writes this rail reports, and the session's repository is measured as before. Left out: a
# tree that holds Claude Code's config directory or is inside it, since the prompt always names a
# transcript there and it changes during every round.
# Declared limits: a tree the prompt does not name is not measured; a write by the adversary in another
# repository is not reported; when several records wait and none is of the prompt in the agent's
# transcript (a teammate's is wrapped), a write in any of their trees is reported and the gate refuses; and a write by another writer inside a measured tree looks like the adversary's unless another
# session's transcript records its whole change (0.65.0, p-2bf372e6e3: see WHO WROTE IT below).
# A path outside the cwd's repository is reported absolute, so the human sees which
# tree it is in; a path in the cwd's repository stays relative, as before.
# hooks/external-adversary.sh runs in the directory the executor runs it from, and the executor does
# not always cd to the reviewed tree first (14 refusals on one shared server, 2026-10-15..23). Since
# 0.68.4 its gate moves the partner to the tree the subagent held when that is a worktree of the
# cwd's repository or a repository nested in it (hooks/lib/subagent_gate.py held_elsewhere); it
# reviews a private copy of it since 0.44.9.
#
# Usage: watch-adversary-writes.sh spawn|start|stop   (payload JSON on stdin)

MODE="${1:-}"
[ "$MODE" = "spawn" ] || [ "$MODE" = "start" ] || [ "$MODE" = "stop" ] || exit 0

INPUT=$(cat)

PY=$(command -v python3 2>/dev/null || command -v python 2>/dev/null || echo python3)
# Claude Code writes the payload as UTF-8, but on Windows python reads stdin, prints and open()s
# with the system code page (cp1252): an accented path arrived garbled and the hook went silent,
# and a file with an accent was misread or rewritten (p-ee6150b00b). Force UTF-8 for every python.
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

# Pull the three fields we need. Prints "agent_id<TAB>cwd<TAB>session" only for a real
# goal-adversary; anything else -> empty, and this hook goes silent. In `spawn` mode the type comes
# from tool_input and the next lines are the absolute paths the prompt names, one per line.
FIELDS=$(printf '%s' "$INPUT" | GS_MODE="$MODE" "$PY" -c '
import hashlib, json, os, sys, re
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(0)
spawn = os.environ.get("GS_MODE") == "spawn"
inp = d.get("tool_input") if spawn else None
if spawn:
    # A spawn made from inside a subagent is not the executor naming its review (same exit as
    # precheck-subagent-model.sh).
    if d.get("tool_name") not in ("Task", "Agent") or d.get("agent_id") or not isinstance(inp, dict):
        sys.exit(0)
    at = inp.get("subagent_type") or ""
else:
    at = d.get("agent_type") or ""
# Same anchor remind-quote-verdict.sh uses: "goal-adversary" and "goalspec:goal-adversary" match,
# "not-goal-adversary-example" does not. That fabricated form slipped a bare substring check once.
if not (isinstance(at, str) and re.search(r"(^|:)goal-adversary$", at.strip().lower())):
    sys.exit(0)
aid = "spawn" if spawn else (d.get("agent_id") or d.get("session_id") or "")
cwd = d.get("cwd") or ""
sid = d.get("session_id") or ""
# No session id, no run directory (0.62.0). Until then the agent id stood in for it, which put the
# findings where neither the reporter nor the SessionEnd cleanup would ever look.
if not aid or not sid:
    sys.exit(0)
# Keys must be filesystem-safe: ids are harness-generated, so this is hygiene, not distrust.
safe = lambda v: re.sub(r"[^A-Za-z0-9_.-]", "_", str(v))[:120]
# The mark of the prompt (4th field, spawn only): lib/subagent_gate.py prompt_mark computes the same.
mark = hashlib.sha256(str(inp.get("prompt") or "").strip().encode("utf-8", "replace")).hexdigest() if spawn else ""
print(safe(aid) + "\t" + str(cwd).replace("\n", " ") + "\t" + safe(sid) + "\t" +
      (mark or str(d.get("agent_transcript_path") or "").replace("\n", " ")))
if spawn:
    seen = set()
    # 0.65.2: on Windows a path may also start with a drive (C:\x or C:/x), the way prompts name
    # paths there; until then only a leading "/" counted, so a Windows prompt named no tree at all
    # (and C:/x lost its drive). The lookbehind keeps the "s:" of https:// from reading as a drive.
    # Elsewhere the pattern is the 0.65.1 one: there "x:/abs/f" is a path after a word, not a drive.
    head = r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|/)" if os.name == "nt" else r"/"
    for m in re.finditer(head + r"[^\s`\x27\"<>()\[\]{},;|*?]+", str(inp.get("prompt") or "")):
        p = m.group(0).rstrip(".:")
        # The Git Bash form of a drive (/c/Users/x): python on Windows reads it as C:/Users/x.
        if os.name == "nt" and re.match(r"/[A-Za-z](/|$)", p):
            p = p[1].upper() + ":" + (p[2:] or "/")
        # A path the review names may not exist yet (a file it will be asked about): its nearest
        # existing parent still says which tree it is in. A root (/, or a drive) says nothing.
        while p and not os.path.exists(p):
            q = os.path.dirname(p)
            p = "" if q == p else q
        if p and os.path.dirname(p) != p:
            p = p if os.path.isdir(p) else os.path.dirname(p)
            if p not in seen:
                seen.add(p)
                print(p)
' 2>/dev/null)

[ -z "$FIELDS" ] && exit 0
FIRST=$(printf '%s\n' "$FIELDS" | head -n 1)
AGENT_KEY=$(printf '%s' "$FIRST" | cut -f1)
PAYLOAD_CWD=$(printf '%s' "$FIRST" | cut -f2)
SESSION_KEY=$(printf '%s' "$FIRST" | cut -f3)
[ -n "$SESSION_KEY" ] || exit 0

# Resolve the repo from the payload cwd, not from this process cwd: a hook runs wherever the harness
# puts it, and the payload states where the session actually is.
[ -n "$PAYLOAD_CWD" ] && [ -d "$PAYLOAD_CWD" ] || PAYLOAD_CWD=$PWD
REPO_ROOT=$(git -C "$PAYLOAD_CWD" rev-parse --show-toplevel 2>/dev/null) || exit 0
[ -n "$REPO_ROOT" ] || exit 0

# Snapshots live OUTSIDE the repository — writing them inside would make this instrument trip on
# itself, the most embarrassing way for a change-detector to fail. One directory per SESSION, owner
# and mode checked (hooks/lib/run_dir.py); empty output means it cannot be used and a note was left.
# A copy of this hook outside the plugin (a --compare baseline, a selftest mutant) finds the
# library through CLAUDE_PLUGIN_ROOT, as remind-handback-verdict.sh does.
RUN_DIR_PY="$(dirname "$0")/lib/run_dir.py"
[ -f "$RUN_DIR_PY" ] || RUN_DIR_PY="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib/run_dir.py"
# The repo root goes along: a state directory inside the repository under review (a repo rooted at
# the home directory) would make the snapshot one of the files it fingerprints, so run_dir.py
# refuses it and leaves a note outside the repository, or in its git directory when every state
# directory is inside it. Compared in Python, as real case-normalised paths: Git Bash on
# Windows gives a forward-slash root and Python a backslash path.
SNAP_DIR=$("$PY" "$RUN_DIR_PY" ensure "$SESSION_KEY" watch-adversary-writes "$REPO_ROOT" 2>/dev/null)
[ -n "$SNAP_DIR" ] || exit 0
SNAP="$SNAP_DIR/$AGENT_KEY.fp"
TARGETS="$SNAP_DIR/target-trees"

# The git common directory of a tree, as a real path: two worktrees of one repository share it.
_gs_common() {
  ( cd "$1" 2>/dev/null && _d=$(git rev-parse --git-common-dir 2>/dev/null) && cd "$_d" 2>/dev/null && pwd -P )
}

# spawn: record the trees the prompt names (see WHICH TREE at the top), in a file named by the hash of the
# prompt and this process (the same prompt may be sent twice). A spawn that names none leaves a record too, or its start would take another's.
if [ "$MODE" = "spawn" ]; then
  MINE=$(_gs_common "$REPO_ROOT")
  NAMED=$(printf '%s\n' "$FIELDS" | sed -n '2,$p')
  ROOTS=""
  ALSO=""
  ALSO_N=0
  CFG=$(cd "${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}" 2>/dev/null && pwd -P)
  if [ -n "$MINE" ]; then
    while IFS= read -r _p; do
      [ -n "$_p" ] && [ -d "$_p" ] || continue
      _top=$(git -C "$_p" rev-parse --show-toplevel 2>/dev/null) || continue
      [ -n "$_top" ] || continue
      if [ "$(_gs_common "$_top")" != "$MINE" ]; then
        [ "$ALSO_N" -lt 3 ] || continue
        _real=$(cd "$_top" 2>/dev/null && pwd -P) || continue
        case "$CFG/" in "$_real"/*) continue ;; esac
        [ -n "$CFG" ] && case "$_real/" in "$CFG"/*) continue ;; esac
        case "
$ALSO
" in *"
also $_top
"*) continue ;; esac
        ALSO="${ALSO:+$ALSO
}also $_top"
        ALSO_N=$((ALSO_N + 1))
        continue
      fi
      case "
$ROOTS
" in *"
$_top
"*) continue ;; esac
      ROOTS="${ROOTS:+$ROOTS
}$_top"
    done <<EOF_PATHS
$NAMED
EOF_PATHS
  fi
  MARK=$(printf '%s' "$FIRST" | cut -f4)
  # Kept for the whole session: the record below goes once its agent has started (STARTED AGAIN at the top).
  printf '%s\n' "cwd $REPO_ROOT" "$ROOTS" > "$SNAP_DIR/prompt-tmp.$$" 2>/dev/null \
    && mv -f "$SNAP_DIR/prompt-tmp.$$" "$SNAP_DIR/prompt-trees.$MARK" 2>/dev/null
  # Written aside and moved: a start never reads half a record. The temp name is this process's own.
  printf '%s\n' "also for $MARK" "$ROOTS" "$ALSO" | grep . > "$SNAP_DIR/target-tmp.$$" 2>/dev/null \
    && mv -f "$SNAP_DIR/target-tmp.$$" "$TARGETS.$MARK.$$" 2>/dev/null
  exit 0
fi

# CONTENT, not `git status`. The tree under review is almost always ALREADY dirty (the uncommitted
# work being verified), so a partner that appends one line to an already-modified file leaves the
# byte-identical " M path" porcelain line before and after. Hash the blobs instead.
# KNOWN GAPS, stated rather than left to be discovered: gitignored paths are invisible to
# `--exclude-standard` (`.goalspec/` is the one that matters and is hashed explicitly below; others
# are out of reach), writes outside the repo root are out of scope by design (that is where scratch
# belongs), and a file changed and changed back reads as unchanged — correctly, nothing was left
# modified. This mirrors hooks/external-adversary.sh so the two backends measure the same thing; when
# one changes, change both.
# ANOTHER SESSION'S RUN STATE is left out (0.63.1). A parallel session of the same project writes
# its own .goalspec/checkpoint-<its id>.md while this adversary runs, and every such write was
# reported as this round's (observed on the team VPS, checkpoint-831306ab-… under session 23ebe429).
# A file named <kind>-<token>.<ext>, the token 8 hex digits or a full session id, belongs to the
# session the token names; it is skipped only when this session's id does not start with it AND a
# transcript of that session exists beside this session's own (below). This
# session's own files and files with no token stay measured: a warning too many, never one too few.
# Declared hole: an adversary that writes a file under a foreign-looking token is not seen.
# The token must name a session that EXISTS: a transcript <token>*.jsonl next to this session's own,
# in ${CLAUDE_CONFIG_DIR:-~/.claude}/projects/<project>/. Without that check any name ending in 8 hex
# digits passed as foreign — a date (report-20261017.md), a short sha, even this session's own id
# with a suffix — and an accidental write under such a name went unseen (adversary round, 0.63.1).
# No transcript directory found for this session -> nothing is skipped.
_gs_session_dir() {
  # $1 = this session's id. Prints the directory that holds its transcript, or nothing.
  [ -n "${1:-}" ] || return 0
  for _t in "${CLAUDE_CONFIG_DIR:-${HOME:-}/.claude}"/projects/*/"$1".jsonl; do
    [ -f "$_t" ] && { printf '%s\n' "${_t%/*}"; return 0; }
  done
  return 0
}
_gs_foreign_runstate() {
  # $1 = file name, $2 = this session's id, $3 = its transcript directory. Exit 0 = another
  # session's file.
  [ -n "${2:-}" ] && [ -n "${3:-}" ] || return 1
  case "$1" in *?.?*) ;; *) return 1 ;; esac  # <kind>-<token>.<ext>: no extension, not the shape
  _re='-([0-9a-f]{8}(-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})?)$'
  [[ ${1%.*} =~ $_re ]] || return 1
  case "$2" in "${BASH_REMATCH[1]}"*) return 1 ;; esac
  for _t in "$3/${BASH_REMATCH[1]}"*.jsonl; do
    [ -f "$_t" ] && return 0
  done
  return 1
}
SESSION_DIR=$(_gs_session_dir "$SESSION_KEY")
# ONE git process for every file (0.68.3). One `git hash-object` per path took 19 s on a checkout
# with ~2000 untracked files, past this hook's timeout, so the harness cut it at SubagentStart and
# SubagentStop (46 times in one user's checkout, 2026-10-14..23) and the round went unmeasured.
# `--stdin-paths` hashes them all in one process (2.4 s there). When it fails (an unreadable file
# stops it) or a name holds a newline (it reads one path per line), each such path is hashed alone,
# as before, so the output is the same line for line. Keep in step with external-adversary.sh.
_gs_hash_paths() {
  # $1 = the tree's root, $2 = the prefix printed before each path. stdin: NUL-delimited paths
  # relative to $1. Prints "<blob|unreadable|absent> <prefix><path>" per path, in input order.
  _hr=$1 _hp=$2 _hn=0 _hb=0 _hok=0
  _hpaths=() _hkind=() _hbatch=() _hsum=()
  while IFS= read -r -d '' _x; do
    _hpaths[_hn]=$_x
    if [ ! -f "$_hr/$_x" ]; then
      _hkind[_hn]=absent
    else
      case "$_x" in
        *$'\n'*) _hkind[_hn]=one ;;
        *) _hkind[_hn]=batch; _hbatch[_hb]="$_hr/$_x"; _hb=$((_hb + 1)) ;;
      esac
    fi
    _hn=$((_hn + 1))
  done
  if [ "$_hb" -gt 0 ] && _hout=$(printf '%s\n' "${_hbatch[@]}" | git -C "$_hr" hash-object --stdin-paths 2>/dev/null); then
    _hi=0
    while IFS= read -r _x; do _hsum[_hi]=$_x; _hi=$((_hi + 1)); done <<EOF_HASHES
$_hout
EOF_HASHES
    [ "$_hi" -eq "$_hb" ] && _hok=1
  fi
  _hi=0 _hj=0
  while [ "$_hi" -lt "$_hn" ]; do
    _x=${_hpaths[_hi]}
    case "${_hkind[_hi]}" in
      absent) printf 'absent %s\n' "$_hp$_x" ;;
      batch) if [ "$_hok" = 1 ]; then printf '%s %s\n' "${_hsum[_hj]}" "$_hp$_x"
             else printf '%s %s\n' "$(git -C "$_hr" hash-object -- "$_hr/$_x" 2>/dev/null || echo unreadable)" "$_hp$_x"; fi
             _hj=$((_hj + 1)) ;;
      *) printf '%s %s\n' "$(git -C "$_hr" hash-object -- "$_hr/$_x" 2>/dev/null || echo unreadable)" "$_hp$_x" ;;
    esac
    _hi=$((_hi + 1))
  done
}
fingerprint_tree() {
  # $1 = the tree's root. Its paths are relative when it is the cwd's repository (as before 0.64.0)
  # and absolute otherwise, so the notice says which tree a path is in.
  _r=$1
  _pre=""
  [ "$_r" = "$REPO_ROOT" ] || _pre="$_r/"
  printf 'HEAD %s\n' "$(git -C "$_r" rev-parse HEAD 2>/dev/null || echo unborn)"
  printf 'staged %s\n' "$(git -C "$_r" diff --cached 2>/dev/null | git hash-object --stdin 2>/dev/null || echo none)"
  git -C "$_r" ls-files -m -o -d --exclude-standard -z 2>/dev/null | _gs_hash_paths "$_r" "$_pre"
  for f in "$_r"/.goalspec/*; do
    [ -f "$f" ] || continue
    _gs_foreign_runstate "${f##*/}" "$SESSION_KEY" "$SESSION_DIR" && continue
    printf '%s %s\n' "$(git -C "$_r" hash-object -- "$f" 2>/dev/null || echo unreadable)" "$_pre${f#"$_r"/}"
  done
}

# The `also` lines, names only; then every tree in $ROOTS, each under a `root` line. The names first: a start cut by
# its timeout half way through the trees must still say which of them are whose (adversary round, 0.77.3).
fingerprint() {
  [ -z "$ALSO" ] || printf '%s\n' "$ALSO"
  while IFS= read -r _root; do
    [ -n "$_root" ] || continue
    printf 'root %s\n' "$_root"
    fingerprint_tree "$_root"
  done <<EOF_ROOTS
$ROOTS
EOF_ROOTS
}

# Several prompts' trees may take a start to its timeout: say in the snapshot that it got to the end.
_gs_done() {
  [ "$(printf '%s\n' "$ALSO" | grep -c '^also for ')" -le 1 ] || printf 'also done\n' >> "$SNAP" 2>/dev/null || true
}

# The trees of this session's repository that a prompt ($1, its hash) named and that are still there, one per line.
# When it named none, the one the session is in now. The same when it named only the main checkout the session was
# in then and the session has moved to a worktree of it since, as before 0.79.1: prompts name files of the main
# checkout in passing (the goal-spec, memory/). A worktree, or another repository, is never dropped for that.
_gs_prompt_trees() {
  _was="" _named="" _other=""
  while IFS= read -r _t; do
    case "$_t" in
      "") ;;
      "cwd "*) _was=${_t#cwd } ;;
      *) [ "$(git -C "$_t" rev-parse --show-toplevel 2>/dev/null)" = "$_t" ] || continue
         [ "$_t" = "$_was" ] && [ -d "$_t/.git" ] && [ "$(_gs_common "$_t")" = "$(_gs_common "$REPO_ROOT")" ] || _other=1
         _named="${_named:+$_named
}$_t" ;;
    esac
  done <<EOF_TREES
$(cat "$SNAP_DIR/prompt-trees.$1" 2>/dev/null)
EOF_TREES
  [ -n "$_other" ] || _named=$REPO_ROOT
  printf '%s\n' "$_named"
}

if [ "$MODE" = "start" ]; then
  # The trees of every record waiting (see SEVERAL AT ONCE at the top); without one, the cwd's repository.
  ROOTS=""
  ALSO=""
  if [ -f "$SNAP" ]; then
    # The same agent, started again with no spawn before it, so a record waiting is another's. It goes on with the
    # review its prompt named: the other repositories in its last snapshot stay, and the trees of this repository
    # are read from what the prompt left. Not from the snapshot's `root` lines: they may be the cwd's repository
    # of then, or a worktree removed since, and keeping them sent the partner to the wrong tree (0.77.2).
    while IFS= read -r _l; do
      case "$_l" in
        "also for "*)
          _own=$(_gs_prompt_trees "${_l#also for }")
          ROOTS="${ROOTS:+$ROOTS
}$_own"
          _l="$_l
$(printf '%s\n' "$_own" | sed 's/^/also own /')" ;;
        "also own "*|"also done"|"") continue ;;
      esac
      ALSO="${ALSO:+$ALSO
}$_l"
    done <<EOF_ALSO
$(grep '^also ' "$SNAP" 2>/dev/null)
EOF_ALSO
  else
    _n=0
    for _f in "$TARGETS".*; do
      [ -f "$_f" ] || continue
      # A spawn that was denied never starts: its record goes after an hour.
      [ -z "$(find "$_f" -mmin +60 2>/dev/null)" ] || { rm -f "$_f" 2>/dev/null; continue; }
      _own=$(grep -v '^also ' "$_f" 2>/dev/null || true)
      [ -n "$_own" ] || _own=$REPO_ROOT
      ROOTS="${ROOTS:+$ROOTS
}$_own"
      ALSO="${ALSO:+$ALSO
}$(grep '^also for ' "$_f" 2>/dev/null)
$(printf '%s\n' "$_own" | sed 's/^/also own /')
$(grep '^also ' "$_f" 2>/dev/null | grep -v '^also for ')"
      _n=$((_n + 1)) _last=$_f
    done
    ALSO=$(printf '%s\n' "$ALSO" | grep . || true)
    # Alone, it is this agent's. With others it stays for their starts, and its own stop removes it.
    [ "$_n" != 1 ] || rm -f "$_last" 2>/dev/null
  fi
  ROOTS=$(printf '%s\n' "$ROOTS" | awk 'NF && !seen[$0]++')
  [ -n "$ROOTS" ] || ROOTS=$REPO_ROOT
  fingerprint > "$SNAP" 2>/dev/null || true
  _gs_done
  # The content this round starts from, for the subagent-first gate of the external partner
  # (0.66.0, hooks/lib/subagent_gate.py): a hold counts only if the content did not change during
  # the round. Fail-open: no library (a --compare copy without CLAUDE_PLUGIN_ROOT) means no record.
  GATE_PY="$(dirname "$0")/lib/subagent_gate.py"
  [ -f "$GATE_PY" ] || GATE_PY="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib/subagent_gate.py"
  [ -f "$GATE_PY" ] && printf '%s\n' "$ROOTS" "$ALSO" | "$PY" "$GATE_PY" start "$SNAP_DIR" "$AGENT_KEY" >/dev/null 2>&1 || true
  exit 0
fi

# stop: no snapshot means this hook did not see the start (installed mid-run, unwritable state directory,
# a harness that skipped the event). Silence is correct — claiming "no writes detected" from a
# measurement that never ran is the broken instrument this whole rail is about.
[ -f "$SNAP" ] || exit 0

# The trees the start measured, from its snapshot, less those of another adversary's prompt; a snapshot
# without them (0.63.1 or older) was the cwd's repository.
BEFORE=$(cat "$SNAP" 2>/dev/null || true)
GATE_PY="$(dirname "$0")/lib/subagent_gate.py"
[ -f "$GATE_PY" ] || GATE_PY="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib/subagent_gate.py"
# A start of several prompts' trees that was cut has nothing to compare, so nothing to report.
_n=$(printf '%s\n' "$BEFORE" | grep -c '^also for ')
CUT=""
[ "$_n" -le 1 ] || printf '%s\n' "$BEFORE" | grep -q '^also done$' || CUT=1
BEFORE=$(printf '%s\n' "$BEFORE" | sed '/^also done$/d')
set -- "$TARGETS".*
if [ -f "$GATE_PY" ] && { [ -e "$1" ] || [ "$_n" -gt 1 ]; }; then
  _own=$("$PY" "$GATE_PY" own "$SNAP" "$(printf '%s' "$FIRST" | cut -f4)" 2>/dev/null || true)
  [ -z "$_own" ] || BEFORE=$_own
fi
ROOTS=$(printf '%s\n' "$BEFORE" | sed -n 's/^root //p')
ALSO=$(printf '%s\n' "$BEFORE" | grep '^also ' || true)
[ -z "$CUT" ] || ROOTS=$(printf '%s\n' "$ALSO" | sed -n 's/^also own //p' | awk '!seen[$0]++')
[ -n "$ROOTS" ] || ROOTS=$REPO_ROOT

AFTER=$(fingerprint 2>/dev/null || true)
# When this round began: the snapshot was last written by `start` or by the previous stop's re-arm.
# Read before the re-arm below rewrites it; other_writer.py looks only at writes since then.
START_TS=$("$PY" -c 'import os, sys; print(os.path.getmtime(sys.argv[1]))' "$SNAP" 2>/dev/null || echo 0)
# RE-ARM, do not delete. A subagent can stop and then keep going (a harness that resumes it, a
# teammate message, a hook that hands it more context), and 0.44.0 deleted the snapshot on the first
# stop — so everything the agent did afterwards was unmeasured, silently. That is exactly what
# happened in the recorded 2026-09-12 incident: the writes this rail exists to catch landed AFTER
# the first stop and no second firing could see them. Making AFTER the new baseline means the next
# stop measures only the new delta.
printf '%s\n' "$AFTER" > "$SNAP" 2>/dev/null || true
_gs_done

[ "$BEFORE" = "$AFTER" ] && exit 0
[ -z "$CUT" ] || exit 0

# Name the path column of every line present in exactly one capture. A changed blob yields two
# differing lines for the same path; sort -u collapses them. The two HEADER lines carry no path, so
# they get NAMED rather than stripped: without this the generic rule prints their bare hash as if it
# were a filename, which is how case 05 (a staged change) first came back reporting a 40-char hex
# string as a modified file. Keep this in step with the identical extractor in external-adversary.sh.
CHANGED=$(diff <(printf '%s\n' "$BEFORE") <(printf '%s\n' "$AFTER") 2>/dev/null \
          | grep -E '^[<>]' \
          | sed -E -e 's/^[<>] HEAD .*/(HEAD moved: a commit or checkout happened during the run)/' \
                   -e 's/^[<>] staged .*/(the git index: content was staged or unstaged)/' \
                   -e 's/^[<>] [^ ]+ ?//' \
          | grep -v '^$' | sort -u || true)
[ -z "$CHANGED" ] && CHANGED="(content changed but no path could be named — inspect \`git status\` by hand)"

# WHO WROTE IT, when the record proves it (0.65.0, p-2bf372e6e3). A path whose whole change is
# another session's recorded Write/Edit calls, chained from the content before to the content after,
# becomes an `other <sid8> <path>` line; every other path stays a `path` line, as before.
# hooks/lib/other_writer.py has the chain and its limits. No library (a --compare baseline copied
# alone without CLAUDE_PLUGIN_ROOT) or any error -> every path stays a `path` line.
OTHER_PY="$(dirname "$0")/lib/other_writer.py"
[ -f "$OTHER_PY" ] || OTHER_PY="${CLAUDE_PLUGIN_ROOT:-}/hooks/lib/other_writer.py"
LINES=""
if [ -f "$OTHER_PY" ]; then
  LINES=$(printf '%s\0%s\0%s' "$BEFORE" "$AFTER" "$CHANGED" \
          | "$PY" "$OTHER_PY" attribute "$SESSION_KEY" "$START_TS" "$REPO_ROOT" 2>/dev/null || true)
fi
[ -n "$LINES" ] || LINES=$(printf '%s\n' "$CHANGED" | sed 's/^/path /')

# DO NOT EMIT HERE. This is the half of 0.44.0 that was wrong, and it was worse than useless.
# MEASURED on 2026-09-12 in a real session (3-tier-memory, session 035edc21): a SubagentStop hook
# emitting `systemMessage`/`additionalContext` has its output delivered to the SUBAGENT THAT JUST
# STOPPED, not to the executor — it lands in that agent's own transcript as
# `type: attachment, isSidechain: true`, and the executor's transcript contains it ZERO times. So the
# party that needed the warning never saw it, and the party the warning is ABOUT received a text
# written in the second person ("YOU edited under an in-flight verifier... decide what to keep or
# revert"). The goal-adversary read it as addressed to itself, concluded it had become the executor,
# and wrote to five files in the repo under review. The detector of adversary writes had become their
# trigger.
#
# So the finding is RECORDED here and REPORTED from a hook whose output does reach the executor:
# hooks/report-adversary-writes.sh, on `Stop`. That routing is measured too, in the same transcript:
# a `hookName: "Stop"` attachment lands with `isSidechain: false` in the executor's own file.
#
# One record per firing, append-only, in this SESSION's run directory so a different session never
# picks it up. The reporter reads, emits, and deletes.
FINDINGS="$SNAP_DIR/findings"
{
  printf 'ts=%s agent=%s repo=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$AGENT_KEY" "$REPO_ROOT"
  printf '%s\n' "$LINES"
  printf 'end\n'
} >> "$FINDINGS" 2>/dev/null || true
exit 0
