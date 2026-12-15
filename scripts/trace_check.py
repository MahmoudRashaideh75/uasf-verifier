#!/usr/bin/env python3
"""Requirement trace gate.

Every acceptance criterion in docs/requirements.yaml must be covered by at least one passing
acceptance test. Tests declare coverage with @pytest.mark.req("R1.1"); the template's conftest
records it as a JUnit property, which this script reads.

Usage: trace_check.py docs/requirements.yaml reports/acceptance.xml [--report out.md] [--json out.json]
                      [--only R1.1,R2.3 [--must R1.1]]
Exit 0 when every criterion (or every one named with --only) is covered by a passing test, 1 otherwise.
The factory uses --only while a roadmap is half built; the verifier always checks all criteria.
With --must (the factory, while a roadmap is half built), only the criteria named there must be
covered: the ones that already passed after an earlier task, so a regression fails the task. Other
--only criteria that are not covered yet are reported as pending: their frozen tests may need pages a
later task builds. Without --must, --only criteria must all be covered, except that a criterion whose
tests only error in setup is pending. Without --only nothing is pending: every criterion needs a
passing test (the factory's final gate and the verifier).
"""
from __future__ import annotations

import argparse
import json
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


def repeat_safe(requirements: Path) -> set[str]:
    """Criteria with repeat_safe: true: an action that must take effect once however often it is sent."""
    data = yaml.safe_load(requirements.read_text()) or {}
    return {str(c["id"]) for r in data.get("requirements", []) for c in r.get("criteria", []) if c.get("repeat_safe") is True}


def repeat_tested(junit: Path) -> set[str]:
    """Criteria with a passing test that carries the repeat_safe mark (recorded by the template's conftest)."""
    out: set[str] = set()
    root = ET.parse(junit).getroot()  # noqa: S314 - as in coverage()
    for case in root.iter("testcase"):
        if any(case.find(t) is not None for t in ("failure", "error", "skipped")):
            continue
        props = list(case.iter("property"))
        if any(p.get("name") == "repeat_safe" and p.get("value") == "1" for p in props):
            out |= {c.strip() for p in props if p.get("name") == "req"
                    for c in str(p.get("value", "")).split(",") if c.strip()}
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


def failure_details(junit: Path, tests: list[str], limit: int = 3, lines: int = 40) -> str:
    """The failure text pytest recorded for the first few of these tests, so whoever fixes a failing
    criterion sees why its own tests failed, not the first failure of some other, pending test."""
    wanted, out = set(tests), []
    root = ET.parse(junit).getroot()  # noqa: S314 - as in coverage()
    for case in root.iter("testcase"):
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        if name not in wanted:
            continue
        for el in [*case.findall("failure"), *case.findall("error")]:
            body = "\n".join((el.text or el.get("message", "")).strip().splitlines()[:lines])
            out.append(f"== {name}\n{body}")
            break
        if len(out) >= limit:
            break
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("requirements", type=Path)
    ap.add_argument("junit", type=Path)
    ap.add_argument("--report", type=Path)
    ap.add_argument("--only", default="", help="comma-separated criterion ids to check")
    ap.add_argument("--must", default=None, help="with --only: the ids that must be covered; the rest may be pending")
    ap.add_argument("--json", type=Path, help="write covered, pending and missing ids here")
    a = ap.parse_args(argv)
    crit = all_crit = criteria(a.requirements)
    if a.only:
        wanted = [c.strip() for c in a.only.split(",") if c.strip()]
        unknown_only = [c for c in wanted if c not in crit]
        if unknown_only:
            raise SystemExit(f"--only names unknown criteria: {', '.join(unknown_only)}")
        crit = {c: crit[c] for c in wanted}
    must = None if a.must is None else {c.strip() for c in a.must.split(",") if c.strip()}
    passed, failed, errored = coverage(a.junit)
    # Without --only (the verifier, the factory's final gate) an action that must not happen twice needs a
    # passing test that sends it again; passing tests that send it once do not cover it.
    if not a.only:
        safe = repeat_tested(a.junit)
        for cid in repeat_safe(a.requirements) - safe:
            if cid in passed:
                failed.setdefault(cid, []).append("(no passing @pytest.mark.repeat_safe test)")
    lines = ["| Criterion | Text | Status | Tests |", "|---|---|---|---|"]
    missing, pending = [], []
    for cid, text in crit.items():
        text = text.replace("|", "/")
        if cid in passed and cid not in failed and cid not in errored:
            lines.append(f"| {cid} | {text} | covered | {', '.join(passed[cid])} |")
        elif a.only and must is not None and cid not in must:
            pending.append(cid)
            tests = failed.get(cid, []) + errored.get(cid, [])
            lines.append(f"| {cid} | {text} | pending (not passing yet) | {', '.join(tests)} |")
        elif a.only and must is None and cid in errored and cid not in failed and cid not in passed:
            pending.append(cid)
            lines.append(f"| {cid} | {text} | pending (setup error) | {', '.join(errored[cid])} |")
        else:
            missing.append(cid)
            why = "failing" if cid in failed or cid in errored else "no test"
            lines.append(f"| {cid} | {text} | {why} | {', '.join(failed.get(cid, []) + errored.get(cid, []))} |")
    unknown = sorted((set(passed) | set(failed) | set(errored)) - set(all_crit))
    summary = f"{len(crit) - len(missing) - len(pending)} of {len(crit)} criteria covered by passing tests"
    if pending:
        summary += f"; {len(pending)} pending: {', '.join(pending)}"
    if missing and must is not None:
        summary += f"; failing but must pass (own criteria, or passed after an earlier task): {', '.join(missing)}"
    if unknown:
        summary += f"; tests reference unknown criteria: {', '.join(unknown)}"
    report = f"# Requirement trace\n\n{summary}\n\n" + "\n".join(lines) + "\n"
    if a.report:
        a.report.write_text(report)
    if a.json:
        covered = [c for c in crit if c not in missing and c not in pending]
        a.json.write_text(json.dumps({"covered": covered, "pending": pending, "missing": missing}))
    print(summary)
    if missing:
        details = failure_details(a.junit, [t for c in missing for t in failed.get(c, []) + errored.get(c, [])])
        if details:
            print("== why the failing criteria fail\n" + details)
    return 0 if not missing and not unknown else 1


if __name__ == "__main__":
    sys.exit(main())
