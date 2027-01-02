{ config, pkgs, lib, profile, ... }:

let
  dotfiles = "${config.home.homeDirectory}/Code/dotfiles";
  securePathOrder = builtins.readFile ./zsh/path-order.zsh;
  homebrewPath = lib.optionals pkgs.stdenv.isDarwin [ "/opt/homebrew/bin" ];
  chromeDevtoolsMcp = pkgs.writeTextFile {
    name = "chrome-devtools-mcp";
    destination = "/bin/chrome-devtools-mcp";
    executable = true;
    text = builtins.readFile ./scripts/chrome-devtools-mcp.js;
  };
  m87GithubRepos = [
    "dematom-labs/alteran"
    "dematom-labs/data-first-jobs"
    "dematom-labs/infrastructure"
  ];
  # The kept agent tooling; the agentTooling activation below reconciles every
  # tool to it. See README.md "Declarative agent tooling".
  agentTooling = lib.importJSON ./agent-tooling.json;
  agentToolingReconcile = ''
    PATH="${lib.makeBinPath [ pkgs.nodejs_24 pkgs.git pkgs.just pkgs.bash pkgs.coreutils pkgs.gnugrep ]}:$HOME/.local/bin:${lib.concatMapStrings (path: "${path}:") homebrewPath}$PATH" \
      ${lib.getExe pkgs.python311} ${./scripts/agent-tooling-reconcile.py} \
      --manifest ${./agent-tooling.json} --justfile "$HOME/Code/dotfiles/justfile" \
      --profile ${lib.escapeShellArg profile}'';
  b2 = pkgs.writeShellScriptBin "b2" ''
    exec ${pkgs.backblaze-b2}/bin/b2v4 "$@"
  '';
  axiApprove = pkgs.writeShellScriptBin "axi-approve" ''
    exec ${lib.getExe pkgs.python311} ${./scripts/axi-approve.py} "$@"
  '';
  tailscaleAppCli = pkgs.writeShellScript "tailscale" ''
    exec /Applications/Tailscale.app/Contents/MacOS/Tailscale "$@"
  '';
  # dibs user config (v0.2.7 docs/config.md, docs/guides/owners.md "Lease policies").
  # shims gates `dibs setup shims` (the dibs-shims build uses DIBS_SHIMS=1); orphan_audit allows the
  # `dibs orphans --adopt` step of the dibs-sweep job (configuration.nix), with the
  # default orphan_evidence_roots (treehouse slots and no-mistakes worktrees).
  # A configured policy row replaces the built-in row, so the shell and shell/scope
  # rows restate every built-in field and change only action: report (shadow mode:
  # due shells are listed under held in sweep, never reclaimed automatically).
  # shell/scope is the built-in scoped(shell) row: 30m ttl and renew, 10m grace.
  dibsConfig = (pkgs.formats.json { }).generate "dibs-config.json" {
    consumer_contract = true;
    exec_owner = true;
    shell_adapter = true;
    live_owner_protection = true;
    treehouse_worktree_adapter = true;
    lease_policies = true;
    scopes = true;
    handoff = true;
    pr_owner = true;
    shims = true;
    orphan_audit = true;
    policies.shell = {
      binding = "hybrid";
      ttl = "8h";
      idle = "30m";
      action = "report";
    };
    policies."shell/scope" = {
      binding = "hybrid";
      ttl = "30m";
      renew = "30m";
      grace = "10m";
      idle = "30m";
      action = "report";
    };
  };
  # The dibs create shims (pkgs.dibs-shims, flake.nix) live in a read-only store
  # directory, so the zsh PATH guard keeps it ahead of /usr/local/bin. Without
  # DIBS_TASK they exec the real tool.
  dibsShimPath = lib.optionals pkgs.stdenv.isDarwin [ "${pkgs.dibs-shims}/bin" ];
  # PreToolUse guard (claude/hooks/dibs-create-guard.py, declared in agent-tooling.json
  # for Claude and Codex). Exits before starting Python unless DIBS_TASK is set.
  # Codex skips a new or changed hook until it is trusted, and the reconciler does
  # not record trust on the user's behalf: trust it once in Codex `/hooks` after a
  # rebuild, or Codex sessions run without the guard.
  dibsCreateGuard = pkgs.writeShellScript "dibs-create-guard" ''
    [ -n "''${DIBS_TASK:-}" ] || exit 0
    exec ${lib.getExe pkgs.python311} ${./claude/hooks/dibs-create-guard.py}
  '';
