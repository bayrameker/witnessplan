# A retry decision after a lost response

A request disappears between commit and acknowledgment. One person asks whether the service is online. Another asks whether a successful lookup includes the commit. The difference matters as soon as the agent can issue a second write.

Run these examples from the source directory with Python 3.10 or later. Planning and policy checks use no network. The optional experiments run a local server.

## Check a saved rule

```sh
python3 -m witnessplan resilience examples/order.wp retry --failures 1 --budget 7 > saved.json
python3 -m witnessplan check-incidents examples/order.wp retry examples/order-incidents.json \
  saved.json --budget 7 --overlap --installed legacy_index --installed new_store --installed journal
```

This is a failing CI test by design. On the legacy order the tree reads the new store (0), the index (offline), then the stale receipt (0). The final branch permits retry. The journal was current and available throughout.

| Field | How to interpret it |
| --- | --- |
| `labeled_views` | Number of distinct triples of case, mode and complete reply vector for these routes |
| `outcomes` | Counts of correct, false allow, false deny and missing branch. Each triple counts once |
| `max_cost`, `over_budget` | Peak charge and number exceeding the cap. The audit follows the tree through the verdict or missing branch even if it exceeds the cap |
| `witnesses` | One shortest failing path by number of reads per failure category, with the expected and actual verdict |

A passing check exits 0. A counterexample exits 1. Bad inputs exit 2. A limit exits 3. In CI supply the target model, action, incident file, routes and cap explicitly. A passing check concerns the supplied policy, never a particular write.

The file can be a saved `resilience` report, a `diagnose` report with a current policy, or a raw tree. For a report only the action name and the tree are used. The checker recomputes all costs. It never substitutes a recommended tree. A read node has `read` and children keyed by `0`, `1` or `unavailable`. A terminal node has only `verdict`, either `allow` or `deny`. No source may repeat on a path. Unreachable branches must be well formed. Use `-` for one input from stdin.

## Price the repair

Start with the index and new store already upgraded. At most one endpoint can fail. Positive records may be delayed during the outage.

```sh
python3 -m witnessplan diagnose examples/order.wp retry examples/order-incidents.json \
  --overlap --budget 7 --installed legacy_index --installed new_store
```

The current design exits 1. Here are the two histories from its conflict record.

| History | Index | Receipt | Journal | New store | Retry |
| --- | --- | --- | --- | --- | --- |
| First attempt closed without a write, index offline | down | 0 | 0 | 0 | allow |
| Committed legacy order, index offline, two delayed reads | down | 0 | 0 | 0 | deny |

No tree can tell these histories apart using those four replies. The cheapest change that works **across all pairs** is a current journal. Its setup price is 9 on top of the 6 already spent. The resulting tree costs at most 7 per decision. From a clean slate, see the [full recommendation](results/overlap-plan.json).

Once the host supplies those three routes, the following commands pass.

```sh
python3 -m witnessplan diagnose examples/order.wp retry examples/order-incidents.json \
  --overlap --budget 7 --installed legacy_index --installed new_store --installed journal > repaired.json
python3 -m witnessplan check-incidents examples/order.wp retry examples/order-incidents.json \
  repaired.json --overlap --budget 7 --installed legacy_index --installed new_store --installed journal
```

`current.status` is `feasible`, `impossible`, `over_budget` or, with the upgrade guard, `fragile`. Only feasible exits 0. A recommendation describes additional installations. No command changes the service. When no additional design fits the cap, `over_budget_alternative` may identify the least expensive worst-case read cost among eligible additions. Compare it with the current cost. Equal setup prices favor fewer changes, then sorted source names.

### Describe the incidents

The [contract](../examples/order.wp) lists true records, permissions and normal prices. The [JSON specification](../examples/order-incidents.json) describes how observations can differ. Here is a minimal file for the same contract.

```json
{
  "incidents": {
    "late": {"may_miss": ["journal"]},
    "index_offline": {"down": ["legacy_index"]}
  },
  "upgrades": {
    "journal": {"setup": 9, "cost": 2, "down_in": []}
  }
}
```

