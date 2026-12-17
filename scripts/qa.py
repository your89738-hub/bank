#!/usr/bin/env python3
"""Run the local OpenFlow AI quality gates documented in docs/QA.md.

The checks mirror .github/workflows/ci.yml: tracked-secret/artifact hygiene, Ruff
for every Python component, pytest with a coverage floor for backend, AI engine and
RPA adapter, and the frontend unit tests, production build and mocked Playwright E2E.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COVERAGE_FLOOR = "80"
FORBIDDEN_SUFFIXES = {".pem", ".key", ".p12", ".pfx"}
FORBIDDEN_DIRECTORIES = {
    "playwright-report",
    "test-results",
    "blob-report",
    "htmlcov",
}
FORBIDDEN_PREFIXES = (
    "rpa/screenshots/",
    "rpa/traces/",
    "backend/var/",
    "uploads/",
)


def _forbidden_tracked_path(path: str) -> bool:
    relative = Path(path)
    name = relative.name
    if name == ".env" or (name.startswith(".env.") and not name.endswith(".example")):
        return True
    if name == "selectors.json":
        return True
    if relative.suffix.lower() in FORBIDDEN_SUFFIXES:
        return True
    if name.startswith(".coverage"):
        return True
    if any(part in FORBIDDEN_DIRECTORIES for part in relative.parts):
        return True
    return path.startswith(FORBIDDEN_PREFIXES)


def _check_tracked_files() -> list[str]:
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        return [f"git ls-files could not run: {type(exc).__name__}"]
    if result.returncode != 0:
        return [f"git ls-files failed with exit code {result.returncode}"]
    tracked = [entry for entry in result.stdout.split("\0") if entry]
    return sorted(path for path in tracked if _forbidden_tracked_path(path))


def _display_cwd(cwd: Path) -> str:
    try:
        relative = cwd.relative_to(ROOT)
    except ValueError:
        return str(cwd)
    return str(relative) if str(relative) != "." else "."


def _run(name: str, command: Sequence[str], cwd: Path = ROOT) -> bool:
    print(f"\n[qa] {name}")
    print(f"     {' '.join(command)}  (cwd: {_display_cwd(cwd)})")
    completed = subprocess.run(list(command), cwd=cwd, check=False)
    if completed.returncode != 0:
        print(f"[qa] FAIL {name} (exit {completed.returncode})")
        return False
    print(f"[qa] PASS {name}")
    return True


def _ruff_command() -> list[str]:
    executable = Path(sys.executable).parent / ("ruff.exe" if os.name == "nt" else "ruff")
    if executable.is_file():
        return [str(executable)]
    found = shutil.which("ruff")
    if found:
        return [found]
    return [sys.executable, "-m", "ruff"]


def _npm_command() -> list[str] | None:
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
    if npm is None:
        return None
    if os.name == "nt" and npm.lower().endswith((".cmd", ".bat")):
        return [os.environ.get("COMSPEC", "cmd"), "/c", npm]
    return [npm]


def _pytest_command(*coverage_targets: str) -> list[str]:
    command = [sys.executable, "-m", "pytest", "-q"]
    for target in coverage_targets:
        command.extend(["--cov", target])
    command.extend(
        [
            "--cov-report=term-missing",
            f"--cov-fail-under={COVERAGE_FLOOR}",
        ]
    )
    return command


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-e2e",
        action="store_true",
        help="skip the mocked Playwright E2E gate (unit tests and build still run)",
    )
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="skip all frontend checks (used by the Python CI job)",
    )
    parser.add_argument(
        "--python-only",
        action="store_true",
        help="alias for --skip-frontend",
    )
    args = parser.parse_args(argv)
    skip_frontend = args.skip_frontend or args.python_only

    failures: list[str] = []
    passed = 0

    print("[qa] tracked secret and artifact hygiene")
    forbidden = _check_tracked_files()
    if forbidden:
        print("[qa] FAIL tracked files that must never be committed:")
        for path in forbidden:
            print(f"     - {path}")
        failures.append("tracked-file hygiene")
    else:
        print("[qa] PASS tracked-file hygiene")
        passed += 1

    ruff = _ruff_command()
    python_checks: list[tuple[str, list[str], Path]] = [
        ("ruff backend", [*ruff, "check", "app", "tests"], ROOT / "backend"),
        ("ruff ai-engine", [*ruff, "check", "."], ROOT / "ai-engine"),
        ("ruff rpa", [*ruff, "check", "."], ROOT / "rpa"),
        ("ruff scripts", [*ruff, "check", "."], ROOT / "scripts"),
    ]

    coverage_ready = importlib.util.find_spec("pytest_cov") is not None
    if coverage_ready:
        python_checks.extend(
            [
                (
                    "pytest backend (coverage >= 80%)",
                    _pytest_command("app"),
                    ROOT / "backend",
                ),
                (
                    "pytest ai-engine (coverage >= 80%)",
                    _pytest_command("pipeline"),
                    ROOT / "ai-engine",
                ),
                (
                    "pytest rpa (bank_portal coverage >= 80%)",
                    [*_pytest_command("bank_portal"), "tests"],
                    ROOT / "rpa",
                ),
            ]
        )
    else:
        print(
            "\n[qa] FAIL pytest-cov is not installed; run scripts/setup.ps1 or "
            "pip install -e \"backend[dev]\""
        )
        failures.append("pytest-cov availability")

    for name, command, cwd in python_checks:
        if _run(name, command, cwd):
            passed += 1
        else:
            failures.append(name)

    if not skip_frontend:
        npm = _npm_command()
        if npm is None:
            print("\n[qa] FAIL npm is not available on PATH")
            failures.append("frontend toolchain")
        else:
            frontend = ROOT / "frontend"
            checks: list[tuple[str, list[str]]] = [
                ("frontend unit tests (vitest)", [*npm, "test"]),
                ("frontend production build", [*npm, "run", "build"]),
            ]
            if not args.skip_e2e:
                checks.append(("frontend mocked E2E (playwright)", [*npm, "run", "test:e2e"]))
            for name, command in checks:
                if _run(name, command, frontend):
                    passed += 1
                else:
                    failures.append(name)

    print("\n[qa] summary")
    if failures:
        print(f"[qa] {passed} passed, {len(failures)} failed: {', '.join(failures)}")
        return 1
    print(f"[qa] all {passed} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
