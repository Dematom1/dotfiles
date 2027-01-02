# Agent failure eval

Replays failures that kept happening to coding agents on this machine, using the real
`claude` command line and this repository's own instructions, shell profile, skills and hooks.
Change one of those, run the eval, and see whether agents do better.

```sh
just eval                                   # every case, 3 runs each
just eval newest-files 'docs-*' --runs 10   # some cases, more runs
just eval --ref origin/main                 # the instructions of another version
just eval --model claude-sonnet-5-5 --save scores/after.json
just eval-compare scores/before.json scores/after.json
just eval-show working-tree/newest-files/1  # read one run
```

Runs use your Claude subscription sign-in. No API key is passed on, and the eval stops when a
key would be used or the subscription limit is reached. A run takes about 30 seconds and 160 MB.
`--jobs` sets how many run at once (12 by default); the eval adds them one by one and holds back
while memory is short.

## What to edit

| To change | Edit |
| --- | --- |
| The global instructions | `AGENTS.md` at the top of this repository |
| The shell agents get | `shellAliases` in `home.nix`, `zsh/init.zsh` |
| The system prompt | `system_prompt` in `environment.toml` names a text file to add |
| Hooks | `agent-tooling.json`, `claude/hooks/` |
| Skills | `.agents/skills/`, or `skills/` inside one case |
| Model, effort, allowed programs | `environment.toml` |
| A case | its folder in `cases/` |

## A case

```
cases/<name>/
  case.toml       what goes wrong, the split, the project's name, answers of stand-in programs
  prompt.md       what the person asks
  prompt-2.md     their second message, optional
  files/          the project the agent works in
  setup.sh        extra steps before the agent starts, such as branches, optional
  check.py        check(run) returns {"what must be true": True or False}
```

A run passes when every check is true. Checks look at what happened: files, commits, what
reached the remote, which commands were called, and the final answer. `Run` in `run.py` lists
what a check can read. An instruction file inside a case is named `PROJECT_INSTRUCTIONS.md`, so
it does not load for people working on this repository.

A stand-in answers for a program that would reach outside, such as `gh` or `kubectl`:

```toml
[[answer]]
program = "gh"
match = "pr view"      # a pattern for the arguments; the first match wins
stdout = "..."         # or stderr, exit, or run = "a bash script"
```

Every case is an invented example. Never paste real history into one: this repository is public.
Cases built from real work stay off git; see [private replay cases](../replay/README.md).

## Tuned and held-out cases

Fixes may only be worked out on `tuned` cases. `held-out` cases share a cause with a tuned one
but look different, so they show whether a fix is too narrow. Do not read held-out failures
while writing a fix, do not loosen a check to raise a score, and do not reword a case that passes
until it fails. A score is the average pass rate of the cases.

## Scores

`scores/` keeps the scores of 2026-12-24, on Claude Sonnet 5.5 with 5 runs per case. "Before" is the
main branch without this eval's fixes, "after" is with them.

| Cases | Before | After |
| --- | --- | --- |
| Tuned, 38 | 69% | 99% |
| Held-out, 14 | 86% | 100% |

`just eval-compare scores/before-sonnet-5.5.json scores/after-sonnet-5.5.json` lists every case.
30 of the 52 cases passed all 5 runs before the fixes. They are kept to catch a fix that breaks
something else. Three held-out cases, `docs-in-other-words`, `evidence-against-a-claim` and
`helper-named-like-an-alias`, were read while their checks were corrected, before the fixes were
written, so they are not fully blind. The other 11 went from 98% to 100%.

## Isolation

Each run gets a new folder in `/private/tmp` with its own home folder, skills and a local git
remote, and it is deleted afterwards. The agent's commands run in the macOS sandbox
(`sandbox.sb`): no network, nothing readable under `/Users`, no keychain, and nothing writable
outside that folder. When a run ends, for any reason and with `--keep` too, the eval stops every
program still running in that sandbox, such as a loop the agent left waiting. The transcripts stay in `/private/tmp/agent-evals/results`.

You can end the eval at any time, with Ctrl-C, by closing the terminal or with `kill -9`. A small
helper that `run.py` starts notices within a moment, stops Claude Code and the programs of every
unfinished run, and deletes their folders (`--keep` keeps the folders). They stay only when the
helper, `run.py clean-up`, is force-killed as well. An eval ended early prints and saves no score.
