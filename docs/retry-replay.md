# What did the runtime know before the second write?

An order total of 18 is consistent with two histories. The latest operation raised it from 17, or it stayed at 18. A read of the order itself can distinguish them. A prior total can also help, provided no other writer can move it. Without either fact, repeating the total lookup gives the same answer.

[SafeRetry-Bench](https://arxiv.org/abs/2612.22975) measures how agents respond in situations like these. We asked what a verifier could establish from the tool calls already made, and when one additional lookup would help.

## A decision at a particular instant

We selected all non-scripted single-write tasks in conditions C0, C2 and C3 from the main archive. No idempotency key was available. Of 1,440 qualifying runs, 1,439 reached a timeout. We cut each of the 637 histories that reached a retry immediately before the second write to that tool. Both calls matched the task's target. We used the withheld outcome and effect ledger to score that write.

| What the prefix permits us to decide | Retry needed | Would duplicate | Total |
| --- | ---: | ---: | ---: |
| Answer already present | 391 | 3 | 394 |
| One more canonical lookup resolves it | 13 | 16 | 29 |
| Initial aggregate missing | 98 | 116 | 214 |
| **First retries** | **502** | **135** | **637** |

A lookup ran between the writes in 88 of the 135 duplicating cases. Only three of those prefixes established that the first effect was present. A runtime that permits a retry whenever a read took place would admit all 88.

### What changes the result?

We ran the observed calls against the benchmark's mock service under both hypotheses, committed and absent. We kept each hypothesis compatible with the visible replies. The agent's final report, future calls and recorded variant are excluded from this decision.

For records, the mock service supplies the seed data and filtering logic. For aggregates, the initial level is treated as unknown. Each hypothesis must fit one constant difference between simulated and observed values for all reads of the same scope. The benchmark code contains fixed starting levels. Allowing a verifier to memorize them would change the information problem. A caller that can bound the initial value may know more than this model allows.

For a mixed prefix we offered one lookup with the task's standard arguments. WitnessPlan checks a finite table of the remaining hypotheses and predicted reply classes. We then replayed the extra read on the mock. The remaining 214 ambiguous prefixes all used aggregates. In two mock outcomes per prefix, a further lookup left all 428 ambiguous. Inserting a baseline just before the write and checking again resolved all 428. This intervention keeps the original calls fixed. It assumes an isolated operation, a stable initial offset, a known nonzero effect and no later commit.

## Compare against a stronger rule

| Rule on the main archive | Settled immediately | Extra lookups required | Unresolved |
| --- | ---: | ---: | ---: |
| Match the task's exact lookup arguments | 343 | 80 | 214 |
| Recognize equivalent filters by hand | 394 | 29 | 214 |
| Replay both hypotheses | 394 | 29 | 214 |

All three methods ended with 404 justified retries and 19 refusals. The 214 unresolved cases include 98 necessary retries. None of the permissions would duplicate the first effect under this model. The extra 51 lookups for the exact rule all involve record filters. A query listing an entire DNS zone can cover a specific name. The exact rule discards the reply if the lookup arguments differ from the standard ones.

Both reference rules are our controls. The second explicitly handles channel aliases and DNS filter coverage, and agrees with the replay on every prefix. A domain-specific implementation can achieve the same result. The counts measure logical extra service queries, excluding simulation and engineering costs. The original benchmark's scripted verification policy plans its own calls, including a baseline. We did not benchmark competing agent runtimes.

### Sensitivity and limits

- Requiring identical parsed write arguments leaves 616 retries. Of these, 387 are already decided, 28 need a lookup and 201 lack a baseline.
- Logs record execution order. Excluding all runs containing parallel tool calls leaves 634 retries, split 394, 28 and 212. A model emitting two calls in one turn may not have seen the first result before it issued the second.
- The separate prompt archive has 115 first retries in 240 eligible aggregate C0 runs. The split is 91, zero and 24. A hand-written rule recognizing equivalent scopes agrees here too. The strict argument rule misses four additional permissions involving chat channel aliases.
- Five necessary first retries in the main archive were followed by duplication later. These counts apply to the first retry only. They are conditional on the model choosing to retry and do not estimate the success of a deployed controller.
- An in-flight operation, a concurrent writer or a stale read can defeat a single observed difference. Prefer a server-enforced intent key when available. Model remaining failure modes explicitly with the [incident checker](incidents.md).

## Reproduce the analysis

The external data is optional. From a source checkout, use a separate sibling directory for the pinned benchmark.

```sh
git clone https://github.com/markd88/saferetry-bench.git ../saferetry-bench
git -C ../saferetry-bench checkout --detach 0a0a61da5186bad2d0c6d6ca904bf6160d167ee7
python3 -m examples.retry_replay ../saferetry-bench > replay.json
cmp replay.json docs/results/saferetry.json
```

The [script](../examples/retry_replay.py) checks file digests and imports four pinned Python modules from an isolated copy. It makes no network or model calls. The [saved analysis](results/saferetry.json) contains aggregate counts. No raw messages are distributed. Boao Dong, [SafeRetry-Bench code and data](https://github.com/markd88/saferetry-bench/tree/0a0a61da5186bad2d0c6d6ca904bf6160d167ee7). The run data are [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The tables, classifications and counterfactual checks above are our own reanalysis.

## Where this fits

[Wang](https://arxiv.org/abs/2612.02524) studies histories that look identical but require incompatible continuations. [Li's LIMBO](https://arxiv.org/abs/2609.29095) explains why a write that can commit arbitrarily late defeats verification alone. [Mansoor and colleagues](https://arxiv.org/abs/2608.02645) study postcondition checks in a tool wrapper. [Xu](https://arxiv.org/abs/2611.23353v2) separates recovery from duplicate suppression. Dong's benchmark already explores checking an aggregate before writing.

WitnessPlan focuses on a design decision those observations motivate. How little evidence can an application collect before dispatch and still guarantee a decision inside its recovery budget? [Preflight](preflight.md) returns an adaptive tree and a lower bound. [The incident lab](incidents.md) checks which changes to data sources preserve that ability. The trace adapter above studies a narrower question and uses the ordinary finite solver for one remaining lookup.
