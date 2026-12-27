# Repository Guidelines

## Worktrees First (mandatory)
**Never work directly in the main worktree (`~/dotfiles`).** Before doing *any* work (first edit, `git switch`/`checkout`, `git add`, commit, rebase, stash, formatter run), worktree out:

- Owner spawned as an omp `task` subagent: works in the worktree the orchestrator created (see the `orchestrator` skill).
- Interactive session: move itself into a worktree only with the omp `tern_worktree` tool, as the last action of the turn. Never `/move` by hand.
- `~/dotfiles` is the deploy checkout: it stays on `main`, clean, and only ever moves by `git pull` (via `nsw`) or to the commit just deployed (`deploy-main`). Hot-reload symlinks point into it, so a branch checked out there goes live immediately.
- Read-only inspection (`git log`, `git show`, `nix eval`) from `~/dotfiles` is fine. Rebase stacked PR branches with the omp `stack` tool (`rebase`/`sync`) from a worktree on one of the stack's branches.
- If you find yourself in `~/dotfiles` with changes or off `main`, stop and move the work to a worktree before continuing.

## Project Overview
NixOS + home-manager configuration for one user (`kuro`) on three hosts: `laptop`, `desktop` (both workstation, Hyprland + DankMaterialShell) and `server` (headless old laptop). One flake, all hosts `x86_64-linux`, nixpkgs `nixos-unstable`.

## Architecture & Data Flow
Dendritic layout: **flake-parts + import-tree, one file per feature**.

