# omp, resumed in the same pane when it crashes: `--restore` reopens the session and goes on with the
# interrupted turn and subagents. A quit, SIGTERM and SIGHUP end it as usual, and so does the fourth
# crash within an hour. extensions/crash-resume.ts writes the relaunch arguments.
# One Telegram message per hour of crashes says that the session came back (sent by the extension in the resumed
# omp), and one more if it does not come back.
# A function, not a wrapper script: omp stays the pane's foreground process, which tern-msg looks up.
omp() {
  if [[ ! -t 0 || ! -t 1 ]]; then
    command omp "$@"
    return
  fi
  zmodload zsh/system zsh/datetime
  local file code key notice
  local -a args=("$@") crashes=()
  while true; do
    file=${XDG_RUNTIME_DIR:-/tmp}/omp-resume/$sysparams[pid]
    rm -f -- "$file"
    OMP_RESUME_FILE=$file OMP_CRASH_CODE=$notice command omp "${args[@]}"
    code=$?
    if [[ ! -s $file ]]; then
      # a resumed omp that ended before its session opened, and not by Ctrl+C or a closed pane
      (($#crashes)) && [[ $code != (0|129|130|143) ]] && _omp_crash_alert $code "${args[@]}"
      return $code
    fi
    args=("${(@0)$(<$file)}")
    rm -f -- "$file"
    [[ -s $args[-1] ]] || return $code
    case $code in
      # an uncaught error; omp records a quit in the session before anything in its teardown can throw
      1) tac -- "$args[-1]" | grep -m1 '"customType":"session_exit"' | grep -q '"kind":"normal"' && return $code ;;
      # SIGILL, SIGTRAP, SIGABRT, SIGBUS, SIGFPE, SIGKILL (out of memory), SIGSEGV
      13[2-7] | 139) ;;
      *) return $code ;;
    esac
    while (($#crashes && crashes[1] < EPOCHSECONDS - 3600)); do shift crashes; done
    crashes+=($EPOCHSECONDS)
    notice=
    (($#crashes == 1)) && notice=$code
    if (($#crashes > 3)); then
      _omp_crash_alert $code "${args[@]}"
      print -ru2 -- "omp crashed $#crashes times within an hour (last exit code $code), so it was not resumed again. To resume it: omp ${(j: :)${(@q)args}}"
      return $code
    fi
    print -ru2 -- "omp crashed (exit code $code); resuming the session, try $#crashes of 3"
    # terminal replies meant for the dead omp would land in the new one's prompt
    while read -t 0 -rsk 1 key; do :; done
  done
}

# exit code, then omp's arguments ending in the session file, whose first line holds its title
_omp_crash_alert() {
  local title=$(head -n1 -- "$@[-1]" | jq -r '.title // empty' 2>/dev/null)
  print -r -- "💥 $HOST · $PWD:t

omp crashed (exit code $1) in \"${title:-$@[-1]:t:r}\" and did not come back. To resume it: omp ${(j: :)${(@q)@[2,-1]}}" |
    telegram-send &!
}
