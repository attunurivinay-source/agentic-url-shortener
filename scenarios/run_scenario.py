#!/usr/bin/env python3
"""Run one assignment scenario end-to-end in a scratch directory.

Steps:
  1. Materialise the scenario's base state into scenarios/output/<name>/work
     (``git archive <base_ref>`` — the repo history holds one commit per
     scenario output, so the base is always a real, reviewed state).
  2. Run the orchestrator CLI against that work dir (auto-approve by
     default; pass --interactive for real human gates).
  3. Verify the end state matches the scenario's verify ref exactly
     (``git archive <verify_ref> shortener`` vs the work dir).

Usage (from the repo root):
    .venv/bin/python scenarios/run_scenario.py brownfield
    .venv/bin/python scenarios/run_scenario.py ambiguous --interactive
    .venv/bin/python scenarios/run_scenario.py greenfield --keep
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "orchestrator"))

from orchestrator.scenarios import SCENARIOS  # noqa: E402


@contextmanager
def _scenario_lock(scenario_name: str):
    """Prevent concurrent runs from rebuilding the same scenario directories."""
    identity = f"{REPO_ROOT.resolve()}:{scenario_name}".encode()
    lock_name = hashlib.sha256(identity).hexdigest()
    lock_path = Path(tempfile.gettempdir()) / f"agentic-url-shortener-{lock_name}.lock"
    lock_file = lock_path.open("a+b")
    locked = False
    try:
        if os.name == "nt":
            import msvcrt
            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            try:
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError(
                    f"scenario {scenario_name!r} is already running; "
                    "let it finish or stop it with Ctrl+C before starting another") from exc
        else:
            import fcntl
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError(
                    f"scenario {scenario_name!r} is already running; "
                    "let it finish or stop it with Ctrl+C before starting another") from exc
        locked = True
        yield
    finally:
        if locked:
            if os.name == "nt":
                import msvcrt
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        lock_file.close()


def _tools_env() -> dict:
    """This VM's persistent toolchain lives under ~/workspace/tools (the
    sandbox wipes /opt and apt installs on restart). Prepend it to PATH so
    `mvn`/`java` resolve even when the shell does not have them."""
    import os
    env = dict(os.environ)
    maven_home = env.get("MAVEN_HOME") or env.get("M2_HOME")
    maven_bin = Path(maven_home) / "bin" if maven_home else None
    jdk_home = env.get("JAVA_HOME")
    jdk_bin = Path(jdk_home) / "bin" if jdk_home else None
    tools = Path.home() / "workspace" / "tools"
    if not maven_bin or not maven_bin.exists():
        candidate = tools / "apache-maven-3.9.9" / "bin"
        maven_bin = candidate if candidate.exists() else None
    if not jdk_bin or not jdk_bin.exists():
        candidate = tools / "jdk-17" / "bin"
        if candidate.exists():
            jdk_bin = candidate
            env["JAVA_HOME"] = str(tools / "jdk-17")
    prepend = [str(path) for path in (maven_bin, jdk_bin) if path and path.exists()]
    if prepend:
        env["PATH"] = os.pathsep.join(prepend + [env.get("PATH", "")])
    return env


def _run(cmd, **kwargs):
    print("+", " ".join(str(c) for c in cmd))
    return subprocess.run(cmd, **kwargs)


def _directory_differences(left: Path, right: Path) -> list[str]:
    """Return relative paths whose contents differ, ignoring generated data."""
    def files_under(root: Path) -> dict[Path, Path]:
        return {
            path.relative_to(root): path
            for path in root.rglob("*")
            if path.is_file()
            and not {"data", "target"}.intersection(path.relative_to(root).parts)
        }

    left_files = files_under(left)
    right_files = files_under(right)
    differences = [str(path) for path in left_files.keys() - right_files.keys()]
    differences.extend(str(path) for path in right_files.keys() - left_files.keys())
    differences.extend(
        str(path) for path in left_files.keys() & right_files.keys()
        if left_files[path].read_bytes() != right_files[path].read_bytes()
    )
    return sorted(differences)


def _git_archive(ref: str, dest: Path, paths: list[str] | None = None) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    cmd = ["git", "-C", str(REPO_ROOT), "archive", ref]
    if paths:
        cmd += ["--"] + paths
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(f"git archive {ref} failed: "
                           f"{proc.stderr.decode(errors='replace')[:500]}")
    import io
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as tar:
        tar.extractall(path=dest)


def _run_scenario(args) -> int:
    scenario = SCENARIOS[args.scenario]
    out_dir = REPO_ROOT / "scenarios" / "output" / args.scenario
    work_dir = out_dir / "work"
    run_dir = out_dir / "run"
    verify_dir = out_dir / "verify"

    print(f"=== scenario: {args.scenario} — {scenario['title']} ===")
    for d in (work_dir, verify_dir):
        if d.exists():
            shutil.rmtree(d)
    _git_archive(scenario["base_ref"], work_dir)
    _git_archive(scenario["verify_ref"], verify_dir, ["shortener"])

    cmd = [sys.executable, "-m", "orchestrator.run",
           "--scenario", args.scenario,
           "--work-dir", str(work_dir),
           "--port", str(scenario["port"]),
           "--run-dir", str(run_dir),
           "--repo-root", str(REPO_ROOT)]
    if not args.interactive:
        cmd.append("--auto-approve")
    env = {"PYTHONPATH": str(REPO_ROOT / "orchestrator")}
    full_env = dict(_tools_env(), **env)
    result = _run(cmd, cwd=str(REPO_ROOT), env=full_env)
    if result.returncode != 0:
        return result.returncode

    # Verify: the work dir's shortener must match the verify ref exactly.
    differences = _directory_differences(
        work_dir / "shortener", verify_dir / "shortener")
    if not differences:
        print("VERIFY OK: work-dir shortener matches the expected end state")
    else:
        print("VERIFY FAILED: work-dir shortener differs from expected end state")
        print("\n".join(differences[:100]))
        return 1

    if not args.keep:
        shutil.rmtree(work_dir)
        shutil.rmtree(verify_dir)
    print(f"artifacts: {run_dir}")
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description="Run one assignment scenario")
    parser.add_argument("scenario", choices=list(SCENARIOS))
    parser.add_argument("--interactive", action="store_true",
                        help="real human approval gates instead of auto-approve")
    parser.add_argument("--keep", action="store_true",
                        help="keep the scratch work dir afterwards")
    args = parser.parse_args()
    try:
        with _scenario_lock(args.scenario):
            return _run_scenario(args)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
