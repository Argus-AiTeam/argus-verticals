"""Pack-only tests including the real CLI and release boundary."""

from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import guard
import ledger
from rules import digest, encode, math_hash

WRITER = dict(agent="engineer", task="scope")
PUBLISHER = dict(agent="engineer", task="solve")
PROOF = "theorem sample (n : Nat) (h : 0 < n) : 0 < n := h\n"
SOURCE = "# A bound\nQuestion.\nFor n positive,\nzero is smaller than n.\n"
QUOTE = "For n positive,\nzero is smaller than n."
SPEC = dict(
    claim_id="C",
    speaker="document",
    stance="asserted",
    statement="n > 0 implies 0 < n.",
    conditions=["n is a positive integer"],
    source=dict(path="paper.md", title="A bound", title_line=1, lines=[3, 4], quote=QUOTE),
    formal=dict(path="Proof.lean", declarations=["sample"]),
)


def codes(result):
    return {
        issue["code"]
        for section in [result, *result.get("items", [])]
        for issue in section["defects"]
    }


def state_fixture():
    context = dict(context_id="ctx", statement="Positive integers", definitions={})
    context.update(content_hash=digest(context), version=1)
    claim = dict(
        claim_id="C",
        version=1,
        natural_statement=SPEC["statement"],
        formal_statement=PROOF,
        context=dict(kind="context", subject_id="ctx", content_hash=context["content_hash"]),
    )
    claim["content_hash"] = math_hash(claim)
    evidence = dict(
        subject=dict(kind="claim", subject_id="C", content_hash=claim["content_hash"]),
        tier="judgement",
        evidence_id="E",
        produced_by="reviewer",
        verdict="supports",
    )
    stale = deepcopy(evidence)
    stale["subject"]["content_hash"] = "0" * 64
    stale["evidence_id"] = "stale"
    return dict(schema_version=2, contexts=[context], claims=[claim], evidence=[evidence, stale])


class GuardTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "paper.md"
        self.proof = self.root / "Proof.lean"
        self.registry = self.root / ledger.REGISTRY
        self.state = self.root / ledger.STATE
        self.source.write_text(SOURCE, encoding="utf-8")
        self.proof.write_text(PROOF, encoding="utf-8")

    def save(self, spec=SPEC, **kwargs):
        result = ledger.register(self.root, spec, WRITER, **kwargs)
        self.assertEqual(result["verdict"], "pass", result)
        return result

    def draft(self, ext=".md", publisher=PUBLISHER):
        records, _ = ledger.load(self.root)
        return guard.render(records.values(), ext, publisher, self.proof.read_text()).encode()

    def check(self, text, ext=".md", publisher=None):
        return guard.check(self.root, text, ext, publisher)

    def cli(self, command, *args, actor=PUBLISHER, code=0):
        env = dict(os.environ, GIT_AUTHOR_EMAIL=f"{actor['agent']}.{actor['task']}@argus.local")
        run = subprocess.run(
            [sys.executable, "-B", guard.__file__, command, *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(run.returncode, code, (run.stdout, run.stderr))
        return run.stdout if "--review" in args else json.loads(run.stdout)

    def review(self, h, verdict="ACCEPT", role="reviewer", code=0):
        event = dict(
            type="handoff",
            role=role,
            task="review",
            ts="2026-01-01T00:00:00Z",
            letter=f"{verdict} C {h}",
        )
        (self.root / "events.jsonl").write_text(encode(event) + "\n")
        return self.cli("review", "C", h, "--events", "events.jsonl", code=code)

    def test_graph_interoperability_and_cli(self):
        graph = dict(
            goal="C",
            routes=[],
            nodes={
                "C": dict(
                    status="open", statement=SPEC["statement"], depends_on=[], evidence=["existing"]
                ),
                "Y": dict(status="open", depends_on=[]),
            },
        )
        self.registry.parent.mkdir()
        self.registry.write_text(encode(graph))
        self.save()
        self.assertEqual(self.cli("list")["items"][0]["entry"]["statement"], SPEC["statement"])
        self.assertEqual(self.cli("verify", "C")["verdict"], "pass")
        self.cli("verify", "Y", code=2)
        updated = json.loads(self.registry.read_bytes())
        self.assertEqual(updated["nodes"]["C"]["evidence"], ["existing"])
        self.assertEqual(updated["nodes"]["Y"], graph["nodes"]["Y"])
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(Path(guard.__file__).parents[1] / "proof_graph_check.py"),
                "check",
                "--project-root",
                str(self.root),
            ],
            check=True,
            capture_output=True,
        )

    def test_actual_review_handoff_required_and_does_not_survive_revision(self):
        h = self.save()["content_hash"]
        self.review(h, role="engineer", code=2)
        self.review(h, verdict="RETURN")
        self.assertIn("closure", codes(self.check(self.draft(), publisher=PUBLISHER)))
        self.review(h)
        self.assertEqual(self.check(self.draft(), publisher=PUBLISHER)["verdict"], "pass")
        new = self.save(dict(SPEC, conditions=["n positive"]), revise=True)
        self.assertNotEqual(new["content_hash"], h)
        self.review(h, code=2)
        self.assertEqual(ledger.load(self.root)[0]["C"]["verdicts"], [])
        self.assertIn("closure", codes(self.check(self.draft(), publisher=PUBLISHER)))

    def test_proof_records_failure_and_new_pass(self):
        h = self.save(dict(SPEC, kind="proof"))["content_hash"]
        self.cli("objective", "C", h, "--", sys.executable, "-c", "raise SystemExit(1)", code=1)
        self.assertIn("closure", codes(self.check(self.draft(), publisher=PUBLISHER)))
        self.cli("objective", "C", h, "--", sys.executable, "-c", "assert 7*6 == 42")
        self.assertEqual(self.check(self.draft(), publisher=PUBLISHER)["verdict"], "pass")

    def test_existing_approval_flag_is_insufficient(self):
        self.registry.parent.mkdir()
        self.registry.write_text(
            encode(
                dict(
                    goal="C",
                    nodes={
                        "C": dict(
                            statement=SPEC["statement"], status="proved", reviewer_confirmed=True
                        )
                    },
                )
            )
        )
        self.save()
        self.assertIn("closure", codes(self.check(self.draft(), publisher=PUBLISHER)))

    def test_cli_release_and_review(self):
        (self.root / "spec.json").write_text(encode(SPEC))
        entry = self.cli("add", "spec.json", actor=WRITER)
        self.review(entry["content_hash"])
        for ext in (".md", ".tsv", ".lean"):
            with self.subTest(ext):
                draft, out = "draft" + ext, "final" + ext
                self.cli("draft", "C", "-o", draft)
                table = self.cli("check", draft, "--review")
                self.assertIn("sample (n : Nat)", table)
                self.assertIn("document<br>asserted<br>", table)
                self.assertEqual(self.cli("release", draft, "-o", out)["released"], out)
                self.assertEqual((self.root / out).read_bytes(), (self.root / draft).read_bytes())
                self.assertEqual(self.cli("check", out)["verdict"], "pass")

    def test_cli_rejects_and_does_not_create_destination(self):
        self.save()
        self.cli("draft", "C", "-o", "draft.md")
        draft = self.root / "draft.md"
        draft.write_bytes(draft.read_bytes().replace(b"asserted", b"quoted"))
        rejected = self.cli("release", "draft.md", "-o", "out.md", code=1)
        self.assertIn("stance", codes(rejected))
        self.assertFalse((self.root / "out.md").exists())

    def test_does_not_replace_previous_release(self):
        self.save()
        self.review(ledger.load(self.root)[0]["C"]["content_hash"])
        self.cli("draft", "C", "-o", "draft.tsv")
        destination = self.root / "out.tsv"
        destination.write_text("previous")
        self.cli("release", "draft.tsv", "-o", "out.tsv", code=2)
        self.assertEqual(destination.read_text(), "previous")

    def test_external_self_support_and_explicit_own_result(self):
        self.save()
        self.cli("draft", "C", "-o", "self.md", actor=WRITER)
        result = self.cli("release", "self.md", "-o", "out.md", actor=WRITER, code=2)
        self.assertIn("self_support", codes(result))
        self.assertFalse((self.root / "out.md").exists())
        # A distinct, explicitly owned result preserves conditions and has no source credit.
        self.save(
            dict(
                claim_id="ours",
                kind="proof",
                statement=SPEC["statement"],
                speaker="system",
                stance="asserted",
                conditions=SPEC["conditions"],
                formal=SPEC["formal"],
            )
        )
        h = ledger.load(self.root)[0]["ours"]["content_hash"]
        self.cli("objective", "ours", h, "--", sys.executable, "-c", "assert 1+1==2", actor=WRITER)
        self.cli("draft", "ours", "-o", "own.md", actor=WRITER)
        self.cli("release", "own.md", "-o", "out.md", actor=WRITER)
        output = (self.root / "out.md").read_text()
        for word in ("system", "ours", "positive integer", "/statement"):
            self.assertIn(word, output)
        self.assertNotIn("paper.md", output)

    def test_identity_cannot_be_overridden(self):
        with patch.dict(os.environ, GIT_AUTHOR_EMAIL="engineer.scope@argus.local"):
            self.assertEqual(ledger.actor(None, None), WRITER)
            with self.assertRaises(ValueError):
                ledger.actor("reviewer", "scope")
        with patch.dict(os.environ, GIT_AUTHOR_EMAIL=""):
            with self.assertRaises(ValueError):
                ledger.actor(None, None)
        self.save()
        row = ledger.load(self.root)[0]["C"]
        self.assertEqual(row["creator"], WRITER)
        self.assertIn("+00:00", row["created_at"])
        self.assertIn("cited_by", codes(self.check(self.draft(), publisher=WRITER)))
        with self.assertRaises(ValueError):
            ledger.register(self.root, dict(SPEC, claim_id="other", creator=PUBLISHER), WRITER)

    def test_correct_speaker_stance_and_qualification(self):
        for i, (speaker, stance) in enumerate(
            [
                ("document", "asserted"),
                ("external", "quoted"),
                ("system", "candidate"),
                ("system", "refuted_attempt"),
            ]
        ):
            spec = dict(SPEC, claim_id=f"C{i}", speaker=speaker, stance=stance)
            if speaker == "system":
                del spec["source"]
            self.save(spec)
        for ext in (".md", ".tsv"):
            self.assertEqual(self.check(self.draft(ext), ext)["verdict"], "pass")

    def test_frozen_ledger_tampering_and_revisions(self):
        self.save()
        original = self.draft()
        with self.assertRaises(ValueError):
            ledger.register(self.root, SPEC, WRITER)
        self.save(dict(SPEC, conditions=["n > 2"]), revise=True)
        self.assertEqual(
            len(json.loads(self.registry.read_bytes())["nodes"]["C"]["provenance_history"]), 1
        )
        self.assertTrue({"conditions", "content_hash"} <= codes(self.check(original)))
        self.registry.write_bytes(self.registry.read_bytes().replace(b"asserted", b"quoted"))
        self.assertIn("Invalid content_hash", self.check(original)["reason"])

    def test_unknown_speaker_abstains(self):
        self.save(
            dict(claim_id="U", statement="P", conditions=[], speaker="unknown", stance="candidate")
        )
        result = self.check(self.draft())
        self.assertEqual(result["verdict"], "cannot_verify")
        self.assertIn("speaker", codes(result))

    def test_missing_pin_never_registered(self):
        spec = dict(SPEC)
        del spec["source"]
        result = ledger.register(self.root, spec, WRITER)
        self.assertIn("location", codes(result))
        self.assertFalse(self.registry.exists())

    def test_quote_must_span_the_declared_lines(self):
        for lines, quote in [
            ([1, 4], QUOTE),
            ([2, 3], QUOTE),
            ([3, 4], "For n positive,"),
            ([3, 4], QUOTE.replace("positive", "nonnegative")),
        ]:
            spec = dict(SPEC, source=dict(SPEC["source"], lines=lines, quote=quote))
            self.assertIn("quote", codes(ledger.register(self.root, spec, WRITER)))
        self.save(dict(SPEC, source=dict(SPEC["source"], quote="positive,\nzero")))

    def test_title_and_source_swaps(self):
        self.save()
        draft = self.draft()
        self.source.write_text(SOURCE.replace("A bound", "Different"))
        self.assertTrue({"source_hash", "title"} <= codes(self.check(draft)))
        self.source.write_text(SOURCE.replace("positive", "negative"))
        self.assertTrue({"source_hash", "quote"} <= codes(self.check(draft)))
        self.source.write_text(SOURCE + "Other version\n")
        self.assertIn("source_hash", codes(self.check(draft)))
        self.source.unlink()
        self.assertEqual(self.check(draft)["verdict"], "cannot_verify")

    def test_split_tex_title_requires_direct_include(self):
        paper = self.root / "main.tex"
        (self.root / "part.tex").write_text(QUOTE)
        spec = dict(
            SPEC,
            source=dict(
                path="part.tex",
                lines=[1, 2],
                quote=QUOTE,
                title_path="main.tex",
                title="A bound",
                title_line=1,
            ),
        )
        paper.write_text("\\title{A bound}\n")
        self.assertIn("title_link", codes(ledger.register(self.root, spec, WRITER)))
        paper.write_text("\\title{A bound}\n\\input{part}\n")
        self.save(spec)

    def test_linked_tex_quote_cannot_be_released_under_another_title(self):
        (self.root / "main.tex").write_text("\\title{A bound}\n\\input{part}\n")
        (self.root / "part.tex").write_text(QUOTE + "\n")
        spec = dict(
            SPEC,
            stance="quoted",
            source=dict(
                path="part.tex",
                lines=[1, 2],
                quote=QUOTE,
                title_path="main.tex",
                title="A bound",
                title_line=1,
            ),
        )
        self.save(spec)
        self.cli("draft", "C", "-o", "draft.md")
        self.cli("release", "draft.md", "-o", "correct.md")
        draft = self.root / "draft.md"
        draft.write_bytes(draft.read_bytes().replace(b"A bound", b"A larger bound"))
        result = self.cli("release", "draft.md", "-o", "wrong.md", code=1)
        self.assertIn("title", codes(result))
        self.assertFalse((self.root / "wrong.md").exists())

    def test_system_candidate_cannot_be_released_as_a_document_assertion(self):
        self.state.parent.mkdir()
        self.state.write_text(encode(state_fixture()))
        self.save(
            dict(
                claim_id="C",
                speaker="system",
                stance="candidate",
                conditions=["n > 0"],
                formal=SPEC["formal"],
            )
        )
        self.cli("draft", "C", "-o", "draft.md")
        self.cli("release", "draft.md", "-o", "correct.md")
        draft = self.root / "draft.md"
        text = (
            draft.read_bytes()
            .replace(b" system ", b" document ")
            .replace(b" candidate ", b" asserted ")
        )
        draft.write_bytes(text)
        result = self.cli("release", "draft.md", "-o", "wrong.md", code=1)
        self.assertEqual(codes(result), {"speaker", "stance"})
        self.assertFalse((self.root / "wrong.md").exists())

    def test_no_out_of_project_evidence(self):
        for path in ("../elsewhere", str(self.source.resolve())):
            with self.assertRaises(ValueError):
                ledger.register(
                    self.root, dict(SPEC, source=dict(SPEC["source"], path=path)), WRITER
                )

    def test_field_changes_in_each_row(self):
        self.save()
        self.save(dict(SPEC, claim_id="D"))
        draft = self.draft(".tsv")
        for field, value in [
            ("claim_id", "unknown"),
            ("content_hash", "0" * 64),
            ("title", "Other"),
            ("location", ""),
            ("quote", "something"),
            ("conditions", "[]"),
            ("speaker", "external"),
            ("stance", "quoted"),
            ("statement", "Changed"),
            ("creator", "somebody"),
            ("formal", "null"),
            ("checks", "passed Lean"),
        ]:
            with self.subTest(field):
                cards = list(csv.DictReader(io.StringIO(draft.decode()), delimiter="\t"))
                cards[1][field] = value
                data = io.StringIO()
                writer = csv.DictWriter(data, guard.FIELDS, delimiter="\t", lineterminator="\n")
                writer.writeheader()
                writer.writerows(cards)
                result = self.check(data.getvalue().encode(), ".tsv")
                self.assertEqual(result["items"][0]["verdict"], "pass")
                self.assertEqual(result["items"][1]["verdict"], "fail")
                self.assertIn(field if field != "claim_id" else "unknown_id", codes(result))

    def test_different_valid_claim_id_does_not_transfer_support(self):
        self.save()
        self.save(dict(SPEC, claim_id="D"))
        bad = self.draft().replace(b"## C", b"## D")
        self.assertIn("content_hash", codes(self.check(bad)))

    def test_untracked_heading_text_and_malformed_rows_never_pass(self):
        self.save()
        draft = self.draft()
        for text in (
            draft + b"\nNew author",
            b"# Invented\n" + draft,
            draft + b"\n\n",
            b"# Report\n",
            b"",
            draft.replace(b"## C", b"## F"),
        ):
            self.assertNotEqual(self.check(text)["verdict"], "pass")
        self.assertNotEqual(
            self.check(b"theorem ex : True := trivial\n", ".lean")["verdict"], "pass"
        )

    def test_lean_body_swap_and_undeclared_claims(self):
        self.save()
        draft = self.draft(".lean")
        result = self.check(draft.replace(b"0 < n := h", b"True := trivial"), ".lean")
        self.assertIn("formal_binding", codes(result))
        bad = draft + b"theorem extra : True := trivial\n"
        self.assertIn("unbound_declarations", codes(self.check(bad, ".lean")))
        self.proof.write_text(PROOF.replace("0 < n := h", "True := trivial"))
        self.assertIn("formal_hash", codes(self.check(draft, ".lean")))

    def test_registered_module_still_needs_all_declarations(self):
        self.proof.write_text(PROOF + "theorem extra : True := trivial\n")
        self.save()
        self.assertIn("unbound_declarations", codes(self.check(self.draft(".lean"), ".lean")))
        self.save(dict(SPEC, claim_id="D", formal=dict(path="Proof.lean", declarations=["extra"])))
        self.assertEqual(self.check(self.draft(".lean"), ".lean")["verdict"], "pass")

    def test_one_claim_may_bind_several_declarations(self):
        self.proof.write_text(PROOF + "lemma extra : True := trivial\n")
        self.save(dict(SPEC, formal=dict(path="Proof.lean", declarations=["sample", "extra"])))
        result = self.check(self.draft(".lean"), ".lean")
        self.assertEqual(result["verdict"], "pass")
        comparison = result["items"][0]["review"]["formal_statement"]
        self.assertIn("theorem sample", comparison)
        self.assertIn("lemma extra", comparison)

    def test_lean_free_text_is_untracked(self):
        self.proof.write_text("-- Manuscript X claims this.\n" + PROOF)
        self.save()
        self.assertIn("untracked_comment", codes(self.check(self.draft(".lean"), ".lean")))

    def test_semantics_go_to_reviewer(self):
        self.proof.write_text("theorem sample : True := trivial\n")
        self.save()
        result = self.check(self.draft(".lean"), ".lean")
        self.assertEqual(result["verdict"], "pass")  # Binding only, even though the texts differ.
        review = result["items"][0]["review"]
        self.assertTrue(review["required"])
        self.assertEqual(review["speaker"], SPEC["speaker"])
        self.assertEqual(review["stance"], SPEC["stance"])
        self.assertEqual(review["natural_statement"], SPEC["statement"])
        self.assertEqual(review["quote"], QUOTE)
        self.assertIn("True := trivial", review["formal_statement"])

    def test_legacy_qualifiers_cannot_be_stripped(self):
        for text, codes_expected in [
            ("Candidate shortcut, not a manuscript assertion: P", {"speaker", "stance"}),
            ("EXTERNAL source, not a staged manuscript assertion: P", {"speaker"}),
        ]:
            result = ledger.register(self.root, dict(SPEC, statement=text), WRITER)
            self.assertEqual(result["verdict"], "cannot_verify")
            self.assertTrue(codes_expected <= codes(result))

    def test_current_math_state_only(self):
        state = state_fixture()
        self.state.parent.mkdir()
        self.state.write_text(encode(state))
        spec = dict(SPEC)
        del spec["statement"]
        self.save(spec)
        row = ledger.load(self.root)[0]["C"]
        self.assertEqual(row["math_state"]["evidence"][0]["evidence_id"], "E")
        self.assertEqual(len(row["math_state"]["evidence"]), 1)
        draft = self.draft()
        self.assertEqual(self.check(draft)["verdict"], "pass")
        updated = dict(state["claims"][0], version=2, natural_statement="New claim")
        updated["content_hash"] = math_hash(updated)
        state["claims"].append(updated)
        self.state.write_text(encode(state))
        self.assertTrue({"state_binding", "statement"} <= codes(self.check(draft)))
        self.state.unlink()
        self.assertIn("state_missing", codes(self.check(draft)))

    def test_no_stale_or_unbound_math_state(self):
        self.state.parent.mkdir()
        self.state.write_text(encode(state_fixture()))
        self.proof.write_text("theorem sample : True := trivial\n")
        self.assertIn("formal_binding", codes(ledger.register(self.root, SPEC, WRITER)))
        for field in ("claims", "contexts"):
            bad = state_fixture()
            bad[field][0]["content_hash"] = "bad"
            self.state.write_text(encode(bad))
            with self.assertRaises(ValueError):
                ledger.register(self.root, SPEC, WRITER)

    def test_nonunique_inputs(self):
        self.save()
        draft = self.draft()
        self.registry.write_bytes(self.registry.read_bytes() * 2)
        self.assertEqual(self.check(draft)["verdict"], "cannot_verify")
        (self.root / "duplicate.json").write_text('{"claim_id":"X","claim_id":"Y"}')
        self.assertIn("duplicate JSON key", self.cli("add", "duplicate.json", code=2)["reason"])


if __name__ == "__main__":
    unittest.main()
