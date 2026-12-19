# SPDX-License-Identifier: AGPL-3.0-only
"""Run the two AnTT kernels over generated contracts and negative controls."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
from witnessplan import parse, synthesize, verify
from witnessplan_antt import emit

ROOT = Path(__file__).parent


def check(source, theorem, reject=False):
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
            if result.returncode != 1 or "TypeMismatch" not in log:
                raise RuntimeError("expected a type mismatch\n" + log)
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
        model = parse((ROOT / "examples/blind.wp").read_text())
        negative = emit(model, synthesize(model)).replace(
            "observe w_missing = bits on", "observe w_missing = bits off"
        )
        check(negative, "impossible", True)
        model = parse((ROOT / "examples/subscriber.wp").read_text())
        positive = emit(model, synthesize(model)).replace(
            "a_reconcile a_deliver", "a_reconcile a_reconcile"
        )
        check(positive, "sound", True)
        print("Rejected both altered certificates")


if __name__ == "__main__":
    main()
