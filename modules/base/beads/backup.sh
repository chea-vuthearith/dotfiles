# Copies every Beads list to another disk: its database through the running server (incremental, history
# included), and its folder.

data=${XDG_DATA_HOME:-$HOME/.local/share}/beads
dest=${BEADS_BACKUP_DIR:-@dest@}
DOLT_CLI_PASSWORD=$(<"$data/password")
# the server's dolt settings, which turn usage reports off
export DOLT_CLI_PASSWORD DOLT_ROOT_PATH=$data/dolt
port=${BEADS_DOLT_SERVER_PORT:-@port@}

# an unmounted disk would otherwise fill the system disk
[[ -v BEADS_BACKUP_DIR ]] || mountpoint -q "@mount@"

umask 077
mkdir -p "$dest/databases" "$dest/lists"
failed=0
for meta in "$data"/lists/*/.beads/metadata.json; do
  [[ -e $meta ]] || continue
  db=$(jq -er .dolt_database "$meta")
  if dolt --host 127.0.0.1 --port "$port" --user root --no-tls --use-db "$db" \
    sql -r null -q "CALL DOLT_BACKUP('sync-url', 'file://$dest/databases/$db')"; then
    echo "backed up $db"
  else
    echo "backup of $db failed" >&2
    failed=1
  fi
done
rsync -a --exclude '/.*' "$data/lists/" "$dest/lists/"
exit "$failed"
