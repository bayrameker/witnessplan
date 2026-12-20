# WitnessPlan

**Catch unsafe agent retries before they reach production.**

WitnessPlan reviews a tool's decision rules when its guarantees change. It replays the current policy against every case you describe, shows the path to each failure and computes a checked alternative. If the tool cannot expose enough evidence, it shows you the cases no policy can tell apart.

[Download the interactive review](https://github.com/bayrameker/witnessplan/releases/download/v0.5.0/review.html) · [Try the offline lab](https://github.com/bayrameker/witnessplan/releases/download/v0.5.0/dispatch-lab.html) · [Review your own tool](docs/review.md) · [CLI](docs/guide.md) · [Source map](docs/architecture.md)

## A single retry created a second job

A job committed just before the caller received HTTP 504. The attempt had closed. Both the search index and the primary receipt were late. The agent looked up the job, found nothing and submitted it again.

![The current policy reads a stale receipt, retries and creates two SQLite rows. The candidate checks the audit ledger, uses the existing receipt and leaves one row.](docs/assets/workflow.svg)

In this controlled HTTP experiment the service stayed the same. We changed **one assumption** in the decision contract. WitnessPlan found a policy that checked the audit ledger first after closure. It avoided the duplicate at a cost of five extra read units.

## See the failure, then verify the fix

Run from the checkout with Python 3.10 or later. No API key, model or external package is required.

```sh
python3 -m examples.reproduce
```

```text
original  receipt_exists    retry         2 SQLite rows
revised   audit_receipt     use_receipt   1 SQLite row
Current policy passed 4/5 cases. Candidate passed 5/5.
Verified both audits, three diagrams and the HTTP 503 trace.
```

The row counts come from two fresh SQLite ledgers. The pass counts cover the five cases listed in the [revised contract](examples/dispatch_stale.wp). The costs are illustrative read weights.

### 1. Describe what changed

The [original contract](examples/dispatch.wp) assumed that after closure a missing receipt meant the job had never been accepted. Add the possibility that the receipt is late. Each bit answers a read in declaration order.

```diff
 read lookup_hit 1
 read attempt_closed 2
 read receipt_exists 4
 read audit_receipt 9

 case acknowledged    1111 -> use_receipt
 case delayed_index   0111 -> use_receipt
 case never_accepted  0100 -> retry
 case still_in_flight 0000 -> wait
+case stale_receipt   0101 -> use_receipt
```

![Three identical answers lead to opposite decisions. Only the audit bit separates a request that never arrived from one that already committed.](docs/assets/collision.svg)

The first three answers match. Changing a prompt or waiting longer cannot distinguish the two rows in this fixed snapshot. The audit bit can.

### 2. Review the current policy

```sh
python3 -m witnessplan review examples/dispatch.wp examples/dispatch_stale.wp \
  --format html > review.html
```

The command deliberately exits **1** because the current policy fails. Open `review.html` locally and select `stale_receipt`. Compare the reads, their costs and the resulting actions. The report runs offline and makes no tool calls.

[![Interactive policy review showing the failing case, current path, candidate path and JSON exports.](docs/assets/review.png)](https://github.com/bayrameker/witnessplan/releases/download/v0.5.0/review.html)

### 3. Decide whether to adopt the candidate

The cheapest policy that covers all five cases costs **11 units in the worst case**. Set `--budget 10` and WitnessPlan explains why no policy fits. With sufficient budget, choose **Save candidate**, then [verify the downloaded policy](docs/review.md#verify-the-candidate) against the revised contract. Adoption stays with your application.

Use the default Markdown output in a pull request check. Pass `--policy` to test the exact certificate your application uses. Without it, WitnessPlan compiles the baseline from the old contract.

## Find the dependency a fallback was hiding

Assume a closed attempt and an index miss. Each edge down removes one source of evidence. A green node means a policy exists for every remaining case.

![When the primary receipt can lag, losing the audit ledger blocks the decision even when the primary stays online.](docs/assets/availability.svg)

**Only one node changes.** The primary endpoint can be up and answering every request while the decision is impossible. In the [offline lab](https://github.com/bayrameker/witnessplan/releases/download/v0.5.0/dispatch-lab.html), toggle the sources in the third panel. The [availability audit](docs/guide.md#audit-the-interface) finds every minimal outage that blocks a decision.

## Why this matters for long-running agents

A worker may resume on another machine after a request has left the process. Its checkpoint records what the worker saw. The remote service owns the facts about what committed. [This OpenAI Agents SDK discussion](https://github.com/openai/openai-agents-python/issues/6735#issuecomment-7874075051) identifies two requirements for a retry here. The original attempt must be unable to commit later, and the lookup must cover everything it could have committed.

Use stable operation keys and server-side deduplication wherever possible. WitnessPlan checks finite, stable snapshots with deterministic binary reads. A missing case can make an unsafe policy pass. The checker cannot authenticate observations, prevent races or guarantee exactly-once execution.

## Inspect the evidence

| Question | Reproducible result |
| --- | --- |
| What did the service commit? | [240 local HTTP trials and two stale-receipt controls](docs/experiments.md#reproduce-the-ledger) |
| What happens at a framework boundary? | [12 LangGraph and OpenAI Agents SDK tool trials](docs/experiments.md#exercise-sdk-tool-calls) without a live model |
| What happens when a read fails? | [Replay the HTTP 503 trace](docs/sessions.md#replay-a-recorded-decision) under a fixed budget |
| How are the diagrams checked? | [AnTT checks for all eight availability nodes](VERIFICATION.md#availability-audits) and [generated SVGs](examples/figures.py) |
| Does this apply beyond retries? | [A completed task with missing output](docs/guide.md#a-completed-task-with-missing-output) and [three cases that agree only in pairs](docs/guide.md#an-example-that-defeats-pairwise-checks) |

[Portable CLI](https://github.com/bayrameker/witnessplan/releases/download/v0.5.0/witnessplan.pyz) · [Python API](docs/sessions.md) · [Verification](VERIFICATION.md) · [Related work](docs/experiments.md#related-work) · [Contributing](CONTRIBUTING.md) · [AGPL-3.0-only](LICENSE) · Bayram Eker
