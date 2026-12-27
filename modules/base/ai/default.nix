{
  inputs,
  config,
  ...
}: let
  inherit (config) username ompProfiles;
in {
  flake.modules.nixos.base.nixpkgs.overlays = [
    (final: _prev: {
      omp = inputs.nixpkgs-omp.legacyPackages.${final.stdenv.hostPlatform.system}.omp.overrideAttrs (old: {
        # An extension's assistant text renderer can return badges with a hover card.
        patches = (old.patches or []) ++ [./omp-reply-marks.patch];
      });
    })
  ];

  flake.modules.homeManager.base = {
    pkgs,
    lib,
    config,
    osConfig,
    ...
  }: let
    # Agent skills for omp.
    # orchestrator: plan and run branch owners; gh-stack: stacked PRs via the gh stack extension;
    # ovnfs: throwaway checkouts and their cleanup;
    # planner: plans in Beads (../beads.nix), built by the agents in ./omp/agents;
    # gh-attach: upstream skill from the pinned gh-attach source (PR images/videos via gh attach);
    # writing: house prose rules (checked with vale below); systematic-debugging, receiving-code-review:
    # obra/superpowers; grill-me (typed as /skill:grill-me) and the grilling it calls: mattpocock/skills;
    # cook (typed as /cook, ./omp/commands/cook.md): grilling that accepts its own suggestions.
    skills =
      {
        orchestrator = ./skills/orchestrator;
        spec-cycle = ./skills/spec-cycle;
        gh-stack = ./skills/gh-stack;
        ovnfs = ./skills/ovnfs;
        gh-attach = "${pkgs.gh-attach.src}/skills/gh-attach";
        writing = ./skills/writing;
        pr-description = ./skills/pr-description;
        pr-review = ./skills/pr-review;
        no-workarounds = ./skills/no-workarounds;
        planner = ./skills/planner;
        # ends with the rules of the agent `worker`, without its frontmatter
        pair = pkgs.runCommand "skill-pair" {} ''
          mkdir $out
          cat ${./skills/pair/SKILL.md} >$out/SKILL.md
          awk 'n > 1; /^---$/ {n++}' ${./omp/agents/worker.md} >>$out/SKILL.md
        '';
        cook = ./skills/cook;
      }
      // lib.genAttrs [
        "systematic-debugging"
        "receiving-code-review"
      ] (name: "${inputs.superpowers}/skills/${name}")
      // lib.genAttrs [
        "grill-me"
        "grilling"
      ] (name: "${inputs.mattpocock-skills}/skills/productivity/${name}");
    # Always-on instructions shared by every agent (omp appends them to APPEND_SYSTEM.md).
    agentRules = builtins.readFile ./agent-rules.md;
    # Opens a fresh Claude usage window on every Anthropic OAuth account with one
    # 10-token message each; see ./warm-claude.sh.
    warmClaude = pkgs.writeShellApplication {
      name = "warm-claude";
      runtimeInputs = [config.programs.omp.package pkgs.curl pkgs.coreutils];
      text = builtins.readFile ./warm-claude.sh;
    };
    # Backs the pr_publish tool (./omp/tools/pr-publish.ts): checks, uploads and publishes a PR body.
    prPublish = pkgs.writeShellApplication {
      name = "pr-publish";
      runtimeInputs = [pkgs.gh pkgs.jq pkgs.vale pkgs.gnugrep pkgs.gawk pkgs.diffutils pkgs.coreutils];
      runtimeEnv.PR_PUBLISH_PATTERNS = ./skills/pr-description/banned.tsv;
      text = builtins.readFile ./omp/tools/pr-publish.sh;
    };
  in {
    imports = [inputs.omp.homeManagerModules.default];

    # trafilatura: HTML-to-text CLI that omp can use (previously a `uv tool` install).
    home.packages = [
      pkgs.python3Packages.trafilatura
      # Claude Code and opencode: installed unconfigured, only as a fallback to omp
      pkgs.claude-code
      pkgs.opencode
      warmClaude
      pkgs.vale
      prPublish
      # shell side of the omp `stack` tool (./omp/tools/stack.ts)
      (pkgs.writeShellApplication {
        name = "omp-stack";
        runtimeInputs = [pkgs.gh pkgs.git pkgs.jq];
        text = builtins.readFile ./omp/tools/stack.sh;
      })
    ];
    # global vale config for the writing skill; styles live in ./vale
    xdg.configFile."vale/.vale.ini".text = ''
      StylesPath = ${./vale}
      MinAlertLevel = suggestion

      [*.{md,txt,rst,adoc}]
      BasedOnStyles = House
    '';

    # programs.omp writes config.yml as a writable copy on every switch, so omp's
    # /settings can save until the next switch resets it.
    programs.omp = {
      enable = true;
      settings = {
        modelRoles = {
          vision = "google-antigravity/gemini-3.7-flash";
          # interactive: judgment and language, minimal wait/scratchpad
          default = "anthropic/claude-opus-5-6:medium";
          # fast/cheap utility + prewalk handoff target
          smol = "anthropic/claude-haiku-5-5:high";
          # escape hatch when low-opus isn't enough
          slow = "anthropic/claude-opus-5-6:high";
          plan = "anthropic/claude-opus-5-6:high";
          # task subagent: plans and writes code on opus-low (no prewalk to haiku)
          task = "anthropic/claude-opus-5-6:low";
          # frequent, trivial outputs
          commit = "anthropic/claude-haiku-5-5:high";
          tiny = "anthropic/claude-haiku-5-5:high";
          # opt-in only: grants fable to per-call task/eval model selection, never routed by default
          fable = "anthropic/claude-fable-5-2";
        };
        # sessions and task subagents stay on opus-low; haiku only for commit/tiny/smol utility work
        prewalk.enabled = false;
        task.prewalk = false;
        # task/eval calls may pick an exact operator-approved model (roles above) per spawn
        task.perCallModel = "on";
        compaction = {
          enabled = true;
          # fixed triggers per model: opus compact at 327k, haiku at 475k
          modelThresholds = {
            "anthropic/claude-opus-5-6" = "f327000";
            "anthropic/claude-haiku-5-5" = "f475000";
            "anthropic/claude-fable-5-2" = "f327000";
          };
          # keep each handoff summary on disk, so decisions lost in compaction can be looked up
          handoffSaveToDisk = true;
          # compact an idle agent above 200k before its prompt cache goes cold
          idleEnabled = true;
          # notes-backed context windows: rollover keeps a notebook + searchable full history instead of lossy summaries
          experimentalContextManagement = true;
        };
        # many agents share one repo: refuse stash / reset --hard / checkout that discard others' work
        bash.gitGuard = true;
        # omp's built-in todo reminder resumes a turn that stops with open todos (it skips
        # turns ending on a question to the user); 5 instead of 3 because long sessions hit 3/3
        todo = {
          reminders = true;
          remindersMax = 5;
        };
        # private notes and permissions per repo, beside its AGENTS.md; worktrees read the main checkout's copy.
        # Git ignores the name everywhere (../git/default.nix)
        contextFiles.extra = ["AGENTS.local.md"];
        # obfuscate secret-looking env values, credential shapes and ~/.omp/agent/secrets.yml entries before sending
        secrets.enabled = "on";
        lsp.diagnosticsOnEdit = true;
        # the webkit browser backend on Tern's ABKit (base/tern.nix), not one omp installs into ~/.o2
        browser.webkitPath = "${pkgs.abkit}";
        tui.vimMode = true;
        # off by default; ./omp/extensions/card-badges.ts draws replies
        extensionRenderers.assistantText = true;
        startup = {
          quiet = true;
          checkUpdate = false;
        };
        # auto-learn: after a stop, capture lessons to memory and mint/enhance skills in ~/.omp/agent/managed-skills (no review step); autoContinue runs one private capture turn at each stop (extra tokens)
        autolearn = {
          enabled = true;
          autoContinue = true;
        };
        symbolPreset = "nerd";
        composer.shape = "pi";
        theme = {
          dark = "titanium";
          light = "light";
        };
        setupVersion = 3;
        colorBlindMode = false;
        statusLine = {
          preset = "default";
          separator = "powerline";
        };
        memory.backend = "hindsight";
        hindsight.apiUrl = "http://server:8888";
        # Retain only the last 3 turns plus 2 of overlap (median ~8k chars, 3 extraction calls), each under its own
        # document id. The default, full-session, re-sent the whole transcript every 3 turns (up to 3.8 MB): on the
        # local model a save outgrew Hindsight's 1 h task limit, and the queue never drained.
        hindsight.retainMode = "last-turn";
        # Off: every new directory, throwaway ones included, got two mental models and two long local-model jobs
        # (693 for 346 directories), which kept saves waiting. In a repo that deserves them: /memory mm seed.
        hindsight.mentalModelAutoSeed = false;
        defaultThinkingLevel = "auto";
        checkpoint.enabled = true;
        # at a plan limit, wait for the reset. Needs usage credits off in the Claude account: with them on the
        # provider never refuses. Not usageReservePolicy = "fail-closed": it refuses the turn instead of waiting
        retry.waitForUsageReset = true;
        # never spend saved Claude resets on a weekly block ("unset" would prompt each time)
        claudeResets.autoRedeemWeekly = "no";
        # deliver every queued steer/follow-up message in one turn instead of one turn each
        steeringMode = "all";
        followUpMode = "all";
        # Long tool output (nix eval traces, logs) spills to artifact:// past 4 KB, ~1K tokens (default 50 KB),
        # keeping 1 KB of head and at most 3 KB / 60 lines of tail inline (defaults 20 KB, 20 KB, 500 lines)
        tools.artifactSpillThreshold = 4;
        tools.artifactHeadBytes = 1;
        tools.artifactTailBytes = 3;
        tools.artifactTailLines = 60;
        # task subagents get the lsp tool (definitions, references, renames) instead of grep
        task.enableLsp = true;
        # subagents may start their own: PR owners delegate (omp's default is 1)
        task.maxRecursionDepth = 3;
        # A path that does not exist turns omp's own ovnfs support off. Otherwise it finds `ovnfs` on PATH and tells
        # every agent to use it instead of worktrees, against the `wt` rule. The ovnfs skill says when to use it.
        ovnfs.path = "/var/empty/ovnfs";
        # github tool: issues, PRs, diffs, search, checkout, push and Actions through gh, instead of raw gh in bash
        github.enabled = true;
        # the "orchestrate" keyword's hidden notice says never stop until done; it fights the spec-cycle skill's wait for "go"
        magicKeywords.orchestrate = false;
        # the user is often away: no LLM recap of an idle terminal, no periodic "how complete are you" side
        # requests to subagents; show per-turn token usage; compact idle sessions from 120K (default 200K)
        recap.enabled = false;
        task.completionProbe = false;
        display.usage.items = [
          "turn.time"
          "turn.tokens"
          "turn.cost"
          "request.stamp"
          "request.input"
          "request.output"
          "request.cache"
          "request.ttft"
          "request.rate"
        ];
        compaction.idleThresholdTokens = 120000;
      };
    };

    home.file = let
      # ./omp type-checked (./omp-typecheck.nix) as one store dir, telegram's placeholder filled in: the files importing from ../lib
      # (board, spawn_owner, telegram, todo-gate) are linked from here, because Bun resolves
      # a module's imports from its real path and a file in its own store path could not reach lib/.
      # checkLid: lid closed = away, laptop only.
      omp = pkgs.runCommand "omp-agent-files" {} ''
        cp -r --no-preserve=mode ${pkgs.omp-agent-src} $out
        substituteInPlace $out/extensions/telegram.ts \
          --replace-fail @checkLid@ ${lib.boolToString (osConfig.networking.hostName == "laptop")}
      '';
      agentFiles =
        lib.mapAttrs' (name: src: lib.nameValuePair "skills/${name}" {source = src;}) skills
        // {
          # subagents that build and review what the planner skill planned; `reviewer` is omp's own, for other reviews
          "agents/worker.md".source = ./omp/agents/worker.md;
          "agents/feature-reviewer.md".source = ./omp/agents/feature-reviewer.md;
          # studies a card and writes only on it; its extension refuses it every other tool that writes
          "agents/preparer.md".source = ./omp/agents/preparer.md;
          "extensions/preparer.ts".source = ./omp/extensions/preparer.ts;
          "commands/cook.md".source = ./omp/commands/cook.md;
          # omp custom tools; see ./omp/tools/README.md
          "tools/tern-worktree.ts".source = ./omp/tools/tern-worktree.ts;
          "tools/pr-review-draft.ts".source = ./omp/tools/pr-review-draft.ts;
          "tools/pr-publish.ts".source = ./omp/tools/pr-publish.ts;
          "tools/stack.ts".source = ./omp/tools/stack.ts;
          # omp's Python LSP is ty only; pyright stays installed for nvim/zed
          "lsp.json".source = ./omp/lsp.json;
          "APPEND_SYSTEM.md".text = builtins.readFile ./omp/APPEND_SYSTEM.md + "\n" + agentRules;
          # Unlike APPEND_SYSTEM.md, omp also gives RULES.md to task subagents.
          "RULES.md".source = ./omp/RULES.md;
          # Shown only when an edit, write or bash call matches the rule's pattern; subagents get them too.
          # `ttsr.disabledRules = ["<name>"]` in the settings above turns one off.
          "rules/beads-commands.md".source = ./omp/rules/beads-commands.md;
          "rules/comment-history.md".source = ./omp/rules/comment-history.md;
          "rules/unneeded-compat.md".source = ./omp/rules/unneeded-compat.md;
          # tern-msg delivers to omp through this socket instead of typing into the prompt
          "extensions/inbox.ts".source = ./omp/extensions/inbox.ts;
          # refuse raw `git worktree add/remove/...` and `omp worktree`: worktrees go through `wt`
          "extensions/worktree-guard.ts".source = ./omp/extensions/worktree-guard.ts;
          # each typed user message blocks state-changing tools until it is recorded in todo or a board card
          "extensions/todo-gate.ts".source = "${omp}/extensions/todo-gate.ts";
          # `todo` replies with what changed and the next open item instead of the whole list
          "extensions/todo-diff.ts".source = ./omp/extensions/todo-diff.ts;
          # goal continuations: drop the objective's stale todo snapshot and the steer's duplicate copy
          "extensions/goal-trim.ts".source = ./omp/extensions/goal-trim.ts;
          # omp drops AGENTS.md from subagent prompts; this puts it back
          "extensions/subagent-agents-md.ts".source = ./omp/extensions/subagent-agents-md.ts;
          # orchestrator: worktree + board card + brief per owner; see ./omp/tools/README.md
          "tools/spawn-owner.ts".source = "${omp}/tools/spawn-owner.ts";
          # the agents' kanban board (Vikunja through ./omp/lib/board.ts); see ./omp/tools/README.md
          "tools/board.ts".source = "${omp}/tools/board.ts";
          # `telegram` (urgent pings, reading what the user sends the bot) and `checkin`; bot and chat in ./telegram.nix
          "extensions/telegram.ts".source = "${omp}/extensions/telegram.ts";
          # card ids in replies are badges with the title, and show the whole card on hover
          "extensions/card-badges.ts".source = "${omp}/extensions/card-badges.ts";
        };
    in
      ompProfiles.inEach agentFiles;

    # The same settings as the default profile's config.yml (programs.omp above), copied the same
    # way: a writable file that /settings can save to until the next switch resets it.
    home.activation.ompProfileConfigs = lib.hm.dag.entryAfter ["writeBoundary"] (lib.concatMapStrings (profile: ''
        run mkdir -p "$HOME/.omp/profiles/${profile}/agent"
        run install -m 600 ${(pkgs.formats.yaml {}).generate "omp-config.yml" config.programs.omp.settings} \
          "$HOME/.omp/profiles/${profile}/agent/config.yml"
      '')
      (lib.remove "default" ompProfiles.names));

    # A Claude subscription's 5-hour window starts with the first message an
    # account receives and lives for 5 hours, so a tiny message at 07:00 buys a
    # window that covers the working day. Every Anthropic account gets one
    # message of its own (~10 tokens each) before the day starts.
    systemd.user.services.warm-claude = {
      Unit.Description = "Open a fresh Claude usage window on every Anthropic account";
      Service = {
        Type = "oneshot";
        # every profile has its own logins
        ExecStart = map (profile: "${pkgs.coreutils}/bin/env OMP_PROFILE=${profile} ${warmClaude}/bin/warm-claude") ompProfiles.names;
        Environment = "HOME=/home/${username}";
      };
    };

    systemd.user.timers.warm-claude = {
      Unit.Description = "Warm the Claude accounts every weekday at 07:00";
      Timer = {
        OnCalendar = "Mon..Fri *-*-* 07:00:00";
        # A laptop asleep at 07:00 runs it as soon as it wakes up.
        Persistent = true;
      };
      Install.WantedBy = ["timers.target"];
    };
  };
}
