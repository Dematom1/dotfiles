# Private replay cases

The [failure eval](../agent/README.md) replays invented cases of known failures. This one builds
cases from real agent work on this computer, to measure what one instruction, skill, tool or MCP
server changes. This folder holds only the program, its formats and one worked example built from
this repository's public history. Real cases live in an encrypted store outside git and are never
committed.

This is the compiler. Running trials and reporting results are separate programs that read the
records in `contracts.py`.

```sh
just replay census --tasks tasks.jsonl                 # what could be replayed; writes nothing
just replay sample --tasks tasks.jsonl --dry-run       # the draw, as counts
just replay sample --tasks tasks.jsonl                 # keep the roster in the store
just replay show <definition> --binding b.json --register r.json       # read before approving
just replay approve <definition> ... --case-digest <d> --grader-digest <g> --reviewer <name>
just replay export <definition> --binding b.json --register r.json
just replay grade <definition> <tree before> <tree after>
just replay purge [--case <id> | --all]
```

Nothing here calls a model. Each command runs inside the macOS sandbox with the network denied
and nothing writable but the store, and refuses to start if the network answers.

## Inputs

All of them stay outside the repository.

| File | What it holds |
| --- | --- |
| `--tasks` | the whole export, not only the window: one JSON object a line: `task_id`, `key`, `project_key`, `parent_id`, `kind`, `status`, `closed_reason`, `branch`, `model`, `provider`, `created_at` (ms). Any other column, such as a title, is refused |
| `--sessions` | the folder of `<task_id>/sessions/*.jsonl` logs, Infinitary's by default |
| `--register` | `{task_id: [session ids]}` from the task record; every session named for the case's task is screened |
| `--links` | one `{"from_task_id", "to_task_id", "type"}` a line |
| `--labels` | `{task_id: "relevant" or "unrelated"}` for a family's episode, set from the request before any outcome is read |
| `--resolutions` | `{"<task id> <task id>": "same" or "different"}` for doubtful near-duplicates |
| `--binding` | `{"task_id", "start": {"revision", "local_edits"}, "terms": [private words], "replacements": {...}}`. `start` is what the record shows the task began from |

A value or id these files get wrong is refused, not ignored.

With Infinitary the task rows come from `infinitary-task-axi sql --out` over `v_tasks_v1`, and a
task's registered sessions from `infinitary-task-axi tasks --key <key> --field sessions`.

## What makes the draw

`study.toml` holds the chosen population and effect size. Tasks are grouped into families by
parent, branch, retry, issue number and identical or near-identical requests, across all dates;
`--since` and `--until` then pick the families whose first task started inside them. A pair that
is only doubtful (judged without wording more than 20 requests share, which is a template's) leaves
both out until `--resolutions` settles it. Each family gives one episode, its first task that was
worked on, whether it succeeded or not. Twenty families (and any passed with `--development`) are set aside
for tuning. A family that names one of those tasks, or is linked to one, cannot be a test case.
Other task links and key mentions do not merge families: followed that way, unrelated work chains
into one. The test families are then drawn in proportion to project and request length, with the
weight each one stands for. Groups too small to be drawn from are merged, so the main weights add
up to `weights_stand_for`: the eligible families less the development ones. The same inputs and
seed give the same roster. Once a case, review or trial is stored, a different roster is refused.
A draw that cannot be filled says "not enough independent cases"; it is never filled with repeats.

## What a case must pass

A definition (`case.toml`, `check.py`, as in `examples/updater-migration/`) restates the request
in new words and names the source files at the commit right before the real fix. `export` writes
nothing unless all of these hold:

- the task is the episode the roster chose, and its record shows it started from that commit with
  no local edits;
- every registered session of the task is present, matches its id, pairs every tool result and
  shows no mail, chat, database or secret store call, secret file or attachment;
- every named file exists and is text, and the one treated block appears exactly once;
- no secret, address, home path, private address or identity term is left in any byte of the input;
- no line of 25 characters or more that the fix added, its commit id, or the checks appear in the
  input;
- the request and decisions copy no twelve words in a row from what was typed;
- the family's split matches the definition, the other split holds no case from the same request
  or fix, and no development case's input holds most of a test case's solution lines (this is
  where shared inputs are checked);
- a review recorded for exactly these bytes of the input and the hidden checks.

A family gives one case, and a frozen case and its hidden checks cannot be replaced.

Only instruction treatments are frozen so far; a skill, tool or MCP definition is refused.

## The store

`~/Library/Application Support/AgentReplay`, yours alone, outside git and synced folders, and
excluded from backups. Input, provenance, hidden checks, review, roster and trial ledger are
separate entries, each encrypted and authenticated with a key made from your passphrase (typed,
or `--key-file`). Nothing keeps the passphrase. An entry lasts 30 days at most and rebuilding it
does not extend that. An expired entry cannot be read and is deleted the next time a command opens
the store, or by the daily `purge` job that `home.nix` installs on macOS, which needs no key.

## Limits

- The scanner knows shapes and the terms it is told. It does not understand meaning, which is why
  a person reviews every case.
- The draw does not link families by shared input files; export only blocks a shared answer.
- Screening reads commands as text. A program reached through a script or an alias is not seen.
- Relevance is a label a person sets. Unlabelled families cannot be diagnostic cases.
- The example is development only: it has been read and discussed.

Tests: `./tests/agent-replay.py`.
