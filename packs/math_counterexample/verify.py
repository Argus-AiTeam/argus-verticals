"""Verify a standalone Lean theorem against the assigned input in separate namespaces."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

AXIOMS = ["propext", "Classical.choice", "Quot.sound"]
# Lake/CLI/Check.lean, builtinTargets and primitiveTargets in Lean 4.36.
BUILTINS = """Quot Quot.mk Quot.lift Quot.ind Nat.add Nat.sub Nat.mul Nat.pow
Nat.gcd Nat.div Nat.mod Nat.beq Nat.ble Nat.land Nat.lor Nat.xor Nat.shiftLeft
Nat.shiftRight String.ofList Char.ofNat List eagerReduce Nat String String.mk Char
optParam autoParam semiOutParam outParam""".split()


def reference(request, source, selector):
    """Select declarations from original inputs only. Never copy a type from the answer."""
    names = list(dict.fromkeys(selector.replace(",", " ").split()))
    if not names:
        raise ValueError("No assigned theorem")
    for name in names:
        if not re.fullmatch(r"[\w']+(?:\.[\w']+)*", name):
            raise ValueError("Use fully qualified declaration names")
        if not re.search(r"(?<![\w.'])" + re.escape(name) + r"(?![\w']|\.[\w'])", request):
            raise ValueError(f"Target {name} must be named in the original request")
        # A supplied header may use an ellipsis for the proof. Only a whole, literal
        # declaration in the operator's text can extend the frozen source.
        header = re.search(
            r"(?m)^[ \t]*((?:theorem|lemma)\s+" + re.escape(name)
            + r"[ \t:][^\n]*?:=)[ \t]*(?:by\s+)?(?:\.\.\.|…|sorry|admit)[ \t]*$",
            request,
        )
        if header:
            source += "\n\n" + header[1] + " by sorry\n"
        elif not re.search(
            r"(?m)^\s*(?:theorem|lemma)\s+(?:[\w']+\.)*"
            + re.escape(name.split(".")[-1]) + r"(?![\w'])", source
        ):
            raise ValueError(f"No original theorem declaration for {name}")
    return source, names


def sandbox():
    """Only system libraries, the host toolchain and explicit Lean import roots are visible."""
    lean = shutil.which("lean")
    if not lean or not shutil.which("bwrap"):
        raise ValueError("Need a Lean distribution and Bubblewrap on PATH")
    tools = Path(lean).resolve().parent.parent
    for tool in ("lean", "leanexport", "lake"):
        if not (tools / "bin" / tool).is_file():
            raise ValueError(f"Missing {tool} in the Lean distribution")
    args = [
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
        "--dir", "/home", "--dir", "/root", "--dir", "/run/user", "--dir", "/var",
        "--ro-bind", str(tools), "/toolchain",
        "--setenv", "PATH", "/toolchain/bin:/usr/bin", "--setenv", "HOME", "/tmp",
        "--setenv", "LANG", "C.UTF-8", "--setenv", "LEAN_NUM_THREADS", "1",
    ]
    for part in ("bin", "lib", "lib64", "share"):
        path = Path("/usr") / part
        if path.exists():
            args.extend(["--ro-bind", str(path), str(path)])
            if part != "share":
                args.extend(["--symlink", "usr/" + part, "/" + part])
    which = Path("/etc/alternatives/which")
    if which.is_symlink() and which.resolve().is_relative_to("/usr/bin"):
        args.extend(["--symlink", str(which.resolve()), str(which)])
    imports = []
    for root in filter(None, os.environ.get("LEAN_PATH", "").split(os.pathsep)):
        if not Path(root).is_absolute() or not Path(root).is_dir():
            raise ValueError("LEAN_PATH must contain trusted absolute directories")
        imports.append(f"/imports/{len(imports)}")
        args.extend(["--ro-bind", str(Path(root).resolve()), imports[-1]])
    return args + ["--setenv", "LEAN_PATH", ":".join(imports)]


def check(job):
    source, names = reference(job["request"], job.get("input", ""), job["statement"])
    names.sort(key=lambda name: name.split(".")[-1] not in job["candidate"])
    isolation = sandbox()
    until = time.monotonic() + 300
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)

        def run(files, command, output):
            args = isolation.copy()
            for file in files:
                args += ["--ro-bind", str(root / file), "/src/" + file]
            args += ["--chdir", "/src", "--", "prlimit", "--core=0",
                     "--fsize=1073741824", "--", *command]
            with (root / output).open("wb") as out, (root / "log").open("wb") as log:
                result = subprocess.run(
                    args, stdin=subprocess.DEVNULL, stdout=out, stderr=log,
                    timeout=max(0, until - time.monotonic()), check=False,
                )
            if result.returncode:
                with (root / "log").open("rb") as stream:
                    detail = stream.read(2048).decode(errors="replace")
                if output == "comparison":
                    with (root / output).open("rb") as stream:
                        detail += stream.read(2048).decode(errors="replace")
                return detail.strip() or f"exit {result.returncode}"
            return ""

        def export(module, target):
            return run(
                [module + ".lean"],
                ["/bin/bash", "-ec",
                 'lean -j1 -o "/tmp/$1.olean" "$1.lean" >&2\n'
                 'export LEAN_PATH="/tmp:$LEAN_PATH"\nexec leanexport "$@"',
                 "export", module, "--", target, *AXIOMS, *BUILTINS],
                module + ".ndjson",
            )

        (root / "Reference.lean").write_text(source, encoding="utf-8")
        (root / "Candidate.lean").write_text(job["candidate"], encoding="utf-8")
        failures = []
        for name in names:
            failure = export("Candidate", name) or export("Reference", name)
            if not failure:
                config = dict(challenge_module="Reference", solution_module="Candidate",
                              theorem_names=[name], permitted_axioms=AXIOMS)
                (root / "config.json").write_text(json.dumps(config))
                failure = run(
                    ["config.json", "Reference.ndjson", "Candidate.ndjson"],
                    ["lake", "comparator", "--config", "config.json",
                     "--challenge-from-export", "Reference.ndjson",
                     "--solution-from-export", "Candidate.ndjson"],
                    "comparison",
                )
            if not failure:
                return name
            failures.append(f"{name}: {failure}")
        raise ValueError("\n".join(failures))


if __name__ == "__main__":
    try:
        print("PASS " + check(json.load(sys.stdin)))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print("Could not verify the assigned theorem.", exc)
        sys.exit(1)
