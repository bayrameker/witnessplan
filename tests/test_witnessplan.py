# SPDX-License-Identifier: AGPL-3.0-only
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from itertools import combinations, product
from pathlib import Path

from witnessplan import Limit, extend, main, parse, step, synthesize, verify
from witnessplan_antt import emit

ROOT = Path(__file__).resolve().parents[1]


def example(key):
    return parse((ROOT / "examples" / (key + ".wp")).read_text())


class CompilerTests(unittest.TestCase):
    def test_examples(self):
        for file in (ROOT / "examples").glob("*.wp"):
            m = parse(file.read_text())
            cert = synthesize(m)
            verify(m, cert)
            if cert["status"] == "policy":
                costs = []
                for r in m.cases:
                    evidence = {}
                    cost = 0
                    for _ in range(len(r.bits) + 1):
                        decision = step(m, cert, evidence)
                        if "act" in decision:
                            break
                        key = decision["read"]
                        self.assertNotIn(key, evidence)
                        i = m.reads.index(key)
                        cost += m.costs[i]
                        evidence[key] = int(r.bits[i])
                    self.assertIn(decision["act"], r.actions)
                    costs.append(cost)
                self.assertEqual(max(costs), cert["worst_cost"])

    def test_all_two_bit_contracts(self):
        # Exhaustive independent cost oracle. With both bits known each row
        # admits an action. Either first bit suffices iff both halves agree.
        choices = [" ".join(c) for size in (1, 2, 3) for c in combinations("abc", size)]
        for actions in product(choices, repeat=4):

            def overlap(*indices):
                return set.intersection(*(set(actions[i].split()) for i in indices))

            expected = (
                0
                if overlap(0, 1, 2, 3)
                else 2
                if overlap(0, 1) and overlap(2, 3)
                else 5
                if overlap(0, 2) and overlap(1, 3)
                else 7
            )
            model = parse(
                "read x 2\nread y 5\n"
                + "\n".join(f"case w{i} {i:02b} -> {a}" for i, a in enumerate(actions))
            )
            cert = synthesize(model, optimal=True)
            self.assertEqual(cert["worst_cost"], expected)
            verify(model, cert, optimal=True)

    def test_pairwise_agreement_insufficient(self):
        m = example("triangle")
        for a, b in combinations(m.cases, 2):
            self.assertTrue(a.actions & b.actions)
        cert = synthesize(m)
        self.assertEqual(cert["cases"], ["first", "second", "third"])
        cert["cases"].pop()
        self.assertRaises(ValueError, verify, m, cert)

    def test_irrelevant_case_removed(self):
        m = parse("read x 1\ncase a 1 -> red\ncase b 1 -> blue\ncase c 1 -> red blue")
        self.assertEqual(synthesize(m)["cases"], ["a", "b"])
        self.assertRaises(
            ValueError,
            verify,
            m,
            {"status": "impossible", "observations": "1", "cases": ["a", "b", "c"]},
        )

    def test_conflict_requires_equal_bits(self):
        self.assertRaises(
            ValueError,
            verify,
            example("blind"),
            {
                "status": "impossible",
                "observations": "1",
                "cases": ["incomplete", "intact"],
            },
        )

    def test_adaptive_branching(self):
        model = example("recovery")
        result = synthesize(model)
        self.assertEqual(result["worst_cost"], 4)
        self.assertEqual(step(model, result, {}), {"read": "accepted"})
        self.assertEqual(step(model, result, {"accepted": 0}), {"read": "input_valid"})
        self.assertEqual(step(model, result, {"accepted": 1}), {"read": "completed"})

    def test_common_action_avoids_read(self):
        self.assertEqual(synthesize(example("consensus"))["worst_cost"], 0)

    def test_inconsistent_observation(self):
        model = example("subscriber")
        cert = synthesize(model)
        self.assertEqual(
            step(model, cert, {"completed": 0, "markers_match": 1}),
            {"stop": "outside_model"},
        )
        for d in [
            {"unknown": 0},
            {"completed": True},
            {"completed": "1"},
            {"completed": 2},
        ]:
            self.assertRaises(ValueError, step, model, cert, d)

    def test_tampering(self):
        model = example("subscriber")
        for key, val in [
            ("worst_cost", True),
            ("worst_cost", 2),
            ("tree", {"act": "deliver"}),
            ("tree", {"read": "completed", "1": {"act": "wait"}}),
        ]:
            cert = synthesize(model)
            cert[key] = val
            self.assertRaises(ValueError, verify, model, cert)

    def test_no_hidden_input(self):
        model = example("recovery")
        cert = synthesize(model)
        cert["tree"]["read"] = "rejected"
        self.assertRaises(ValueError, verify, model, cert)

    def test_extend_projection(self):
        result = extend(example("blind"), example("options"))
        self.assertEqual(result["add"], ["markers_match"])
        self.assertEqual(parse(result["source"]), example("subscriber"))

    def test_multiple_extra_columns(self):
        r = extend(example("handshake"), example("handshake_options"))
        self.assertEqual(r["additional_cost"], 4)
        self.assertEqual(len(r["add"]), 3)
        self.assertEqual(synthesize(parse(r["source"]))["status"], "policy")

    def test_extend_preserves_assumptions(self):
        m = example("blind")
        self.assertEqual(extend(m, m)["status"], "insufficient")
        self.assertRaises(ValueError, extend, m, example("catalog"))
        self.assertRaises(
            ValueError,
            extend,
            m,
            parse(
                "read completed 1\ncase incomplete 0 -> wait\ncase missing 1 -> deliver\ncase intact 1 -> deliver"
            ),
        )

    def test_zero_extra(self):
        m = example("subscriber")
        self.assertEqual(extend(m, m)["additional_cost"], 0)

    def test_limits(self):
        self.assertRaises(Limit, synthesize, example("recovery"), limit=1)
        self.assertRaises(Limit, parse, "\n".join(f"read r{i} 1" for i in range(17)))

    def test_grammar(self):
        for s in [
            "",
            "read t 0",
            "read t 1\nread t 2",
            "case blank 0 -> a",
            "read a 2\ncase o 01 -> x",
            "read a 1\ncase b 0 -> x x",
            "read a 1\ncase b 1 -> bad-name",
            "read a 1\ncase b 1 -> x\ncase b 1 -> z",
        ]:
            self.assertRaises(ValueError, parse, s)

    def test_checked_example_sync(self):
        m = example("triangle")
        self.assertEqual(
            emit(m, synthesize(m)) + "\n", (ROOT / "proof/src/Lib.antt").read_text()
        )

    def test_cli_roundtrip(self):
        path = str(ROOT / "examples/blind.wp")
        out = StringIO()
        with redirect_stdout(out), tempfile.TemporaryDirectory() as d:
            self.assertEqual(main(["compile", path]), 1)
            f = Path(d) / "cert.json"
            f.write_text(out.getvalue())
            self.assertEqual(main(["check", path, str(f)]), 0)
            f.write_text('{"status":"policy","status":"impossible"}')
            with redirect_stderr(out):
                self.assertEqual(main(["check", path, str(f)]), 2)


if __name__ == "__main__":
    unittest.main()
