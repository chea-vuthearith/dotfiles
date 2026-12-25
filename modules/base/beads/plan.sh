# plan [WHAT...]   opens a planner to talk to, in the current project; without words it asks what to plan
# plan CARD        takes that card up: one in Todo, Planning, Planned or In review, from anywhere
# One word with a dash is a card id. The card's rules are in `dispatch plan` (../dispatcher/dispatcher.py), which also
# names the omp profile for it. Without a card `omp` picks the profile of the folder's project itself.

options=(--model @plan)
if [[ $# == 1 && $1 =~ ^[a-z0-9][a-z0-9-]*-[a-z0-9]+(\.[0-9]+)*$ ]]; then
  pane=-
  if [[ -n ${TERN_PANE-} ]]; then pane=$(uname -n):$TERN_PANE; fi
  found=$(dispatch plan "$1" "$pane" --check </dev/null)
  mapfile -t card < <(jq -r '.list, .source, .checkout, .column, .profile' <<<"$found")
  list=${card[0]} source=${card[1]} checkout=${card[2]} column=${card[3]}
  options=(--profile "${card[4]}" "${options[@]}")

  in_source() { identify && [[ $source == "$origin" || $source == "$main" ]]; }
  if [[ $list == personal ]]; then
    cd
  elif ! in_source; then
    if ! { [[ -n $checkout ]] && cd "$checkout" 2>/dev/null && in_source; }; then
      echo "plan: $(uname -n) has no checkout of $source at ${checkout:-a known place}; run this again inside one" >&2
      exit 1
    fi
  fi
  dispatch plan "$1" "$pane" </dev/null >/dev/null
  text="Take up the card $1 (bd @$list show $1). It was in $column."
else
  text=${*:-Ask me what to plan.}
  if ! identify; then text+=$'\n\n'"This is not in a repo: plan in the list personal (bd @personal)."; fi
fi

exec omp "${options[@]}" "/skill:planner $text"
