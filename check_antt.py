# SPDX-License-Identifier: AGPL-3.0-only
"""Run the two AnTT kernels over generated contracts and negative controls."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from witnessplan import audit, parse, restrict, synthesize, verify, verify_audit
from witnessplan.antt import emit

ROOT = Path(__file__).parent


def check(source, theorem, reject=None):
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        (root / "src").mkdir()
        (root / "antt-project.json").write_text('{"name":"witness","mounts":{}}\n')
        (root / "src/Lib.antt").write_text(source, encoding="utf-8")
        env = dict(
            os.environ, ANTT_NO_PROJECT_YAML="1", ANTT_CACHE_DIR=str(root / "cache")
        )

        def run(*cmd):
            return subprocess.run(
                cmd, cwd=root, env=env, capture_output=True, text=True, timeout=60
            )

        result = run("antt", "check", "src")
        log = result.stdout + result.stderr
        if reject:
            if result.returncode != 1 or reject not in log:
                raise RuntimeError(f"expected {reject}\n" + log)
            return
        if result.returncode:
            fail(log)
        replay = run(
            "antt-core",
            "--kernel",
            "both",
            "--show",
            "witness." + theorem,
            env["ANTT_CACHE_DIR"],
        )
        log = replay.stdout + replay.stderr
        if replay.returncode or not all(
            word in log
            for word in (
                "kernel: new",
                "kernel: proved",
                "axioms: none",
                "native extensions enabled: none",
                "passed",
            )
        ):
            fail(log)


def fail(log):
    raise RuntimeError(log)


def check_availability():
    """Type-check every node in the README availability diagram."""
    for name in ("dispatch", "dispatch_stale"):
        model = parse((ROOT / "examples" / (name + ".wp")).read_text(encoding="utf-8"))
        subset = restrict(model, {"lookup_hit": 0, "attempt_closed": 1})
        report = audit(subset)
        verify_audit(subset, report)
        for hidden in ([], ["receipt_exists"], ["audit_receipt"], list(subset.reads)):
            visible = restrict(subset, {}, hidden)
            ok = any(set(group) <= set(visible.reads) for group in report["sufficient"])
            theorem = "sound" if ok else "impossible"
            cert = synthesize(visible)
            verify(visible, cert)
            check(emit(visible, cert), theorem)
            print(f"{name} {visible.reads} {theorem}  both kernels passed")


def main():
    files = [Path(s) for s in sys.argv[1:]] or sorted((ROOT / "examples").glob("*.wp"))
    for source in files:
        model = parse(source.read_text(encoding="utf-8"))
        cert = synthesize(model)
        verify(model, cert)
        code = emit(model, cert)
        theorem = "sound" if cert["status"] == "policy" else "impossible"
        check(code, theorem)
        print(f"{source.name}  {theorem}  both kernels passed")
    if len(sys.argv) == 1:
        check_availability()
        for name, given, hidden, theorem in (
            (
                "dispatch_stale",
                {"attempt_closed": 1, "receipt_exists": 0},
                ["audit_receipt"],
                "impossible",
            ),
            ("blind", {"completed": 0}, [], "sound"),
            ("blind", {"completed": 1}, [], "impossible"),
            ("dispatch", {"lookup_hit": 0}, ["receipt_exists"], "sound"),
            (
                "dispatch",
                {"lookup_hit": 0, "attempt_closed": 1},
                ["receipt_exists", "audit_receipt"],
                "impossible",
            ),
        ):
            cmd = [
                sys.executable,
                str(ROOT / "witnessplan.py"),
                "antt",
                str(ROOT / "examples" / (name + ".wp")),
                "--given",
                json.dumps(given),
            ]
            for read in hidden:
                cmd.extend(["--without", read])
            code = subprocess.check_output(cmd, text=True)
            check(code, theorem)
            print(f"{name} conditioned {theorem}  both kernels passed")
        model = parse((ROOT / "examples/blind.wp").read_text())
        negative = emit(model, synthesize(model)).replace(
            "observe w_missing = bits on", "observe w_missing = bits off"
        )
        check(negative, "impossible", "TypeMismatch")
        model = parse((ROOT / "examples/subscriber.wp").read_text())
        positive = emit(model, synthesize(model)).replace(
            "a_reconcile a_deliver", "a_reconcile a_reconcile"
        )
        check(positive, "sound", "TypeMismatch")
        proof = subprocess.check_output(
            [
                sys.executable,
                str(ROOT / "witnessplan.py"),
                "compare",
                str(ROOT / "examples/dispatch_before.wp"),
                str(ROOT / "examples/dispatch.wp"),
                "--antt",
            ],
            text=True,
        )
        if proof != (ROOT / "examples/dispatch_regression.antt").read_text(
            encoding="utf-8"
        ):
            fail("regression example is out of sync")
        check(proof, "regression")
        print("dispatch regression  both kernels passed")
        check(
            proof.replace(
                "revisedRule0 : RevisedAllowed a_use_receipt",
                "revisedRule0 : RevisedAllowed a_retry",
            ),
            "regression",
            "MissingCases",
        )
        print("Rejected all three altered certificates")
        revised = subprocess.check_output(
            [
                sys.executable,
                str(ROOT / "witnessplan.py"),
                "compare",
                str(ROOT / "examples/dispatch.wp"),
                str(ROOT / "examples/dispatch_stale.wp"),
                "--antt",
            ],
            text=True,
        )
        check(revised, "regression")
        print("stale receipt regression  both kernels passed")


if __name__ == "__main__":
    main()
