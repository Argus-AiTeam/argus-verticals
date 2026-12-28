"""Tests on original notes. Reader fixtures test routing, not model accuracy."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

import item
from item import check_item


def note(**changes):
    outgoing = dict(
        family="010",
        heading="Tree reconstruction",
        source="survey.tex#L8-L9",
        credit="The survey cites Neri's conjecture that",
        result_passage="every finite tree of order at least three is reconstructible.",
        identifier="LEAVES",
        local_claim="Every finite tree with at least two vertices has at least two leaves.",
        lean_theorem="theorem leafPair (n : Nat) (h : 2 ≤ n) : 1 < n",
    )
    outgoing.update(changes)
    entry = dict(
        key="LEAVES",
        version=2,
        natural_statement="Every finite tree with at least two vertices has at least two leaves.",
        checked_declaration="Trees.leafPair",
    )
    record = dict(
        family="010",
        catalogue_heading="Tree reconstruction.",
        manuscript_text="The survey cites Neri's conjecture that every finite tree of order at least three is reconstructible.",
        ledger_entry=entry,
    )
    return dict(uid="opaque", item=outgoing, record=record)


FAITHFUL = [
    note(
        credit="Reconstruction is a conjecture of Neri, according to this survey.",
        result_passage="It concerns all finite trees on three or more vertices.",
        local_claim="Take a finite tree with more than one vertex. Two distinct leaves can be found.",
    ),
    note(
        credit="Neri (conj., cited here)",
        result_passage="T finite tree, |V(T)| ≥ 3 ⇒ T reconstructible.",
        local_claim="T a finite tree, 2 ≤ |V(T)| ⇒ #leaves(T) ≥ 2.",
    ),
    note(
        credit="综述转述了 Neri 的猜想，",
        result_passage="任一至少有三个顶点的有限树均可重构。",
        local_claim="只要有限树不止一个顶点，它便至少有两片叶子。",
    ),
]
CHANGED = {
    "speaker": note(credit="The survey's own authors conjecture that"),
    "stance": note(credit="The survey cites Neri's proof that"),
    "conditions": note(local_claim="Pick any finite tree. There will be at least two leaves."),
    "content": note(
        result_passage="no finite tree on three or more vertices can be reconstructed."
    ),
}


class ItemTests(unittest.TestCase):
    def test_verbatim(self):
        for name in ("Trees.leafPair", "leafPair"):
            row = note(lean_theorem=f"theorem {name} (n : Nat) (h : 2 ≤ n) : 1 < n")
            result = check_item(row, reader=self.fail)
            self.assertEqual((result["uid"], result["verdict"]), ("opaque", "pass"))
            self.assertIn("formal_statement", result["review"])
            self.assertNotIn("reader", result)

    def test_only_mechanical_mismatches_fail(self):
        for key, change, code in [
            ("identifier", "C2", "identifier"),
            ("family", "110", "family"),
            ("heading", "Forests", "title"),
            ("lean_theorem", "theorem unbound : True", "theorem"),
            ("lean_theorem", "theorem Other.leafPair : True", "theorem"),
        ]:
            with self.subTest(key=key, change=change):
                row = note(**{key: change}, credit="Neri, cited in this survey, conjectures:")
                result = check_item(row, reader=self.fail)
                self.assertEqual(result["verdict"], "fail")
                failures = [i["code"] for i in result["defects"] if i["status"] == "fail"]
                self.assertEqual(failures, [code])

    def test_free_wording_always_abstains_offline(self):
        for row in (
            FAITHFUL
            + list(CHANGED.values())
            + [
                note(local_claim=note()["item"]["local_claim"].replace("Every", "Each")),
                note(result_passage=note()["item"]["result_passage"].rstrip(".")),
            ]
        ):
            with self.subTest(outgoing=row["item"]):
                result = check_item(row)
                self.assertEqual(result["verdict"], "cannot_verify")
                self.assertNotIn("reader", result)

    def test_metered_reader_sees_only_one_comparison(self):
        prompt = Path(item.__file__).with_name("REVIEWER.md").read_text(encoding="utf-8")
        for row in FAITHFUL:
            call = Mock(return_value=dict(faithful=True, differences={}))
            result = check_item(dict(row, label="hidden"), reader=call)
            self.assertEqual(result["verdict"], "cannot_verify")
            self.assertTrue(result["reader"]["faithful"])
            call.assert_called_once()
            system, user = call.call_args.args[0]
            self.assertEqual(system, dict(role="system", content=prompt))
            self.assertEqual(user["role"], "user")
            self.assertEqual(
                json.loads(user["content"]),
                dict(
                    outgoing=row["item"],
                    ledger_entry=row["record"]["ledger_entry"],
                    source_passage=row["record"]["manuscript_text"],
                ),
            )

    def test_reader_names_each_difference_separately_from_the_verdict(self):
        for dimension, row in CHANGED.items():
            differences = {dimension: "Evidence differs from the note."}
            call = Mock(return_value=dict(faithful=False, differences=differences))
            result = check_item(row, reader=call)
            self.assertEqual(result["reader"]["differences"], differences)
            self.assertFalse(result["reader"]["faithful"])
            self.assertEqual(result["verdict"], "cannot_verify")
            call.assert_called_once()

    def test_invalid_answers_do_not_decide(self):
        for answer in [
            None,
            "yes",
            {},
            {"faithful": 1, "differences": {}},
            {"faithful": False, "differences": {}},
            {"faithful": False, "differences": {"stance": " "}},
            {"faithful": False, "differences": {"other": "unknown"}},
            {"faithful": True, "differences": {"content": "wrong"}},
        ]:
            result = check_item(FAITHFUL[0], reader=Mock(return_value=answer))
            self.assertEqual(result["verdict"], "cannot_verify")
            self.assertIn("reader_error", result)
            self.assertNotIn("reader", result)

    def test_missing_evidence_skips_reader(self):
        for row in [
            {},
            {"uid": "one", "item": {}},
            None,
            {"uid": "x", "record": []},
            note(source="file.tex#L8-L2"),
            note(lean_theorem="?"),
            note(credit=""),
            note(credit="Neri", untracked="This was proved."),
        ]:
            self.assertEqual(check_item(row, reader=self.fail)["verdict"], "cannot_verify")

    def test_cli_reader_stream(self):
        script = """
