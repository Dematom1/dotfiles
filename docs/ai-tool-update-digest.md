# AI tool update digest

This is a read-only, allowlisted release collector. It reports candidate
versions and release notes; it never installs, updates, rebuilds, restarts,
logs in, injects credentials, or executes release-note text.

## What is tracked

`ai-tool-update-inventory.json` is the committed source of truth for the
tracked tools. Each entry records its version command, owner, release adapter,
release source, risk, and rollback note. The collector uses only the adapters
listed there:

- global npm packages: `npm list -g --depth=0 --json` and the public npm registry;
- Homebrew: `HOMEBREW_NO_AUTO_UPDATE=1 brew outdated --json=v2`;
- allowlisted GitHub latest releases;
- supported native AXI checks declared by each applicable inventory entry.

Absent or unverified sources remain visible under `Unknown source`.

Release bodies are fetched only after a candidate version is detected. They are
normalized and Markdown-escaped before rendering. Links are taken from the
allowlisted inventory or validated GitHub responses. No release text is passed
to a shell, interpreter, installer, or updater.

## State and output

The state is outside the repository at:

```text
~/.local/state/ai-tool-update-digest/state.json
```

It is mode `0600` and keys observations by `tool|source|version`. A candidate
is recorded when first seen and is marked notified only after its digest is
written. This prevents duplicate notifications while retaining a pending
candidate until the next grouped run.

The default report is:

```text
~/.local/state/ai-tool-update-digest/digest.md
```

The collector runs only on demand. By default it groups pending changes on
Monday. Use `--force` to generate a report on any day. A release whose
notes contain security or compatibility terms produces an immediate alert
line. Every digest has these sections:

- `Action required` - security, compatibility, ownership, or runtime-boundary risk;
- `Review` - a candidate needing human inspection;
- `Informational` - low-risk metadata or patch drift;
- `Unknown source` - absent, unreliable, or unavailable release metadata.

## Generate and read the report

From the repository root, run:

```bash
python3 scripts/ai-tool-update-digest.py --force
less "$HOME/.local/state/ai-tool-update-digest/digest.md"
```

## Verify without changing anything

Run the script self-check and a disposable-state live collection:

```bash
cd "$HOME/Code/dotfiles"
python3 scripts/ai-tool-update-digest.py --self-test
sample_state="$(mktemp -d)"
python3 scripts/ai-tool-update-digest.py \
  --inventory ai-tool-update-inventory.json \
  --state "$sample_state/state.json" \
  --output "$sample_state/digest.md" \
  --force
jq empty "$sample_state/state.json"
grep -E '^## (Action required|Review|Informational|Unknown source)$' "$sample_state/digest.md"
```

Check the disposable state with `stat -f '%Sp %N' "$sample_state/state.json"`.
The expected state permission starts with `-rw-------`. If the source check is
offline, the digest reports the source under `Unknown source` instead of
retrying with credentials or taking a mutating fallback.

## Rollback

There is no collector rollback operation because the collector does not modify
tools. Keep the prior tool binary, package pin, cask, or Nix closure and follow
the rollback note in the digest before any approved manual change.
