# Repository Guidelines

## Worktrees First (mandatory)
**Never work directly in the main worktree (`~/dotfiles`).** Before doing *any* work (first edit, `git switch`/`checkout`, `git add`, commit, rebase, stash, formatter run), worktree out:

- Owner spawned as an omp `task` subagent: before the spawn the orchestrator runs `herdr worktree create --cwd <repo checkout> --branch <branch> --base <base> --label <slug> --no-focus` (`<base>` the parent PR's branch when stacking, else `origin/main`). It prints JSON: the worktree path is `.result.root_pane.cwd` (`~/.herdr/worktrees/<repo>/<branch-slug>`), the workspace id `.result.root_pane.workspace_id`. That pane stays an idle shell; the user sees the worktree in the Herdr sidebar. The subagent runs every command there, pushes its own branch and opens its own PR. Retire it with `herdr worktree remove --workspace <id>` once the branch is pushed (`--force` only if the user agreed to drop local changes).
- Interactive (Herdr pane) session: move itself into a worktree only with the omp `herdr_worktree` tool, then end the turn and resume in the new workspace. Never `/move` by hand.
- `~/dotfiles` is the deploy checkout: it stays on `main`, clean, and only ever moves by `git pull` (via `nsw`). Hot-reload symlinks point into it, so a branch checked out there goes live immediately.
- Read-only inspection (`git log`, `git show`, `nix eval`) from `~/dotfiles` is fine. Rewriting remote PR branches needs no checkout: `git replay --ref-action=print --onto <base> <range>`, then push the printed SHAs with `--force-with-lease`.
- If you find yourself in `~/dotfiles` with changes or off `main`, stop and move the work to a worktree before continuing.

## Project Overview
NixOS + home-manager configuration for one user (`kuro`) on three hosts: `laptop`, `desktop` (both workstation, Hyprland + DankMaterialShell) and `server` (headless old laptop). One flake, all hosts `x86_64-linux`, nixpkgs `nixos-unstable`.

## Architecture & Data Flow
Dendritic layout: **flake-parts + import-tree, one file per feature**.

```
flake.nix ─ import-tree ./modules ─► every modules/**/*.nix is a flake-parts module
  feature file ─► flake.modules.nixos.<profile>       (NixOS module)
               └► flake.modules.homeManager.<profile> (home-manager module for kuro)
  modules/hosts/<h>/default.nix ─► hosts.<h>.profiles = ["base" "desktop"]
  modules/flake/hosts.nix ─► nixosConfigurations.<h> = nixosSystem {
        modules of every profile in hosts.<h>.profiles ++ ["host-<h>"],
        home-manager.users.kuro.imports = matching homeManager modules }
```

- Profiles: `base` (all hosts), `desktop` (laptop + desktop), `host-<name>` (one host). Missing profile/class combos are skipped silently.
- A feature owns **everything** about itself in one file, across classes and profiles: packages, overlay, `nix.settings` caches, firewall ports, user groups, HM config, aliases. Example: `modules/base/aria2.nix` publishes `homeManager.base` (CLI), `nixos.desktop` (daemon + `aria2` group) and `homeManager.desktop` (secret, symlink).
- Never define the same feature in two files or per host when it can be shared. Host files hold only real differences (hardware, monitors, IPs, power).
- Flake-level options (`modules/flake/meta.nix`): `config.username` (`"kuro"`), `config.repoDir` (`/home/kuro/dotfiles`). Read them in the **outer** function.

## Key Directories
- `modules/flake/` – scaffolding: `flake-parts.nix`, `meta.nix` (options), `hosts.nix` (host builder, `lib.toLocal`).
- `modules/base/` – every host: nix settings, users/sudo, cli, zsh, nvim, git, ssh, tailscale, herdr, ai (omp/claude/opencode), `langs/*` (toolchains + LSPs).
- `modules/desktop/` – workstation profile: hyprland (`conf/*.lua`), DMS shell (`shell.nix`), stylix theme, ghostty, zed, yazi, xdg, sound, keep-awake.
- `modules/hosts/<h>/` – `default.nix` (profiles + `_hardware-configuration.nix` import) and host-only modules.
- `scripts/maintain.sh` – manual helper; `wallpapers/` – stylix image.

## Development Commands
```sh
# build a host (no --impure; hardware configs are in-repo)
nix build --no-link .#nixosConfigurations.<laptop|desktop|server>.config.system.build.toplevel
# fail on any evaluation warning
nix eval --no-eval-cache --option abort-on-warn true --raw .#nixosConfigurations.<h>.config.system.build.toplevel.drvPath
# inspect a merged value
nix eval --json .#nixosConfigurations.<h>.config.users.users.kuro.extraGroups
nix eval .#nixosConfigurations.<h>.config.home-manager.users.kuro.programs.zsh.shellAliases.nsw
# deploy (zsh aliases from modules/base/zsh/default.nix)
nsw    # git pull; nixos-rebuild switch --sudo --flake ~/dotfiles#<hostname>
nswu   # nix flake update + nsw --upgrade
# format
alejandra -q modules   # Nix
stylua <file.lua>      # Lua (config: modules/base/nvim/conf/stylua.toml)
```
There is no `formatter`, `devShell` or `checks` output; `nix fmt` errors.

Agents never build on the laptop. To deploy: wake the desktop (`tailscale ssh server -- wake-desktop`), run `nsw` there over `ssh -A` first (`ssh -A -t desktop zsh -ic nsw`; the secrets input needs the forwarded agent), then `nsw` on the laptop, which then substitutes from the desktop's harmonia cache (`desktop.local`, LAN only) instead of building.
Check first whether the desktop is already up (`tailscale ssh desktop -- true`). If you woke it for a task, power it off when you are done with it: `tailscale ssh desktop -- systemctl poweroff` (no sudo needed; a polkit rule in `modules/hosts/desktop/agent-poweroff.nix` allows it). If it was already up, leave it on.
DMS suspends the desktop after 60 min without keyboard/mouse input, and SSH work does not count. Hold it awake during remote work: `tailscale ssh desktop -- 'systemctl --user start keep-awake.service && dms ipc call inhibit enable'`, and after: `tailscale ssh desktop -- 'dms ipc call inhibit disable; systemctl --user stop keep-awake.service'`. Skip both if `systemctl --user is-active keep-awake.service` was already `active` (the user turned it on). `systemd-inhibit --what=sleep` does not work over SSH (polkit wants interactive auth from a non-local session); `keep-awake toggle` would also mute the speakers.

## Code Conventions & Common Patterns
- Feature module shape:
  ```nix
  {config, inputs, ...}: let inherit (config) username; in {   # flake-parts scope
    flake.modules.nixos.base = {pkgs, ...}: { ... };           # NixOS scope
    flake.modules.homeManager.base = {pkgs, osConfig, ...}: { ... };  # HM scope
  }
  ```
  Use `{...}:` when no flake-scope args are needed. Files are named after the feature (`tailscale.nix`, `nvim/default.nix` with assets alongside).
- Overlays live with their feature (`nixpkgs.overlays` in `ai`, `herdr`, `hyprland`, `theme`); use `final.stdenv.hostPlatform.system`, never `pkgs.system` (deprecated, warns).
- User groups are appended by the owning feature: `users.users.${username}.extraGroups = ["docker"];`.
- HM reads host facts via `osConfig` (e.g. `osConfig.networking.hostName`).
- Host-specific opt-out: `lib.mkForce` in `modules/hosts/<h>/` (e.g. `server/agent.nix` disables keychain/ssh-agent to keep the forwarded agent).
- Hot-reload configs: `config.lib.file.mkOutOfStoreSymlink (lib.toLocal ./conf)` links into the `~/dotfiles` checkout (nvim `conf/`, hypr `conf/`, zed, herdr `config.toml`). Edits in a worktree go live only after merge + `nsw`; verify them beforehand through build output. Everything else (`builtins.readFile`, `./file` sources, zsh `*.sh` snippets) needs `nsw`.
- Files herdr/apps rewrite are copied by `home.activation`, not symlinked (`base/herdr/machines.nix`).
- herdr is patched (`base/herdr/session-machines.patch`) so saved SSH machines are per local session: `default` uses `~/.local/state/herdr/client/endpoints.json`, others `client/sessions/<name>/endpoints.json`. Declare them in the `sessions` attrset of `base/herdr/machines.nix`; re-check the patch when bumping the `herdr` input.
- `herdr-ship` (`base/herdr/ship.sh`, keys `prefix+m` / `prefix+shift+m`, agent rule in `ai/omp/APPEND_SYSTEM.md`) moves omp sessions to a saved herdr machine: rsync mirror of the cwd's repo + `--path`s, `omp session pack/unpack`, `omp --restore` in a pane on the target. Needs rsync on both ends (installed by the herdr module).
- `tern-ship` (`base/tern/ship.sh`, packaged in `base/tern.nix`, same agent rule) does the same for omp panes in Tern: a tab in the target's Tern session of the same name, over ssh to a host from `~/.config/tern/hosts`. `tern-msg` (`base/tern/msg.sh`, agent rule in `ai/agent-rules.md`) sends agent-to-agent messages to a Tern pane, here or on another host; omp receives them through its inbox socket (`ai/omp/extensions/inbox.ts`), other programs get them pasted. Both need `tern-msg`, omp and rsync on the target's PATH.
- Files prefixed `_` are not imported by import-tree (`_hardware-configuration.nix`).
- zsh snippets (`base/zsh/{plugins,zshrc,keys}.sh`) are concatenated into `initContent`; guard optional tools: `if (( $+commands[wl-copy] )); then ... fi`.
- Hyprland is configured in **Lua** (`modules/desktop/hyprland/conf/{general,keybinds,rules,auto}.lua`, tabs). API `hl.bind(keys, hl.dsp.*, opts)`; stubs at `${pkgs.hyprland}/share/hypr/stubs/hl.meta.lua` (wired via generated `.luarc.json`), but bind opts are whatever `hlBind` reads in Hyprland's `src/config/lua/bindings/LuaBindingsToplevel.cpp` (stubs omit `mouse`, `auto_consuming`). Feature-owned binds go in the feature's Nix file via `wayland.windowManager.hyprland.extraLuaFiles.<name>.content` (see `desktop/keep-awake.nix`). Gotchas: repeat flag is `repeating` (not `repeatable`); keyboard resize needs `relative = true`.

## Important Files
- `flake.nix` – inputs only; outputs = `mkFlake (import-tree ./modules)`.
- `modules/flake/hosts.nix` – how profiles become `nixosConfigurations`; defines `lib.toLocal`.
- `modules/hosts/<h>/default.nix` – host profile list.
- `modules/base/nix.nix` – substituters, gc/optimise, unfree.
- `modules/base/zsh/default.nix` – `nsw`/`nswu`.
- `modules/desktop/shell.nix` – DMS settings (idle/lock/suspend).
- `modules/base/ai/` – omp (`programs.omp` from the `omp` flake, package from nixpkgs), custom tools, extensions (`inbox.ts` for `tern-msg`), `APPEND_SYSTEM.md`, `agent-rules.md`, agent skills (`skills/`, upstream `herdr`) for omp, Claude Code and opencode. `herdr-label` lives in `base/herdr/label.sh`.

## Runtime/Tooling Preferences
- Nix flakes only; never `--impure`, never `/etc/nixos` imports.
- `secrets` input is a **private** git+ssh flake (`inputs.secrets.{sshConfig,sopsFile}`); evaluation needs the user's SSH agent, which is why `nsw` builds as the user with `--sudo`. On remote hosts use `ssh -A`.
- Secrets use **sops-nix** (`modules/base/secrets.nix`): `secrets.yaml` (age-encrypted, recipients in its `.sops.yaml`) lives in the secrets repo and is decrypted to `/run/secrets/<name>` on activation. Each feature declares its own `sops.secrets.<name>` and reads `config.sops.secrets.<name>.path` (aria2, harmonia, server hindsight). One shared age key (the admin key, backed up in Bitwarden) is the only recipient and sits on every host at `/var/lib/sops-nix/key.txt` (`scripts/sops-setup.sh` installs and verifies it; `generateKey = false`). Edit with `./edit.sh` in the secrets repo (reads the host key via sudo), then bump the lock.
- Store mesh (`modules/base/binary-cache.nix`): every host serves its store via harmonia on `:5080` (signed with the shared `harmonia-key`) and substitutes from the other two at `<host>.local`, so only on the same LAN (mDNS via systemd-resolved in `modules/base/mdns.nix`; never Tailscale). Each host still builds locally (no `buildMachines`: offloaded builds OOMed the server). Add new hosts to its `hosts` list.
- Fresh machine (no GitHub SSH yet): `scripts/bootstrap.sh <host>` (installed system) or `scripts/bootstrap.sh <host> --install /mnt` (installer ISO) overrides the input with `bootstrap/secrets-stub` (`sshConfig = ""`, empty `secrets.yaml`, `bootstrap = true`; lock file untouched). `secrets.nix` then skips sops validation/decryption, so sops consumers stay down until the shared key is placed and a real `nsw` runs. Keep the stub's attributes in sync with every `inputs.secrets.*` use.
- Hand-placed by choice, never committed or in sops: `/etc/wireguard/wg0.conf`, `/var/lib/tailscale/authkey` (rotating; only needed while logged out).
- Remote access is Tailscale SSH (MagicDNS names `laptop`, `desktop`, `server`); no OpenSSH server is configured.
- New files must be `git add`ed before flake evaluation sees them.
- `hyprctl` from a nix shell may need `env -u LD_LIBRARY_PATH hyprctl ...`; test dispatchers live with `hyprctl dispatch 'hl.dsp.window.resize({x = -100, y = 0, relative = true})'`.
- Work lands as stacked draft PRs (`gh stack`), one worktree and one concern per branch.

## Testing & QA
No tests, CI or `checks`. Before pushing:
1. Build all three hosts (command above); a change in `base/` affects every host.
2. Run the `abort-on-warn` eval for each host; keep warnings at zero.
3. Spot-check merged values with `nix eval` (groups, aliases, services) when moving options between files.
4. Exercise runtime behaviour where possible (`hyprctl dispatch`, built `home-files` under `nix build ...home-manager.users.kuro.home-files`).
