#!/usr/bin/env python3
"""Requirement trace gate.

Every acceptance criterion in docs/requirements.yaml must be covered by at least one passing
acceptance test. Tests declare coverage with @pytest.mark.req("R1.1"); the template's conftest
records it as a JUnit property, which this script reads.

Usage: trace_check.py docs/requirements.yaml reports/acceptance.xml [--report out.md] [--only R1.1,R2.3]
Exit 0 when every criterion (or every one named with --only) is covered by a passing test, 1 otherwise.
The factory uses --only while a roadmap is half built; the verifier always checks all criteria.
With --only, a criterion whose tests only error in setup (a fixture needs a page a later task builds,
such as sign-in) is reported as pending and does not fail the gate. A test that runs and fails still
does. Without --only nothing is pending: every criterion needs a passing test.
"""
from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml


def criteria(requirements: Path) -> dict[str, str]:
    data = yaml.safe_load(requirements.read_text()) or {}
    out: dict[str, str] = {}
    for req in data.get("requirements", []):
        for c in req.get("criteria", []):
            cid = str(c["id"])
            if cid in out:
                raise SystemExit(f"duplicate criterion id {cid}")
            out[cid] = str(c.get("text", ""))
    if not out:
        raise SystemExit("no acceptance criteria found in requirements file")
    return out


def coverage(junit: Path) -> tuple[dict[str, list[str]], dict[str, list[str]], dict[str, list[str]]]:
    """Map criterion id -> passing tests, -> failing or skipped tests, and -> tests that errored in
    setup (pytest's JUnit <error message="failed on setup ...">: the test body never ran). A teardown
    error counts as failing: the body ran, and cleanup broke."""
    passed: dict[str, list[str]] = {}
    failed: dict[str, list[str]] = {}
    errored: dict[str, list[str]] = {}
    root = ET.parse(junit).getroot()  # noqa: S314 - expat on Python 3.12 limits entity expansion and resolves no external entities
    for case in root.iter("testcase"):
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        errors = case.findall("error")
        setup_error = bool(errors) and all(e.get("message", "").startswith("failed on setup") for e in errors)
        bad = case.find("failure") is not None or case.find("skipped") is not None or (errors and not setup_error)
        err = setup_error
        bucket = failed if bad else errored if err else passed
        for prop in case.iter("property"):
            if prop.get("name") == "req":
                for cid in str(prop.get("value", "")).split(","):
                    bucket.setdefault(cid.strip(), []).append(name)
    return passed, failed, errored


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("requirements", type=Path)
    ap.add_argument("junit", type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--only", default="", help="comma-separated criterion ids to check")
    a = ap.parse_args(argv)
    crit = all_crit = criteria(a.requirements)
    if a.only:
        wanted = [c.strip() for c in a.only.split(",") if c.strip()]
        unknown_only = [c for c in wanted if c not in crit]
        if unknown_only:
            raise SystemExit(f"--only names unknown criteria: {', '.join(unknown_only)}")
        crit = {c: crit[c] for c in wanted}
    passed, failed, errored = coverage(a.junit)
    lines = ["| Criterion | Text | Status | Tests |", "|---|---|---|---|"]
    missing, pending = [], []
    for cid, text in crit.items():
        text = text.replace("|", "/")
        if cid in passed and cid not in failed and cid not in errored:
            lines.append(f"| {cid} | {text} | covered | {', '.join(passed[cid])} |")
        elif a.only and cid in errored and cid not in failed and cid not in passed:
            pending.append(cid)
            lines.append(f"| {cid} | {text} | pending (setup error) | {', '.join(errored[cid])} |")
        else:
            missing.append(cid)
            why = "failing" if cid in failed or cid in errored else "no test"
            lines.append(f"| {cid} | {text} | {why} | {', '.join(failed.get(cid, []) + errored.get(cid, []))} |")
    unknown = sorted((set(passed) | set(failed) | set(errored)) - set(all_crit))
    summary = f"{len(crit) - len(missing) - len(pending)} of {len(crit)} criteria covered by passing tests"
    if pending:
        summary += f"; {len(pending)} pending, their tests error in setup: {', '.join(pending)}"
    if unknown:
        summary += f"; tests reference unknown criteria: {', '.join(unknown)}"
    report = f"# Requirement trace\n\n{summary}\n\n" + "\n".join(lines) + "\n"
    if a.report:
        a.report.write_text(report)
    print(summary)
    return 0 if not missing and not unknown else 1


if __name__ == "__main__":
    sys.exit(main())
