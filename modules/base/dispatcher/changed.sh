# A bd hook: something changed in a list. `dispatch watch` looks at `changed`. The path units see the `pending` files
# and ring every dispatcher, because each may own epics of this list; but not the one that made the change ($DISPATCHER).
run=${DISPATCHER_RUNTIME:-/run/user/$UID/dispatcher}
touch "$run/changed"
for profile in @profiles@; do
  [ "$profile" = "${DISPATCHER-}" ] || touch "$run/$profile/pending"
done