- A fixed case and one hidden incident mode apply throughout. An implicit healthy mode is always included. Every case can occur in every mode. A source may be read once.
- `down` returns unavailable. `may_miss` allows 1 to return 0 or 1. A true 0 stays 0. Omitted sources return the true bit. The two lists must be disjoint. Within a mode all combinations of permitted replies are possible.
- `--overlap` adds each pairing of one pure lag mode and one pure outage mode, with outage taking precedence. A replacement goes down in a pairing if it was down in either mode. Declare other combinations explicitly. The switch does not infer combinations of multiple outages.
- A replacement returns the true bit except in modes listed in **its own** `down_in`. The default is an empty list. Include outages that still affect the replacement. Both `setup` and `cost` are integer prices from 1 to 999999. Failed attempts pay their full price.
- The analysis assumes at most 16 reads, 128 rows and 1,024 case-mode pairs. The search caps combined design checks, mixed subproblems and policy expansion at 50,000 steps. The saved-tree auditor accepts at most 50,000 nodes. Exhaustion leaves the question open.

### Review a service improvement

```sh
python3 -m witnessplan diagnose examples/status.wp retry examples/status-incidents.json --guard-upgrades
```

In this [small example](results/fragile.json), a heartbeat outage tells the policy which record is reliable. Making the heartbeat always available removes that signal. A future upgrade would allow both accepted and rejected requests to produce `000`. The report shows a minimum set of additions causing failure and proposes upgrading the acceptance read first. The guard preserves the existence of some decision tree under every later installation in this file. Recheck the budget and the deployed tree whenever a route changes.

## Run the repaired rule

```python
import json
from pathlib import Path
from witnessplan import diagnose, overlap_incidents, parse, run_incident

model = parse(Path("examples/order.wp").read_text())
spec = json.loads(Path("examples/order-incidents.json").read_text())
spec = overlap_incidents(model, "retry", spec)
live = ("legacy_index", "new_store", "journal")
current = diagnose(model, "retry", spec, installed=live, budget=7)["current"]
if current["status"] != "feasible":
    raise RuntimeError("No verified in-budget rule")

def observe(key, upgraded):
    # Recorded legacy order. Refuse any route that this fixture cannot serve.
    return "intent-7.closed", {("legacy_index", True): None, ("journal", True): 1}[key, upgraded]

trace = run_incident(model, "retry", spec, current["policy"], observe,
                     installed=live, cost=current["cost"], snapshot="intent-7.closed", budget=7)
assert trace["spent"] == 4 and trace["next"] == {"act": "deny"}
```

The runner checks the generated tree and its maximum charge before calling the adapter. A changed label, unexpected branch or insufficient budget stops the run. Invalid adapter data and callback exceptions propagate to the host. Stop on errors. The stricter runtime checker expects the generated form, with exactly the reachable children and immediate verdicts on unanimous branches.

**The host must enforce intent identity, closure and the selected read route.** Both connections in this experiment carry the same snapshot label. A stale answer may follow a perfectly valid path. Bind any subsequent write to the verified state and use server-side duplicate suppression where possible. If the first operation could still commit, model a pending case before using the result.

## Reproduce the evidence

```sh
python3 -m examples.order_lab > orders.json
python3 -m examples.incident_lab > lag.json
python3 -m examples.incident_lab --overlap > overlap.json
python3 -m examples.policy_matrix > matrix.json
python3 -m examples.incident_oracle > oracle.json
```

| Evidence | What gets exercised |
| --- | --- |
| [120 original trials](results/order.json) | Six rows, five outage patterns, four strategies, five-unit cap for read policies |
| [225 separate trials](results/lag.json) | 75 schedules per strategy under a six-unit cap. A policy designed for lag or an outage passes all 75 |
| [732 joint trials](results/overlap.json) | 75 original schedules plus 108 simultaneous incidents per strategy under a seven-unit cap. The same two-route policy duplicates 24 orders |
| [48 combinations](results/policy-matrix.json) | Frozen rules on all 16 installations. The minimum passing setup prices are 18, 16 and 15 for outage-only, separate and joint trees |
| [Independent solver](results/incident-oracle.json) | 40 fixture designs and 2,048 generated designs checked against explicit reply vectors |

All four endpoints query one database. When an answer is delayed, a SQLite reader holds a pre-commit transaction in WAL mode. The service loses the first response after closing the attempt. The keyed control reuses an intent ID with a unique constraint. Schedules include empty subsets of missed records. No prevalence or latency estimate follows.

### Inspect the weighted proof

```sh
python3 -m witnessplan diagnose examples/order.wp retry examples/order-incidents.json \
  --overlap --budget 7 --installed legacy_index --installed new_store --installed journal \
  --format antt > order.antt
cmp order.antt examples/order.antt
```

[The module](../examples/order.antt) charges once per unit of price, including failed queries. Its 72 worlds yield 28 distinct complete views. Export supports at most 128 expanded worlds and cost 16. The kernel checks the verdict and the upper bound for the encoded tree. [Read the verification argument and its limits](../VERIFICATION.md#incident-policies).
