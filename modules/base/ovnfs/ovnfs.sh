# The ovnfs command (see ./default.nix). A daemon with its own state (OVNFS_STATE or --state, as in a test)
# is left alone.
verb=""
own=${OVNFS_STATE:-}
skip=0
for arg in "$@"; do
  if ((skip)); then
    skip=0
    continue
  fi
  case $arg in
    --state | --mount)
      own=1
      skip=1
      ;;
    --state=* | --mount=*) own=1 ;;
    --color) skip=1 ;;
    -*) ;;
    *)
      verb=$arg
      break
      ;;
  esac
done

if [[ -z $own ]]; then
  case $verb in
    new | fork | run | attach | send)
      free=$(($(stat -f -c '%a * %S / 1073741824' "$HOME")))
      if ((free < ${OVNFS_MIN_FREE_GIB:-10})); then
        echo "ovnfs: $free GiB free on the disk, too little to open a checkout. Try ovnfs-gc (OVNFS_MIN_FREE_GIB=0 overrides)." >&2
        exit 1
      fi
      ;;
  esac
  case $verb in
    stop | restart) exec systemctl --user "$verb" ovnfs.service ;;
    update)
      echo "ovnfs: comes from the dotfiles; bump modules/base/ovnfs/default.nix" >&2
      exit 1
      ;;
    "" | help | version | completion | config | serve) ;;
    # no fallback: without the unit, ovnfs would start a daemon of its own, outside the limits
    *) systemctl --user start ovnfs.service ;;
  esac
fi
exec @ovnfs@ "$@"
