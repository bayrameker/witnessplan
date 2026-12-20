# Verify a proposed action

Use `assess` at the boundary between a proposal and an effect. The agent supplies an action name. Your application selects the contract, binds the target revision and collects observations from sources it trusts. The verifier checks the proposal for that snapshot. It never writes to the target.

Generate the offline lab from a checkout with `python3 -m examples.decision_lab > decision-lab.html`. Change the proposed action to `hold` while the revision lookup is offline. Then select `deploy`. The same observations justify different conclusions.

## Write the contract

In the [example](../examples/deploy.wp), an approval may exist for a different revision. The three bits follow the order of the reads. The numbers next to the reads are their costs.

```text
read tests_passed 1
read approval_seen 1
read approval_matches 3

case failed_unreviewed 000 -> hold
case failed_stale      010 -> hold
case failed_approved   011 -> hold
case unreviewed        100 -> hold
case stale             110 -> hold
case approved          111 -> hold deploy
```

`approval_matches` means a valid approval for the exact target. A positive match implies an approval exists. The table therefore excludes `001` and `101`. The checker returns `outside_model` if supplied bits force either combination.

In a real integration define the repository, environment, operation, revision and any other relevant parameters before collecting evidence. Action names are labels. Checking `deploy` alone does not bind the agent's arguments or establish the caller's authority.

## Python integration

Run this example from the checkout. The sample values stand in for observations your application would read independently.

```python
from pathlib import Path
from witnessplan import assess, parse, verify_decision

contract = parse(Path("examples/deploy.wp").read_text())
scope = {"snapshot": "release-7.rev-b", "budget": 5}
facts = {"tests_passed": 1, "approval_seen": 1}
record = assess(contract, "deploy", facts, **scope)

assert record["next"] == {"read": "approval_matches"}
assert verify_decision(contract, "deploy", facts, record, **scope) is False

# The adapter checked the approval against this same revision.
confirmed = {**facts, "approval_matches": 1}
updated = {**scope, "budget": 2}  # The lookup cost three units.
record = assess(contract, "deploy", confirmed, **updated)
assert verify_decision(contract, "deploy", confirmed, record, **updated) is True
assert record["basis"]["facts"] == {"tests_passed": 1, "approval_matches": 1}
```

An unavailable lookup is an unknown value. Leave its bit out and pass `without=["approval_matches"]`. Charge any attempted read against the caller's remaining budget. If the operation, source revision or snapshot changes, start again with fresh evidence. A proof about a prior snapshot may still be internally valid.

Use the Boolean returned by `verify_decision`. A record is a nonempty dictionary even on denial. Invalid input raises `ValueError` and a search or size limit raises `Limit`. Stop on errors. Keep the effect conditional on the actual target and authorization state remaining valid.

## Replay a record

The CLI uses the same arguments when producing and checking a record. The original model, action, scope and evidence must come from the caller. Treat the record as untrusted. In this example both commands intentionally exit 1.

```sh
python3 -m witnessplan assess examples/deploy.wp deploy \
  --snapshot release-7.rev-b --budget 5 --without approval_matches \
  --given '{"tests_passed":1,"approval_seen":1}' > decision.json
python3 -m witnessplan check-decision examples/deploy.wp deploy decision.json \
  --snapshot release-7.rev-b --budget 5 --without approval_matches \
  --given '{"tests_passed":1,"approval_seen":1}'
```

| Exit | Meaning for both commands |
| --- | --- |
| 0 | All compatible cases permit the proposal and at least one exists |
| 1 | Denied, unresolved or outside the model |
| 2 | Invalid invocation, unknown action, malformed evidence or invalid record |
| 3 | Contract size or search limit reached |

A `witnessplan/decision-v1` record stores the action, label, given bits, unavailable names, remaining budget, verdict and both case lists. An allow or deny includes a minimal explanation. For each retained fact, `necessary` identifies a case yielding the opposite verdict if that fact is dropped from the explanation. Other minimal explanations may exist. For a mixed result, the certificate describes how to classify the action with more information or why no classifier can work. A budget stop never grants permission to follow the attached tree.

Records reveal input bits and scenario names. Use opaque labels without secrets. No signature, expiry, anti-replay storage or automatic version lookup is implied.

## Reproduce the race

```sh
python3 -m examples.git_lab
```

The [fixture](../examples/git_lab.py) initializes a fresh bare Git repository per scenario. Two revisions have distinct file contents. Local refs represent a target, a synthetic approval and a marker. Passing tests and an unavailable lookup are injected. The commit identities, ref reads and conditional writes are real. No remote, actual approval service, model or deployment is involved.

| Schedule | Snapshot verdict | Local marker |
| --- | --- | --- |
| No approval | Deny | Skipped |
| Approval for A, target B | Deny | Skipped |
| Failed tests, approval for B | Deny | Skipped |
| Revision lookup unavailable | Unresolved | Skipped |
| Valid approval for B | Allow | Created for B |
| B advances to C after verification | Allow | Blocked by Git |
| Approval disappears after verification | Allow | Blocked by Git |

The experiment checks both ref values and creates the marker in the same [Git ref transaction](https://git-scm.com/docs/git-update-ref). These checks protect that one local write. A subsequent external deployment would require its own conditional mechanism. Checking a ref before an unrelated write leaves a race. The example assumes immutable test status for each revision and cannot detect a change that is completely reversed before the transaction.

[Recorded runs](results/git.json) · [Decision checker](../witnessplan/decision_check.py) · [Formal scope](../VERIFICATION.md#proposed-actions)
