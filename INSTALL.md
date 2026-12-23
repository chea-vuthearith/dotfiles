# Installing a host

The `secrets` flake input (`git+ssh://git@github.com/chea-vuthearith/secrets.git`) is private, so a
fresh machine without a GitHub SSH key can't evaluate this flake. `scripts/bootstrap.sh` swaps in the
public stub `bootstrap/secrets-stub` (`sshConfig = ""`, empty `secrets.yaml`, `bootstrap = true`) and
leaves `flake.lock` untouched. With the stub, `modules/base/secrets.nix` declares the sops secrets but
doesn't validate or decrypt them. After the first real `nsw`, everything runs normally.

| Stays off until the real `nsw` | Why |
| --- | --- |
| Work SSH hosts (`~/.ssh/config` extras) | `sshConfig` comes from the secrets repo |
| aria2 RPC secret (desktop), harmonia + hindsight (server) | no sops decryption |

## 1. Install NixOS (installer ISO)

Partition, format and mount the target at `/mnt` as usual. Clone straight to where the installed system
expects the checkout (`repoDir` = `/home/kuro/dotfiles`). The nvim, hypr, zed and herdr configs are
out-of-store symlinks into it (`lib.toLocal`), so they only resolve if the checkout is there:

```sh
nix-shell -p git
mkdir -p /mnt/home/kuro
git clone https://github.com/chea-vuthearith/dotfiles.git /mnt/home/kuro/dotfiles
cd /mnt/home/kuro/dotfiles
```

**Existing host** (`laptop`, `desktop`, `server`): if the disks changed, regenerate the hardware config
and overwrite the committed one:

```sh
nixos-generate-config --root /mnt --show-hardware-config > modules/hosts/<host>/_hardware-configuration.nix
```

**New host**: create `modules/hosts/<host>/default.nix` with the profile list (copy
`modules/hosts/server/default.nix`; add `"desktop"` for a workstation), write the hardware config as above
into `modules/hosts/<host>/_hardware-configuration.nix`, and `git add` both (flakes ignore untracked files).

Install:

```sh
scripts/bootstrap.sh <host> --install /mnt
```

`nixos-install` asks for the root password at the end. Give the checkout to the user (it was cloned as root),
set the user's password, then reboot:

```sh
nixos-enter --root /mnt -c 'chown -R kuro:users /home/kuro && passwd kuro'
reboot
```

If NixOS is already installed (any config), clone to `~/dotfiles` and run `scripts/bootstrap.sh <host>`
instead. That runs `nixos-rebuild switch`.

### Raspberry Pi (`pi`)

Attach the disk (USB SSD, or an SD card in a USB reader) to the server and install onto it. This erases the
disk; the script stops unless name, model and size match:

```sh
lsblk -bdo NAME,MODEL,SIZE,TRAN; ls -l /dev/disk/by-id/usb-*
scripts/pi-install.sh /dev/disk/by-id/usb-<name> '<model>' <bytes>
```

A first run takes about an hour, most of it one Go program (`sops-install-secrets`) that no binary cache has
and that is compiled under emulation. It copies the shared age key, the Pi's WireGuard key and the server's password hash for `kuro` onto the disk.
Then, on the Pi:

1. Plug the disk into a blue USB port, then the network cable, then power. No SD card.
2. After about 3 minutes, `ssh pi.local` from the server (key login; `sudo` asks for the server's password).
3. `tailscale login`, and open the printed link. In the Tailscale admin console, turn off key expiry for `pi`.

**The Pi does not start.** A Pi 4 made before late 2020 may have a bootloader that cannot start from USB. With a
screen on the HDMI port next to the power socket and no SD card, the bootloader shows what it tries; an old one
never lists USB, or shows nothing. To update it:

1. In Raspberry Pi Imager choose Raspberry Pi 4, then **Misc utility images**, **Bootloader**, **USB Boot**, and
   write it to any SD card. The card is erased.
2. Unplug the SSD, insert the card, power the Pi. A steadily fast-blinking green light or a green screen means done.
3. Remove power and card, plug the SSD in again, power on.

## 2. First boot

Log in as `kuro`. The hot-reload symlinks already resolve because `~/dotfiles` exists. Commit any hardware
config or new host files later, once GitHub SSH works.

## 3. sops host key

Every host decrypts `secrets.yaml` with the same age key: the admin key, backed up in Bitwarden, which is
the only recipient in the secrets repo's `.sops.yaml`. Nothing generates it; install it with:

```sh
scripts/sops-setup.sh           # paste the key from Bitwarden, then Ctrl-D
```

The script checks that the key decrypts the pinned `secrets.yaml` before writing
`/var/lib/sops-nix/key.txt`. It evaluates the real `secrets` input, so it needs GitHub SSH access. To edit
secrets, run `./edit.sh` in the secrets repo; it reads the host key via `sudo`.

## 4. Switch to the real config

Back on the new host:

```sh
cd ~/dotfiles
nix flake update secrets   # only if the secrets repo moved since the last lock bump
nsw
```

`nsw` builds as you with `--sudo`, so it uses your SSH agent to fetch the secrets repo. Check:

```sh
ls /run/secrets/                   # decrypted secrets for this host
systemctl --failed
```

Commit and push the `flake.lock` bump (and any new host files) through a PR, as usual.
