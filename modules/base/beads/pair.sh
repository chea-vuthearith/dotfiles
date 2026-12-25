# pair CARD   work on a card in In review together with a worker, in its worktree on the server; also goes on with a
#             session that was closed. The rules are in `dispatch pair` (../dispatcher/dispatcher.py).
if [[ $# != 1 || $1 == -* ]]; then
  echo "usage: pair CARD" >&2
  exit 1
fi
pane=-
if [[ -n ${TERN_PANE-} ]]; then pane=$(uname -n):$TERN_PANE; fi
exec dispatch pair "$1" "$pane"
