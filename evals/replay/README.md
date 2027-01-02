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
just replay approve <definition> ... --case-digest <d> --reviewer <name>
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
| `--tasks` | one JSON object a line: `task_id`, `key`, `project_key`, `parent_id`, `kind`, `status`, `closed_reason`, `branch`, `model`, `provider`, `created_at` (ms). Any other column, such as a title, is refused |
| `--sessions` | the folder of `<task_id>/sessions/*.jsonl` logs, Infinitary's by default |
| `--register` | `{task_id: [session ids]}` from the task record; only registered sessions can back a case |
| `--links` | one `{"from_task_id", "to_task_id", "type"}` a line |
| `--labels` | `{task_id: "relevant" or "unrelated"}`, set from the request before any outcome is read |
| `--resolutions` | `{"<task id> <task id>": "same" or "different"}` for doubtful near-duplicates |
| `--binding` | `{"task_id", "sessions": [...], "relevance", "terms": [private words], "replacements": {...}}` |

With Infinitary the task rows come from `infinitary-task-axi sql --out` over `v_tasks_v1`, and a
task's registered sessions from `infinitary-task-axi tasks --key <key> --field sessions`.

## What makes the draw

`study.toml` holds the chosen population and effect size. Tasks are grouped into families by
parent, branch, retry, issue number and identical or near-identical requests; wording that more
than 20 requests share is a template's and is not compared. A doubtful pair leaves both out until
`--resolutions` settles it. Each family gives one episode, its first task that was worked on,
whether it succeeded or not. Twenty families (and any passed with `--development`) are set aside
for tuning. A family that names one of those tasks, or is linked to one, cannot be a test case.
Other task links and key mentions do not merge families: followed that way, unrelated work chains
into one. The test families are then drawn in proportion to project and request length, with the
weight each one stands for. Groups too small to be drawn from are merged, so the weights always add
up to the eligible families. The same inputs and seed give the same roster. A draw that cannot be
filled says "not enough independent cases"; it is never filled with repeats.

## What a case must pass

A definition (`case.toml`, `check.py`, as in `examples/updater-migration/`) restates the request
in new words and names the source files at the commit right before the real fix. `export` writes
nothing unless all of these hold:

- the sessions are registered, present, match their ids, pair every tool result and touched no
  mail, chat, database, secret store or attachment;
- every named file exists and is text, and the one treated block appears exactly once;
- no secret, address, home path, private address or identity term is left in any byte of the input;
- no line the fix added, its commit id, or the checks appear in the input;
- the request and decisions copy no twelve words in a row from what was typed;
- the family's split matches the definition, and nothing crosses between splits;
- a review recorded for exactly these bytes.

Only instruction treatments are frozen so far; a skill, tool or MCP definition is refused.

## The store

`~/Library/Application Support/AgentReplay`, yours alone, outside git and synced folders, and
excluded from backups. Input, provenance, hidden checks, review, roster and trial ledger are
separate entries, each encrypted and authenticated with a key made from your passphrase (typed,
or `--key-file`). Nothing keeps the passphrase. An entry lasts 30 days at most and rebuilding it
does not extend that. Expired entries are deleted the next time any command opens the store, and
cannot be read meanwhile; nothing runs on a timer.

## Limits

- The scanner knows shapes and the terms it is told. It does not understand meaning, which is why
  a person reviews every case.
- Families are not linked by shared input files.
- Relevance is a label a person sets. Unlabelled families cannot be diagnostic cases.
- The example is development only: it has been read and discussed.

Tests: `./tests/agent-replay.py`.
