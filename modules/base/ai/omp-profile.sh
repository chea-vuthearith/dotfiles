# omp-profile [FOLDER | SESSION_FILE]   the omp profile a session file lies in, or that the folder's project uses
# omp-profile --check PROFILE           after a start on PROFILE: asks the server, and says so when that was wrong or unsure
# omp-profile --refresh                 fetches the copy
# A project's profile is stored on the server beside its Beads list (`dispatch profile` sets it). Other hosts read a copy
# of `bd lists`, so omp starts without waiting for the server; ./omp/extensions/project-profile.ts runs --check after it.
copy=${XDG_STATE_HOME:-$HOME/.local/state}/omp-profile/lists

on_server() { [[ $(uname -n) == @server@ ]]; }

refresh() {
  mkdir -p "${copy%/*}"
  local new
  new=$(mktemp "$copy.XXXXXX")
  if ssh -T -o BatchMode=yes -o ConnectTimeout=5 @server@ bd lists >"$new" 2>/dev/null; then
    mv "$new" "$copy"
  else
    rm "$new"
    return 1
  fi
}

# The profile of the project in the current folder.
of_project() {
  local rows profile
  if ! identify; then
    echo default
    return
  fi
  if on_server; then rows=$(list_rows); else rows=$(cat "$copy" 2>/dev/null) || true; fi
  profile=$(awk -F'\t' -v origin="$origin" -v main="$main" '
    origin != "" && $2 == origin { found = $4; exit }
    $2 == main { found = $4 }
    END { print found }' <<<"$rows")
  echo "${profile:-default}"
}

case ${1-} in
  --refresh) on_server || refresh ;;
  --check)
    if on_server || ! identify; then exit; fi
    if refresh; then
      now=$(of_project)
      [[ $now == "$2" ]] || echo "This project uses the omp profile $now, but this session runs on $2: the copy on $(uname -n) was old. Quit and start omp again to switch."
    elif [[ -e $copy ]]; then
      echo "The server does not answer. This session uses the omp profile $2, as the server said on $(date -r "$copy" '+%d %b, %H:%M')."
    else
      echo "The server does not answer and $(uname -n) has no copy of the projects' omp profiles yet. This session uses $2."
    fi
    ;;
  *)
    path=$(realpath -m -- "${1:-.}")
    root=$(realpath -m -- "$HOME/${PI_CONFIG_DIR:-.omp}")
    case $path in
      "$root"/profiles/*/*)
        name=${path#"$root"/profiles/}
        echo "${name%%/*}"
        ;;
      "$root"/*) echo default ;;
      *)
        if [[ -d $path ]]; then cd "$path"; fi
        of_project
        ;;
    esac
    ;;
esac
