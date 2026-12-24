# The Dolt server behind every Beads list, with a password made on first start.

data=${XDG_DATA_HOME:-$HOME/.local/share}/beads
umask 077
mkdir -p "$data/dolt"
if [[ ! -s $data/password ]]; then
  head -c 32 /dev/urandom | base64 -w0 | tr -d '+/=' >"$data/password"
fi
DOLT_ROOT_PASSWORD=$(<"$data/password")
export DOLT_ROOT_PASSWORD DOLT_ROOT_PATH=$data/dolt
# dolt reports usage to its makers unless told not to
dolt config --global --add metrics.disabled true >/dev/null
exec dolt sql-server --loglevel warning --data-dir "$data/dolt" \
  --host 127.0.0.1 --port "${BEADS_DOLT_SERVER_PORT:-@port@}"
