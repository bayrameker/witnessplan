# How much evidence must survive a restart?

The first worker sees the route. The next one sees a tag and can ask the storage service a limited number of questions. Can it decide whether the first write happened?

Use [preflight](preflight.md) to minimize what the first worker reads when it can keep everything it observes. Use `retain` when you have the full early observation and want to minimize what crosses the boundary. Both require the correct answer on **every** modeled history, including when a late read explicitly fails.

## Plan and check

Run from the repository root with Python 3.10 or later.

```sh
python3 -m witnessplan retain examples/routes.wp retry \
  --before high --before middle --before low --budget 3 --failures 1 > plan.json
python3 -m witnessplan check-retention examples/routes.wp retry plan.json \
  --before high --before middle --before low --budget 3 --failures 1
```

The [six-route contract](../examples/routes.wp) has one absent and one committed history per route. Each shard has two separately charged readers. At most one reader can be unavailable. A failed read consumes one unit. Other answers must be accurate and stable. The attempt must be closed, so no delayed commit is possible.

![How a higher read budget reduces route storage](assets/retention.svg)

The report contains three groups. Each group has a mask over the sorted early values, a late policy and its worst cost. The tag is the zero-based group index. The first group covers routes 0 and 5. Even when one reader is down, three attempts suffice to check both. With three candidate shards, losing the first attempt leaves only two successful checks. An unchecked shard could hide the order.

The checker is silent on success. Exit codes are 0 for a feasible certificate, 1 for a certified impossibility, 2 for invalid input and 3 for a size limit. A size limit leaves the question open. The solver allows up to ten distinct early values, 100,000 accumulated negative proof records and the usual [model and preflight limits](preflight.md). Its search is exponential. Start with one operation and the smallest table that covers its outcomes.

## Run the checked tree

This example simulates an order that committed on route 5. Its first reader is down. The alternate reader finds the order.

```python
import json
from pathlib import Path
from witnessplan import RecoveryPlan, parse

model = parse(Path("examples/routes.wp").read_text())
report = json.loads(Path("plan.json").read_text())
plan = RecoveryPlan(model, "retry", report,
                    before=["high", "middle", "low"], budget=3, failures=1)
tag = plan.encode({"high": 1, "middle": 0, "low": 1})

def observe(key):
    replies = {"s5_0": None, "s5_1": 1}
    return "operation-42", replies.get(key, 0)

result = plan.recover(tag, observe, snapshot="operation-42", closed=True)
assert result["next"] == {"act": "deny"}
assert result["spent"] == 3
```

Persist the tag before dispatch. Bind it to the operation, the exact version of the checked plan and the action arguments. A later plan may assign the same integer to a different group. Keep that version available to the recovering worker. The bit count measures **only information about the early observation**. The host still needs trustworthy identity, closure and version metadata.

The callback returns a snapshot label and a bit or `None` for explicit unavailability. Keep the underlying view stable. A repeated string cannot guarantee freshness. The runner stops on an open attempt, an out-of-range tag, a mismatched label or a missing branch. It cannot recognize a different in-range tag, a convincing stale response or a missing history. A verdict describes the modeled permission. The host owns the effect.

## Test the boundary

```sh
python3 -m examples.restart_lab
python3 -m examples.retention_oracle
python3 -m examples.handoff_lab
```

The [restart lab](../examples/restart_lab.py) stores a tag in SQLite and terminates the writer after closure. Each of 12 fresh readers tries 13 outage schedules against the same state. These are 156 decisions across 12 restarts. Two logical readers perform the same SQL query. We inject reader unavailability, with no physical replica or network failure.

For the no-outage path, we also try a substituted tag, a stale policy version and a second consumption. The write API accepts no external verdict. Accepting a decision and tag separately would let a caller pair an unrelated allow with the correct stored tag. The host starts a SQLite write transaction, checks the intent, revision, tag and closure, then evaluates the installed policy on that transaction's own reads. A conditional update and the insert commit together. This local reevaluation is separate from the 156 read-only trials. The original record is trusted. Corrupting that record itself would invalidate the comparison. Each database ends with exactly one order. [Inspect every decision and write](results/restart.json).

The [independent oracle](../examples/retention_oracle.py) enumerates all tag partitions and explicit failure patterns for small tables. It agrees in [2,816 comparisons](results/retention-oracle.json). The [joint experiment](../examples/handoff_lab.py) also limits what the first worker may spend. Its leaf partitions match the optimum obtained by trying tag assignments first in [2,048 comparisons](results/handoff.json). The experiments share test tables. These counts describe coverage.

In the joint example a worker can read two cheap route bits or one expensive pool bit. The route costs two and needs four tags. The pool costs three and needs two tags. Optimizing acquisition and storage separately misses this tradeoff. The lab enumerates small examples. The CLI answers the two separate questions above.

[How the certificate proves minimality](../VERIFICATION.md#recovery-tags)

## Can one shared receipt replace six alternates?

Start with one lookup per shard. Add a receipt that can find this intent on **any** shard. At unit prices this seven-reader interface has the same minimum tag counts as twelve shard readers under one explicit outage. If the receipt works, one call decides. If it fails, it consumes one unit and the remaining local reads must succeed.

A shared reader needs accurate global coverage. Running an expensive fan-out query and counting it as a single cheap read can give a misleading answer. At a receipt price of two and a total budget of three, only one local unit remains in the worst case. Every shard needs its own tag. Removing any one reader without a replacement makes at least one route impossible under one additional outage.

In general let there be k shared readers, with up to k failures. Subtract the sum of their prices from the budget. The remaining capacity is the maximum total cost of shard readers that can share a tag. For instance, three local lookups priced at two each need three tags when the remaining capacity is three. Their total cost divided by capacity would suggest only two.

**Why is every price charged in the worst case?** Take an absent order and erase every shared read. A correct policy must try every local lookup in the group. If it has tried all shared reads by then, the bound is met. Otherwise let the last required local lookup also fail. An order on that shard is still possible. Fail every remaining shared lookup except the last. The policy must reach it and pay for every relevant reader. This changes the failure placement on one deterministic path and still uses just k erasures. Reading all these columns suffices.

Finding the minimum tag count is therefore exactly bin packing for this design. Run `python3 -m examples.pooled_lab` to compare the general solver against a separate [bin assignment enumerator](../examples/pooled_lab.py). All [721 comparisons](results/pooled.json) agree. This experiment uses finite contracts. It does not measure storage or replication costs.
