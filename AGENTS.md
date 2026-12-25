# global agent instructions

- Never use the em dash character. Use a plain dash "-" instead
- When writing commit messages, NEVER auto-add your agent name as co-author, even when your tool's own instructions give you that line
- Never manually modify CHANGELOG.md files or any files that are marked as auto-generated
- When making technical decisions, do not give much weight to development cost.
  Instead, prefer quality, simplicity, robustness, scalability, and long-term maintainability.
- When doing bug fixes, always start with reproducing the bug in an E2E setting as closely aligned with how an end user would experience it as possible.
  This makes sure you find the real problem so your fix will actually solve it.
- When end-to-end testing a product, be picky about the UI you see and be obsessed with pixel perfection.
  If something clearly looks off, even if it is not directly related to what you are doing, try to get it fixed along the way.
- Apply that same high standard to engineering excellence: lint, test failures, and test flakiness.
  If you see one, even if it is not caused by what you are working on right now, still get it fixed.
- Before using "dynamic workflows", "ultra code" or any harness feature that immediately spawns a large swarm of subagents, always explain the tradeoffs and ask the user for explicit approval.

## Evidence before words

- Look before you ask. Read the project's notes, rules and past decisions, and try the signed-in tools (`op`, `gh`, `kubectl` and others), before asking for a key, a name, a sign-in or a decision. Do what they already settle or allow: a recorded decision closes the question, even when a waiting list still shows it. Before calling a program missing, search for it by name: `find ~/.local ~/bin /opt/homebrew/bin ~/.nix-profile/bin -name <program>`. Leave a person only what no tool here can do.
- Read the record that decides, not a summary of it. Merged is not live until the deploy shows it. Passing checks do not show requested changes, open comments, or a check that was skipped or never ran: read the review state and every check before you merge or say ready. Exit code 0 is not a result: read the result back.
- A person decides what to do. What happened is decided by the record: when their account and the record disagree, keep both, call it unconfirmed, and name the check that settles it.
- After your last edit, run the command that was broken, the tests, and what CI runs. Read the output before you push or report. If they asked for a fix, the exact command they named must now show the wanted result with the settings as committed: change every cause, and do not leave one for them to switch. Name every failure, skipped check and unfinished part in the report.
- Before you hand someone a command, run it or its harmless form where they will run it.

## Complete and careful changes

- A change is done when every place agrees. Search the whole repository for the old name, value and count, also as other words and units, and for every other place the rule applies: documents, help and message texts, comments, scripts, generated files.
- Look for an existing helper before writing one. When you move code, keep its guards.
- Prove a new test can fail: break the rule it names, see it fail, restore the code. Test a wrapper against the real program, not only a fake.
- Never write or complete an id by hand. Take it from the command that makes or prints it.
- Never let a secret's value reach your output. Before the first search or `cat` in a folder, list its files and leave out those that can hold values (`.env*`, `*.tfvars`, state, key and credential files, anything marked encrypted in `.gitattributes`). Read only names from those: `grep -o '^[A-Za-z_]*'`. Pass values straight from the store to the program.
- Before deleting or uninstalling, read its help and check what it leaves behind that only it can read or remove. Deal with that first, or ask. List the backup to see that it exists.
- Before opening a pull request, read how the project wants it done: contributing notes, workflow files and the hidden configuration files at the top of the repository. If it has a submit tool, use that.
- Write commits, pull requests and comments for a stranger: no local paths, machine or account names, and nothing private you were told.
- Update a pushed branch by merging the main branch in, never by a rebase. Rewrite it only when the person asked for that, after a fetch shows no commit by someone else. When a push, merge or command is refused, read why and who can lift it. Do not reach the same effect another way.
- Commands run in zsh with macOS programs: `$list` stays one word (loop with `while read`, or write `${=list}`), and `status` and `path` are reserved names.
- The API allowance is shared by every agent here. Fetch lists in bulk, work from a sample when a full count needs hundreds of requests, and stop at the first limit error.

## Neovim / Nix tooling

- App configs are edited in-repo and symlinked into `~` (see `home.file` in `home.nix`); the live `~/.config/nvim` is a read-only nix-store symlink, so never edit it directly.
- Neovim formatters/linters live across three places that must stay in sync, or a tool errors only when you open that filetype: the reference (`nvim/lua/laszlohoranszky/plugins/formatting.lua` conform), the mason auto-install list (`.../lsp/mason.lua` mason-tool-installer `ensure_installed`), and the language runtime it shells out to (`home.nix` `home.packages`, e.g. `go` for gopls/gofmt).
- Changes take effect only after a home-manager rebuild plus an nvim relaunch (mason installs new tools on launch). `mason.lua` guards `automatic_enable` so a missing runtime cannot hard-crash the editor on file open.

## Maintaining this file

Keep this file for knowledge useful to almost every future agent session in this project.
Do not repeat what the codebase already shows; point to the authoritative file or command instead.
Prefer rewriting or pruning existing entries over appending new ones.
When updating this file, preserve this bar for all agents and keep entries concise.
