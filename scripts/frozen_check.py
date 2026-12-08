#!/usr/bin/env python3
"""Frozen-file manifest. The factory writes it when acceptance tests and CI are frozen;
the verifier re-computes it. Any added, removed or changed frozen file fails the check.

Usage: frozen_check.py write MANIFEST GLOB...   |   frozen_check.py verify MANIFEST
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect(globs: list[str], root: Path = Path(".")) -> dict[str, str]:
    files: dict[str, str] = {}
    for g in globs:
        for p in sorted(root.glob(g)):
            if p.is_file() and "__pycache__" not in p.parts:
                files[p.as_posix()] = digest(p)
    return files


def write(manifest: Path, globs: list[str]) -> int:
    files = collect(globs)
    lines = [f"# globs: {' '.join(globs)}"] + [f"{h}  {f}" for f, h in sorted(files.items())]
    manifest.write_text("\n".join(lines) + "\n")
    print(f"froze {len(files)} files")
    return 0


def verify(manifest: Path) -> int:
    text = manifest.read_text().splitlines()
    globs = text[0].removeprefix("# globs: ").split()
    expected = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in text[1:] if line.strip()}
    actual = collect(globs)
    problems = [f"changed: {f}" for f in expected if f in actual and actual[f] != expected[f]]
    problems += [f"removed: {f}" for f in expected if f not in actual]
    problems += [f"added: {f}" for f in actual if f not in expected]
    for p in problems:
        print(p)
    print("frozen files intact" if not problems else f"{len(problems)} frozen-file problems")
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "write":
        sys.exit(write(Path(sys.argv[2]), sys.argv[3:]))
    if len(sys.argv) == 3 and sys.argv[1] == "verify":
        sys.exit(verify(Path(sys.argv[2])))
    sys.exit(__doc__)
