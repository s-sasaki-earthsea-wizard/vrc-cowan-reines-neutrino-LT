"""Recount the E09 pair classes from the raw CSV files with SQLite alone.

A pair is a signal pair when every truth contribution of its prompt candidate is the
prompt stage of one event, every contribution of its delayed candidate is the delayed
stage of the same event, and that event is a signal. It is a correlated pair when the
two single events are the prompt and delayed events of one correlated parent. Every
other pair is accidental. Candidate counts are recounted from candidates.csv.
Usage: python scripts/verify_e09_sqlite.py AGGREGATE RAW_ROOT OUTPUT
"""

import argparse
import csv
import json
import sqlite3
from pathlib import Path

WINDOWS_US = (1, 2, 4, 8, 16, 32)
CLASSIFY = """
WITH sides AS (
    SELECT p.rowid AS pair, 'prompt' AS side, h.event_id, h.stage
    FROM pairs p JOIN hit_truth h ON h.hit_id IN (p.prompt_left, p.prompt_right)
    WHERE p.window_us = :w
    UNION
    SELECT p.rowid, 'delayed', h.event_id, h.stage
    FROM pairs p JOIN hit_truth h ON h.hit_id IN (p.delayed_left, p.delayed_right)
    WHERE p.window_us = :w
),
single AS (
    SELECT pair, side, MIN(event_id) AS event_id, MIN(stage) AS stage, COUNT(*) AS n
    FROM sides GROUP BY pair, side
),
joined AS (
    SELECT p.rowid AS pair, s.event_id AS prompt_event, s.stage AS prompt_stage, s.n AS prompt_n,
           d.event_id AS delayed_event, d.stage AS delayed_stage, d.n AS delayed_n
    FROM pairs p
    JOIN single s ON s.pair = p.rowid AND s.side = 'prompt'
    JOIN single d ON d.pair = p.rowid AND d.side = 'delayed'
    WHERE p.window_us = :w
)
SELECT CASE
    WHEN prompt_n = 1 AND delayed_n = 1 AND prompt_stage = 'prompt' AND delayed_stage = 'delayed'
         AND prompt_event = delayed_event
         AND (SELECT origin FROM events WHERE event_id = prompt_event) = 'signal' THEN 'signal'
    WHEN prompt_n = 1 AND delayed_n = 1 AND prompt_stage = 'prompt' AND delayed_stage = 'delayed'
         AND c.source IS NOT NULL THEN 'correlated:' || c.source
    ELSE 'accidental' END AS class, COUNT(*)
FROM joined LEFT JOIN correlated c
  ON c.prompt_event_id = prompt_event AND c.delayed_event_id = delayed_event
GROUP BY class
"""


def load_csv(db, table, path, columns):
    """Load selected columns of a CSV file into a new table."""
    db.execute(f"CREATE TABLE {table} ({', '.join(columns)})")
    names = [column.split()[0] for column in columns]
    with path.open(newline="") as source:
        reader = csv.DictReader(source)
        db.executemany(
            f"INSERT INTO {table} VALUES ({', '.join('?' * len(names))})",
            ([row[name] if row[name] != "" else None for name in names] for row in reader))


def recount(raw):
    """Count the pair classes of every window and the candidate classes of one run."""
    db = sqlite3.connect(":memory:")
    load_csv(db, "hit_truth", raw / "hit_truth.csv",
             ("hit_id INTEGER", "event_id INTEGER", "stage TEXT"))
    db.execute("CREATE INDEX hit_key ON hit_truth (hit_id)")
    load_csv(db, "events", raw / "events.csv", ("event_id INTEGER PRIMARY KEY", "origin TEXT"))
    load_csv(db, "correlated", raw / "correlated.csv",
             ("parent_id INTEGER", "source TEXT", "prompt_event_id INTEGER",
              "delayed_event_id INTEGER"))
    db.execute("CREATE INDEX parent_key ON correlated (prompt_event_id, delayed_event_id)")
    load_csv(db, "candidates", raw / "candidates.csv", ("classification TEXT",))
    db.execute("CREATE TABLE pairs (window_us INTEGER, prompt_left INTEGER, prompt_right INTEGER, "
               "delayed_left INTEGER, delayed_right INTEGER)")
    for window in WINDOWS_US:
        with (raw / "selections" / f"w{window}" / "pairs.csv").open(newline="") as source:
            reader = csv.DictReader(source)
            db.executemany("INSERT INTO pairs VALUES (?, ?, ?, ?, ?)", (
                (window, row["prompt_left_hit_id"], row["prompt_right_hit_id"],
                 row["delayed_left_hit_id"], row["delayed_right_hit_id"]) for row in reader))
    windows = []
    for window in WINDOWS_US:
        classes = dict(db.execute(CLASSIFY, {"w": window}).fetchall())
        accepted = db.execute("SELECT COUNT(*) FROM pairs WHERE window_us = ?", (window,)).fetchone()[0]
        windows.append({"window_us": window, "accepted_pairs": accepted, "classes": classes})
    kinds = dict(db.execute("SELECT classification, COUNT(*) FROM candidates GROUP BY classification"))
    parents = dict(db.execute("SELECT source, COUNT(*) FROM correlated GROUP BY source"))
    db.close()
    return {"windows": windows, "prompt_candidates": kinds.get("prompt", 0),
            "delayed_candidates": kinds.get("delayed", 0), "correlated_parents": parents}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aggregate", type=Path)
    parser.add_argument("raw_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    aggregate = json.loads(args.aggregate.read_text())
    checks = []
    for run in aggregate["runs"]:
        print(f"Recounting {run['run_id']}", flush=True)
        mine = recount(args.raw_root / run["run_id"])
        for key in ("prompt_candidates", "delayed_candidates", "correlated_parents"):
            checks.append({"run_id": run["run_id"], "quantity": key,
                           "summarizer": run["counts"][key], "sqlite": mine[key],
                           "match": run["counts"][key] == mine[key]})
        for theirs, ours in zip(run["windows"], mine["windows"], strict=True):
            expected = {"accepted_pairs": theirs["accepted_pairs"],
                        "classes": {k: v for k, v in theirs["classes"].items() if v}}
            got = {"accepted_pairs": ours["accepted_pairs"], "classes": ours["classes"]}
            checks.append({"run_id": run["run_id"], "window_us": theirs["window_us"],
                           "quantity": "pair_classes", "summarizer": expected, "sqlite": got,
                           "match": expected == got})
    report = {"study": "E09", "sqlite_version": sqlite3.sqlite_version,
              "aggregate": str(args.aggregate), "all_match": all(c["match"] for c in checks),
              "checks": checks}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True)
        output.write("\n")
    print(f"E09: {sum(c['match'] for c in checks)}/{len(checks)} checks match")
    if not report["all_match"]:
        raise SystemExit("SQLite recount differs from the aggregate")


if __name__ == "__main__":
    main()
