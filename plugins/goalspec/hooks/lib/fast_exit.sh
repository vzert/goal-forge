# fast_exit.sh -- sourced by the hooks that run on every tool call, prompt or stop.
#
# Why: each of these hooks started python to learn, almost always, that it had nothing to say. On
# one Linux host the three hooks of one Bash call cost 96-353 ms EACH (python start, the shared
# module, a parse of the whole transcript); bash alone starts in 5 ms.
#
# Contract: every function here tests a NECESSARY condition of the hook speaking. It returns 0
# ("nothing to say, exit now") only when that condition is certainly absent, and non-zero on any
# doubt: an unreadable or missing transcript, an escaped path (Windows), a grep error, a \u00xx
# escape that could spell a letter. Non-zero means "run the python as before", so a wrong guess
# costs time, never a decision. A new way for a hook to speak must be added here first:
# test/fast-exit-branches.py compares each hook with and without this file.
#
# Inside a goalspec session the two brakes also use gs_quiet (end of this file): the mark each one
# left when it was last silent says what must appear in the NEW part of the transcript for it to speak.

# gs_field <name>: sets GS_VAL to a top-level string of the payload. Fails unless the key is there
# once and its value is not empty nor escaped. (A key quoted inside a string shows as \"name\".)
gs_field() {
  local rest
  GS_VAL=""
  case "$INPUT" in *"\"$1\""*) ;; *) return 1 ;; esac
  rest=${INPUT#*"\"$1\""}
  case "$rest" in *"\"$1\""*) return 1 ;; esac
  rest=${rest#"${rest%%[!: ]*}"}
  case "$rest" in '"'*) ;; *) return 1 ;; esac
  rest=${rest#\"}
  GS_VAL=${rest%%\"*}
  case "$GS_VAL" in ''|*\\*) return 1 ;; esac
}

# Sets GS_TP to the payload's transcript_path. Fails unless it is there once, unescaped, a file.
gs_transcript() {
  GS_TP=""
  gs_field transcript_path || return 1
  GS_TP=$GS_VAL
  [ -f "$GS_TP" ] && [ -r "$GS_TP" ]
}

# gs_absent <ERE>: 0 only when grep read the whole transcript and found no match (exit status 1).
# An escape that could spell a letter of the words looked for (GS_ESCAPED) counts as a match.
gs_absent() {
  gs_transcript || return 1
  LC_ALL=C grep -aqiE -e "$1" -e "$GS_ESCAPED" -- "$GS_TP" 2>/dev/null
  [ $? -eq 1 ]
}

# Escapes that could spell a letter: \u0020-\u007f, and the three that python's re.I takes for i or s
# (U+0130, U+0131, U+017F).
GS_ESCAPED='\\u(00[2-7][0-9a-f]|013[01]|017f)'
# JSON allows any blank around the colon, so the shapes below use [[:space:]]*.
# The raw-JSON shapes of terminal_actions' goalspec_entry: the typed command tag, the Skill call.
GS_ENTRY='command-name[^ ]{0,16}goalspec|"skill"[[:space:]]*:[[:space:]]*"[^"]*goalspec'
GS_INTERVIEW='command-name[^ ]{0,16}goalspec:interview|"skill"[[:space:]]*:[[:space:]]*"[^"]*interview'
# GOAL_SPEC_RE inside a JSON string: '#', any whitespace (raw, \n, \u00a0), 'Goal-spec'. python's re.I
# also takes the two-byte long s (U+017F) for the s.
GS_HEADING='#([^A-Za-z0-9]|\\[a-z]|\\u[0-9a-f]{4})*goal-(s|..)pec'
# A Write or Edit of a .goalspec checkpoint.
GS_CHECKPOINT_WRITE='"file_path"[[:space:]]*:[[:space:]]*"[^"]*goalspec[^"]*checkpoint'

gs_never_entered()     { gs_absent "$GS_ENTRY"; }
gs_no_interview()      { gs_absent "$GS_INTERVIEW"; }
gs_no_own_checkpoint() { gs_absent "$GS_CHECKPOINT_WRITE"; }
gs_no_session_name()   { gs_absent 'session[^A-Za-z0-9]{1,8}name'; }

# No spec heading and no entry, in the transcript or in the payload (last_assistant_message).
gs_no_spec_nor_entry() {
  gs_absent "$GS_HEADING|$GS_ENTRY" || return 1
  printf '%s' "$INPUT" | LC_ALL=C grep -aqiE -e "$GS_HEADING" -e "$GS_ESCAPED" 2>/dev/null
  [ $? -eq 1 ]
}

# No word any of terminal_actions' PUSH/MERGE/DEPLOY/DESTRUCTIVE patterns needs, anywhere in the
# payload. "rm" needs a non-word character after it.
gs_no_terminal_word() {
  case "$INPUT" in
    ''|*'\u00'*) return 1 ;;
    *push*|*merge*|*deploy*|*--prod*|*publish*|*apply*|*delete*|*migrate*|*upgrade*) return 1 ;;
    *rm[!A-Za-z0-9_]*) return 1 ;;
  esac
  return 0
}

