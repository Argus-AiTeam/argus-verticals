---
name: math_counterexample
description: "For a fixed mathematical goal, verify and deliver the exact proof or counterexample, including in Lean 4. New or publishable claims need independent novelty review."
version: 0.2.3
verify: verify.py
verify_env: LEAN_PATH
targets: "standalone Lean proofs. Set statement to the fully qualified target name, or comma-separated names when the user permits either. Set source to the original Lean input and artifact to the requested result."
checkpoint: "If a full proof is within a few concrete steps, complete it now. Otherwise end this attempt while there is room for another. Save working lemmas, then hand to yourself (to=engineer) with a compact cumulative note on verified facts, files, dead ends and a genuinely different next route. This restarts the same Engineer, with no new agent. Do not return an open target to the giver."
finish: "Use the remaining allowance on the most promising concrete proof. Save each repair immediately. Prioritize checking the full target and handing it back over exploring or writing explanations. If the next request may be the last, leave the strongest honest artifact and identify any precise gap."
attempts: "Start with the exact formal statement. Test the cheapest obstruction, then pursue the strongest route. Save compiling helpers as you go. For bounded work read the fixed-goal strategy in SKILL.md. If a route stalls with budget left, hand to yourself for a fresh approach with a cumulative note on checked lemmas and dead ends. Keep solving until verified or the limit binds. Check the final file with Lean and inspect its axioms. Send it to the giver. Argus runs the full independent verifier automatically, so avoid repeating that export yourself."
---

# Proofs and counterexamples

Use the requested result to decide when to finish. A request for a new proof, a stronger result or a publishable contribution always needs the research review below, even when the statement is fixed.

## Fixed goal

For a specified proof, refutation or construction, one Engineer can usually solve and check it directly. Work in the requested artifact. Unless requested, skip campaign notes, proof graphs and novelty searches. Check any external result you rely on, including its hypotheses.

- Keep the target, definitions, assumptions and quantifiers unchanged. A witness must meet every condition. Finite tests alone cannot establish a universal claim over an infinite domain.
- For standalone Lean, the dispatcher selects this pack as the checker. Give the exact theorem name from the request, the original source path, and the result path. The checker uses the original declarations, including single-line headers ending in `:= by ...` in the request. For Lean, compile the final source in the project environment. Check the target declaration and inspect its dependencies with `#print axioms`. Even a successful compile may hide a hole (`sorry`, `admit`) or an unauthorized axiom. Recheck after edits.
- When the check settles the exact request, hand the result and evidence back to the task's sender. Use a Reviewer for any material judgment left, such as whether a translation is faithful, or when requested. Return work for a specific gap and say what would resolve it. If verification is missing, say what remains open.

## Research

For claims of novelty or publishability, the Reviewer must compare the contribution with the closest primary sources and assess its significance independently. A compiler cannot establish novelty. In a [continuous counterexample campaign](special_prompts/30-continuous-counterexample-search.md), an excluded route alone leaves the campaign open.

- **Scope:** Freeze the exact mathematical statement, quantifiers, normalizations, and objective mode (`targeted` vs. `exploratory`), and record known primary-source theorems and failed routes.
- **Solve:** Construct explicit witnesses, exact symbolic/rational certificates (using Jacobian or standalone exact verifiers), or formal Lean 4 proofs, and maintain the directed dependency graph in `research/PROOF_GRAPH.json`.
- **Review:** Independently replay every computational certificate, verify primary-source proposition alignment, and check that `research/PROOF_GRAPH.json` has zero unproved blocking nodes on the goal path.

## Research graph checks

For reports, tables and Lean releases, use the [provenance guard](provenance/README.md). Register sources when read, send `guard.py check --review` with the frozen draft to the Reviewer, and deliver only the file written by `guard.py release`. If attribution fails, correct the evidence or register a separate, explicitly system-owned result.

```sh
python3 '<this folder>/proof_graph_check.py' check --project-root .
python3 '<this folder>/proof_graph_check.py' gap --project-root .
```

### Bounded attempts

If the user sets limits, budget across the whole task, including compilation, the final independent check and reporting. The first plausible route can fail. Inspect definitions for degeneracies and test small or extreme cases, symmetry and the negation when allowed. Decide what would distinguish the routes, then prove the useful intermediate facts in Lean early. Locate the exact library signatures locally. Test related fragments together and fix the earliest real error first.

Protect useful progress in the workspace. Keep the best candidate in the requested file, isolate experiments and save checked helper lemmas separately if needed. Use the remaining allowance to finish a promising proof. When a major obstruction survives a serious attempt, switch methods while there is still time to implement another. Budget reminders mark opportunities to do this. A new strategy should change the mathematical reduction or direction, beyond changing tactics for the same stuck goal. For a checked task with explicit limits, a hand-off to yourself starts a fresh session on the same task. In that letter carry forward the checked lemmas and paths, counterexamples, specific dead ends and what a distinct approach could try. No additional agent is needed. Do not spend the whole allowance on planning, repeated tactics or commentary.

On a successful check, deliver immediately. An isolated failed approach or an unproved draft is no reason to end early. When little allowance remains, concentrate on completing the shortest viable path and save each repair. If verification is impossible, identify the exact remaining obligation and report it as unestablished. Never present an unchecked file as a proof.

## Independent acceptance

[verify.py](verify.py) needs Linux, Bubblewrap, prlimit, Python 3 and a direct Lean 4.36 toolchain on PATH including leanexport and lake. Set LEAN_PATH on the host to trusted, read-only, absolute library directories. Keep workspace and agent-writable libraries out of it. The checker isolates each source and compares their exports in a third sandbox. It permits only propext, Classical.choice and Quot.sound. It checks one named theorem or any one of the explicitly permitted alternatives. It cannot certify translation, novelty, multiple required conclusions, stricter axiom policies or imports from the work in progress. Separate distinct obligations and send remaining judgments for independent review. Missing inputs, unsupported tools or an inconclusive comparison leave the proof unestablished.

## Needs

Python 3.11+; `proof_graph_check.py` uses only the Python standard library. Optional tools used by campaigns include Jacobian (`jacobian` CLI / `jacobian-mcp`) for exact symbolic/LP/SMT/integer-matrix certificates and Lean 4 (`lake` / `lean`) for formal proof verification.

## Research role references

This pack supplies the graph checker. Use the Python framework commands in these references only if the project provides them.

- manager: [math-research-manager.md](skills/manager/math-research-manager.md)
- planner: [math-research-planning.md](skills/planner/math-research-planning.md)
- engineer: [math-research-execution.md](skills/engineer/math-research-execution.md)
- reviewer: [math-research-review.md](skills/reviewer/math-research-review.md)

## Supporting files

- [LICENSE](LICENSE)
- [proof_graph.py](proof_graph.py)
- [proof_graph_check.py](proof_graph_check.py)
