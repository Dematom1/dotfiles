# Private replay studies

The [failure eval](../agent/README.md) replays invented cases of known failures. This one builds
cases from real agent work on this computer, to measure what one instruction, skill, tool or MCP
server changes. This folder holds only the program, its formats and one worked example built from
this repository's public history. Real cases live in an encrypted store outside git and are never
committed.

The compiler freezes cases, `trials.py` runs them, offline only (see [Trials](#trials)),
`verdicts.py` asks a person about what the checks left open, and `analysis.py` reports on the
recorded attempts. All read the records in `contracts.py`.

```sh
just replay census --tasks tasks.jsonl                 # what could be replayed; writes nothing
just replay requests --tasks tasks.jsonl               # the requests still to label; writes nothing
just replay sample --tasks tasks.jsonl --dry-run       # the draw, as counts
just replay sample --tasks tasks.jsonl                 # keep the roster in the store
just replay show <definition> --binding b.json --register r.json       # read before approving
just replay approve <definition> ... --case-digest <d> --grader-digest <g> --reviewer <name>
just replay export <definition> --binding b.json --register r.json
just replay grade <definition> <tree before> <tree after>
just replay purge [--case <id> | --all]

just replay plan                                      # runs, tokens and families of the study
just replay lock pilot --split development --manifests m.json
just replay power pilot                               # families the pilot says the test needs
just replay lock study --split test --manifests m.json --pilot pilot
just replay verdicts <study>                           # attempts that await your verdict
just replay judge <study> <ticket>                     # read one; add --verdict pass|fail --reviewer <name>
just replay report study
```

Nothing here calls a model. Each of these commands runs inside the macOS sandbox with the network denied
and nothing writable but the store, and refuses to start if the network answers.

## Inputs

All of them stay outside the repository.

| File | What it holds |
| --- | --- |
| `--tasks` | the whole export, not only the window: one JSON object a line: `task_id`, `key`, `project_key`, `parent_id`, `kind`, `status`, `closed_reason`, `branch`, `model`, `provider`, `created_at` (ms). Any other column, such as a title, is refused |
| `--sessions` | the folder of `<task_id>/sessions/*.jsonl` logs, Infinitary's by default |
| `--register` | `{task_id: [session ids]}` from the task record; every session named for the case's task is screened |
| `--links` | one `{"from_task_id", "to_task_id", "type"}` a line |
| `--labels` | `{task_id: "relevant" or "unrelated"}` for a family's episode, set from the request before any outcome is read (see [Labelling](#labelling)) |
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

## Labelling

`requests` prints one `{"task_id", "request"}` a line for every eligible family that `--labels` does
not name yet, and nothing of how the work ended. Label from that alone, before opening the task
record, from the top: the lines come in the order the draw takes unrelated families, so you can stop
as soon as enough are unrelated. The unseen set needs 72 (`diagnostic` in `study.toml`), beside the
10 the pilot takes; the draw reports a shortfall below that. The roster is sealed once a case is
stored, so a label cannot change after an outcome.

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

A definition changes one of four things. Everything it names is frozen into the case, so the
privacy screens, the digest and the review cover it:

| `[treatment]` | Arm B has, arm A lacks |
| --- | --- |
| `kind = "instruction"`, `file`, `starts` | one bullet or paragraph of an instruction file |
| `kind = "skill"`, `name`, `folder` (with `SKILL.md`) | one skill; `environment.tools` must offer `Skill` |
| `kind = "tool"`, `name` | one of the case's built-in tools |
| `kind = "tool"`, `program`, `file` | one command on the agent's `PATH` |
| `kind = "mcp"`, `name`, `folder`, `command` (`{folder}` is where its files are) | one local server |

## Trials

```sh
just replay-trial gates                                      # why a live run is refused
just replay-trial plan --study-id offline-x                  # verify both arms, lock the study
just replay-trial run --study-id offline-x --script s.json   # the paired attempts
just replay-trial run --live                                 # refused; prints the failed gates
```

Trials run offline only. The installed `claude` runs for real, but its model is a stand-in on
this computer that answers from `--script` (a list of replies, or `{"A": [...], "B": [...]}`;
`{"text": "..."}` ends the turn and `{"tool": "Bash", "input": {...}}` calls a tool). Nothing is
signed in, sent or billed, so the results say nothing about a model: they show that a study is
set up correctly. Study ids start with `offline-`, and only development cases run: `plan` takes
every frozen one, and needs the roster from `sample`.

- **One change.** `plan` starts each arm once and keeps the first request the command line sends:
  prompts, instructions, tool catalog and listings. With the fixture's files, programs,
  environment, sandbox rules and the command line's own digest, that is the arm's manifest. B
  must hold the treated thing once, A not at all, and nothing else may differ. An attempt whose
  first request differs from the locked one is refused before it is answered. Date, folder and
  the fixture's commit id are the only things taken out before comparing. The second arm of a
  pair is also held to the date the first was told: past midnight it is not answered, and the
  pair is run again.
- **Lock.** `plan` then writes the record `replay lock` writes (see [Locking](#locking)) with both
  manifest digests, so the study cannot be locked again differently.
- **Order.** `pilot_attempts` pairs per case. A case's pairs alternate which arm goes first, half
  the cases start with each, and pairs are interleaved. Attempts and seed come from the roster's
  copy of `study.toml`.
- **Reset.** Every attempt gets a new folder built from the frozen case, with its own home and a
  local git remote, deleted afterwards.
- **Guest.** The command line and everything it starts run in a macOS sandbox that allows
  nothing unlisted: it writes only in that folder, reads files only in that folder and in system
  software (no terminals), and reaches only the stand-in. Before each attempt a probe inside it
  tries some of the ways out, and anything it reaches blocks the start; what no rule closes is
  under [Limits](#limits). The folder is in the account's own temporary folder. Outward programs
  such as `gh` answer from the case's `environment.services` (entries as in the failure eval); a
  call none of them answers fails the attempt, as does `curl`, `nc`, `wget`, `rsync` to an rsync
  server, and the like, or git over http, https, git or ftp, used for an address other than this
  computer's.
- **Hidden checks** run after the agent's programs are stopped, in a second sandbox with no
  network. Checks that crash or hang on what the agent left make the attempt `unscorable`, or
  `fail` if it also broke a limit or a rule; it is not run again. For an `unscorable` attempt the
  runner keeps what a person needs to judge it (see [A person's verdict](#a-persons-verdict)).
- **Limits and losses** are in `runtime.toml`. Reaching a reply, tool or time limit is a failure.
  A lost attempt (the command line died, the checks' sandbox never started, the provider failed
  with a server, sign-in or rate error, the date changed within a pair, or the runner was ended)
  is recorded as `infrastructure` and its pair is run again once, as attempt `planned + number`; the originals
  stay. Why an attempt ended early is its `stopped`; `violations` holds only what the agent did. Another model, a changed command line, runner, case or setting, or a program that
  survives its attempt stops the study for good. An attempt the study started is never dropped
  from its ledger.
- **Accounting.** Each attempt records its time, model replies, tool calls, tokens, `retries`
  (requests the command line sent again) and `wrong_calls` (tool calls that returned an error).
  Clarification requests are not recorded: nothing short of a judge tells a question from an
  answer. Queue time is not either: attempts start one at a time and nothing waits in a queue.
- **Interruption.** A helper stops every program of an unfinished attempt and deletes its folder,
  however the runner ended.

A live run is refused because nothing can say before the first request that usage credits and
overage are off, no allowance has been agreed, a sandbox is not the disposable guest the plan
asks for, and there is no code that would start one.

## A person's verdict

An attempt is `unscorable` when the checks found nothing that fails it but could not settle it: a
point they hand to a person, or checks that crashed on the work. `verdicts` lists those attempts
as tickets and `judge` shows one: the request, what was already decided, the open points and what
the work changed. A ticket says neither which version ran nor what became of the task in real life.
The changes are read against the starting files without the treated block, so the same work reads
the same from either version.

A verdict is bound to that one attempt, its case and its checks, and is given once. It can settle
only an open attempt: a failed check, a violation or a reached limit stays a failure. `power` and
`report` read the verdicts and say how many a person gave. What `judge` shows is encrypted in the
store and expires with its case; purging the case or the study removes it and the verdicts.

## Sizing a study

`study.toml` holds the population (`mix` or `target`), the effect to detect, the roster sizes, the
limits a result is held to and the figures `plan` scales. Families needed is
`ceil(7.85 × variance / gain²)`, for 80% power at a two-sided 5%. Before the pilot the variance
comes from the [failure suite's](../agent/README.md) saved scores: 52 cases, five attempts each.
The variance of their differences (0.14763) less the luck within cases leaves 0.13302 between
cases; at two attempts per arm that is 0.170, so 134 independent families for 10 points, 60 for 15
and 533 for 5. Those were invented cases and several changes at once, so this only sizes the study.

The token ceiling follows that size: every planned attempt of the agreed roster (`development`,
`main`, `diagnostic`) running to the reply limit in `runtime.toml`, at the past sessions' tokens per
reply, which is about 34 million new tokens for the pilot and 241 million for the test. `lock`
refuses a plan that cannot finish inside it, at the larger of the past sessions' tokens per attempt
and what the pilot used, and the runner stops a study that reaches it. It is a stop, not an
allowance.

`power` also counts the pilot attempts stopped at the reply, tool and time limits. Settle the limits
in `runtime.toml` from that before the test set is locked; both versions always run under the same.

The pilot's variance can raise the families needed, never lower them. What counts is Kish's
effective number, `(Σw)² / Σw²`: unequal weights are worth fewer families than there are, and
repeated attempts add none. The figure assumes families are independent and does not simulate the
draw.

## Locking

`lock` fixes a study before its first attempt: the roster (so the unseen set and stopping rules),
the one change, and for each case the digests of the case, its checks and the two launch manifests
the runner computed (`--manifests`: `{case_id: {"A": digest, "B": digest}}`). A test study is
refused without a complete pilot of the same roster and change, with too few frozen families, or
on an unseen set another study has already opened. The lock expires with the store's entries.

The runner records planned attempts as 1 to `attempts`, attempt `n` of both arms being a pair. If
the infrastructure lost an arm of pair `n`, the pair may be run again once, as attempt
`attempts + n` of both arms.

## Reading a report

- `decision`: `benefit` or `harm` when the 95% interval is wholly above or below zero,
  `inconclusive` otherwise (which is not "no effect"), and `no claim` with every reason when the
  pilot is missing, an attempt was never recorded, the families are too few or missing verdicts
  could change the answer.
- `success`: B's pass fraction less A's per family, averaged with the draw's weights. Whole families
  are resampled within strata (`n-1` of `n`, rescaled). `worst_case` and `best_case` count every
  missing verdict against and for the change.
- `verdicts_from_a_person`: how many verdicts a person gave, by version and for the pilot.
  `pilot_limits_hit`: the pilot attempts each limit stopped.
- `harm`: violations by arm, and unrelated work with each family counted once. "No material harm"
  needs the lower bound above -5 points and at least 72 such families: with fewer, even none
  getting worse cannot rule out losing 5%.
- `allowance`: every recorded attempt, lost and replaced ones too. More than 10% higher tokens or
  seconds per success is flagged. Retries and wrong calls are summed when every attempt carries
  them; whatever is missing, and clarification requests and queue time, is named as not
  recorded.
- `rollout.blockers`: why not to adopt the change. Nothing is ever enabled by a report.

A report is refused outright when an attempt ran under another manifest (drift: separate the
versions, never splice them), case or checks than locked, or breaks the rerun rule.

No model judge exists here and none is on: a verdict comes from deterministic checks, and what
they cannot settle is `unscorable` until a person judges it. A judge may be added only for a rubric with at least 50
untouched human labels (20 accepts and 20 rejects), at least 90% agreement, at most 5% false
approvals among rejects and at most 5% order reversals.

## The store

`~/Library/Application Support/AgentReplay`, yours alone, outside git and synced folders, and
excluded from backups. Input, provenance, hidden checks, review, roster and trial ledger are
separate entries, as are a study's lock, what a person is shown of an open attempt and each
verdict, each encrypted and authenticated with a key made from your passphrase (typed,
or `--key-file`). Nothing keeps the passphrase. An entry lasts 30 days at most and rebuilding it
does not extend that. An expired entry cannot be read and is deleted the next time a command opens
the store, or by the daily `purge` job that `home.nix` installs on macOS, which needs no key.

## Limits

- The guest shares the host's kernel. It is enough for a scripted stand-in, not for a model's
  own choices. It can read the arguments and environment variables of your other programs, where
  keys often sit. Nothing can leave an offline guest; a live one would need a disposable machine.
- A network attempt is blocked but not counted as a violation when a script of the agent's own
  makes it, when a program the runner does not stand in for makes it (such as `openssl`), when
  a system program is named by its full path, or when git's guest configuration is overridden.
  Neither is a call to `security`, which the command line makes itself.
- The case's clock is not applied: the command line and the shell take the date from the
  computer, and the command line's date setting had no effect when tried.
- The scanner knows shapes and the terms it is told. It does not understand meaning, which is why
  a person reviews every case.
- The draw does not link families by shared input files; export only blocks a shared answer.
- Screening reads commands as text. A program reached through a script or an alias is not seen.
- Relevance is a label a person sets. Unlabelled families cannot be diagnostic cases.
- A verdict is blind to the version only as far as the work is: work that quotes or names the change,
  or an open point that quotes it, gives the version away.
- A person is shown the files an attempt changed, not its final answer, and no file over 200 kB.
- The example is development only: it has been read and discussed.

Tests: `./tests/agent-replay.py`, `./tests/agent-replay-report.py` and `./tests/agent-trials.py`
(needs `claude` on the `PATH`).
