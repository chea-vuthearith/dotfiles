# The Dolt server behind every Beads list, with a password made on first start.

data=${XDG_DATA_HOME:-$HOME/.local/share}/beads
umask 077
mkdir -p "$data/dolt"
if [[ ! -s $data/password ]]; then
  head -c 32 /dev/urandom | base64 -w0 | tr -d '+/=' >"$data/password"
fi
DOLT_ROOT_PASSWORD=$(<"$data/password")
export DOLT_ROOT_PASSWORD DOLT_ROOT_PATH=$data/dolt
# usage reports to dolt's makers are on by default; restoring a backup needs a commit author
dolt config --global --add metrics.disabled true >/dev/null
dolt config --global --add user.name beads >/dev/null
dolt config --global --add user.email beads@localhost >/dev/null
exec dolt sql-server --loglevel warning --data-dir "$data/dolt" \
  --host 127.0.0.1 --port "${BEADS_DOLT_SERVER_PORT:-@port@}"
