# The omp session that holds the loop and the workers of one profile's dispatcher. systemd starts it again whenever it ends.
# `--resume`, because `omp --restore` needs a terminal; the loop itself wakes the workers that were cut off.

state=${DISPATCHER_STATE:-$HOME/.local/state/dispatcher}/$DISPATCHER_PROFILE
mkdir -p "$state/sessions" "$state/empty"
cd "$state/empty"
find "$state/sessions" -mindepth 1 -maxdepth 1 -mtime +30 -exec rm -r {} +

# The loop deletes this file when no worker of the old session is needed any more.
resume=--resume
if [[ ! -s $state/session ]]; then
  resume=--session-id
  cat /proc/sys/kernel/random/uuid >"$state/session"
fi

exec omp --profile "$DISPATCHER_PROFILE" -p --wait-async "$resume" "$(<"$state/session")" --session-dir "$state/sessions" \
  --config @config@ --model @model@ \
  --append-system-prompt "You start one program and do nothing else." \
  "Call eval once with language py, timeout 0 and exactly this code:
import sys; sys.path.insert(0, '@dir@'); import dispatcher; dispatcher.serve(agent, wait, write, tool)
Then end your turn. The cell runs in the background for good. Call no other tool, and answer everything that arrives later with: ok"
