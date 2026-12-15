#!/usr/bin/env python3
"""Upgrade a populated database and prove no data was lost (UASF-10).

An upgrade tested on an empty database says nothing about the rows a running app already holds. The
verifier fills a database at an earlier version of the app (its own acceptance tests create real data
through its own pages and endpoints), takes a snapshot, applies this version's migrations and compares:

    upgrade_check.py base                      the commit to upgrade from, or nothing
    upgrade_check.py snapshot URL out.json     rows per table and the sum of every numeric column
    upgrade_check.py compare before after      exit 1 when a table or numeric column is gone, a table
                                               has fewer rows, or a column's total changed
    upgrade_check.py reset URL                 an empty public schema again, for the steps after

New tables, new columns and new rows are fine. A migration that really must drop data is an owner
decision: the tests-amendment gate, not a silent pass.
"""
from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

MIGRATIONS = "migrations/versions"
SKIP_TABLES = {"alembic_version"}


def base(max_commits: int = 200) -> str:
    """The nearest earlier commit on the first-parent history whose migrations differ from this commit's
    ("" when every earlier commit has the same schema, or there are no migrations)."""
    def tree(rev: str) -> str:
        p = subprocess.run(["git", "rev-parse", f"{rev}:{MIGRATIONS}"], capture_output=True, text=True)
        return p.stdout.strip() if p.returncode == 0 else ""

    head = tree("HEAD")
    if not head:
        return ""
    revs = subprocess.run(["git", "rev-list", "--first-parent", f"--max-count={max_commits}", "HEAD~1"],
                          capture_output=True, text=True).stdout.split()
    for rev in revs:
        t = tree(rev)
        if t and t != head:
            return rev
    return ""


def snapshot(url: str) -> dict:
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    meta = sa.MetaData()
    meta.reflect(engine)
    out: dict = {}
    with engine.connect() as conn:
        for name, table in sorted(meta.tables.items()):
            if name in SKIP_TABLES:
                continue
            numeric = [c for c in table.columns if isinstance(c.type, (sa.Integer, sa.Numeric, sa.Float))
                       and not c.primary_key]
            rows = conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
            sums = {}
            for c in numeric:
                total = conn.execute(sa.select(sa.func.coalesce(sa.func.sum(c), 0))).scalar_one()
                sums[c.name] = str(Decimal(str(total)).normalize())
            out[name] = {"rows": rows, "sums": sums}
            # Each existing row's numbers by key, so an upgrade that also inserts rows is still checked row by row.
            pk = list(table.primary_key.columns)
            if pk and numeric:
                values = {}
                for r in conn.execute(sa.select(*pk, *numeric)):
                    key = json.dumps([str(v) for v in r[:len(pk)]])
                    values[key] = {c.name: None if v is None else str(Decimal(str(v)).normalize())
                                   for c, v in zip(numeric, r[len(pk):], strict=True)}
                out[name]["by_key"] = values
    engine.dispose()
    return out


def compare(before: dict, after: dict) -> list[str]:
    problems = []
    for name, b in sorted(before.items()):
        a = after.get(name)
        if a is None:
            problems.append(f"table {name} ({b['rows']} rows) is gone after the upgrade")
            continue
        if a["rows"] < b["rows"]:
            problems.append(f"table {name} has {a['rows']} rows after the upgrade, {b['rows']} before")
        for col, total in sorted(b["sums"].items()):
            if col not in a["sums"]:
                problems.append(f"{name}.{col} (total {total}) is gone or no longer a number after the upgrade")
            elif "by_key" not in b and a["rows"] == b["rows"] and Decimal(a["sums"][col]) != Decimal(total):
                problems.append(f"{name}.{col} totals {a['sums'][col]} after the upgrade, {total} before")
        changed = [k for k, vals in (b.get("by_key") or {}).items()
                   if k not in (a.get("by_key") or {})
                   or any(col in a["sums"] and a["by_key"][k].get(col) != v for col, v in vals.items())]
        if changed:
            problems.append(f"{name}: {len(changed)} existing rows are gone or have other numbers after the upgrade "
                            f"(keys {', '.join(changed[:5])})")
    return problems


def reset(url: str) -> None:
    import sqlalchemy as sa

    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(sa.text("DROP SCHEMA public CASCADE"))
        conn.execute(sa.text("CREATE SCHEMA public"))
    engine.dispose()


def main(argv: list[str]) -> int:
    cmd, *args = argv
    if cmd == "base":
        print(base())
    elif cmd == "snapshot":
        Path(args[1]).write_text(json.dumps(snapshot(args[0]), indent=1, sort_keys=True))
    elif cmd == "compare":
        before, after = (json.loads(Path(p).read_text()) for p in args)
        problems = compare(before, after)
        rows = sum(t["rows"] for t in before.values())
        if not rows:
            # The earlier version's tests left no data (they failed early, or clean up after themselves): an
            # empty upgrade proves nothing, so say so instead of reporting "no data lost".
            print("::warning::inconclusive: the earlier version's tests left no data, so the upgrade ran on an "
                  "empty database")
            return 0
        print(f"{rows} rows in {len(before)} tables before the upgrade; "
              + ("no data lost" if not problems else f"{len(problems)} problems:"))
        for p in problems:
            print("::error::" + p)
        return 1 if problems else 0
    elif cmd == "reset":
        reset(args[0])
    else:
        raise SystemExit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