```
flake.nix ─ import-tree ./modules ─► every modules/**/*.nix is a flake-parts module
  feature file ─► flake.modules.nixos.<profile>       (NixOS module)
               └► flake.modules.homeManager.<profile> (home-manager module for the user)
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
- `modules/base/` – every host: nix settings, users/sudo, cli, zsh, nvim, git, ssh, tailscale, tern, ai (omp), `langs/*` (toolchains + LSPs).
- `modules/base/ai/` – `programs.omp` from the `omp` flake (package from nixpkgs), custom tools, extensions, `APPEND_SYSTEM.md`, `agent-rules.md`, `omp/RULES.md` (rules that also reach task subagents), and agent skills in `skills/` plus upstream `gh-attach` and superpowers.
- `modules/desktop/` – workstation profile: hyprland (`conf/*.lua`), DMS shell (`shell.nix`), stylix theme, ghostty, zed, yazi, xdg, sound, keep-awake.
- `modules/hosts/<h>/` – `default.nix` (profiles + `_hardware-configuration.nix` import) and host-only modules.
- `wallpapers/` – stylix image.

## Development Commands
```sh
# build a host (no --impure; hardware configs are in-repo)
nix build --no-link .#nixosConfigurations.<laptop|desktop|server>.config.system.build.toplevel
# fail on any evaluation warning: all three hosts, one eval at a time across agents
# (flock; parallel ~1 GB evals get killed by earlyoom on the server)
nix-eval-hosts              # or: nix-eval-hosts server
# the eval it runs per host:
nix eval --no-eval-cache --option abort-on-warn true --raw .#nixosConfigurations.<h>.config.system.build.toplevel.drvPath
# inspect a merged value
nix eval --json .#nixosConfigurations.<h>.config.users.users.kuro.extraGroups
nix eval .#nixosConfigurations.<h>.config.home-manager.users.kuro.programs.zsh.shellAliases.nswu
# deploy
nsw    # script in modules/base/binary-cache.nix: git pull, probe the peer caches, then nixos-rebuild switch --sudo --flake ~/dotfiles#<hostname>
nswu   # zsh alias: nix flake update + nsw --upgrade
# format
alejandra -q modules   # Nix
stylua <file.lua>      # Lua (config: modules/base/nvim/conf/stylua.toml)
```
There is no `formatter` or `devShell` output; `nix fmt` errors.

Agents never build on the laptop; they build on the desktop or server. Any remote work on the desktop follows `scripts/deploy.sh`'s rules: check it is up first, hold it awake, and power it off only if you woke it.
Deploy with `scripts/deploy.sh` (no password or SSH agent needed; never from the laptop): it wakes the desktop if needed, holds it awake, runs `deploy-main` on the desktop, then the laptop and server (which substitute from the desktop's cache), reports each host, and powers the desktop off only if it woke it from off. With names (`scripts/deploy.sh server laptop`) it deploys only to those, and without `desktop` among them it leaves the desktop alone and each host builds for itself. `--dry-run` prints the steps.
`deploy-main` (`modules/base/deploy/`) starts the root unit `nixos-upgrade.service`, which deploys GitHub's `main` and nothing else, then fast-forwards `~/dotfiles` to that commit. polkit lets the user start that one unit. Which commit runs: `nixos-version --configuration-revision`.

## Code Conventions & Common Patterns
- Feature module shape:
  ```nix
  {config, inputs, ...}: let inherit (config) username; in {   # flake-parts scope
    flake.modules.nixos.base = {pkgs, ...}: { ... };           # NixOS scope
    flake.modules.homeManager.base = {pkgs, osConfig, ...}: { ... };  # HM scope
  }
  ```
  Use `{...}:` when no flake-scope args are needed. Files are named after the feature (`tailscale.nix`, `nvim/default.nix` with assets alongside).
- Overlays live with their feature (`nixpkgs.overlays` in `ai`, `tern`, `hyprland`, `theme`); use `final.stdenv.hostPlatform.system`, never `pkgs.system` (deprecated, warns).
- User groups are appended by the owning feature: `users.users.${username}.extraGroups = ["docker"];`.
- HM reads host facts via `osConfig` (e.g. `osConfig.networking.hostName`).
- Host-specific opt-out: `lib.mkForce` in `modules/hosts/<h>/` (e.g. `server/agent.nix` disables keychain/ssh-agent to keep the forwarded agent).
- Hot-reload configs: `config.lib.file.mkOutOfStoreSymlink (lib.toLocal ./conf)` links into the `~/dotfiles` checkout (nvim `conf/`, hypr `conf/`, zed). Edits in a worktree go live only after merge + `nsw`; verify them beforehand through build output. Everything else (`builtins.readFile`, `./file` sources, zsh `*.sh` snippets) needs `nsw`.
- Files apps rewrite are copied by `home.activation`, not symlinked (Tern's `settings.json` in `base/tern.nix`).
- `tern-ship` (`base/tern/ship.sh`, packaged in `base/tern.nix`) moves an omp session to another machine (agent rule in `ai/omp/APPEND_SYSTEM.md`). `tern-msg` (`base/tern/msg.sh`, rule in `ai/agent-rules.md`) messages a Tern pane; omp receives it through `ai/omp/extensions/inbox.ts`. `tern-ship` needs rsync, `tern-msg` and omp on the target.
- `omp` typed in a shell is a zsh function (`base/ai/omp/crash-resume.zsh`): after a crash it runs `omp --restore <session>` in the same pane, at most 3 times an hour. `ai/omp/extensions/crash-resume.ts` tells it which session. `command omp` skips it. `base/ai/omp-reply-marks.patch`, applied in `base/ai/default.nix`, patches omp: an extension's assistant text renderer may also return `{ text, marks }`, badges with a hover card that Tern draws. When it no longer applies to a new omp the build stops: port it, or drop it once omp can do this itself. `ai/omp/extensions/card-badges.ts` uses it: ids of cards and steps in a reply are badges with the title in Tern, with the card on hover and the board on a click; the build of `omp-agent-src` runs its test.
- ovnfs (`base/ovnfs/`): `ovnfs.path` in `base/ai/default.nix` stops omp from telling agents to use it instead of worktrees; the `ovnfs` skill says when to use it. `ovnfs-gc` cleans up checkouts every 6 hours; run `ovnfs-gc-test.sh` after bumping ovnfs.
- omp profiles (`base/ai/profiles.nix`): `ompProfiles.names` is the one list of them; put files in every profile's agent folder with `ompProfiles.inEach`, never by path. `omp` on PATH is a launcher (`omp-launcher.sh`) that picks the project's profile; `--profile`, `OMP_PROFILE` and a session file given by path win. Which project uses which profile is not in this public repo but in `settings.json` beside its Beads list on `server`: `dispatch profile` shows it, `dispatch profile <list> <name>` sets it, `dispatch profile <epic> <name>` overrides it for one card. Other hosts read a copy (`omp-profile.sh`), and `ai/omp/extensions/project-profile.ts` tells when it was wrong.
- Beads (`base/beads.nix`, `base/beads/bd.sh`): `bd` is our wrapper, on every host. It works on the task list of the repo you are in, kept on `server` in `~/.local/share/beads` and never in a repo; the user service `beads` serves it. Our own statuses are in `create` in `bd.sh`; the frozen ones never show in `bd ready`, and a card or question only the user can handle is `mine`. `bash modules/base/beads/bd-test.sh` tests it on a throwaway list; `beads/throwaway.sh` makes that environment for other tests too. The `planner` skill writes the plans; the omp agents `worker` and `feature-reviewer` (`ai/omp/agents/`) build and review them. The agent `preparer` studies a card that has the metadata `job=prepare` and is in Todo or Planning; `ai/omp/extensions/preparer.ts` refuses it every tool but the reading ones and its own `card`, which only writes on that card: notes, and the verdicts on its feedback. A session that loads `planner` or `pair` is exempt from the todo gate and the away checks (`ai/omp/lib/beads.ts`).
- Dispatcher (`base/dispatcher.nix`, `base/dispatcher/dispatcher.py`): gives released `bd` tasks to workers. One user service per omp profile runs on `server` (`dispatcher-default`, `dispatcher-personal`), each one omp session (`session.sh`); its model is made up (`loop-model.ts`): it starts the Python loop without a login or usage left, and tells a worker that sends it a message that nobody reads there. The workers are its subagents. Every service reads all lists, but an epic belongs to one service (`runs_on` in its metadata), and only that one hands it on, while none of its workers runs. The limits on workers and merges hold for all services together (locks in `$XDG_RUNTIME_DIR/dispatcher`). `dispatch workers <n>`, or `+` and `-` on the board, sets how many workers may run, 1 to 10 (3 until it is set); below `MIN_FREE_MB` of free memory nothing starts, whatever the number. Everything it knows is in `bd` metadata, so it may be killed at any time; read `dispatch status` and `journalctl --user -u dispatcher-<profile>`. `dispatch go <epic>` releases a feature, or ends one in review that has no new tasks: it merges the pull request if the list's `settings.json` has `"ending": "merge"`, else it takes it out of draft. `dispatch ship <card> <host>...` merges one in review and deploys `main` to these hosts (unit `dispatch-deploy@<card>`). Every 5 minutes each service asks GitHub in one request (`base/dispatcher/github.py`) what the pull requests of its cards in In review wait for: `coworker review`, `changes asked`, `QA` or `ready to merge`, and without one of these the card waits for the user's look. A review, a comment, a failed QA or a failed check on one starts a round of feedback (`take_up` in `dispatcher.py`) after 10 minutes without another: each becomes a child with the label `feedback`, the card goes to Planning with `feedback N`, `preparer` writes a verdict and an answer on each, and the card comes to Planned, red, once. His own comments and those of bots start nothing. With auto approve it skips Planned, but waits in Planning, red, for the answers to open questions. A merged one closes its card, one closed without a merge turns it red. A list's `settings.json` takes `qa`, `{"pass": <label>, "fail": <label>}`: a merged card then waits for the `pass` label; and `people`, the bots that count like coworkers. `dispatch adopt <list>...` prints the cards it would make for the user's own open pull requests that have none, and only reads; `--yes` makes them and sets `"adopt": true` in the list's `settings.json`, after which new ones get a card by themselves. A stack is one card that follows its lowest open pull request; one of only drafts goes to Deferred, and to In review as soon as one of them is ready, unless the user moved the card himself. Changes released on such a card go to the branch of that pull request (`adopted` in the metadata); each release first brings its worktree up to date with GitHub, and while that has work of the user that is not on GitHub, nothing starts. A card that depends on another starts once that one is in review, on top of its branch, and is merged after it. `dispatch move` and `undo` make the moves of the board; `cards.py` says which are allowed. `t`, `tm` and `tmd` make one task. `dispatch pause` stops the workers of all services until `dispatch resume`; the switch is the file `~/.local/state/dispatcher/paused`. A profile at its usage limit pauses its own workers and starts nothing, so the other profile has all places; merges go on. The first sign is a 429 at the end of a worker's transcript, then `omp usage` gives the end of the limit, which is kept in `<profile>/limit` in the state folder; a limit of up to 5 minutes is sat out. The workers go on after it, after a new login, or after `dispatch resume <profile>`. Every pause also ends the processes a worker left, found by `PI_SESSION_FILE` in their environment. A comment on a card (`dispatch comment`) reaches its workers over the service's socket, which takes one JSON line per connection. `dispatch auto` lets a card go on without the user; its unused steps are in the metadata `auto`. `plan [text | card id]` opens a planner (`base/beads/plan.sh`), for a card on the omp profile that `dispatch plan` names, the same as its workers'. `pair <card id>` (`base/beads/pair.sh`) opens an omp session on `server` in the worktree of a card in review, to change it live; its rules are the `pair` skill plus those of the agent `worker`, joined at build. While the card's `state` is `together` the dispatcher starts nothing on it, and the session holds a lock as long as it is open. The `bd` hooks ring the services through path units. `dispatch cards` prints every card of all lists as JSON and `dispatch watch` prints it again after each change; which column a card is in, its colour and its moves are decided in `base/dispatcher/cards.py` only. A released card is in Open until one of its tasks starts, then in In progress, and in Blocked while all that is left needs the user or something outside. A released feature that nothing moves for a minute becomes a question with the status `mine` under its epic, unless only another card holds it. A card is red exactly when the work cannot be finished without an action of the user, and its text says which one (`needs_user` in `cards.py`). A card that turns red sends one Telegram message, except one in Mine and a plan that only waits for approval (`RedCards`, in one service for all profiles; `red.json` in the state folder has the cards the user was told of). The loop sends the systemd heartbeat: keep blocking calls on its main thread inside `sh()`.
- Board (`base/tern/plugins/beads-board/`, `alt+w b`): a Tern plugin that shows the cards of `dispatch watch`, calls `dispatch` for everything the user does, and holds no rules of its own. The worker of the open card, and only of that one, comes from `dispatch follow` (`base/dispatcher/follow.py`), which reads omp's transcript. Only `window.luau` can open panes: `host.luau` asks it with `beads-board:` links. Test it from the repo root, as the scripts load the stub by path: `tern plugin test modules/base/tern/plugins/beads-board --out /tmp/board-shots`; for one scenario put the path of its file before `--out`. `tests/stub/` is the same plugin with a made-up `dispatch`, plus commands that tell the stub what happens next. To try or film it with the real `dispatch`, name one that runs under `beads/throwaway.sh` in the `dispatch.luau` of a copy, then drive `tern serve` with `tern ctl` (`tern help dev`). Build nodes as plain tables there: `tern.ui` functions copy all children on every level, which is slow with 200 cards.
- Worktrunk (`base/worktrunk/`) is `wt`, through home-manager's `programs.worktrunk`. Its `pre-remove` hooks stop the loss of detached commits and uncommitted work; `ai/omp/extensions/worktree-guard.ts` refuses raw `git worktree` commands. A host without Nix gets the release binary plus a copy of the config: `tar xJ -C ~/.local/bin --strip-components=1 worktrunk-x86_64-unknown-linux-musl/wt` on the [release](https://github.com/max-sixty/worktrunk/releases/latest) tarball, then `scp ~/.config/worktrunk/{config.toml,*.sh} <host>:.config/worktrunk/`.
- Files prefixed `_` are not imported by import-tree (`_hardware-configuration.nix`).
- omp rules (`base/ai/omp/rules/`) reach an agent only when a tool call matches their pattern. List each new one in `base/ai/default.nix`; test it with `omp ttsr test -r <file>`.
- zsh snippets (`base/zsh/{plugins,zshrc,keys}.sh`) are concatenated into `initContent`; guard optional tools: `if (( $+commands[wl-copy] )); then ... fi`.
- Hyprland is configured in **Lua** (`modules/desktop/hyprland/conf/{general,keybinds,rules,auto}.lua`, tabs). API `hl.bind(keys, hl.dsp.*, opts)`; stubs at `${pkgs.hyprland}/share/hypr/stubs/hl.meta.lua` (wired via generated `.luarc.json`), but bind opts are whatever `hlBind` reads in Hyprland's `src/config/lua/bindings/LuaBindingsToplevel.cpp` (stubs omit `mouse`, `auto_consuming`). Feature-owned binds go in the feature's Nix file via `wayland.windowManager.hyprland.extraLuaFiles.<name>.content` (see `desktop/keep-awake.nix`). Gotchas: repeat flag is `repeating` (not `repeatable`); keyboard resize needs `relative = true`.

## Important Files
- `flake.nix` – inputs only; outputs = `mkFlake (import-tree ./modules)`.
- `modules/base/nix.nix` – substituters, gc/optimise, unfree.
- `modules/desktop/shell.nix` – DMS settings (idle/lock/suspend).
- `modules/base/vikunja.nix` – Vikunja kanban board for omp agents on `server` (`http://server:3456`, tailnet only, postgres `vikunja` DB + `/var/lib/vikunja/files`, no backup yet); every host gets the `vikunja-token` sops secret and `~/.config/board/config.json` for the `board` tool. Admin CLI: `sudo vikunja-admin`.

## Runtime/Tooling Preferences
- Nix flakes only; never `--impure`, never `/etc/nixos` imports.
- `secrets` input is a **private** git+ssh flake (`inputs.secrets.{sshConfig,lanMacs,sopsFile}`); evaluation needs the user's SSH agent, which is why `nsw` builds as the user with `--sudo` (on remote hosts use `ssh -A`). `nixos-upgrade.service` reads it with a read-only GitHub deploy key instead (sops `dotfiles-deploy-key`).
- Secrets use **sops-nix** (`modules/base/secrets.nix`): `secrets.yaml` (age-encrypted, recipients in its `.sops.yaml`) lives in the secrets repo and is decrypted to `/run/secrets/<name>` on activation. Each feature declares its own `sops.secrets.<name>` and reads `config.sops.secrets.<name>.path` (aria2, harmonia, server hindsight). One shared age key (the admin key, backed up in Bitwarden) is the only recipient and sits on every host at `/var/lib/sops-nix/key.txt` (`scripts/sops-setup.sh` installs and verifies it; `generateKey = false`). Edit with `./edit.sh` in the secrets repo (reads the host key via sudo), then bump the lock.
- Store mesh (`modules/base/binary-cache.nix`): every host serves its store via harmonia on `:5080` (signed with the shared `harmonia-key`; the firewall admits only the hosts' network cards, `lanMacs` in the secrets flake) and substitutes from the other two at `<host>.local`, so only on the same LAN (mDNS via systemd-resolved in `modules/base/mdns.nix`; never Tailscale). Only peers that answer the `nix-peer-probe` service (boot, every 5 min, NetworkManager events, start of `nsw`) are used: it writes them to `/run/nix-peers/peers.conf`, which nix.conf `!include`s, and restarts nix-daemon when that file changes. Each host still builds locally (no `buildMachines`: offloaded builds OOMed the server). Add new hosts to its `hosts` list.
- Fresh machine (no GitHub SSH yet): `scripts/bootstrap.sh <host>` (installed system) or `scripts/bootstrap.sh <host> --install /mnt` (installer ISO) overrides the input with `bootstrap/secrets-stub` (`sshConfig = ""`, empty `lanMacs`, empty `secrets.yaml`, `bootstrap = true`; lock file untouched). `secrets.nix` then skips sops validation/decryption, so sops consumers stay down until the shared key is placed and a real `nsw` runs. Keep the stub's attributes in sync with every `inputs.secrets.*` use.
- Hand-placed by choice, never committed or in sops: `/etc/wireguard/wg0.conf`, `/var/lib/tailscale/authkey` (rotating; only needed while logged out).
- Remote access is Tailscale SSH (MagicDNS names `laptop`, `desktop`, `server`); no OpenSSH server is configured.
- New files must be `git add`ed before flake evaluation sees them.
- `hyprctl` from a nix shell may need `env -u LD_LIBRARY_PATH hyprctl ...`; test dispatchers live with `hyprctl dispatch 'hl.dsp.window.resize({x = -100, y = 0, relative = true})'`.
- Work lands as stacked draft PRs (`gh stack`), one worktree and one concern per branch.

## Testing & QA
No CI. One VM test, for the deploy job: `nix build --no-link .#checks.x86_64-linux.deploy` (run it on the desktop). Every host build type-checks our omp extensions and tools (`base/ai/omp-typecheck.nix`); to run only that: `nix build --no-link .#nixosConfigurations.server.pkgs.omp-agent-src`. Before pushing, build and run the `abort-on-warn` eval for all three hosts (commands above; `base/` affects every host), spot-check merged values with `nix eval` when moving options, and exercise runtime behaviour where possible (`hyprctl dispatch`, built `home-files`).
