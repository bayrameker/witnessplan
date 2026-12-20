# WitnessPlan

**When can an agent safely retry?** · Python 3.10+ · No runtime dependencies

The order request times out. The account now shows **18 orders**.

Perhaps it had 17 and the last request succeeded. Perhaps it had 18 and nothing happened. A second lookup still says 18. The most useful read was the one the agent could have made **before** sending the request.

WitnessPlan checks a proposed action against a finite model of your system. It can find the cheapest reads before dispatch or, given those observations, compute how many bits must survive a restart. It builds a recovery plan for each possible record and explains when the budget is too small. An independent checker can replay the plan and the argument that a cheaper one fails. Your application controls every write.

[Quick start](#try-a-four-row-contract) · [Evidence from published traces](docs/retry-replay.md) · [Design a recovery plan](docs/preflight.md) · [Run the incident lab](docs/incidents.md) · [Verification](VERIFICATION.md) · [Architecture](docs/architecture.md)

## What a lookup can tell you

In a reanalysis of **637 first retries** from [SafeRetry-Bench](https://arxiv.org/abs/2612.22975), 135 duplicated a write. In 88 of those cases a lookup had already run. How often did the available evidence actually settle the question?

![Of 637 first retries, 394 were decidable from the logs, 29 needed one lookup and 214 lacked a baseline. Of those 214, 98 needed a retry and 116 would duplicate.](docs/assets/evidence.svg)

The difficult cases cut both ways. Withholding all 214 uncertain retries would also withhold 98 necessary ones. We replayed each prefix in the mock service under both possible outcomes. A further lookup alone resolved none of those 428 replays. With a baseline before the write and a lookup afterward, all 428 became distinguishable.

The analysis treats each initial aggregate as unknown and stable except for this write. A rule written specifically for these tasks reached the same decisions as our replay. [Inspect the controls, assumptions and reproduction commands](docs/retry-replay.md). Counts are our analysis of Boao Dong’s [published run data](https://github.com/markd88/saferetry-bench/tree/0a0a61da5186bad2d0c6d6ca904bf6160d167ee7), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## What if a different worker has to finish the job?

An order could land on any of six shards. The first worker knows the destination. Its replacement has three lookups, one of which might fail. **How much of the route must the first worker save?**

Two bits suffice. Save a tag identifying a pair of shards. If the first lookup fails, try its alternate reader. If both shards report absence, the closed attempt did not commit. The same three attempts cannot rule out a commit on a third shard.

![Minimum route information for six destinations with one possible failure. A budget of two needs three bits, three needs two bits, four needs one bit and seven needs none.](docs/assets/retention.svg)

Every pair of routes can share a tag. **No triple can.** Testing pairs alone would miss the storage requirement entirely. The [planner and checker](docs/retention.md) agree on the minimum and supply a recovery tree for each tag.

We terminated 12 writers after their attempts closed and started fresh workers against SQLite. All 156 scheduled decisions were correct. When we substituted another valid tag, **all six committed orders received a false retry permission**. The host checked the original record and recomputed permission inside the write transaction. No duplicate was inserted. [Read the traces](docs/results/restart.json) or [run the experiment](examples/restart_lab.py).

**Does each shard need two readers?** In a second contract, six shard lookups and one shared receipt give the same guarantees as twelve shard lookups. The receipt must cover every shard and cost one unit. Raise that cost to two and the three-unit budget now needs six tags. [Compare the designs](docs/retention.md#can-one-shared-receipt-replace-six-alternates).

## Try a four-row contract

Run from this checkout. The first command plans. The second checks the tree and its lower bound without rerunning the search.

```sh
python3 -m witnessplan preflight examples/counter.wp retry --before prior --budget 1 > plan.json
python3 -m witnessplan check-preflight examples/counter.wp retry plan.json --before prior --budget 1
```

[The contract](examples/counter.wp) describes an isolated counter. A closed attempt increments it exactly once or leaves it alone. Retain one bit of parity before the write. A changed parity afterward rules out retry. The [certificate](docs/results/preflight.json) also shows why skipping the initial read fails. Another writer, a reset or a pending first attempt breaks this example.

| Your decision | Start here |
| --- | --- |
| How many bits must survive a restart? | [Size a recovery record](docs/retention.md) |
| What must the first worker read? | [Plan before the write](docs/preflight.md) |
| Could a stale read fool our existing policy? | [Replay the policy](docs/incidents.md#check-a-saved-rule) |
| Which source should we upgrade? | [Price a repair](docs/incidents.md#price-the-repair) |
| May this particular proposal proceed? | [Check a snapshot](docs/decisions.md) |
| What if a read fails without warning? | [Compare decision costs](docs/resilience.md) |

For a complete example, run a temporary HTTP service against SQLite. The journal and the stale receipt both return successful responses. Only one sees the commit.

```sh
python3 -m examples.quickstart
```

## An outage can hide a stale answer

During a migration there are four places to look for an order. In this recorded run, a legacy order is missing from the new store, the index is offline and the receipt reader is a transaction behind. Two policies retry. The third spends four units to find the original commit.

![Three recorded policies for a lost acknowledgment. The first two rely on a stale receipt and duplicate an order. The third reads the current journal after the index fails and leaves one order.](docs/assets/order.svg)

We ran a [loopback HTTP service](examples/order_lab.py) against SQLite. A second connection held a real pre-commit snapshot for delayed reads. Each strategy faced the same 183 scheduled incidents. The three read policies had a seven-unit cap.

| Policy and available routes | Exactly one order | Duplicates | Missing |
| --- | ---: | ---: | ---: |
| Plan for an explicit outage | 126 | 57 | 0 |
| Plan for lag or an outage in isolation, two current routes | 159 | 24 | 0 |
| Plan for lag during an outage, three current routes | 183 | 0 | 0 |
| Retry with a server-enforced idempotency key | 183 | 0 | 0 |

**How much of that difference comes from the policy?** We replayed all three trees on the same three current routes. Each earlier rule still permitted two wrong retries. The last permitted none. With all four routes current, every rule passed. [Compare all 48 combinations](docs/results/policy-matrix.json) or [inspect the HTTP traces](docs/results/overlap.json). These are controlled schedules, some with identical replies. The counts measure coverage of this contract.

## Try it on a saved policy

From a source checkout, generate a policy that tolerates one explicit outage. Then check it against the harder incident model. Both commands run offline.

```sh
python3 -m witnessplan resilience examples/order.wp retry --failures 1 --budget 7 > saved.json
python3 -m witnessplan check-incidents examples/order.wp retry examples/order-incidents.json \
  saved.json --overlap --budget 7 --installed legacy_index --installed journal --installed new_store
```

The check exits **1**. It finds one distinct failure among 72 labeled views. The new store returns zero, the index is unavailable and the stale receipt returns zero. The agent would retry a committed order. Two schedules produced that same failure.

Now price a replacement decision tree assuming only the index and new store are current.

```sh
python3 -m witnessplan diagnose examples/order.wp retry examples/order-incidents.json \
  --overlap --budget 7 --installed legacy_index --installed new_store
```

The current design fails. WitnessPlan recommends a current journal at an additional setup cost of nine. Keeping the original tree would require upgrading the receipt as well, bringing the additional cost to twelve. The prices are illustrative. [Run the repaired policy, inspect the AnTT certificate and reproduce the results](docs/incidents.md).

**Use a durable idempotency key when the service enforces one.** Read-based reconciliation is useful for a closed attempt when that guarantee is unavailable. If the first request can still commit, the same empty view may describe an in-flight order. Include that state in the contract and withhold the retry until the ambiguity is resolved. The application owns the writes.

## Four attempts. One possible failure. Where do you start?

In this [seven-row contract](examples/five.wp), an agent proposes `release`. It can always wait. You need to know whether it may release.

With all sources online, start at `r2` or `r3` and finish in two reads. If one read may fail without notice, **either choice can cost five attempts**, even with the best possible recovery. Start at `r4` and follow the returned tree to guarantee a verdict within four attempts.

![A first read of r2 or r3 needs two attempts with all sources online and five with one hidden failure. Only r4 fits the four-attempt budget under failure.](docs/assets/first-reads.svg)

Run the example from this checkout. The command plans without calling an agent or contacting a service.

```sh
python3 -m witnessplan resilience examples/five.wp release --failures 1 --budget 4
```

The [report](docs/results/five.json) separates the three costs. If the failed source is known up front, the worst case costs **3**. Discovering it during execution costs **4** with the right policy. Repeatedly choosing a plan that assumes all remaining reads will work costs **5**. Each failed attempt counts.

The example covers all 42 combinations of seven rows and six availability patterns. [Twelve AnTT results](docs/resilience.md#what-the-kernels-check) include a policy within budget and a proof that no three-read tree works. We replayed them with the AnTT kernels from Rattle and Open Rattle. These bounds apply to the stated contract.

## A valid decision can go stale

In a temporary Git repository, we recorded approval for one revision and simulated a deployment proposal. We changed the target or revoked approval between verification and the write. The only effect was a local marker.

![Five Git experiments. An old approval is denied, an unavailable lookup is unresolved, two valid decisions are stopped after the refs change, and unchanged refs allow a marker.](docs/assets/git.svg)

WitnessPlan checked the snapshot. **Git stopped the two writes that became invalid later.** The application verified both refs and created the marker in one transaction. Run all [seven schedules](docs/results/git.json) locally with Git and Python. No remote or deployment service is involved.

```sh
python3 -m examples.git_lab
```

## Check the action the agent actually proposed

The [deployment contract](examples/deploy.wp) always permits `hold`. A planner can pick it immediately. To evaluate `deploy`, the checker has to answer a different question. Does **every** remaining case permit deployment?

```sh
python3 -m witnessplan assess examples/deploy.wp deploy \
  --snapshot release-7.rev-b --budget 5 \
  --given '{"tests_passed":1,"approval_seen":1}'
```

The command exits **1**. Two cases remain. In `stale` the approval belongs to another revision. In `approved` it matches B. The [decision record](docs/results/unresolved.json) asks for `approval_matches` and proves that resolving this question costs at least three more read units under the declared prices.

| Next observation | Verdict | What the caller learns |
| --- | --- | --- |
| Approval matches B | `allow` | All remaining cases permit deployment |
| Approval belongs to A | `deny` | Every remaining case rules it out |
| Lookup unavailable | `unresolved` | The two cases look identical without the lookup |
| Approval matches, but no approval exists | `outside_model` | The evidence contradicts the contract |

Only `allow` exits zero. Replay the [positive example](docs/results/allow.json) with independently supplied evidence.

```sh
python3 -m witnessplan check-decision examples/deploy.wp deploy docs/results/allow.json \
  --snapshot release-7.rev-b --budget 5 \
  --given '{"tests_passed":1,"approval_seen":1,"approval_matches":1}'
```

Two facts carry the decision. Remove the passing tests and `failed_approved` becomes possible. Remove the revision match and `stale` becomes possible. The record names both counterexamples. [Inspect the generated AnTT proof](examples/deploy.antt) or [run the checker from Python](docs/decisions.md#python-integration).

## Review a policy before shipping it

A tool call timed out after the job committed. The primary receipt was late. The existing policy submitted a duplicate. Adding this possibility to the contract exposed a dependency on the audit ledger.

![The current policy retries and leaves two SQLite rows. The candidate pays five more read units to check the audit ledger and leaves one row.](docs/assets/workflow.svg)

```sh
python3 -m examples.reproduce
```

```text
original  receipt_exists    retry         2 SQLite rows
revised   audit_receipt     use_receipt   1 SQLite row
Current policy passed 4/5 cases. Candidate passed 5/5.
Verified both audits, eight diagrams and the HTTP 503 trace.
```

The counts come from controlled HTTP and SQLite runs. Costs are illustrative weights. [Generate a review](docs/review.md) to compare both paths or [run the same review in CI](docs/review.md#make-the-check-useful-in-ci).

## Where the guarantees end

WitnessPlan reasons about a finite table of states and the possible replies under declared incidents. A missing case can make an unsafe action look valid. The checker relies on the host for accurate observations. Snapshot labels cannot prevent concurrent changes. Keep identity checks, authorization, idempotency and write-time conditions in the system that owns the effect.

| Explore | Evidence |
| --- | --- |
| [Action verification](docs/decisions.md) | [Counterexamples and exact classification](VERIFICATION.md#proposed-actions) |
| [Outages and read budgets](docs/guide.md#audit-the-interface) | [Build the offline dispatch lab](examples/render_lab.py) |
| [LangGraph and OpenAI Agents](docs/experiments.md#exercise-sdk-tool-calls) | [12 SDK trials](docs/results/sdk.json) without a live model |
| [Missing task output](docs/guide.md#a-completed-task-with-missing-output) | [Three A2A schedules](docs/experiments.md#check-a-different-domain) |

[CLI reference](docs/guide.md#language-and-commands) · [Verification](VERIFICATION.md) · [Related work](docs/experiments.md#related-work) · [Contributing](CONTRIBUTING.md) · [AGPL-3.0-only](LICENSE) · Bayram Eker
