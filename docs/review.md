# Review a change to an agent tool

Use `review` when you can describe the old interface, a revised guarantee and the actions each case permits. The result is a decision about the **current policy**. A candidate is a separate proposal. A valid candidate never turns a broken baseline green.

## Choose a way to run

- From a checkout, use `python3 -m witnessplan`. The examples below use this form.
- Download [witnessplan.pyz](https://github.com/bayrameker/witnessplan/releases/download/v0.5.0/witnessplan.pyz) and run `python3 witnessplan.pyz --help`. Supply your own contract files. The portable CLI includes the HTML template and needs only Python 3.10+.
- Install the [wheel](https://github.com/bayrameker/witnessplan/releases/tag/v0.5.0) in a virtual environment and use `witnessplan`. To build the portable file locally, run `python3 scripts/build_zipapp.py` from the repository root.

The [sample review](https://github.com/bayrameker/witnessplan/releases/download/v0.5.0/review.html) works offline. Download it and open it in a browser with JavaScript enabled. To review a different change, generate a new report with the CLI.

## Start with an actual policy

Suppose a provider changes when a receipt becomes visible. Update the [contract](../examples/dispatch_stale.wp) with every additional state you consider possible. Read names identify the same observation across revisions. Preserve their meaning. A renamed read appears missing to the old policy. An omitted case drops out of replay and is listed in the report.

If the application already uses a saved policy, pass that certificate as `baseline.json`. Otherwise generate one for this walkthrough.

```sh
python3 -m witnessplan compile examples/dispatch.wp > baseline.json
python3 -m witnessplan review examples/dispatch.wp examples/dispatch_stale.wp \
  --policy baseline.json --format html > review.html
```

The second command exits 1. This is the intended result. Select `stale_receipt` in the report. The old policy followed a negative primary receipt to `retry`. The new policy observes the audit ledger and selects `use_receipt`. Compare `still_in_flight` too. Both policies stop reading after the first two units and choose `wait`.

| Report element | Interpretation |
| --- | --- |
| Pass or block | Whether the baseline completes with an allowed action and fits the optional budget on every revised case |
| Current cost | Worst cost using revised prices. Unavailable if a path needs a missing read |
| Candidate cost | Minimum worst-case cost across all revised cases, with an independently checked lower bound |
| No policy | A group of indistinguishable cases has no shared action. Add an observation or revisit the permitted actions |
| Omitted cases | Old case names absent from the new table. Review these separately before accepting a pass |

A budget is a ceiling on the sum of read weights for **each** path. Try `--budget 10`. The candidate still illustrates which reads would work, but the report disables the candidate download. A verified lower bound of 11 rules out all cheaper policies for this contract. A failed read during a live session requires [separate handling](sessions.md).

## Verify the candidate

Save `candidate.json` and `review.json` from the report into your working directory. Then run the checks below. If you specified a budget, repeat it when checking the review.

```sh
python3 -m witnessplan check-review examples/dispatch.wp examples/dispatch_stale.wp \
  review.json --policy baseline.json
python3 -m witnessplan check examples/dispatch_stale.wp candidate.json --optimal
python3 -m witnessplan review examples/dispatch_stale.wp examples/dispatch_stale.wp \
  --policy candidate.json --budget 11
```

The first command verifies the recorded **block**. The second checks the candidate for legality and minimum worst cost. The final review treats that candidate as the baseline on the revised contract. It passes five of five cases. No command changes application configuration or sends a job.

For a headless workflow, use `--format json`. The `candidate` member contains the certificate. Inspect `candidate.status` and `candidate.worst_cost` before treating it as deployable. An impossibility certificate has no policy tree.

## Make the check useful in CI

Run the following shell step in a checkout with the two contracts and a trusted `baseline.json`. The Markdown stays readable in job logs and can be copied to a job summary. The final exit code preserves the result even when the shell stops on failed commands.

```sh
status=0
python3 -m witnessplan review examples/dispatch.wp examples/dispatch_stale.wp \
  --policy baseline.json --budget 11 > review.md || status=$?
cat review.md
exit "$status"
```

| Exit | Meaning |
| --- | --- |
| 0 | `review` passed, or `check-review` verified a report. A verified report may record a block |
| 1 | `review` found a disallowed action, a missing read on a reached path or an over-budget path |
| 2 | Invalid input, policy, budget or report. The original contract must admit a baseline policy |
| 3 | Model or search limit reached. No decision follows |

Keep the baseline and original contract under independent control. Without `--policy`, `review` synthesizes one possible baseline. Without `--policy`, `check-review` verifies the baseline inside the report against the supplied original contract. Neither operation attests which policy ran in production.

The HTML and JSON include case labels, allowed actions, observation bits and both certificates. Use synthetic data for public examples. Review exported files before sharing. [Verification details](../VERIFICATION.md#policy-reviews) cover what the checker can establish.
