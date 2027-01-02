# Dotfiles

macOS development environment managed with Determinate Nix, nix-darwin, Home
Manager, an existing Homebrew installation, and `just` recipes for agent tools
and skills. The same flake also builds a headless Linux AI sandbox server - see
[Linux sandbox server](#linux-sandbox-server) - and the always-on
[agent server](#agent-server).

## Supported machines

The flake owns the machine-to-account mapping:

| Profile | Platform | Account | Home directory | Host module | Flake output |
|---|---|---|---|---|---|
| `personal` | aarch64-darwin | `laszlohoranszky` | `/Users/laszlohoranszky` | `hosts/personal.nix` | `darwinConfigurations.personal` |
| `work` | aarch64-darwin | `laszlo` | `/Users/laszlo` | `hosts/work.nix` | `darwinConfigurations.work` |
| `sandbox` | x86_64-linux | `captain` | `/home/captain` | `hosts/sandbox.nix` | `nixosConfigurations.sandbox` |
| `sandbox` | x86_64-linux | `captain` | `/home/captain` | `hosts/server.nix` | `nixosConfigurations.server` |

`flake.nix` is the username source of truth. It passes the selected username to
nix-darwin, which sets `system.primaryUser` and `users.users`, and Home Manager
is attached to that same user. `home.nix` derives its username, home directory,
and `~/Code/dotfiles` links from that configuration.

`rebuild.sh` defaults to `personal` for backward compatibility. Before running
`darwin-rebuild`, it evaluates the selected profile's primary user and compares
it with `id -un`. An unknown profile, an empty profile marker, or a profile for
a different account fails without activating anything. In particular, running
without the work marker as `laszlo` cannot silently target the personal home.

### Apply and verify gcloud

Nix owns the gcloud binary on macOS. The rebuild does not manage or modify
`~/.config/gcloud`, so existing credentials, authentication state, and
configuration remain owned by gcloud. Apply the selected macOS profile with:

```bash
./rebuild.sh
```

After the rebuild, verify the binary owner, SDK version, and existing auth state
with these read-only commands:

```bash
type -a gcloud
gcloud --version
gcloud auth list
```

### Tailscale CLI

On macOS, Home Manager exposes `tailscale` on `PATH` through
`~/.local/bin/tailscale`, which forwards arguments to
`/Applications/Tailscale.app/Contents/MacOS/Tailscale`. This keeps the CLI
version aligned with the installed app instead of using the nixpkgs CLI.
The app must already be installed; its installation method is unchanged.
Apply the wrapper with `just rebuild`, then use `type -a tailscale` to check
command resolution. Non-Darwin profiles continue to use the nixpkgs package.

### Approve staged AXI releases

Home Manager installs `axi-approve` to review and approve staged releases of
`argo-workflows-axi`, `argocd-axi`, and `datadog-axi` using an npm OTP entered
at a hidden terminal prompt or read from 1Password. See [setup and approval
instructions](docs/axi-approve.md).

### Claude account auto-balancing

Home Manager installs `claude-swap` 0.30.0 (`cswap`) from pinned PyPI sources,
including Textual 8.2.8 because the nixpkgs version is too old. Rebuild with
`just rebuild personal` (or `just rebuild work`); this runs `darwin-rebuild
switch` with Home Manager attached, not a separate `home-manager switch`.
Do not use `cswap upgrade` for this Nix-managed installation.

The macOS auto agent is enabled by default. Set up both accounts manually:

1. With the current account logged into Claude Code, run `cswap add`.
2. In Claude Code, use `/login` to log into the other account, then run
   `cswap add` again. Do **not** `/logout` first: it can revoke the saved
   account's refresh token.
3. Run `cswap list` and `cswap status` to verify the accounts and active login.
4. Run `just rebuild personal` (or `just rebuild work`) again to apply the
   account setup.

The Home Manager agent `org.nix-community.home.claude-swap` runs
`cswap auto --interval 60 --threshold 90` at login and restarts if it exits.
Both stdout and stderr go to `~/Library/Logs/claude-swap/launchd.log`.
It polls every 60 seconds, a low-overhead interval for quota windows that
change over hours, and runs at background priority. It rotates the default
Claude login; Firstmate stays unpinned. Do not wrap Firstmate in `cswap run`
or bind it to a particular account. To stop automatic rotation, set the same
option back to `false` and rebuild.

Home Manager also exports `QUOTA_AXI_CLAUDE_SWAP=1`; open a new shell after
rebuilding so quota-axi displays one `claude-swap:<digest>` lane per account.
Optional display names belong in your local
`~/.config/quota-axi/config.json` under `tui.accountLabels`, not this repo.
On macOS, cswap owns credentials in Keychain and backups/settings under
`~/.claude-swap-backup/`. Never commit account data, tokens, or exports here.

### Menu bar

Both Mac profiles install Ice through the `jordanbaird-ice` Homebrew cask and
launch it at login. Apply with `just rebuild`.

Home Manager also persists current-host global menu bar preferences through
`home.activation.menuBarSpacing` in `home.nix`. Log out and back in, or restart
SystemUIServer after rebuilding, to apply the spacing.

## Included configuration

| Tool | Purpose |
|---|---|
| **nvim** | Neovim with LSP, DAP, and Treesitter |
| **tmux** | Terminal multiplexer |
| **zsh** | Home Manager shell, Powerlevel10k, and live `zsh/init.zsh` extras |
| **ghostty** / **wezterm** | Terminal emulators |
| **atuin** | Shell history search |
| **direnv** | Per-project environments |
| **git** | Git configuration with delta |
| **Pi Launcher** | Signed Pi app; `just report-pi-signed-drift` checks its bundled Pi version |
| **M87** | Local-first GitHub review queue with pinned Nix packaging |
| **Agent skills / Pi extensions** | Declared cross-agent skills and pinned Pi-native FFF search extension |
| **yazi** | Terminal file manager |
| **bat** | Syntax-highlighted output |
| **aerospace** | macOS window manager |
| **sketchybar** | macOS status bar |

## Prerequisites

- An Apple Silicon Mac with the matching account name from the table above
- [Determinate Nix](https://determinate.systems/)
- Homebrew already installed and available to nix-darwin
- Git, or the Xcode Command Line Tools needed to clone this repository
- A 1Password account for the private values referenced by `zsh/secrets.tpl`

`nix-homebrew` is imported, but intentionally not enabled. nix-darwin manages
the existing Homebrew installation through its Homebrew activation. Activation
uses cleanup mode `none` for both Mac profiles, so applications and formulae not
declared in the shared or selected host configuration are preserved. It never
uses `uninstall` or `zap` for cleanup: a cask's zap stanza trashes paths it may
share with other installs, as the claude-code cask did with native Claude Code's `~/.local/bin/claude` and `~/.claude.json`.

Neither Mac profile manages the Infinitary cask, so `just rebuild` leaves an
existing installation and its channel alone (Homebrew Bundle would try to
install over an app that has no Homebrew receipt). Run `just setup-infinitary`
once: on a fresh Mac it installs the cask on the channel in use (stable by
default); where the app is already installed it runs `brew install --cask
--adopt`, which registers the app in place, but only when its version equals the
cask's. After that, update it with `just update-casks --with-infinitary` (see
[Updating and checks](#updating-and-checks)).

Antigravity is declared as two casks, `antigravity` (the app) and
`antigravity-cli` (`agy`, linked into `/opt/homebrew/bin`, which Infinitary
searches). The app already carries a Homebrew receipt, so no adopt step is
needed; Bundle leaves an installed copy of it in place. Update the CLI with
`brew upgrade --cask antigravity-cli`, not `agy update` (the cask disables it).
Do not also run Google's script installer: its copy in `~/.local/bin` would
shadow Homebrew's. Sign in from Infinitary: Settings, Intelligence, Add
account, Antigravity.

On macOS, `home.nix` adds `/opt/homebrew/bin` to the Home Manager session path
and to interactive and non-interactive zsh shells, including terminals launched
from Rex. The ordering policy in [zsh/path-order.zsh](zsh/path-order.zsh) still
puts protected directories, including protected Nix profiles and `/usr/bin`,
ahead of user-writable Homebrew directories. Apply with `just rebuild` (which
runs `darwin-rebuild switch`), then open a new shell.

## Fresh-machine bootstrap

```bash
# 1. Install Determinate Nix (provides `nix`). Skip if `nix --version` already
#    works. Open a new shell afterwards so nix is on PATH.
curl -fsSL https://install.determinate.systems/nix | sh -s -- install

# 2. Clone to the canonical location.
git clone https://github.com/Dematom1/dotfiles.git "$HOME/Code/dotfiles"
cd "$HOME/Code/dotfiles"

# 3. Pick this machine's profile and activate the config (needs sudo). `just`
#    isn't installed yet, so run it once through nix. Work Macs pass `work`;
#    personal Macs can omit the argument (personal is the default).
nix run nixpkgs#just -- setup work

# 4. Authenticate 1Password, render ~/.secrets, and install agent tooling/skills.
op signin
just bootstrap
```

`just setup` installs Nix if it is missing, then rebuilds; `just rebuild` skips
the install and just activates. Both take the profile as an argument -
`just setup work` or `just rebuild personal` - which writes
`~/.config/dotfiles-profile` before rebuilding. Omit it to keep the current
marker (personal is the default). `rebuild.sh` refuses to activate a profile
whose primary user doesn't match the current macOS account, so the wrong
profile fails fast. Supported values are only `personal` and `work`.

A clone outside `~/Code/dotfiles` is also supported: `rebuild.sh` creates the
canonical `~/Code/dotfiles` symlink to the checkout. It refuses to replace an
existing non-symlink at that path.

### What each layer owns

1. **`flake.nix`** selects the host profile and its account name, then composes
   the per-platform modules. `mkDarwinHost` builds the Macs (shared Darwin
   module + host module + Home Manager + Homebrew); `mkNixosHost` builds the
   Linux sandbox (host module + Home Manager); `mkLinuxHome` exposes standalone
   Home Manager for non-NixOS Linux. All three share one Home Manager wiring
   (`hmModule`).
2. **`configuration.nix`** owns macOS system defaults, the selected macOS user,
   shared Homebrew packages, and shared system configuration. Darwin only.
3. **`hosts/personal.nix` and `hosts/work.nix`** append machine-specific
   Homebrew packages; `hosts/personal.nix` also enables
   [Local signoff](#local-signoff). **`hosts/sandbox.nix`** is the standalone NixOS module for
   the Linux sandbox (SSH, `captain`, Docker + gVisor, firewall). Profile-specific
   Nix packages are selected in `home.nix`.
4. **`home.nix`** owns user packages, zsh structure and aliases, and selected
   out-of-store links into this repository. It is shared across all platforms;
   macOS-only modules are gated behind `pkgs.stdenv.isDarwin`. Treehouse, every
   AXI tool, M87, backpass, acpx and the pi-fff extension come from the pinned
   Nix packages described under [Automated tool updates](#automated-tool-updates).
   Its `agentTooling` activation reconciles agent plugins, MCP servers, hooks,
   Pi packages, and skills to [agent-tooling.json](agent-tooling.json) (see
   [Declarative agent tooling](#declarative-agent-tooling)).
5. **`just bootstrap`** renders secrets, installs the self-updating
   FirstMate/Pi/Herdr/No Mistakes/Claude Code stack, installs Ponytail for Pi
   and for Claude Code where available, refreshes skills, and wires the
   generated skill directories. It does not register AXI session hooks.

The AXI hook policy lives in [justfile](justfile) (`axi-tools`,
`axi-tools-no-hooks`, and the work-only list); `just setup-firstmate` and
`just update-firstmate` remove superseded npm-global copies of the
Nix-installed tools. `just rebuild` no longer registers AXI session hooks.
Each activation retries per-tool cleanup until that tool's success marker is
written. It uses available tool uninstall commands or removes only that tool's
exact SessionStart command from Claude and Codex settings (see
[Declarative agent tooling](#declarative-agent-tooling)). Unconfirmed user-owned
`tasks-axi` hooks are left in place for review and prevent that tool's marker
from being written. Claude Code has
one install, the native self-updating one in `~/.local/bin`; it is deliberately
not a Homebrew cask.
On macOS, attended `just rebuild` activation installs it when missing or not
working, and skips installation during dry runs. A failed installation only
warns with the manual install command, so the rebuild still completes.
`just setup-firstmate` uses the same installer.

Home Manager uses `mkOutOfStoreSymlink`, so edits to linked files apply without
copying them into the Nix store or rebuilding. On first activation, an existing
file in the way is renamed with a `.bak` suffix.

Linking is intentionally selective. Home Manager links the listed application
configurations, top-level shell files, shared agent instructions, and the
Claude skill source. It links only `karabiner.json`, leaving Karabiner assets and
backups tool-owned. It also leaves `~/.claude/settings.json` unlinked because
Claude's plugin manager mutates it. The reconciler directly edits its hooks;
activation also invokes installers that manage their own settings, including
plugin enablement.

Shared-skill content is generated by `just update-skills` for the maintained
agent surfaces documented in [.agents/SKILLS.md](.agents/SKILLS.md). The skills
CLI uses copy mode so Claude's linked skill root cannot produce self-referential
leaf links. OpenCode wiring removes only links that point to this repository's
`.agents/skills` tree, preserves tool-managed links and existing destinations,
and creates only missing links. Generated skill content and Claude/Pi
registries remain gitignored.

## Nix-managed agent tools

### Automated tool updates

Each npm CLI is one directory, `packages/npm/<name>`, whose `package.json`
pins one dependency and whose `package-lock.json` pins its whole tree.
`packages/npm-tool.nix` builds it with `importNpmLock`, which fetches every
tarball by the lockfile's own integrity hash, so no `npmDepsHash` exists to
drift. Adding a directory adds the package (`flake.nix` reads the directory).
Treehouse and Basecamp's HEY CLI (`hey`, which hey-axi wraps) are flake inputs
pinned to upstream release tags, and
`kubernetes-axi`/`docker-axi` (no releases, no npm) track their default
branch through `flake.lock`.

Updates arrive as pull requests:

- Renovate (`renovate.json`) checks `packages/npm` daily, after a one-day
  release soak, groups the minor and patch updates into one PR (each major
  version gets its own), and merges its PRs through Renovate after all checks
  pass. One broken update holds back the whole group: to let the others
  through, add a later `packageRules` entry that sets `groupName` to `null` for
  that package.
  Native platform auto-merge stays off: GitHub would wait only for the required
  checks, while Renovate waits for all of them.
- Renovate also opens one lock file maintenance PR a month, which is merged by
  hand. Between monthly runs it leaves that PR alone, so if another merge
  conflicts with it, tick the PR's rebase checkbox to refresh it.
- `.github/dependabot.yml` lets Dependabot check the flake inputs daily and open
  one grouped PR for the newer versions of treehouse, hey-cli, dibs,
  kubernetes-axi and docker-axi. A release waits one day before Dependabot
  proposes it, except dibs, which is bumped by hand right after a release.
  If treehouse or hey-cli is bumped by hand less than a day after its release,
  Dependabot proposes the older release instead. Grouped PR titles name only the
  group, so the versions are in the PR body and file changes.
  `.github/workflows/pin-downgrade.yml` fails a Dependabot PR that moves
  treehouse, hey-cli or dibs back to an older release. It does not check
  kubernetes-axi or docker-axi, which are pinned to branches. The main
  ruleset does not require it, so a failure does not block a merge: still check
  the versions before merging.
  Nothing merges these PRs automatically. `nixpkgs-signoff` is never listed: its
  rebuilt signer would drop off the App key's Keychain access list.
- `.github/workflows/darwin-build.yml` builds both Macs' systems and runs
  `nix flake check` on `macos-26` (Apple silicon) for every PR. Builds of main
  start from nothing and save every package they built in GitHub's cache
  (`scripts/export-built-paths.py`). Every other build reuses those packages,
  so it builds only what changed. The main ruleset, declared in infrastructure
  Terraform, requires its `darwin-build` check, so a PR cannot merge until the
  build passes.

Merged updates are not activated automatically: run `just rebuild`. Roll back
with a revert PR, or locally with `sudo darwin-rebuild --rollback`. Do not use
the tools' own updaters (`treehouse update`, `hey upgrade`, `lavish-axi update`, ...) on these
installs; they would fight the pins.

### M87 GitHub discovery

M87 is installed from the exact `@kunchenguid/m87` npm identity,
whose authoritative upstream is <https://github.com/kunchenguid/m87>, with
integrity hashes pinned in `packages/npm/m87/package-lock.json`. Upstream
requires Node 22.13 or newer and publishes no license declaration, so the Nix
package uses Node 24 and is marked unfree. On the managed Mac profiles, Home
Manager puts the executable at `/etc/profiles/per-user/$USER/bin/m87`; the
standalone Linux Home Manager outputs expose it through their normal profile
path. It does not replace or delete `~/.m87`, so the existing queue, audit
history, and operator state remain in place.

For fresh state, Home Manager uses M87's native headless initializer,
`m87 init --yes --plugin github --github-repo ... --no-install-service`, with
the `m87GithubRepos` list in [home.nix](home.nix). Upstream has no organization-discovery
flag, so none is invented. For existing state, Home Manager preserves the queue
and reapplies M87's official full-replacement plugin configuration with all
intended selectors:

- `owned_repos=true` preserves Dematom1-owned repository discovery;
- `authored_external=true` adds Dematom1-authored issues and PRs in other repos
  within M87's upstream lookback window;
- `explicit_repos` adds only the Dematom Labs repositories declared in that list.

The configuration deliberately omits `username=dematom-labs`: M87 must continue
to derive the viewer as Dematom1. It also adds no credential. M87 continues to
use the existing `gh` authentication selected by its upstream plugin.

This change does not activate or restart the live installation. After merging,
the personal-machine operator runs `just rebuild personal`. Activation checks
the Nix runtime and replacement plugin manifests, then transactionally repoints
installed npm plugin paths to Nix. It unloads the legacy worker before starting
the managed worker so the two workers never share the queue. The legacy plist
and npm package remain available until the managed PID, control socket, daemon
status, and GitHub sync pass their checks. If takeover fails, activation restores
the old plugin paths and reloads the legacy worker. Only a healthy takeover
permits removal of the legacy plist, npm shim, and npm package. Cleanup errors
warn and leave the managed worker running; a later rebuild retries cleanup.
If that rebuild changes the managed plist, cleanup retains the legacy files
and lets Home Manager update the service. A subsequent rebuild retries cleanup.
Activation does not replace `~/.m87`. If activation fails, fix the reported error
and rerun `just rebuild personal`. Do not run `m87 daemon install`: that creates a competing
service outside Home Manager. Then run `m87 plugin doctor` and
`m87 plugin sync github`; do not
approve any recommendation merely to test discovery. Review/merge actions,
credentials, and repository action policy are separate operator concerns and
are not changed by this discovery configuration.

### M87 desktop notifications

Run `just rebuild` to install the macOS Home Manager job in
[modules/m87-notify.nix](modules/m87-notify.nix). It polls `m87 list` every five
minutes. New recommended GitHub pull requests and issues produce one batched
macOS notification. Empty batches are quiet. The job never merges or approves
items and does not write to an inbox.

Messages contain validated GitHub
pull-request and issue URLs and the fixed label `recommended: review`, not
free-form summaries or verdicts. Items in `dematom-labs/infrastructure` request
review only and state that a separate decision is required.

The notifier tracks delivered item IDs in
`~/.local/state/m87-notify/seen.json`. A changed recommendation for an already
seen item does not trigger another notification. If the macOS notification
command fails, the job leaves the batch unseen for the next poll. Logs are in
`~/Library/Logs/m87-notify.log` and `~/Library/Logs/m87-notify.error.log`.

### Declarative agent tooling

[agent-tooling.json](agent-tooling.json) declares the kept agent tooling. On
every `just rebuild`, the Home Manager `agentTooling` activation runs
[scripts/agent-tooling-reconcile.py](scripts/agent-tooling-reconcile.py), which
brings each tool's own state to exactly that set:

| Manifest key | Tool state | Reconciliation |
|---|---|---|
| `claude.plugins`, `claude.marketplaces` | Claude's plugin registry | The `claude plugin` CLI uninstalls undeclared user-scope plugins and retired project plugins, removes undeclared marketplaces, and adds and installs missing ones. Existing declared marketplaces and user-scope plugins are updated to their latest versions on each reconciliation. |
| `claude.mcpServers` | `~/.claude.json` `mcpServers` | Declared fields are set and undeclared servers are removed; see the credential preservation rules below. `retiredProjectMcpServers` are removed from every project scope; other project servers stay. |
| `claude.hooks` | `~/.claude/settings.json` and `settings.local.json` hooks | `ensure` entries are written (replacing any hook that matches them), hooks matching a `keep` substring or a name in `axi-tools` are preserved, and other hooks are removed, including those of `axi-tools-no-hooks`. Rebuilds do not register AXI hooks; cleanup targets old SessionStart entries per tool, retrying on later activations until cleanup succeeds. `settings.local.json` only loses hooks. If the justfile lists cannot be read, hooks are left untouched with a warning. |
| `claude.settings` | `~/.claude/settings.json` keys | Each declared key is set to its value; every other key is left as it is. `cleanupPeriodDays` is the one declared today: Claude Code deletes transcripts older than it at startup (30 days by default), so the declared value keeps history for at least six months. |
| `codex.mcpServers` | `~/.codex/config.toml` `[mcp_servers.*]` | As for Claude. Every other table is preserved byte for byte. |
| `codex.hooks` | `~/.codex/hooks.json` | As for Claude. |
| `pi.packages` | `~/.pi/agent/settings.json` `packages` | Only declared package sources remain; existing per-package options and ordering are preserved. Pi installs a missing package on its next start. pi-fff and terminal-status-title are Nix-linked extensions, so they are not packages. |
| `pi.skills` | `~/.pi/agent/skills` | Pi-root skills allowed to stay; everything else there is removed. None are declared: the pstack skills come with the kept `pstack-claude` Pi package and Claude plugin. |
| `skills.sources`, `skills.keep` | `~/.claude/skills`, `~/.agents/skills`, `~/.codex/skills`, `~/.pi/agent/skills` | Non-hidden undeclared entries and broken links are removed, stale skill-lock entries are dropped, and missing declared skills are installed with the skills CLI. See [the skill reference](.agents/SKILLS.md). |

On macOS, a Home Manager LaunchAgent updates existing declared Claude marketplaces and plugins every Monday at 09:00, without reconciling other agent-tooling state. Its log is `~/Library/Logs/agent-tooling-update.log`.

Activation invokes `rtk init -g --hook-only --auto-patch` and
`herdr integration install claude`, `codex`, and `pi` when their CLIs are
available. Missing tools warn without failing activation. The 16 legacy
Impeccable command skills are replaced by the consolidated upstream `impeccable`
skill. Home Manager links the vendored `pi/extensions/terminal-status-title.js`.

AXI binaries are installed from pinned npm releases by Home Manager. Rebuilds
and Home Manager activations do not register AXI hooks; `axi-tools` preserves
existing hooks, while `axi-tools-no-hooks` excludes them from preservation and
selects tools for legacy cleanup. Home Manager activation retries per-tool
cleanup until its success marker is written. Unconfirmed user-owned `tasks-axi`
hooks are left for review and prevent that tool's marker. `argocd-axi`
requires a reachable Argo CD server; connection setup for
https://argocd.dematom1.com with SSO or per-agent read-only tokens is pending a
separate change. Rex is an explicit exception: the app owns its skill and hook,
and this repository preserves them. Activation may invoke the setup hooks
installer after backup preparation when Rex advertises it and hook settings
pass validation.

The reconciler is idempotent: a second run changes nothing. Before its first
mutation, it snapshots tool configurations, plugin registries, skill locks,
existing skill directories, and known project settings to
`$XDG_STATE_HOME/dotfiles/agent-tooling-backups/<UTC timestamp>/` (default:
`~/.local/state/dotfiles/agent-tooling-backups/<UTC timestamp>/`). Paths inside
`~` retain their home-relative location; external project paths retain their
absolute path without the leading slash. The timestamped directory and every
directory beneath it are created with mode `0700` to protect private
configuration. Originals are retained once per run, including before external
installers run. An unchanged run discards its snapshot.
Absent configuration files receive declared initial state. A file it cannot
parse is left untouched with a warning. Network and CLI failures also only
warn, so they never fail a rebuild.
Preview the plan without changing anything:

```bash
python3 scripts/agent-tooling-reconcile.py --manifest agent-tooling.json --dry-run
```

The manifest holds no secrets. A declared field replaces the live value;
existing fields omitted from the declaration, including `headers` and `env`,
survive. A server that lists `requiredHeaders` (uidotsh) is created without credentials when absent, for
example after `~/.claude.json` is lost. While it lacks its header, each run warns that it needs
re-authentication and prints the `claude mcp add` command that adds the header. Tokens are never copied back
from backup snapshots, so a token you remove stays removed. AXI cleanup removes
old SessionStart entries from Claude and Codex settings per tool.
Never put the token in this repository.

To add a tool, declare it in `agent-tooling.json` and run `just rebuild`. To
remove one, delete its entry and rebuild.

- **Claude plugin:** add its marketplace to `claude.marketplaces` (name to
  GitHub `owner/repo`) and `plugin@marketplace` to `claude.plugins`.
- **MCP server:** add the non-secret fields under `claude.mcpServers` or
  `codex.mcpServers`. A leading `~/` expands to the home directory.
- **Hook:** add an `ensure` entry for a hook dotfiles defines, or a `keep`
  substring for one an installer writes. Rebuilds do not register AXI hooks.
  Listing a tool in `axi-tools` preserves existing hooks; listing it in
  `axi-tools-no-hooks` excludes it from preservation and makes it a cleanup
  target.
- **Pi package:** add its source string to `pi.packages`.
- **Skill:** follow [the skill reference](.agents/SKILLS.md#adding-or-removing-a-skill).

Use `/reload-plugins` or a new session in Claude Code, and `/reload` in Pi,
after a rebuild. Quit running Claude Code sessions before rebuilding: a running
session can write its own copy of `~/.claude.json` back over the result. A
second rebuild converges either way.

Activation removes `playground@claude-plugins-official` at existing project
paths reported by Claude's plugin registry. It also removes only retired
headroom hooks from `.claude/settings.local.json` in projects recorded in
`~/.claude.json` and the manifest's `projectPaths`. Unrelated project settings
are preserved, and missing project directories are skipped.

The only manual removal is in **claude.ai, Settings > Connectors**: disconnect
**Gmail**, **Google Calendar**, **Google Drive**, and **Notion**. Keep **Claude
Docs** and the synced account skills. Malformed local JSON remains untouched
with a warning until repaired. Codex may ask to trust changed hooks. Removed
Pi package caches remain on disk but are no longer loaded.

The Xirp app may re-add its hooks when it updates; the next rebuild removes
them again.

### Agent skills and Pi packages

`just rebuild` installs any missing declared skill and removes undeclared ones.
`just update-skills` reinstalls every declared source to pick up new upstream
content. See [the skill reference](.agents/SKILLS.md) for the sources,
discovery paths, and why installation uses physical copies. Invoke a skill such
as Vision with `/skill:vision` in Pi or `/vision` in Claude Code. The copies and
tool registries are never committed.

`just update` still refreshes Ponytail through its native package managers
(`just _update-ponytail`). Its presence is declared in `agent-tooling.json` like
every other plugin and Pi package. Do not edit Claude's generated plugin
registry by hand.

The exact npm package `@ff-labs/pi-fff` is pinned with npm integrity
hashes in `packages/npm/pi-fff/package-lock.json` and linked at Pi's native extension path
`~/.pi/agent/extensions/pi-fff/index.ts`. This registers the `fffind`,
`ffgrep`, and `fff-multi-grep` tools. It is not a declared Pi package, so the
`agentTooling` activation removes a duplicate `npm:@ff-labs/pi-fff`
registration. Existing Pi sessions use `/reload` after
`just rebuild personal`.

The personal Home Manager profile also supplies GnuPG's `gpg` command for the
Terraform secret workflow. It replaces the former Homebrew formula without
creating or importing keys or changing credential storage. Apply it after merge
with `just rebuild personal`.

### Reproducing this Pi config (non-Nix)

For people who want this Pi setup without the Home Manager machinery,
`scripts/install-pi-config.sh` installs the portable core: the shared packages
(`@nikolauska/linear-axi`, `@ff-labs/pi-fff`) and the
Fireworks provider defaults (dark theme, hidden thinking block). It skips the
machine-specific pieces - Nix-store links, the Databricks skills, and the
OpenCode Go model catalog - so bring your own `FIREWORKS_API_KEY`.

```bash
FIREWORKS_API_KEY=... ./scripts/install-pi-config.sh
```

Override `PI_DEFAULT_PROVIDER`, `PI_DEFAULT_MODEL`, or `PI_ENABLED_MODELS` to
point it at a different provider or model.

### Pi Launcher and signed-Pi drift

Both macOS profiles declaratively install `kunchenguid/tap/pi-launcher`, the
signed Pi Launcher app. Home Manager installs no credentialed Pi entrypoint:
regular `pi` is the only Pi command. This repository no longer supplies
`OPENCODE_API_KEY`; `pi` reads it from its environment, as configured outside
this repository.

The durable custom Pi model catalog is `pi/models.json`; Home Manager links it to
`~/.pi/agent/models.json` without copying it into the Nix store. It contains only
the `OPENCODE_API_KEY` environment-variable reference, never the key itself. Do
not put the key in a shell profile, command argument, log, session environment,
or generated file.

Ox Alpha supports only the `low`, `high`, and `max` thinking levels. The trial
uses `--thinking high`; `max` requires a separate explicit captain instruction.

`just report-pi-signed-drift` is a read-only report of the bundled Pi version
against upstream stable and any open `upstream-pi-blocked` issue. The existing
`just update-firstmate` recipe runs this report after its unchanged regular-Pi
update. The report never updates or installs anything and never closes or
retries an upstream issue. On macOS, verify the report with:

```bash
just rebuild personal
just report-pi-signed-drift
./tests/pi-signed.sh
```

### Local signoff

The personal Mac installs `signoff`, the signer that posts the App-signed
`local-signoff` check run. It runs a repository's trusted `just signoff` recipe
on a fresh checkout of a pull request head; see
[packages/signoff-src/README.md](packages/signoff-src/README.md) for what it
does and its trust model. [modules/signoff.nix](modules/signoff.nix) installs
it at `/run/current-system/sw/bin/signoff` and declares the `signoff watch`
launchd agent.

- **Source:** `dematom-labs/workflows` is private, so CI and the root-run
  `darwin-rebuild` cannot fetch it as a flake input. `packages/signoff-src` is
  its `signoff/` directory at the `rev` pinned in
  [packages/signoff.nix](packages/signoff.nix). To move to another commit, run
  `scripts/vendor-signoff.sh <sha>`, then `nix build .#signoff`, which runs the
  signer's tests.
- **Build:** the signer is built from its own `nixpkgs-signoff` input, pinned
  to one nixpkgs commit in [flake.nix](flake.nix). `nix flake update`,
  Renovate, and Dependabot never move it, so routine nixpkgs
  bumps leave the binary, and its Keychain access list entry, unchanged.
- **Trusted PATH:** the signer's default, `/run/current-system/sw/bin`, then
  `/etc/profiles/per-user/<user>/bin`, then `/usr/bin:/bin`. These are the only
  places `git`, `just`, and a recipe can resolve tools. `home.packages`
  supplies `git`, `just`, `bun`, `node`, `uv`, `python3`, and `go`;
  [modules/signoff.nix](modules/signoff.nix) adds `ast-grep`, `ruby`, and
  `bash` to the system profile. Add a package to one of them when a
  repository's recipe needs another tool. Tool updates do not rebuild the
  signer.
- **Watcher:** `services.signoff.watch.enable` is off by default. When on, a
  user agent runs one `signoff watch` pass every 120 seconds with App ID
  `5460531`, installation `174959222`, and key fingerprint
  `SHA256:tlF5N8zgxWi5AR2FZdYPcRdbm8C1Dk4LkwsMp77A4Uk=`. A pass exits when done,
  so launchd schedules passes instead of keeping a process alive, and never
  runs two at once. Output goes to `~/.local/state/signoff/watch.log`, and each
  signed head's full log to `~/.local/state/signoff/<owner>/<repo>/<sha>.log`.
- **Keychain errors:** when a pass fails with any `keychain
  .../login.keychain-db:` error, such as an access list denial or no key
  matching the fingerprint, the watcher writes the binary path and watcher
  settings to `~/.local/state/signoff/keychain-denied`, logs one line that
  quotes the error, and skips later passes. A rebuild that changes the binary
  or a watcher setting (for example a corrected `keyFingerprint`) removes the
  marker and runs normally. After fixing the cause without a rebuild, such as
  adding the binary to the access list (below), clear it with
  `rm ~/.local/state/signoff/keychain-denied`.

Before turning the watcher on, add the installed binary to the App key's access
list. Until then, every signature raises a Keychain prompt.

1. After `just rebuild personal`, print the binary's store path and copy it:

   ```bash
   readlink -f /run/current-system/sw/bin/signoff
   ```

2. Open Keychain Access:

   ```bash
   open "/System/Library/CoreServices/Applications/Keychain Access.app"
   ```

3. Select the **login** keychain and the **Keys** category. Double-click the
   private key imported for the `dematom-local-signoff` App (kind
   **private key**, RSA 2048-bit). Its name depends on how it was imported.
4. On the **Access Control** tab, select **Confirm before allowing access**.
   Under **Always allow access by these applications**, click **+**, press
   **Cmd-Shift-G**, paste the store path from step 1, press **Return**, and
   click **Add**. Select every other entry in the list and click **-**.
5. Click **Save Changes** and enter the login password.

Each signoff build has a new store path and code signature, so repeat these
steps whenever that path changes: after `scripts/vendor-signoff.sh` or a bump
of `nixpkgs-signoff`. To bump `nixpkgs-signoff`:

1. Set the commit in its `url` in [flake.nix](flake.nix), then run
   `nix flake update nixpkgs-signoff`.
2. Run `nix build .#signoff`, which runs the signer's tests.
3. Run `just rebuild personal`.
4. Repeat the access list steps above with the new store path, and remove the
   old entry.
5. If the watcher paused on the new binary, run
   `rm ~/.local/state/signoff/keychain-denied`.

To turn the watcher on, set `services.signoff.watch.enable = true;` in
[hosts/personal.nix](hosts/personal.nix) and run `just rebuild personal`. Then
check that it is loaded and signing:

```bash
launchctl print "gui/$(id -u)/org.nixos.signoff-watch"
tail -f ~/.local/state/signoff/watch.log
```

`nix flake check` runs the `signoff-install` check. It verifies that only the
personal Mac installs the signer, that changing the main nixpkgs Go toolchain
or any tool leaves the signer's derivation unchanged, that every versioned tool
and `bash` is in the personal system or per-user profile, that the watcher
ships off with the settings above, that the binary refuses a repository outside `dematom-labs`,
and that a stubbed Keychain error pauses the watcher until the marker is
removed or the binary or watcher settings change.

## Linux sandbox server

The flake builds a headless Linux AI sandbox server that `captain` SSHes into.
It is provider-agnostic: no cloud-vendor assumptions, so it applies to any
provisioned x86_64-linux box (bare metal, a droplet, an EC2/GCE instance, a
local VM). The `nixpkgs` pin carries the full Linux/NixOS package set, so it
alone drives both the Darwin hosts and this sandbox. Three narrowly scoped
inputs sit beside it: `nixpkgs-unstable` exists only so an overlay can pull a
fresher `terraform`, `nixpkgs-bun` exists only so an overlay can pull a newer
`bun` (both in `flake.nix`), and `nixpkgs-signoff` builds only the Mac signer
([Local signoff](#local-signoff)). None is a general-purpose second package
set.

Several Linux outputs, so it works on NixOS and on any other distro:

| Output | Use when | Apply / build |
|---|---|---|
| `nixosConfigurations.sandbox` | The box is (or will be) NixOS | `nixos-rebuild switch --flake .#sandbox` |
| `homeConfigurations."captain@x86_64-linux"` | Any non-NixOS Linux with Nix + Home Manager (also an `aarch64-linux` variant) | `home-manager switch --flake '.#captain@x86_64-linux'` |
| `homeConfigurations."root@x86_64-linux"` | A box only SSH-reachable as root, with no `captain` account (also an `aarch64-linux` variant) | `home-manager switch --flake '.#root@x86_64-linux'` |

The `root@` outputs apply the identical environment to `/root` instead of
creating a system user; `mkLinuxHome` in `flake.nix` takes the username and
home directory as overridable arguments (defaulting to `captain`).

`hosts/sandbox.nix` is the NixOS host module. What it shares with the
[agent server](#agent-server) lives in `modules/linux-base.nix`:

- **SSH** via `services.openssh` with key-based auth only - password and
  keyboard-interactive auth disabled and root login refused. Add `captain`'s
  public key to `users.users.captain.openssh.authorizedKeys.keys` before
  applying, or manage keys out-of-band.
- **`captain`** is a normal `wheel` user with password-less sudo (login is
  key-only) and `zsh` as the login shell. Home Manager provides the portable
  shell/CLI environment - see the platform gating note below.
- **Container runtime: Docker + gVisor.** Isolation for AI-authored workloads
  comes from a gVisor-sandboxed plane rather than the container runtime, so a
  standard rootful Docker daemon is used. gVisor's `runsc` is registered as an
  available runtime but not the default (runc stays default); the sandbox plane
  selects it per workload with `docker run --runtime=runsc`. `captain` is in the
  `docker` group to reach the daemon socket without sudo.
- **Boot + filesystem** are `lib.mkDefault` placeholders (grub on `/dev/sda`, an
  ext4 root) plus the `qemu-guest` profile for broad virtualized-provider
  drivers. On a real host, import the machine's generated
  `hardware-configuration.nix` (`nixos-generate-config`); its definitions win
  over the defaults. The placeholders exist only so the toplevel builds without
  a machine attached.
- **Firewall** allows only inbound SSH.

Home Manager (`home.nix`) is shared with the Macs. macOS-only modules - the
`aerospace` window manager, `wezterm`, the `chrome-devtools` browser MCP,
desktop fonts, and the GUI-app config links (ghostty, sketchybar, karabiner) -
are gated behind `pkgs.stdenv.isDarwin`, so the sandbox gets only the portable
tools (zsh, git, atuin, direnv, bat, neovim, kubernetes CLIs, language
toolchains, and the shared agent instructions). The shared `zsh/init.zsh`
likewise gates its macOS-only blocks (the 1Password agent socket and the
SketchyBar cwd hook) behind `$OSTYPE`, so it loads cleanly on Linux. Like the
Macs, the sandbox links live files from a `~/Code/dotfiles` checkout via
`mkOutOfStoreSymlink`, so clone the repo there.

`kubernetes-axi` is built from the exact upstream commit pinned by
`flake.lock` and exposed as `packages.<system>.kubernetes-axi`; it is no longer
installed by the shared Home Manager package list. The package build runs
upstream's unit suite. The flake also exposes a bounded
`checks.<system>.kubernetes-axi-doctor` smoke test. That smoke test removes
`kubectl` from `PATH` before running `kubernetes-axi doctor`, which proves the
installed executable starts without contacting or mutating a cluster.

### Validation

`nix flake check` passes and every Linux output evaluates to a derivation, but
this repo is maintained on Apple Silicon, which cannot *realize* Linux
derivations without a remote Linux builder. To actually build on the Mac,
configure one and run:

```bash
nix build '.#packages.x86_64-linux.kubernetes-axi'
nix build '.#packages.x86_64-linux.default'
nix build '.#checks.x86_64-linux.kubernetes-axi-doctor'
nix build '.#packages.aarch64-linux.kubernetes-axi'
nix build '.#packages.aarch64-linux.default'
nix build '.#checks.aarch64-linux.kubernetes-axi-doctor'
nix build '.#nixosConfigurations.sandbox.config.system.build.toplevel'
nix build '.#nixosConfigurations.server.config.system.build.toplevel'
nix build '.#checks.x86_64-linux.server-vm'
nix build '.#homeConfigurations."captain@x86_64-linux".activationPackage'
nix build '.#homeConfigurations."root@x86_64-linux".activationPackage'
nix build '.#homeConfigurations."captain@aarch64-linux".activationPackage'
nix build '.#homeConfigurations."root@aarch64-linux".activationPackage'
```

Without a Linux builder, these `nix build` commands fail fast with a platform
mismatch; the real build happens on the Linux host during `nixos-rebuild` /
`home-manager switch`.

## Agent server

`nixosConfigurations.server` (`hosts/server.nix`) is the always-on machine that
is the home of the [Infinitary](https://getinfinitary.com/) first mate and runs
its crew's Linux work, with no screen. It adds to the shared Linux base:

- Tailscale, with Infinitary's connection port (47623) opened on the Tailscale
  interface. The firewall otherwise admits only SSH, and Docker publishes ports
  to the server itself unless a container names another address.
- Infinitary from its published NixOS recipe (`packages/infinitary/package.nix`),
  polkit and TPM support for its Secrets.
- KVM with libvirt, Chromium, and `nix-ld` so that downloaded programs such as a
  project's test browser run.
- Nightly updates that go back by themselves, and daily database snapshots.

Every update restarts it, so its boot never waits for a download: the agent
tooling reconcile runs from a user timer shortly after boot instead of during
Home Manager activation.

It holds no cluster access or production keys; add none.

`tests/server-vm.nix` boots it in a virtual machine and
`tests/server-update.py` runs the update script through every power cut. Both run
in the `linux-server` workflow. A Mac cannot build them.

### Install

1. In the firmware setup, turn on the CPU's TPM (fTPM on AMD). Infinitary's
   Secrets needs it, and `systemd-analyze has-tpm2` must answer `yes`.
2. In the NixOS 26.05 installer, make a GPT disk with a FAT32 EFI partition
   labelled `ESP` and an ext4 root labelled `nixos`, and mount them at
   `/mnt/boot` and `/mnt`. Encrypting the root is a choice to make now: without
   it, someone holding the whole machine can open what Infinitary's Secrets
   keeps.
3. Clone this repository and fill in `hosts/server-hardware.nix`: compare with
   `nixos-generate-config --root /mnt --show-hardware-config`, add your SSH
   public key, and set `server.hardwareReady = true`.
4. `sudo nixos-install --flake .#server`, then reboot.
5. Commit the filled-in file to `main`. Until it is there, the nightly update
   refuses to install anything.
6. On the server: `sudo tailscale up`, then clone this repository to
   `~/Code/dotfiles` and run `sudo nixos-rebuild switch --flake ~/Code/dotfiles#server`
   once more so the linked files resolve.
7. Install the agent clients the crew uses, such as Claude Code with its vendor
   installer, and sign in to GitHub with `gh auth login`.

### Move the first mate to it

Both computers must run the same Infinitary version; see
[Infinitary's version](#infinitarys-version).

1. On the Mac, open Settings, Devices and add a computer that runs work. Run the
   command it shows on the server.
2. On that computer's row, turn on "Runs your first mate" and work through its
   Ready list. The Mac stays paired: it controls the first mate and still takes
   work, such as iPhone and Mac builds.

What the move carries and what it leaves:

- It carries the record, knowledge, crew and first mate folders, conversations,
  the paired devices and what Secrets keeps (confirmed on the Mac).
- Project folders cross as their Git history. Uncommitted, untracked and ignored
  files, such as `.env` files, stay behind, as do folders outside a project.
- Subscriptions, code host and integration sign-ins and website sign-ins stay
  behind. Sign in again on the server.
- The server cannot confirm anything itself. Approve Secrets uses from the Mac
  or a paired phone. Restoring a Secrets backup or starting Secrets over needs a
  confirmation at the machine, so keep the Mac's copy (below).
- iPhone and Mac builds and anything that reads the macOS Keychain stay on the
  Mac.

### Updates and going back

Each night `server-update` builds `nixosConfigurations.server` from this
repository's `main`, with nixpkgs at the head of `nixos-26.05`, so security
fixes need no merge. When the result differs from what is running, and it is
between 3 and 5 AM, the server installs it and restarts once. It keeps the new
system only if SSH, Tailscale, Docker, the network and Infinitary all work as
they did before. Otherwise it restarts into the previous one and does not
install that build again. A system that cannot boot is left behind by the
reboot, because the firmware's default stays on the old one until the new one
has passed; a hang that never reboots needs a power cycle.

Whatever reaches `main` runs as root on the server the next night.

```bash
sudo server-update status       # an open attempt, and systems gone back from
journalctl -u server-update -u server-update-confirm
sudo systemctl start server-update   # try now (reboots only inside the window)
```

To go back by hand, pick an earlier entry in the boot menu, or run
`sudo nixos-rebuild switch --rollback`. Data is not rolled back.

### Infinitary's version

A Nix install never updates itself, and other computers' windows follow the
home's version upward only, so keep the server at the version they run:

```bash
scripts/update-infinitary.sh <version>   # then commit packages/infinitary/package.nix
```

The nightly update installs it and restarts.

### Backing up the first mate's record

The server holds the only live copy of the record.

1. **Live copy on the Mac.** In Settings, Devices, turn on "Can run your first
   mate" for the Mac. It keeps a copy that follows every change while it is
   awake, and can take over if the server is lost. Keep Secrets with that copy
   when asked. This covers a dead disk or machine.
2. **Dated snapshots on the server.** `infinitary-record-snapshot.timer` keeps
   14 daily copies of the record and knowledge databases in
   `~/infinitary-snapshots`. This covers a damaging change that the live copy
   would repeat. It does not include crew folders or conversations. To restore,
   stop Infinitary, copy a snapshot's files over those in `~/.config/infinitary`,
   delete their `-wal` and `-shm` files and start it.

Nothing leaves the two computers. Losing both at once loses the record.

## Credentials and authenticated skills

`zsh/secrets.tpl` contains only 1Password references. Real values are rendered
to `~/.secrets`, which is outside the repository and sourced by the Home
Manager zsh setup:

```bash
op signin
just refresh-secrets
```

## AI runtime hygiene

The runtime uses a selective diagnostics policy:

- Claude Code operational usage metrics and redacted error diagnostics remain at
  their enabled vendor defaults.
- Determinate Nix crash and installer diagnostics remain enabled.
- `chrome-devtools-axi` remains the browser launcher. Home Manager points its
  supported `CHROME_DEVTOOLS_AXI_MCP_PATH` override at a Nix-managed copy of
  `scripts/chrome-devtools-mcp.js` in the profile closure, independent of the
  dotfiles checkout location. That JavaScript entrypoint passes
  `--no-usage-statistics` to the MCP server. The vendor opt-out environment
  variable is also exported for direct invocations.
- Launched browsers use Chrome for Testing, not the installed Chrome: a
  killed launch of the installed Chrome leaks a
  `com.google.Chrome.code_sign_clone` copy. Activation installs the current
  stable build into `~/.cache/puppeteer` and refreshes the
  `~/.cache/puppeteer/chrome/current` link that
  `CHROME_DEVTOOLS_AXI_EXECUTABLE_PATH` points through; a failed download
  only warns and keeps the previous build.
- A browser that `chrome-devtools-axi` launched closes after 30 minutes without
  a command (`CHROME_DEVTOOLS_AXI_IDLE_TIMEOUT_MS`), so a session that never
  runs `chrome-devtools-axi stop` does not leave Chrome in memory. The next
  command starts a fresh browser; earlier pages are gone. A browser that is
  already running keeps the setting it started with.
- Clawdbot is intentionally retired. It is not a package, bootstrap dependency,
  or launch service in this repository and must not be added back without an
  explicit decision.

`just check-regressions` verifies the Neovim fff search mapping and the browser
opt-out for both host profiles, keeps Claude and Determinate Nix diagnostics
opt-outs absent, and rejects Clawdbot across tracked configuration, script, and
launch-service surfaces.

## Updating and checks

```bash
cd "$HOME/Code/dotfiles"
git pull
just rebuild          # system, Homebrew, Home Manager, and profile packages
just update           # skills, the FirstMate agent stack, and Ponytail
just update-casks     # installed Homebrew casks (macOS)
just check-regressions
```

`just update-casks` updates every outdated cask Homebrew has on record, except
pinned ones, and leaves formulae alone. It never uses `--zap`. It leaves
AgentsView, Pi Launcher and Postico to their own updaters: macOS refuses this
job's write to those apps.

- **Infinitary needs a yes.** Updating it pauses every task it runs until it
  restarts, so by default the command only says that an update is waiting. In a
  terminal it asks. Elsewhere, such as in a coding agent's shell, get a yes
  first, then run `just update-casks --with-infinitary`. That also repairs a
  copy that Homebrew installed but has no record of. A copy from the downloads
  page updates itself and is left alone.
- **It outlives the shell that started it.** The work runs as a launchd job, so
  it finishes although Infinitary restarts and stops its agents' shells. The
  log is `~/Library/Logs/update-casks.log`; `just update-casks --status` shows
  the last run and says whether it finished, failed, was cut off (exit 1) or is
  still running (exit 2).
- **It is safe to run again.** A second call joins a run in progress, and the
  run after a cut-off one installs the interrupted cask again.
- **macOS may refuse the change.** The job checks this before it replaces an
  app. If it says so, allow `bash` under System Settings > Privacy & Security >
  App Management and run it again.

`just check-regressions` evaluates both flake profiles and verifies their
Darwin and Home Manager homes. Its Terraform check selects both Darwin profiles
on Apple Silicon macOS or the portable sandbox Home Manager output on supported
Linux systems, then verifies the selected package sets and the activated
operator path when safe local evidence is available. It also checks profile
validation, selective OpenCode links, the kept skill sources, SketchyBar
state-file safety (on macOS; on Linux it instead asserts the hook stays
undefined), AXI hook failures and stale shadowing copies, the Neovim fff search mapping, the shell
coding agents get, the cask update job against a stand-in Homebrew and launchd,
and shell regressions.

`just eval` replays recurring agent failures through Claude Code and scores the
instructions, shell, skills, and hooks in this checkout. See
[evals/agent/README.md](evals/agent/README.md).

`just replay` builds private, encrypted replay cases from real agent work on this
Mac and reports studies of them, without calling a model. A daily launchd job deletes expired cases.
`just replay-trial` runs paired trials of one change on those cases, offline
only.
See [evals/replay/README.md](evals/replay/README.md).

## Key bindings

### Neovim

See [nvim/CHEATSHEET.md](nvim/CHEATSHEET.md) for the authoritative reference.

### Tmux

- `Ctrl-Space` - Prefix
- `prefix + |` / `prefix + -` - Split vertical / horizontal
- `prefix + r` - Reload config
- `Alt+1-5` - Switch windows
- `prefix + C-j` - Session switcher

### Shell

- `Ctrl-R` - Atuin history search
- `Ctrl-T` - FZF repository selector and tmux
- `z <dir>` - Zoxide smart cd
- `y` - Yazi file manager

Shell aliases are for people. In a coding agent's shell `zsh/init.zsh` removes them.

## Repository map

```text
dotfiles/
├── flake.nix            # host/profile/account mapping and module composition
├── configuration.nix    # shared nix-darwin system and Homebrew configuration
├── home.nix             # Home Manager packages, links, zsh (macOS-gated where needed)
├── hosts/               # personal.nix, work.nix (Mac deltas), sandbox.nix (Linux NixOS)
├── modules/             # opt-in nix-darwin modules (signoff)
├── packages/            # custom Nix package definitions
├── rebuild.sh           # validated profile selection and darwin-rebuild
├── justfile             # bootstrap, update, skills, and checks
├── tests/               # focused configuration regressions
├── evals/agent/         # recurring agent failures, replayed through Claude Code
├── evals/replay/        # private cases from real agent work, offline trials and reports
├── .agents/             # shared skill source and provenance
├── nvim/ zsh/ ghostty/ atuin/ direnv/ git/ yazi/ bat/
├── aerospace/ sketchybar/ karabiner/
├── .wezterm.lua
└── .tmux.conf
```
