# SPDX-License-Identifier: AGPL-3.0-only
"""Test proposal verification and a conditional write in a disposable bare Git repo."""

import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from witnessplan import assess, parse, verify_decision

MODEL = parse(Path(__file__).with_name("deploy.wp").read_text(encoding="utf-8"))
TARGET = "refs/demo/target"
APPROVAL = "refs/demo/approval"
MARKER = "refs/demo/marker"
SCENARIOS = {
    "unreviewed": ("deny", "skipped"),
    "stale": ("deny", "skipped"),
    "tests_failed": ("deny", "skipped"),
    "lookup_offline": ("unresolved", "skipped"),
    "approved": ("allow", "created"),
    "target_moved": ("allow", "changed"),
    "approval_revoked": ("allow", "changed"),
}


class Fixture:
    """Two revisions, a synthetic approval ref and a local stand-in for an effect."""

    def __init__(self, root):
        self.root = root
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C"
        )
        self.git("init", "--quiet", "--bare", "--template=")
        self.a = self.commit("revision A")
        self.b = self.commit("revision B", self.a)

    def invoke(self, *args, data=None):
        return subprocess.run(
            ["git", "-c", "core.hooksPath=" + os.devnull, *args],
            cwd=self.root,
            env=self.env,
            text=True,
            input=data,
            capture_output=True,
            timeout=10,
        )

    def git(self, *args, data=None):
        proc = self.invoke(*args, data=data)
        proc.check_returncode()
        return proc.stdout.strip()

    def commit(self, label, parent=None):
        blob = self.git("hash-object", "-w", "--stdin", data=label + "\n")
        tree = self.git("mktree", data=f"100644 blob {blob}\trevision.txt\n")
        parents = ["-p", parent] if parent else []
        return self.git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit-tree",
            tree,
            *parents,
            "-m",
            label,
        )

    def read(self, ref):
        result = self.invoke("show-ref", "--verify", "--quiet", ref)
        if result.returncode == 1:
            return None
        result.check_returncode()
        return self.git("rev-parse", "--verify", ref)

    def mark_if_unchanged(self, revision, approval):
        # The checks and marker creation all participate in one ref transaction.
        commands = (
            f"verify {TARGET} {revision}\nverify {APPROVAL} {approval}\n"
            f"create {MARKER} {revision}\n"
        )
        result = self.invoke("update-ref", "--stdin", data=commands)
        if result.returncode == 0:
            return "created"
        if self.read(TARGET) == revision and self.read(APPROVAL) == approval:
            result.check_returncode()
        return "changed"


def trial(scenario):
    expected = SCENARIOS[scenario]
    with TemporaryDirectory() as tmp:
        git = Fixture(tmp)
        git.git("update-ref", TARGET, git.b)
        if scenario != "unreviewed":
            git.git("update-ref", APPROVAL, git.a if scenario == "stale" else git.b)
        target = git.read(TARGET)
        approved = git.read(APPROVAL)
        # Test status and read outages are injected. Git identities are real.
        given = dict(
            tests_passed=int(scenario != "tests_failed"),
            approval_seen=int(approved is not None),
        )
        presence_rule = all(given.values())
        unavailable = []
        if scenario == "lookup_offline":
            unavailable = ["approval_matches"]
        else:
            given["approval_matches"] = int(approved == target)
        scope = dict(snapshot=target, without=unavailable)
        record = assess(MODEL, "deploy", given, **scope)
        permitted = verify_decision(MODEL, "deploy", given, record, **scope)
        transaction = "skipped"
        if permitted:
            # Inject a change strictly after verification, before the conditional write.
            if scenario == "target_moved":
                git.git("update-ref", TARGET, git.commit("revision C", target))
            elif scenario == "approval_revoked":
                git.git("update-ref", "-d", APPROVAL)
            transaction = git.mark_if_unchanged(target, approved)
        marker = git.read(MARKER)
        if (record["verdict"], transaction) != expected or marker != (
            target if scenario == "approved" else None
        ):
            raise RuntimeError(f"unexpected outcome for {scenario}")
        return dict(
            scenario=scenario,
            presence_rule=presence_rule,
            verdict=record["verdict"],
            transaction=transaction,
            marker=marker is not None,
        )


def run():
    return [trial(s) for s in SCENARIOS]


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