# The payload names no .goalspec checkpoint at all.
gs_payload_without_checkpoint() {
  case "$INPUT" in ''|*'\u00'*|*checkpoint*) return 1 ;; esac
  return 0
}

# Nothing for watch-shared-checkout.sh: before a tool call, no string of the payload has "git ... commit" or
# "git ... push" with no shell separator between them; after one, no goalspec checkpoint is named.
gs_no_git_commit_nor_checkpoint() {
  case "$INPUT" in ''|*'\u00'*) return 1 ;; esac
  gs_field hook_event_name || return 1
  if [ "$GS_VAL" != PreToolUse ]; then
    case "$INPUT" in *goalspec*checkpoint*) return 1 ;; esac
    return 0
  fi
  case "$INPUT" in *git*commit*|*git*push*) ;; *) return 0 ;; esac
  printf '%s' "$INPUT" | LC_ALL=C grep -aqE \
    'git([^;&|"\]|\\.)*([[:space:]]|\\[nrt])(commit|push)([^A-Za-z0-9_]|$)' 2>/dev/null
  [ $? -eq 1 ]
}

# A call made inside a subagent: both brakes ignore it. The harness writes agent_id before tool_input;
# only that part of the payload is looked at, so nothing in the tool's own input can pass for it.
gs_subagent_call() {
  case "$INPUT" in *'"tool_input"'*) ;; *) return 1 ;; esac
  case "${INPUT%%'"tool_input"'*}" in
    *'"agent_id":"'[A-Za-z0-9]*|*'"agent_id": "'[A-Za-z0-9]*) return 0 ;;
  esac
  return 1
}

# What has to appear in the new part of the transcript for a brake to speak, per kind of mark.
# python's re.I also takes the dotless i (U+0131, two bytes) for the i. A close and a spec count only
# in the assistant's own events, one per line, so both have to be on a line of that type: a tool
# result or a hook message that quotes the marker is far more common and changes nothing.
GS_CLOSE='\[complet(i|..)on-rev(i|..)ew:'
GS_ASSISTANT='"type"[[:space:]]*:[[:space:]]*"assistant"'

# gs_quiet <hook> <setting>: 0 when the hook's own mark (lib/quiet_mark.py) says it was silent up to a
# byte, the transcript still has there the line it had, and the part after it holds nothing that could
# make the hook speak. No mark, a mark of another plugin copy, transcript or setting: 1, run python.
gs_quiet() {
  local sid tp base f="" dir v root path start kind need setting tail
  gs_field session_id || return 1
  sid=$GS_VAL
  case "$sid" in *[!A-Za-z0-9_-]*) return 1 ;; esac
  gs_transcript || return 1
  tp=$GS_TP
  for base in "${XDG_STATE_HOME:-}" "${HOME:-}/.local/state"; do
    case "$base" in /*) ;; *) continue ;; esac
    f=$base/goalspec/run-$sid/quiet-$1
    [ -f "$f" ] && break
    f=""
  done
  [ -n "$f" ] || return 1
  dir=${f%/*}
  [ -O "$dir" ] && [ ! -L "$dir" ] && [ -O "$f" ] && [ ! -L "$f" ] || return 1
  {
    IFS= read -r v && IFS= read -r root && IFS= read -r path && IFS= read -r start &&
      IFS= read -r kind && IFS= read -r need && IFS= read -r setting && IFS= read -r tail
  } < "$f" || return 1
  [ "$v" = goalspec-quiet-1 ] && [ "$root" = "${CLAUDE_PLUGIN_ROOT:-}" ] && [ "$path" = "$tp" ] &&
    [ "$setting" = "$2" ] && [ -n "$tail" ] || return 1
  case "$start$need" in *[!0-9]*) return 1 ;; esac
  tail -c "+$start" -- "$tp" 2>/dev/null | {
    IFS= read -r v && [ "$v" = "$tail" ] || exit 1
    case "$kind" in
      done) exit 0 ;;
      entry) LC_ALL=C grep -aqiE -e "$GS_ENTRY" -e "$GS_ESCAPED" ;;
      close) LC_ALL=C grep -aqiE -e "$GS_ASSISTANT.*$GS_CLOSE|$GS_CLOSE.*$GS_ASSISTANT" -e "$GS_ESCAPED" ;;
      spec) LC_ALL=C grep -aqiE -e "$GS_ASSISTANT.*$GS_HEADING|$GS_HEADING.*$GS_ASSISTANT" -e "$GS_ESCAPED" ;;
      count)
        LC_ALL=C grep -aoiE -e '"type"[[:space:]]*:[[:space:]]*"tool_use"' -e "$GS_ESCAPED" | {
          v=0
          while IFS= read -r tail; do
            case "$tail" in \"*) v=$((v + 1)) ;; *) exit 1 ;; esac
            [ "$v" -lt "$need" ] || exit 1
          done
        }
        exit ;;
      *) exit 1 ;;
    esac
    [ $? -eq 1 ]
  }
}
