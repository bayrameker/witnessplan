# Can the next worker read yesterday’s checkpoints?

A bookseller splits its receipt index into two shards. A worker saves the order ID and the shard number, sends the order and loses the reply. By the time the job resumes, Hamburg has moved from shard 0 to shard 1.

The number still parses. Looking up the order in today’s shard 0 returns nothing in two different histories. In one, the order never went through. In the other, the book is on its way from Hamburg.

| Saved tag | What the old worker meant | What the new worker checks | Receipt it could miss |
| --- | --- | --- | --- |
| `0` | Berlin or Hamburg | Berlin or Bremen | Hamburg |
| `1` | Bremen | Berlin or Bremen | None |

## Reproduce the mistake

Run these commands separately from a checkout with Python 3.10 or later. Each tests a one-read budget. The first deliberately exits 1.

```sh
python3 -m witnessplan upgrade examples/upgrade/saved.json examples/upgrade/reused.json
```

```text
FAIL  Read budget per saved tag = 1
Tag '0' cannot distinguish a missing receipt from one in 'hamburg' after ['shard_0'] returns no hits.
Tag '0' needs at least 1 lookup. One option is ['archive'].
Tag '1' needs at least 1 lookup. One option is ['shard_0'].
```

The example service also exposes an archive covering Berlin and Hamburg. [Change one lookup](../examples/upgrade/repaired.json) for tag `0` and rerun the check. It exits 0.

```sh
python3 -m witnessplan upgrade examples/upgrade/saved.json examples/upgrade/repaired.json --json
```

If that archive is unavailable, the worker needs both shards for tag `0` in the worst case. With only one read, leave the order unresolved on a miss. Another option is to keep the original reader available until the old jobs finish.

## Put the check in CI

1. **Freeze the old meaning.** Export a [saved map](../examples/upgrade/saved.json) from the release that wrote the checkpoints. Each key is a persisted tag. List every stable location where its receipt could be found. Keep this file independent of the new code. Run the check for every still-readable format. If the format is unknown, take the union of possible locations for each indistinguishable tag.
2. **Describe the candidate.** Export the [new worker’s plan](../examples/upgrade/reused.json) from its routing code. `readers` maps each lookup to the locations it can search for one intent. Restrict locations to the saved universe. `plan` gives the actual lookup order for every saved tag when each read misses. Stop at the first hit. `budget` is the maximum number of calls per recovery. Each call costs one unit.
3. **Run the command below in your test job.** Use synthetic names. Reports include tag, reader and location names. Keep the report on failure and let the exit code fail the job.

```sh
python3 -m witnessplan upgrade saved.json candidate.json --json > upgrade-report.json
```

| Exit | Meaning |
| ---: | --- |
| 0 | All supplied plans stay within budget and cover every possible location. |
| 1 | At least one plan exceeds the budget or leaves a possible receipt unchecked. |
| 2 | Missing file, invalid input or malformed invocation. |
| 3 | Search limit reached. No conclusion. |

`passed` evaluates the supplied plans. `feasible` asks whether **some** complete plan fits the budget for every tag. The first example returns `false` and `true` respectively. A worker that queries the wrong shard can fail even when a good alternative exists.

From Python, call `witnessplan.check_upgrade(saved, candidate)` with the two decoded objects. For each tag the report includes the in-budget prefix, every unresolved location, the minimum worst-case read count and one shortest plan. A minimum of `null` means that even all readers together cannot cover the tag. A plan with redundant reads past the budget fails even when its prefix covers the tag.

## What makes the minimum exact?

Follow the branch where every lookup misses. If any possible location remains unchecked, a receipt there produces precisely the same replies as no receipt. Every complete policy must therefore cover the tag on this branch. Conversely, searching any cover and stopping at the first hit suffices. The [solver](../witnessplan/upgrade.py) takes one remaining location, tries each reader that contains it and solves the smaller problem. Every cover contains one of those readers. [Tests](../tests/test_upgrade.py) compare the result with enumeration of reader subsets.

## Scope of a pass

The original attempt has ended. The intent ID survives. Receipts for that intent are complete, stable and visible to every declared reader that covers their location. Each read is a truthful yes or no on the same snapshot. Treat outages and stale responses as unknown. Use the [incident model](incidents.md) for unreliable observations and [race replay](recovery.md) for competing writers.

The check cannot discover an omitted old location, verify a live service, or tell whether the deployed code follows a hand-written map. Test the exported mappings against real readers before relying on them. A pass establishes lookup coverage under these assumptions. It grants no permission to submit a write.

Use nonempty printable names without leading or trailing whitespace. JSON keys must be unique. Group members must be distinct. Empty plans and an empty reader map are allowed. The saved map and individual location groups must be nonempty. The budget can be zero. The checker accepts up to 64 readers and 16 locations per tag, and stops after 65,536 distinct search states per call.
