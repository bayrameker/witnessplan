# WitnessPlan

**What must an agent observe before it can safely retry a write?**

A job submission returns HTTP 504. The search index is empty. The job might already be in the database, still on its way, or gone for good. Each state calls for a different action. Which question should the agent ask next?

WitnessPlan compiles a small table of possible states, observable facts and allowed actions into a decision tree. It minimizes the worst-case cost of gathering evidence. If the interface cannot support a decision, the compiler shows you **which cases look identical and disagree on what to do**.

[Run the offline lab](https://github.com/bayrameker/witnessplan/releases/download/v0.3.0/dispatch-lab.html) · [Language and CLI](docs/guide.md) · [Python API](docs/sessions.md) · [Experiments](docs/experiments.md) · [Verification](VERIFICATION.md)

![A committed job with a stale receipt. The original contract retries and writes twice. Adding one case directs the agent to the audit ledger and leaves one row.](docs/assets/compare.png)

## Reproduce the duplicate

From a checkout, run these commands with Python 3.10 or later. The lab starts a temporary server on loopback and writes to SQLite. It needs no packages, API keys or model.

```sh
python3 -m examples.dispatch_lab
python3 -m examples.render_lab > dispatch-lab.html
```

Open `dispatch-lab.html` locally. Choose **Stale primary receipt**. The first request committed before the 504. Both the index and the normal receipt endpoint are behind.

The [original contract](examples/dispatch.wp) treats the receipt as authoritative. It sees a closed attempt and no receipt, retries and creates a duplicate. The [revision](examples/dispatch_stale.wp) adds a single possibility. Read the bits from left to right.

```text
read lookup_hit 1
read attempt_closed 2
read receipt_exists 4
read audit_receipt 9

case acknowledged    1111 -> use_receipt
case delayed_index   0111 -> use_receipt
case never_accepted  0100 -> retry
case still_in_flight 0000 -> wait
case stale_receipt   0101 -> use_receipt
```

Compare `0100` with `0101`. Only the audit ledger separates the two. The revised policy asks whether the attempt is closed, then consults the ledger if needed. The worst-case cost rises from **6 to 11** in illustrative units. Those five extra units buy the distinction that rules out the duplicate in this example.

```sh
python3 witnessplan.py compare examples/dispatch.wp examples/dispatch_stale.wp
```

The comparison exits 1 intentionally. It names `stale_receipt`, the old path, the action it selected and the permitted alternative. Use this check when an API changes its consistency guarantees. Add `--antt` to generate a machine-checkable counterexample.

## What happens when evidence is unavailable?

Select **Primary offline** and lower the budget to 14. The original policy spends 2 checking closure and 4 on a failed receipt read. The audit costs 9. With only 8 left, the session stops. The revised policy goes straight from closure to audit and finishes within budget.

With 15 units the original policy can recover too. Replay the entire session, including the HTTP 503, without running the optimizer again.

```sh
python3 -m examples.dispatch_lab --trace > trace.json
python3 witnessplan.py check-trace examples/dispatch.wp trace.json \
  --snapshot job-7.v1 --budget 15
# {"verified": "trace", "next": {"act": "use_receipt"}}
```

An unavailable read contributes no bit. A changed snapshot label stops the session. The [Python adapter](docs/sessions.md) calls only the read function you supply. Your application decides whether to execute an action.

## Count the writes

![Final rows after a 504 across committed, rejected and pending jobs. Always retry gives 2, 1, 2. Never retry gives 1, 0, 1. Server deduplication and the modeled policy each give 1, 1, 1.](docs/assets/counts.png)

The [240 local trials](docs/results/matrix.json) repeat three controlled schedules under four strategies. The table assumes an accurate receipt. The stale-receipt experiment above deliberately breaks that assumption. [Twelve SDK trials](docs/results/sdk.json) exercise LangGraph and OpenAI Agents tool calls against the same service. See the [experiment design](docs/experiments.md) for the retry settings, controls and limits.

If you control the write endpoint, give each logical operation a stable key and enforce uniqueness there. WitnessPlan helps with the separate decision of whether to wait, recover a result, retry or stop when the caller has incomplete information.

## Try it on your own interface

1. **Find a missing observation.** [A completed task](examples/blind.wp) can still have missing artifacts. Run `python3 witnessplan.py extend examples/blind.wp examples/options.wp` to find the cheapest sufficient set of proposed fields.
2. **Check every allowed action.** [Three cases](examples/triangle.wp) can agree in pairs while sharing no single action. Inspect the [AnTT impossibility proof](proof/src/Lib.antt).
3. **Verify the cost.** Pipe a policy and its lower bound to the independent checker.

```sh
python3 witnessplan.py compile examples/dispatch_stale.wp --optimal |
  python3 witnessplan.py check examples/dispatch_stale.wp - --optimal
```

The language models finite, stable snapshots with deterministic binary observations. A missing case can make a wrong decision look valid. A checker cannot authenticate a receipt, rule out a concurrent write or guarantee exactly-once execution. [Verification and limits](VERIFICATION.md) describes the search bounds and the scope of the AnTT proofs.

Install the CLI with `python3 -m pip install .` or use the [release wheel](https://github.com/bayrameker/witnessplan/releases/tag/v0.3.0). The core has no runtime dependencies. Examples and proof tooling live in the source checkout.

[Background and related work](docs/experiments.md#related-work) · [Contributing](CONTRIBUTING.md) · [AGPL-3.0-only](LICENSE) · Bayram Eker
