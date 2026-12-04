{ pkgs, username, ... }:

let
  digestHome = "/Users/${username}/Code/dotfiles";
in
{
  # Determinate already manages the Nix daemon, so nix-darwin shouldn't.
  nix.enable = false;

  # Determinate owns /etc/nix/nix.conf and includes this file for local
  # settings. Cap local builds at 4 jobs x 2 cores = 8 threads, under the 10
  # performance cores of a 14-core Mac, so agent-driven builds leave headroom
  # for interactive work. Substitution (most of a rebuild) is not limited by
  # these settings. The hashes are the Determinate installer's stub, which the
  # first rebuild replaces.
  environment.etc."nix/nix.custom.conf" = {
    text = ''
      max-jobs = 4
      cores = 2
    '';
    knownSha256Hashes = [
      "6787fade1cf934f82db554e78e1fc788705c2c5257fddf9b59bdd963ca6fec63"
      "3bd68ef979a42070a44f8d82c205cfd8e8cca425d91253ec2c10a88179bb34aa"
    ];
  };

  nixpkgs.config.allowUnfree = true;
  nixpkgs.hostPlatform = "aarch64-darwin";
  system.stateVersion = 6;
  system.primaryUser = username;

  users.users.${username} = {
    name = username;
    home = "/Users/${username}";
  };

  # Wire zsh into the nix environment: puts /etc/profiles/per-user/$USER/bin
  # (home.packages) and /run/current-system/sw/bin on PATH for every shell.
  programs.zsh.enable = true;

  system.defaults = {
    NSGlobalDomain = {
      AppleInterfaceStyle = "Dark";
      KeyRepeat = 2;          # fast key repeat
      InitialKeyRepeat = 15;  # short delay before repeat
      _HIHideMenuBar = true;  # auto-hide the menu bar
      AppleShowAllExtensions = true;
    };
    dock.autohide = true;
    finder.FXPreferredViewStyle = "Nlsv";  # list view by default
    finder.CreateDesktop = false;          # clean desktop
    trackpad.Clicking = true;              # tap to click
  };
  # Each run logs the sweep, then the opt-in orphan audit (dibs v0.2.7 docs/adapters.md
  # "Adopting agent orphans"): Compose projects with agent evidence get a 30m lease
  # owned by the exiting audit process, so a later sweep reclaims them. The audit
  # runs even when the sweep fails; the job's exit status is the sweep's on failure.
  launchd.user.agents.dibs-sweep.serviceConfig = {
    ProgramArguments = [ "/bin/sh" "-c" "date -u +%FT%TZ; ${pkgs.dibs}/bin/dibs sweep --confirm --json; sweep=$?; ${pkgs.dibs}/bin/dibs orphans --adopt --ttl 30m --json; audit=$?; [ $sweep -eq 0 ] || exit $sweep; exit $audit" ];
    StartInterval = 600;
    RunAtLoad = true;
    EnvironmentVariables.PATH = "/etc/profiles/per-user/${username}/bin:/Users/${username}/.nix-profile/bin:/run/current-system/sw/bin:/opt/homebrew/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin:/Users/${username}/.docker/bin:/usr/bin:/bin:/usr/sbin:/sbin";
    StandardOutPath = "/Users/${username}/Library/Logs/dibs-sweep.log";
    StandardErrorPath = "/Users/${username}/Library/Logs/dibs-sweep.log";
  };

  launchd.user.agents.ice.serviceConfig = {
    ProgramArguments = [ "/usr/bin/open" "-a" "/Applications/Ice.app" ];
    RunAtLoad = true;
  };

  launchd.user.agents.ai-tool-update-digest = {
    serviceConfig = {
      ProgramArguments = [
        "${pkgs.python3}/bin/python3"
        "${digestHome}/scripts/ai-tool-update-digest.py"
        "--inventory"
        "${digestHome}/ai-tool-update-inventory.json"
      ];
      EnvironmentVariables = {
        HOMEBREW_NO_AUTO_UPDATE = "1";
        HOMEBREW_NO_ENV_HINTS = "1";
        PATH = "/opt/homebrew/bin:/usr/local/bin:/etc/profiles/per-user/${username}/bin:/run/current-system/sw/bin:/Users/${username}/.nix-profile/bin:/Users/${username}/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin";
      };
      StartCalendarInterval = {
        Hour = 9;
        Minute = 0;
      };
      ProcessType = "Background";
      LowPriorityIO = true;
      StandardOutPath = "/Users/${username}/Library/Logs/ai-tool-update-digest.log";
      StandardErrorPath = "/Users/${username}/Library/Logs/ai-tool-update-digest.log";
    };
  };

  homebrew = {
    # nix-homebrew is imported but intentionally not enabled, so this drives an
    # EXISTING Homebrew install (a prerequisite on a fresh Mac) via `brew bundle`.
    enable = true;
    # Preserve undeclared apps, formulae, and their data during activation.
    onActivation.cleanup = "none";
    onActivation.autoUpdate = true;
    onActivation.extraFlags = [ "--force" ];
    brews = [
      # not in nixpkgs
      "felixkratz/formulae/sketchybar"
      "herdr"
      "rtk"
    ];
    taps = [
      "kunchenguid/tap"
      "infinitary-labs/tap"
    ];
    casks = [
      "wezterm"
      # Claude Code is deliberately not a cask: its native install in
      # ~/.local/bin (`just setup-firstmate`) updates itself, and a second copy
      # on PATH went stale behind it.
      "ghostty"
      "jordanbaird-ice"
      "1password-cli"
      "ngrok"
      "postico"
      "opensuperwhisper"
      "agentsview"
      "antigravity"
      # Activation installs but never upgrades it (`--no-upgrade`): an upgrade
      # quits the running app, and with it any rebuild started from inside it.
      # Upgrade with the command its update notice shows. Never uninstall with
      # `--zap`: the zap trashes its saved work in Application Support.
      "infinitary-labs/tap/infinitary"
      "kunchenguid/tap/baby-menu"
      "kunchenguid/tap/pi-launcher"
      # The cask owns the app; postActivation copies its signed binary to
      # /usr/local/bin/av after Homebrew updates the cask.
      "automic-vault/isotopes/automic-vault"
      # fonts
      "font-hack-nerd-font"
      "font-meslo-lg-nerd-font"
      "font-sf-pro"
      "font-symbols-only-nerd-font"
      "sf-symbols"
    ];
  };

  # Homebrew owns the app bundle and runs before postActivation. Keep the
  # PATH-visible CLI byte-for-byte aligned with the signed bundle binary.
  system.activationScripts.postActivation.text = ''
      # Retired berth agent: setupLaunchAgents deletes its plist, but its unload
      # runs without asuser and its failure is ignored, so the job can outlive
      # the switch. Boot it out by label in the user's GUI domain; absent is fine.
      retiredUid=$(/usr/bin/id -u ${username}) || exit 1
      if /bin/launchctl asuser "$retiredUid" /usr/bin/sudo --user=${username} -- /bin/launchctl print "gui/$retiredUid/org.nixos.berth-sweep" >/dev/null 2>&1; then
        /bin/launchctl asuser "$retiredUid" /usr/bin/sudo --user=${username} -- /bin/launchctl bootout "gui/$retiredUid/org.nixos.berth-sweep" || exit 1
      fi

      /usr/bin/sudo -u ${username} /opt/homebrew/bin/brew upgrade --cask automic-vault || true

      app="/Applications/Automic Vault.app"
      bundled="$app/Contents/MacOS/av"
      target="/usr/local/bin/av"

      if [ ! -x "$bundled" ]; then
        echo "error: Automic Vault bundled av is missing: $bundled" >&2
        exit 1
      fi

      bundled_version=$("$bundled" --version 2>/dev/null) || {
        echo "error: unable to read the Automic Vault bundled av version" >&2
        exit 1
      }
      if [ -z "$bundled_version" ]; then
        echo "error: Automic Vault bundled av returned an empty version" >&2
        exit 1
      fi

      if [ -x "$target" ]; then
        target_version=$("$target" --version 2>/dev/null) || target_version="unavailable"
        if [ "$target_version" != "$bundled_version" ] || ! /usr/bin/cmp -s "$bundled" "$target"; then
          echo "warning: Automic Vault av mismatch ($target_version vs $bundled_version); replacing $target" >&2
        fi
      else
        echo "Installing Automic Vault av $bundled_version at $target" >&2
      fi

      if [ ! -x "$target" ] || ! /usr/bin/cmp -s "$bundled" "$target"; then
        /bin/mkdir -p "$(/usr/bin/dirname "$target")" || exit 1
        /usr/bin/install -o root -g wheel -m 755 "$bundled" "$target" || exit 1
      fi

      if ! /usr/bin/cmp -s "$bundled" "$target"; then
        echo "error: $target is not identical to the bundled Automic Vault av" >&2
        exit 1
      fi
      target_version=$("$target" --version 2>/dev/null) || {
        echo "error: unable to read the PATH-visible Automic Vault av version" >&2
        exit 1
      }
      if [ "$target_version" != "$bundled_version" ]; then
        echo "error: Automic Vault av version mismatch after synchronization ($target_version vs $bundled_version)" >&2
        exit 1
      fi
    '';
}
