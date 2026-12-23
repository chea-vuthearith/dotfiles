#!/usr/bin/env bash
# Build the Pi's SD card image on an x86_64 host: pi-image.sh [output directory]
# Nearly everything is fetched from the aarch64 binary cache; the few host-specific pieces and the
# image itself run under QEMU user emulation. The emulator is registered in a private user
# namespace, so neither sudo nor a change to the host is needed.
# The image holds no usable secret: secrets.yaml in it is encrypted, the key is placed by hand.
set -euo pipefail

out=$(realpath -m "${1:-$HOME/pi-image}")
flake=$(realpath "$(dirname "$0")/..")
store=$out/store

if [[ ${PI_IMAGE_NS:-} != 1 ]]; then
  mkdir -p "$store"
  qemu=$(nix build --no-link --print-out-paths --inputs-from "$flake" nixpkgs#pkgsStatic.qemu-user)
  export PI_IMAGE_NS=1 qemu
  exec unshare --user --map-root-user --mount "$(realpath "$0")" "$out"
fi

mount -t binfmt_misc none /proc/sys/fs/binfmt_misc
# ELF header of a 64-bit little-endian aarch64 program. F: open the emulator now, so the build
# sandbox does not have to contain it.
magic='\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00'
mask='\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\x00\xff\xfe\xff\xff\xff'
printf '%s' ":aarch64:M::$magic:$mask:$qemu/bin/qemu-aarch64:F" >/proc/sys/fs/binfmt_misc/register

# A store of its own: the host's daemon runs outside this namespace and cannot emulate.
image=$(nix build --store "$store" --option build-users-group "" --option extra-platforms aarch64-linux \
  --no-link --print-out-paths --print-build-logs \
  "$flake#nixosConfigurations.pi.config.system.build.sdImage")
cp -v "$store$image"/sd-image/*.img.zst "$out/"
