#!/usr/bin/env python3
"""Requirement trace gate.

Every acceptance criterion in docs/requirements.yaml must be covered by at least one passing
acceptance test. Tests declare coverage with @pytest.mark.req("R1.1"); the template's conftest
records it as a JUnit property, which this script reads.

Usage: trace_check.py docs/requirements.yaml reports/acceptance.xml [--report out.md] [--only R1.1,R2.3]
Exit 0 when every criterion (or every one named with --only) is covered by a passing test, 1 otherwise.
The factory uses --only while a roadmap is half built; the verifier always checks all criteria.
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


def coverage(junit: Path) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Map criterion id -> passing tests, and criterion id -> failing tests."""
    passed: dict[str, list[str]] = {}
    failed: dict[str, list[str]] = {}
    root = ET.parse(junit).getroot()  # noqa: S314 - expat on Python 3.12 limits entity expansion and resolves no external entities
    for case in root.iter("testcase"):
        name = f"{case.get('classname', '')}::{case.get('name', '')}"
        ok = not any(case.find(t) is not None for t in ("failure", "error", "skipped"))
        for prop in case.iter("property"):
            if prop.get("name") == "req":
                for cid in str(prop.get("value", "")).split(","):
                    (passed if ok else failed).setdefault(cid.strip(), []).append(name)
    return passed, failed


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
    passed, failed = coverage(a.junit)
    lines = ["| Criterion | Text | Status | Tests |", "|---|---|---|---|"]
    missing = []
    for cid, text in crit.items():
        text = text.replace("|", "/")
        if cid in passed and cid not in failed:
            lines.append(f"| {cid} | {text} | covered | {', '.join(passed[cid])} |")
        else:
            missing.append(cid)
            why = "failing" if cid in failed else "no test"
            lines.append(f"| {cid} | {text} | {why} | {', '.join(failed.get(cid, []))} |")
    unknown = sorted((set(passed) | set(failed)) - set(all_crit))
    summary = f"{len(crit) - len(missing)} of {len(crit)} criteria covered by passing tests"
    if unknown:
        summary += f"; tests reference unknown criteria: {', '.join(unknown)}"
    report = f"# Requirement trace\n\n{summary}\n\n" + "\n".join(lines) + "\n"
    if a.report:
        a.report.write_text(report)
    print(summary)
    return 0 if not missing and not unknown else 1


if __name__ == "__main__":
    sys.exit(main())