in
{
  imports = [ ./modules/m87-notify.nix ./modules/claude-swap.nix ./modules/agent-tooling-timing.nix ];

  services.claude-swap.autoEnable = true;

  # home.username / home.homeDirectory are derived from the profile's
  # users.users entry in configuration.nix.
  home.stateVersion = "26.05";

  home.sessionPath = homebrewPath ++ lib.optionals pkgs.stdenv.isDarwin [
    "${config.home.homeDirectory}/.local/bin"
    "/usr/local/bin"
  ];

  home.packages = lib.optionals pkgs.stdenv.isDarwin [ pkgs.dibs ] ++ (with pkgs; [
    # core cli - portable across macOS and the Linux sandbox
    just doppler tmux jq yq bat fd fzf eza zoxide atuin direnv delta glab backblaze-b2 b2
    # git
    git git-crypt lazygit lazydocker
    # kubernetes / infra
    argocd kubectl kubernetes-helm kustomize k9s kubectx terraform
    # agent tools; npm ones are pinned by packages/npm/<name>/package-lock.json
    m87 backpass acpx treehouse axiApprove
    # AXI agent tools (https://axi.md); the justfile lists define hook ownership
    gh-axi chrome-devtools-axi tasks-axi quota-axi pg-axi docker-axi npm-axi
    pypi-axi homebrew-axi jev-axi bun-axi hetzner-axi argocd-axi argo-workflows-axi datadog-axi terraform-axi search-console-axi
    linear-axi hey-axi hey-cli lavish-axi k8s-axi cf
    # dev / build
    neovim gh prek cmake lld luarocks protobuf shellcheck actionlint grype syft
    nodejs_24 (lib.hiPrio pkgs.npm-cli) bun python311 go uv memray
    # upstream pipx 1.8.0 test suite is broken in this nixpkgs pin; skip its checks
    (pipx.overridePythonAttrs (_: { doCheck = false; }))
    # net
    websocat curl
  ]
  ++ lib.optionals (!pkgs.stdenv.isDarwin) [
    tailscale
  ]
  # macOS-only: GUI/desktop tooling that either won't build on Linux (aerospace)
  # or is pointless on a headless server (wezterm, the browser MCP, desktop fonts).
  ++ lib.optionals pkgs.stdenv.isDarwin [
    # Nix owns the gcloud binary; gcloud owns ~/.config/gcloud.
    google-cloud-sdk
    # window manager (was a homebrew cask from nikitabobko/tap - native in nixpkgs)
    aerospace
    wezterm
    chromeDevtoolsMcp
    nerd-fonts.hack
  ]
  # personal Mac only (the Homebrew equivalent lives in hosts/personal.nix)
  ++ lib.optionals (profile == "personal") [
    # personal-only nix packages
    gnupg argo-workflows velero hcloud
    (azure-cli.withExtensions [ azure-cli.extensions.azure-devops ])
  ]
  # work Mac only (the Homebrew equivalent lives in hosts/work.nix)
  ++ lib.optionals (profile == "work") [
    # work-only nix packages
    awscli2
    slack-axi aws-axi gws-axi notion-axi
  ]);
  # Desktop fonts only matter where there's a GUI.
  fonts.fontconfig.enable = pkgs.stdenv.isDarwin;
  home.sessionVariables = {
    EDITOR = "nvim";
  }
  # chrome-devtools-axi is a macOS desktop browser launcher; its MCP wiring has
  # no place on the headless sandbox.
  // lib.optionalAttrs pkgs.stdenv.isDarwin {
    # chrome-devtools-axi's MCP SDK filters arbitrary inherited variables, so
    # route it through the tracked launcher that passes the explicit opt-out.
    CHROME_DEVTOOLS_AXI_MCP_PATH = "${chromeDevtoolsMcp}/bin/chrome-devtools-mcp";
    CHROME_DEVTOOLS_MCP_NO_USAGE_STATISTICS = "1";
    # Chrome for Testing, kept current by home.activation.chromeForTesting.
    CHROME_DEVTOOLS_AXI_EXECUTABLE_PATH = "${config.home.homeDirectory}/.cache/puppeteer/chrome/current/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing";
    # 30 minutes in ms. The browser helper outlives the session that started it
    # and by default runs until `chrome-devtools-axi stop`; it ignores any value
    # that is not a whole number, such as "30m".
    CHROME_DEVTOOLS_AXI_IDLE_TIMEOUT_MS = "1800000";
  };

  # Edit-in-place: the real files stay in the repo, ~ just points at them
  # (mkOutOfStoreSymlink, so edits don't need a rebuild - unlike a store copy).
  # Portable links, applied on every platform. mkOutOfStoreSymlink points at the
  # live checkout at ~/Code/dotfiles (the sandbox clones the repo there too), so
  # edits apply without a rebuild.
  home.file = {
    # ~/.config/* app configs
    ".config/nvim".source       = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/nvim";
    ".config/bat".source        = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/bat";
    ".config/yazi".source       = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/yazi";
    ".config/opencode".source   = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/opencode";
    ".config/atuin".source      = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/atuin";
    ".config/direnv".source     = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/direnv";
    ".config/git".source        = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/git";

    # ~ home-dir dotfiles
    ".tmux.conf".source   = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/.tmux.conf";
    ".p10k.zsh".source    = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/zsh/p10k.zsh";

    # AI tooling - one AGENTS.md shared across Claude + Codex
    ".config/herdr".source         = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/herdr";
    # ~/.claude/settings.json is intentionally NOT linked: Claude's plugin
    # manager mutates it. See README.md "Declarative agent tooling"
    # for activation's reconciliation policy.
    # Claude gets a composition entrypoint (shared AGENTS.md + Claude-only RTK)
    ".claude/CLAUDE.md".source     = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/claude/CLAUDE.md";
    ".codex/AGENTS.md".source      = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/AGENTS.md";
    # Generated skills for the maintained agent surfaces. `just update-skills`
    # uses the skills CLI's copy mode because a relative leaf symlink under this
    # linked root can otherwise point back to itself. See .agents/SKILLS.md.
    ".claude/skills".source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/.agents/skills";
    # pi-fff is a real Pi extension entrypoint, not merely an installed package.
    # It is not a declared Pi package, so the agentTooling activation removes its
    # duplicate npm registry entry.
    ".pi/agent/extensions/pi-fff".source = "${pkgs.pi-fff}/${pkgs.pi-fff.extensionPath}";
    ".pi/agent/extensions/terminal-status-title.js".source = ./pi/extensions/terminal-status-title.js;
    ".pi/agent/models.json".source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/pi/models.json";
  }
  # macOS-only: configs for GUI apps (window manager, terminals, status bar,
  # keyboard remapper) that don't exist on the headless Linux sandbox.
  // lib.optionalAttrs pkgs.stdenv.isDarwin {
    ".config/ghostty".source    = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/ghostty";
    ".config/aerospace".source  = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/aerospace";
    ".config/sketchybar".source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/sketchybar";
    # dibs is installed only on Darwin (home.packages). A store file, not a link:
    # the config is declared in home.nix and changes on rebuild.
    ".config/dibs/config.json".source = dibsConfig;
    ".claude/hooks/dibs-create-guard".source = dibsCreateGuard;
    # only the JSON - let Karabiner keep its assets/ + automatic_backups/ out of the repo
    ".config/karabiner/karabiner.json".source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/karabiner/karabiner.json";
    ".wezterm.lua".source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/.wezterm.lua";
    ".local/bin/tailscale".source = tailscaleAppCli;
  };

  # ByHost preferences need -currentHost, not CustomUserPreferences.
  # See README.md "Menu bar" for applying the spacing after a rebuild.
  home.activation.menuBarSpacing = lib.mkIf pkgs.stdenv.isDarwin (
    lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      $DRY_RUN_CMD /usr/bin/defaults -currentHost write -g NSStatusItemSpacing -int 6
      $DRY_RUN_CMD /usr/bin/defaults -currentHost write -g NSStatusItemSelectionPadding -int 4
    ''
  );

  # Activation's PATH holds only a few Nix store tools, so name curl and the
  # installer's other tools explicitly; macOS's own dirs supply shasum and sysctl.
  home.activation.claudeNativeInstall = lib.mkIf pkgs.stdenv.isDarwin (
    lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      PATH="${lib.makeBinPath [ pkgs.curl pkgs.coreutils pkgs.gnused ]}:/usr/bin:/bin:/usr/sbin:/sbin" \
        DRY_RUN="''${DRY_RUN+1}" ${pkgs.bash}/bin/bash ${./scripts/install-claude-native.sh}
    ''
  );

  home.activation.chromeForTesting = lib.mkIf pkgs.stdenv.isDarwin (
    lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      PATH="${lib.makeBinPath [ pkgs.nodejs_24 ]}:/usr/bin:/bin:/usr/sbin:/sbin" \
        DRY_RUN="''${DRY_RUN+1}" ${pkgs.bash}/bin/bash ${./scripts/install-chrome-for-testing.sh}
    ''
  );

  # Reconcile Claude plugins, marketplaces, MCP servers and hooks, Codex MCP
  # servers and hooks, Pi packages, and every skill root to agent-tooling.json.
  # Network or parse problems only warn, so a rebuild never fails.
  home.activation.agentTooling = lib.hm.dag.entryAfter [ "linkGeneration" "claudeNativeInstall" ]
    (lib.optionalString (!config.agentToolingAfterBoot) ''
      dry_run=()
      if [[ -v DRY_RUN ]]; then dry_run=(--dry-run); fi
      ${agentToolingReconcile} "''${dry_run[@]}"
    '');

  # A timer, so neither boot nor the user manager's start waits for downloads.
  systemd.user = lib.mkIf config.agentToolingAfterBoot {
    services.agent-tooling = {
      Unit.Description = "Reconcile agent tooling";
      Service = {
        Type = "oneshot";
        ExecStart = "${pkgs.writeShellScript "agent-tooling-reconcile" agentToolingReconcile}";
      };
    };
    timers.agent-tooling = {
      Unit.Description = "Reconcile agent tooling after boot";
      Timer.OnStartupSec = "30s";
      Install.WantedBy = [ "timers.target" ];
    };
  };

  home.activation.axiHookCleanup = lib.hm.dag.entryAfter [ "agentTooling" ] ''
    if [[ -v DRY_RUN ]]; then
      echo "Skipping AXI hook cleanup during dry run."
    else
      AXI_HOOK_REMOVER=${./scripts/remove-axi-session-start-hook.py} \
      PATH="${lib.makeBinPath [ pkgs.bash pkgs.coreutils pkgs.python311 ]}:$HOME/.nix-profile/bin:/etc/profiles/per-user/${config.home.username}/bin:$PATH" \
        ${lib.getExe pkgs.bash} ${./scripts/cleanup-axi-hooks.sh} \
        || echo "warning: AXI hook cleanup incomplete; a later activation will retry." >&2
    fi
  '';

  launchd.agents.agentToolingUpdate = lib.mkIf pkgs.stdenv.isDarwin {
    enable = true;
    config = {
      ProgramArguments = [
        "${lib.getExe pkgs.python311}"
        "${./scripts/agent-tooling-reconcile.py}"
        "--manifest" "${./agent-tooling.json}"
        "--update-only"
        "--justfile" "${config.home.homeDirectory}/Code/dotfiles/justfile"
        "--profile" profile
      ];
      EnvironmentVariables.PATH = "${lib.makeBinPath [ pkgs.nodejs_24 pkgs.git pkgs.just pkgs.bash pkgs.coreutils pkgs.gnugrep ]}:${config.home.homeDirectory}/.local/bin:${lib.concatMapStrings (path: "${path}:") homebrewPath}:/usr/local/bin:/usr/bin:/bin";
      StartCalendarInterval = [{ Weekday = 1; Hour = 9; Minute = 0; }];
      Nice = 10;
      LowPriorityIO = true;
      StandardOutPath = "${config.home.homeDirectory}/Library/Logs/agent-tooling-update.log";
      StandardErrorPath = "${config.home.homeDirectory}/Library/Logs/agent-tooling-update.log";
    };
  };

  # Private replay cases expire after 30 days whether or not anyone opens their store.
  launchd.agents.replayPurge = lib.mkIf pkgs.stdenv.isDarwin {
    enable = true;
    config = {
      ProgramArguments = [ "${lib.getExe pkgs.python311}" "-B" "${./evals/replay}/cli.py" "purge" ];
      StartCalendarInterval = [{ Hour = 12; Minute = 0; }];
      # A computer that was off at that hour still purges once it is back.
      RunAtLoad = true;
      ProcessType = "Background";
      StandardOutPath = "${config.home.homeDirectory}/Library/Logs/replay-purge.log";
      StandardErrorPath = "${config.home.homeDirectory}/Library/Logs/replay-purge.log";
    };
  };

  launchd.agents.m87 = lib.mkIf pkgs.stdenv.isDarwin {
    enable = true;
    config = {
      ProgramArguments = [ "${pkgs.m87}/bin/m87" "daemon" "run" ];
      EnvironmentVariables = {
        M87_DAEMON = "1";
        M87_STATE_DIR = "${config.home.homeDirectory}/.m87";
        M87_SKIP_SHELLENV = "1";
        PATH = "${lib.makeBinPath [ pkgs.gh pkgs.git pkgs.acpx ]}:${config.home.homeDirectory}/.local/bin:${config.home.homeDirectory}/.opencode/bin:/usr/bin:/bin:/usr/sbin:/sbin";
      };
      RunAtLoad = true;
      KeepAlive = true;
      StandardOutPath = "${config.home.homeDirectory}/.m87/daemon.log";
      StandardErrorPath = "${config.home.homeDirectory}/.m87/daemon.log";
    };
  };

  # Retain the npm worker's files until exclusive takeover and sync succeed.
  # Installing the exact generated plist lets setupLaunchAgents skip this job.
  home.activation.m87DaemonHandoff = lib.mkIf pkgs.stdenv.isDarwin (
    lib.hm.dag.entryBetween [ "setupLaunchAgents" ] [ "writeBoundary" "m87GithubDiscovery" ] ''
      ${lib.getExe pkgs.python311} ${./scripts/m87-remove-npm-daemon.py} \
        ${pkgs.m87} "$newGenPath/LaunchAgents/org.nix-community.home.m87.plist"
    ''
  );

  # M87 stores plugin configuration with its existing queue in ~/.m87. Use its
  # native non-interactive initializer only for a fresh state, without starting
  # a daemon mid-activation. Then apply the full replacement config so existing
  # owned sources survive alongside authored work and the explicit org allowlist.
  home.activation.m87GithubDiscovery = lib.hm.dag.entryBetween [ "setupLaunchAgents" ] [ "writeBoundary" ] ''
    state_dir="''${M87_STATE_DIR:-$HOME/.m87}"
    if [[ ! -f "$state_dir/m87.sqlite" ]]; then
      $DRY_RUN_CMD ${lib.getExe pkgs.m87} init --yes --plugin github \
        --github-repo ${lib.escapeShellArgs m87GithubRepos} \
        --no-install-service
    fi
    if [[ -f "$state_dir/m87.sqlite" ]]; then
      if plugin_list=$($DRY_RUN_CMD ${lib.getExe pkgs.m87} plugin list); then
        :
      else
        status=$?
        [[ -z "$plugin_list" ]] || printf '%s\n' "$plugin_list" >&2
        echo "ERROR: m87 plugin list failed (exit $status)" >&2
        exit "$status"
      fi
      if ${pkgs.gawk}/bin/awk '
        /^installed:/ { in_installed = 1; next }
        /^[^[:space:]]/ { in_installed = 0 }
        in_installed && /^[[:space:]]*-[[:space:]]+id:[[:space:]]+github[[:space:]]*$/ { found = 1 }
        END { exit !found }
      ' <<<"$plugin_list"; then
        :
      else
        status=$?
        if [[ $status -ne 1 ]]; then
          echo "ERROR: m87 plugin list output could not be parsed (exit $status)" >&2
          exit "$status"
        fi
        $DRY_RUN_CMD ${lib.getExe pkgs.m87} plugin add github
      fi
      $DRY_RUN_CMD ${lib.getExe pkgs.m87} plugin configure github --config \
        owned_repos=true \
        authored_external=true \
        'explicit_repos=${lib.concatStringsSep "," m87GithubRepos}'
    fi
  '';

  # ---------------------------------------------------------------------------
  # Zsh - declarative structure; imperative extras live-sourced from the repo.
  # home-manager now owns ~/.zshrc and ~/.zshenv.
  # ---------------------------------------------------------------------------
  programs.zsh = {
    enable = true;
    autosuggestion.enable = true;      # ghost-text suggestions from history
    syntaxHighlighting.enable = true;  # valid commands highlighted green

    # was ~/.zshenv (volta/cargo) - ported so it survives home-manager taking over
    envExtra = ''
      [ -r "$HOME/.cargo/env" ] && . "$HOME/.cargo/env"

      # Keep the same managed tools available to interactive and non-interactive
      # shells, then place protected directories ahead of user-writable ones.
      typeset -U path PATH
      path=(
        ${lib.concatStringsSep "\n        " (map (path: ''"${path}"'') dibsShimPath)}
        "$HOME/.opencode/bin"
        "$HOME/.lmstudio/bin"
        "/usr/local/zig"
        ${lib.concatStringsSep "\n        " (map (path: ''"${path}"'') homebrewPath)}
        "$HOME/.bun/bin"
        "/etc/profiles/per-user/$USER/bin"
        "$HOME/go/bin"
        "$HOME/.local/bin"
        $path
      )
      ${securePathOrder}
    '';

    # macOS /etc/zprofile runs after .zshenv and invokes path_helper, which can
    # restore unsafe inherited ordering. Re-apply the ordering in .zprofile so
    # login shells pass the final PATH to child processes.
    profileExtra = ''
      ${securePathOrder}
    '';

    history = {
      size = 10000;
      save = 10000;
      path = "${config.home.homeDirectory}/.zhistory";
      share = true;
      expireDuplicatesFirst = true;
      ignoreDups = true;
    };

    shellAliases = {
      ".."   = "cd ..";
      "..."  = "cd ../..";
      ls     = "eza --icons=always";
      ll     = "eza -la --icons=always";
      tree   = "eza --tree --icons=always";
      cat    = "bat";
      n      = "nvim .";
      k      = "kubectl";
      da     = "direnv allow";
      gs     = "git status";
      gd     = "git diff";
      gl     = "git log --oneline -20";
    };

    oh-my-zsh = {
      enable = true;
      theme = "";                       # prompt comes from the powerlevel10k plugin
      plugins = [ "git" "web-search" ];
    };

    plugins = [
      {
        name = "powerlevel10k";
        src = pkgs.zsh-powerlevel10k;
        file = "share/zsh/themes/powerlevel10k/powerlevel10k.zsh-theme";
      }
    ];

    initContent = lib.mkMerge [
      # runs first - p10k instant prompt must precede any output
      (lib.mkBefore ''
        # p10k instant-prompt verbosity is owned by ~/.p10k.zsh (set to quiet there)
        ENABLE_CORRECTION="false"
        COMPLETION_WAITING_DOTS="true"
        if [[ -r "''${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-''${(%):-%n}.zsh" ]]; then
          source "''${XDG_CACHE_HOME:-$HOME/.cache}/p10k-instant-prompt-''${(%):-%n}.zsh"
        fi
      '')
      # runs last - live-editable extras + machine-local escape hatches
      (lib.mkAfter ''
        source "$HOME/Code/dotfiles/zsh/init.zsh"
        [[ -f ~/.p10k.zsh ]]     && source ~/.p10k.zsh
        [[ -f ~/.secrets ]]      && source ~/.secrets
        [[ -f ~/.zshrc.local ]]  && source ~/.zshrc.local
        ${securePathOrder}
      '')
    ];
  };
}
