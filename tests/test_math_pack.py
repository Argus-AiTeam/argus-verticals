"""Exercise the instructions and checker available in a standalone store install."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PACKS = Path(__file__).resolve().parents[1] / "packs"
NAME = "math_counterexample"


@pytest.fixture
def installed(tmp_path: Path) -> Path:
    catalog = json.loads((PACKS / "catalog.json").read_text(encoding="utf-8"))
    package = next(p for p in catalog["packs"] if p["name"] == NAME)
    dest = tmp_path / NAME
    for entry in package["files"]:
        path = Path(entry["path"])
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PACKS / NAME / path, dest / path)
    return dest


def test_fixed_proof_can_finish_from_the_pack_entry(installed: Path) -> None:
    text = (installed / "SKILL.md").read_text(encoding="utf-8")
    summary = next(line for line in text.splitlines() if line.startswith("description:"))
    assert "fixed" in summary and "independent novelty review" in summary
    goal = text.partition("## Fixed goal\n")[2].partition("\n## ")[0]
    assert "unchanged" in goal and "#print axioms" in goal and "sorry" in goal
    assert "hand the result and evidence back" in goal and "Reviewer" in goal
    assert "skip campaign notes, proof graphs and novelty searches" in goal
    assert "PROOF_GRAPH" not in goal and "argus_skill" not in goal


def test_research_still_requires_independent_evidence(installed: Path, tmp_path: Path) -> None:
    text = (installed / "SKILL.md").read_text(encoding="utf-8")
    research = text.partition("## Research\n")[2]
    assert "always needs the research review" in text.partition("## Fixed goal")[0]
    assert "Reviewer must compare" in research and "primary sources" in research and "significance" in research
    campaign = Path("special_prompts/30-continuous-counterexample-search.md")
    assert f"]({campaign.as_posix()})" in research
    rules = (installed / campaign).read_text(encoding="utf-8")
    assert 'novelty_status="verified_new"' in rules and "independent Reviewer replay" in rules

    # Even a graph with no open nodes fails if its only proof lacks independent confirmation.
    graph = tmp_path / "research" / "PROOF_GRAPH.json"
    graph.parent.mkdir()
    graph.write_text(json.dumps({"goal": "G", "nodes": {"G": {"status": "proved"}}}), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(installed / "proof_graph_check.py"), "check", "--project-root", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert result.returncode == 2
    assert "without reviewer confirmation" in result.stderr


def test_target_comes_from_assignment_and_original_input(installed: Path) -> None:
    import runpy

    reference = runpy.run_path(str(installed / "verify.py"))["reference"]
    before = "def P : Prop := True"
    request = "theorem pos : P := by ...\ntheorem neg : ¬ P := by ..."
    source, targets = reference(request, before, "pos, neg")
    assert targets == ["pos", "neg"]
    assert source.startswith(before)
    assert "theorem pos : P := by sorry" in source and "theorem neg : ¬ P" in source
    with pytest.raises(ValueError, match="original request"):
        reference(request, before, "helper")
    with pytest.raises(ValueError, match="No original"):
        reference("Show helper", before, "helper")
    original = "namespace A\ntheorem target : True := by sorry\nend A"
    assert reference("Prove A.target.", original, "A.target") == (original, ["A.target"])


@pytest.mark.parametrize(
    ("body", "accepted"),
    [
        ("theorem result : P := by intro n; rfl", True),
        ("theorem result : P := by sorry", False),
        ("theorem result : True := by trivial", False),
        ("axiom fake : P\ntheorem result : P := fake", False),
        ("theorem other : P := by intro n; rfl", False),
    ],
)
def test_lean_acceptance(installed: Path, body: str, accepted: bool) -> None:
    if not all(shutil.which(tool) for tool in ("leanexport", "lean", "lake", "bwrap")):
        pytest.skip("Requires a standalone Lean toolchain and Bubblewrap")
    source = "def P : Prop := ∀ n : Nat, n = n\n"
    job = dict(
        request="theorem result : P := by ...",
        input=source,
        statement="result",
        candidate=source + body + "\n",
    )
    result = subprocess.run(
        [sys.executable, "-I", str(installed / "verify.py")],
        input=json.dumps(job), text=True, capture_output=True, timeout=360,
    )
    assert (result.returncode == 0) == accepted, result.stdout + result.stderr
    assert result.stdout.startswith("PASS result") == accepted
