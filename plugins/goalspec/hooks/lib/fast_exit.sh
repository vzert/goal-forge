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

# Sets GS_TP to the payload's transcript_path. Fails unless it is there once, unescaped, a file.
gs_transcript() {
  local rest
  GS_TP=""
  case "$INPUT" in *'"transcript_path"'*) ;; *) return 1 ;; esac
  rest=${INPUT#*'"transcript_path"'}
  case "$rest" in *'"transcript_path"'*) return 1 ;; esac
  rest=${rest#"${rest%%[!: ]*}"}
  case "$rest" in '"'*) ;; *) return 1 ;; esac
  rest=${rest#\"}
  GS_TP=${rest%%\"*}
  case "$GS_TP" in ''|*\\*) return 1 ;; esac
  [ -f "$GS_TP" ] && [ -r "$GS_TP" ]
}

# gs_absent <ERE>: 0 only when grep read the whole transcript and found no match (exit status 1).
# A \u0020-\u007f escape could spell any of the words looked for, so it counts as a match.
gs_absent() {
  gs_transcript || return 1
  LC_ALL=C grep -aqiE -e "$1" -e '\\u00[2-7][0-9a-f]' -- "$GS_TP" 2>/dev/null
  [ $? -eq 1 ]
}

# The raw-JSON shapes of terminal_actions' goalspec_entry: the typed command tag, the Skill call.
GS_ENTRY='command-name[^ ]{0,16}goalspec|"skill" *: *"[^"]*goalspec'
GS_INTERVIEW='command-name[^ ]{0,16}goalspec:interview|"skill" *: *"[^"]*interview'
# GOAL_SPEC_RE inside a JSON string: '#', any whitespace (raw, \n, \u00a0), 'Goal-spec'. python's re.I
# also takes the two-byte long s (U+017F) for the s.
GS_HEADING='#([^A-Za-z0-9]|\\[a-z]|\\u[0-9a-f]{4})*goal-(s|..)pec'
# A Write or Edit of a .goalspec checkpoint.
GS_CHECKPOINT_WRITE='"file_path" *: *"[^"]*goalspec[^"]*checkpoint'

gs_never_entered()     { gs_absent "$GS_ENTRY"; }
gs_no_interview()      { gs_absent "$GS_INTERVIEW"; }
gs_no_own_checkpoint() { gs_absent "$GS_CHECKPOINT_WRITE"; }
gs_no_session_name()   { gs_absent 'session[^A-Za-z0-9]{1,8}name'; }

# No spec heading and no entry, in the transcript or in the payload (last_assistant_message).
gs_no_spec_nor_entry() {
  gs_absent "$GS_HEADING|$GS_ENTRY" || return 1
  printf '%s' "$INPUT" | LC_ALL=C grep -aqiE -e "$GS_HEADING" 2>/dev/null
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
