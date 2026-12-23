#!/usr/bin/env bash
# Install the `pi` host onto a disk attached to the server (USB SSD, or an SD card in a reader).
# ERASES THE DISK. The disk is named by its by-id path and must match the model and size given:
#
#   scripts/pi-install.sh /dev/disk/by-id/usb-... '<model>' <bytes>      (see lsblk -bdo NAME,MODEL,SIZE)
#
# Packages come from the aarch64 binary cache, straight onto the disk; the few hundred small
# host-specific files are built there under QEMU emulation, registered only inside a private
# namespace. Secrets are copied from this server to the disk and nowhere else.
# Needs root through sudo (SUDO="sudo -S" etc. to override).
set -euo pipefail

if [[ ${1:-} != --root ]]; then
  (($# == 3)) || { sed -n '2,6s/^# \{0,1\}//p' "$0" >&2; exit 2; }
  flake=$(realpath "$(dirname "$0")/..")
  # Evaluate as the user (private secrets input); root only gets store paths.
  system=$(nix eval --raw "$flake#nixosConfigurations.pi.config.system.build.toplevel.drvPath")
  hook=$(nix eval --raw "$flake#nixosConfigurations.pi.config.system.build.installBootLoader")
  qemu=$(nix build --no-link --print-out-paths --inputs-from "$flake" nixpkgs#pkgsStatic.qemu-user)
  exec ${SUDO:-sudo} "$(realpath "$0")" --root "$1" "$2" "$3" "$system" "$hook" "$qemu" "$PATH"
fi

disk=$2 model=$3 size=$4 system=$5 hook=$6 qemu=$7
export PATH=$8
die() { echo "pi-install: $*" >&2; exit 1; }

# Every check runs again right before the first write.
check_disk() {
  local dev
  [[ $disk == /dev/disk/by-id/* && $disk != *-part* && -b $disk ]] || die "$disk: not a whole disk under /dev/disk/by-id"
  dev=$(readlink -f "$disk")
  [[ $(lsblk -dno TYPE "$dev") == disk ]] || die "$dev is not a disk"
  [[ $(lsblk -dno TRAN "$dev") == usb ]] || die "$dev is not on USB"
  [[ $(lsblk -dno MODEL "$dev" | sed 's/ *$//') == "$model" ]] || die "$dev is a '$(lsblk -dno MODEL "$dev")', not '$model'"
  [[ $(blockdev --getsize64 "$dev") == "$size" ]] || die "$dev has $(blockdev --getsize64 "$dev") bytes, not $size"
  [[ -z $(lsblk -no MOUNTPOINTS "$dev" | tr -d ' \n') ]] || die "$dev is mounted or used as swap"
}

for key in /var/lib/sops-nix/key.txt /etc/wireguard/pi-link/pi.key; do [[ -s $key ]] || die "$key is missing"; done
password=$(getent shadow kuro | cut -d: -f2)
[[ $password == \$* ]] || die "no password hash for kuro on this host"
check_disk

mnt=$(mktemp -d /run/pi-install.XXXXXX)
cleanup() {
  umount "$mnt/boot" 2>/dev/null || true
  umount "$mnt" 2>/dev/null || true
  rmdir "$mnt" 2>/dev/null || true
}
trap cleanup EXIT

check_disk
echo "Erasing $disk ($model)"
wipefs -qa "$disk"
# MBR: every Pi 4 bootloader version reads it.
sfdisk -q --wipe always --wipe-partitions always "$disk" <<EOF
label: dos
start=4MiB, size=512MiB, type=c, bootable
start=516MiB, type=83
EOF
udevadm settle
mkfs.vfat -F 32 -n PI-BOOT "$disk-part1" >/dev/null
mkfs.ext4 -qF -L pi-root "$disk-part2"
mount -o noatime "$disk-part2" "$mnt"
mkdir -p "$mnt"/{boot,etc,proc,sys,dev,run,tmp,var/lib,nix/var/nix/profiles}
mount -o umask=0077 "$disk-part1" "$mnt/boot"

echo "Installing the system"
nix copy --derivation --no-check-sigs --to "$mnt" "$system"
# A user namespace that maps every system user, so nix can use its build users inside. Bash starts
# again once the ids are mapped: only then does it get root's rights in the namespace.
# shellcheck disable=SC2016  # expanded by the inner shell
env mnt="$mnt" system="$system" hook="$hook" qemu="$qemu" \
  unshare --user --mount bash -c 'until [[ $(id -u) == 0 ]]; do sleep 0.1; done; exec bash -euo pipefail -c "$1"' _ '
  mount -t binfmt_misc none /proc/sys/fs/binfmt_misc
  # ELF header of a 64-bit little-endian aarch64 program. F: open the emulator now, so the
  # build sandbox and the chroot do not have to contain it.
  magic="\x7fELF\x02\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x02\x00\xb7\x00"
  mask="\xff\xff\xff\xff\xff\xff\xff\x00\xff\xff\xff\xff\xff\xff\x00\xff\xfe\xff\xff\xff"
  printf %s ":aarch64:M::$magic:$mask:$qemu/bin/qemu-aarch64:F" >/proc/sys/fs/binfmt_misc/register

  out=$(nix build --store "$mnt" --option extra-platforms aarch64-linux \
    --option filter-syscalls false --option keep-outputs false --cores 2 --max-jobs 2 \
    --no-link --print-out-paths "$system^out")
  nix-env --store "$mnt" -p "$mnt/nix/var/nix/profiles/system" --set "$out"

  # The configuration'"'"'s own boot installer, so later deploys do the same.
  mount --rbind /proc "$mnt/proc"
  mount --rbind /dev "$mnt/dev"
  chroot "$mnt" "$hook" "$out"
' &
builder=$!
until [[ $(readlink /proc/$builder/ns/user) != "$(readlink /proc/$$/ns/user)" ]]; do sleep 0.1; done
echo "0 0 65536" >/proc/$builder/uid_map
echo "0 0 65536" >/proc/$builder/gid_map
wait $builder
touch "$mnt/etc/NIXOS"
nix-collect-garbage --store "$mnt" >/dev/null

echo "Placing secrets"
umask 077
install -d -m 700 "$mnt/var/lib/sops-nix" "$mnt/etc/wireguard" "$mnt/etc/wireguard/pi-link"
install -m 600 /var/lib/sops-nix/key.txt "$mnt/var/lib/sops-nix/key.txt"
install -m 600 /etc/wireguard/pi-link/pi.key "$mnt/etc/wireguard/pi-link/pi.key"
# Same password as on this server, for the console and sudo.
printf '%s\n' "$password" >"$mnt/var/lib/kuro-password"

echo "Checking"
sync
umount "$mnt/boot"
umount "$mnt"
echo 3 >/proc/sys/vm/drop_caches # read back from the disk, not from memory
fsck.vfat -n "$disk-part1"
e2fsck -fn "$disk-part2"
mount -o ro "$disk-part2" "$mnt"
mount -o ro "$disk-part1" "$mnt/boot"
nix --extra-experimental-features read-only-local-store store verify --store "local?root=$mnt&read-only=true" --all --no-trust
cmp /var/lib/sops-nix/key.txt "$mnt/var/lib/sops-nix/key.txt"
cmp /etc/wireguard/pi-link/pi.key "$mnt/etc/wireguard/pi-link/pi.key"
prefix=$(sed -n 's/^os_prefix=//p' "$mnt/boot/config.txt")
system_out=$(sed -n 's|^init=\(/nix/store/[^/]*\)/init .*|\1|p' "$mnt/boot/${prefix}cmdline.txt")
for file in kernel initrd; do
  cmp "$mnt$(readlink "$mnt$system_out/$file")" "$mnt/boot/$prefix$file.img"
done
umount "$mnt/boot"
umount "$mnt"
echo "Installed and checked: $system_out"