import json, sys
system, user = json.load(sys.stdin)["messages"]
data = json.loads(user["content"])
assert system["role"] == "system" and user["role"] == "user"
if data["outgoing"]["credit"] == "unavailable":
    sys.exit(3)
assert "Neri" in data["source_passage"]
print(json.dumps({"faithful": False, "differences": {"stance": "Conjecture reported as proof."}}))
"""
        rows = [note(), note(heading="Other"), note(credit="unavailable"), CHANGED["stance"]]
        process = subprocess.run(
            [
                sys.executable,
                "-B",
                item.__file__,
                "-",
                "--reader",
                sys.executable,
                "-B",
                "-c",
                script,
            ],
            input="".join(json.dumps(dict(row, uid=str(i))) + "\n" for i, row in enumerate(rows)),
            capture_output=True,
            check=True,
            text=True,
        )
        answers = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual([r["uid"] for r in answers], ["0", "1", "2", "3"])
        self.assertEqual(
            [r["verdict"] for r in answers], ["pass", "fail", "cannot_verify", "cannot_verify"]
        )
        self.assertNotIn("reader", answers[0])
        self.assertNotIn("reader", answers[1])
        self.assertIn("reader_error", answers[2])
        self.assertEqual(
            answers[3]["reader"]["differences"], {"stance": "Conjecture reported as proof."}
        )


if __name__ == "__main__":
    unittest.main()
