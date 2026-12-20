"""Recount the E11 and E12 aggregates from the native CSV files with SQLite alone.

The counting rules are written here in SQL from the plans, without the Python
selector or summarizer. Energy cuts: prompt 0.15-0.50 MeV in each tank; delayed
both tanks positive and sum 3-11 MeV (inclusive). Bins are 0.125 us wide.
Usage: python scripts/verify_external_sqlite.py {e11,e12} AGGREGATE OUTPUT RUN...
"""

import argparse
import csv
import json
import sqlite3
from pathlib import Path

TABLES = {
    "deposits": "event_id INTEGER, detector_id TEXT, bin INTEGER, first_time_us REAL, "
                "energy_mev REAL, steps INTEGER",
    "fates": "event_id INTEGER, outcome TEXT, volume TEXT, process TEXT, time_us REAL, "
             "pre_end_kinetic_mev REAL, capture_z INTEGER, capture_a INTEGER",
    "entries": "event_id INTEGER, volume TEXT, time_us REAL, kinetic_mev REAL",
    "captures": "event_id INTEGER, track_id INTEGER, parent_id INTEGER, volume TEXT, time_us REAL, "
                "pre_capture_kinetic_mev REAL, capture_z INTEGER, capture_a INTEGER",
}
WINDOWS_US = (1, 2, 4, 8, 16, 32)
BINS_PER_US = 8
CLASSIFY = """
    CASE WHEN l.energy_mev BETWEEN 0.15 AND 0.50 AND r.energy_mev BETWEEN 0.15 AND 0.50 THEN 'prompt'
         WHEN l.energy_mev > 0 AND r.energy_mev > 0
              AND l.energy_mev + r.energy_mev BETWEEN 3 AND 11 THEN 'delayed'
         ELSE 'rejected' END
"""


def load(db, runs):
    """Load every native table of every run, tagged with its seed."""
    db.execute("CREATE TABLE runs (run INTEGER PRIMARY KEY, label TEXT)")
    for name, columns in TABLES.items():
        db.execute(f"CREATE TABLE {name} (run INTEGER, {columns})")
    for path, label in runs:
        seed = json.loads((path / "conditions.json").read_text())["seed"]
        db.execute("INSERT INTO runs VALUES (?, ?)", (seed, label))
        for name, columns in TABLES.items():
            width = len(columns.split(","))
            with (path / f"{name}.csv").open(newline="") as source:
                reader = csv.reader(source)
                next(reader)
                db.executemany(
                    f"INSERT INTO {name} VALUES (?{', ?' * width})",
                    ([seed, *(value if value != "" else None for value in row)] for row in reader))
    db.execute("CREATE INDEX deposit_key ON deposits (run, event_id, bin, detector_id)")


def candidates(db, left, right):
    """Create a table of two-tank candidates of one triad."""
    db.execute(f"""
        CREATE TABLE candidates AS
        SELECT l.run, l.event_id, l.bin, {CLASSIFY} AS kind
        FROM deposits l JOIN deposits r
          ON r.run = l.run AND r.event_id = l.event_id AND r.bin = l.bin
        WHERE l.detector_id = ? AND r.detector_id = ?""", (left, right))


def scalar(db, sql, *args):
    return db.execute(sql, args).fetchone()[0]


def e11(db):
    """Recount the E11 primary metric, fake pairs, fates and thermal cadmium captures."""
    candidates(db, "T0:L", "T0:R")
    result = {}
    for (label,) in db.execute("SELECT DISTINCT label FROM runs ORDER BY label").fetchall():
        level = {
            "delayed_events": scalar(db, """
                SELECT COUNT(*) FROM (SELECT DISTINCT c.run, c.event_id FROM candidates c
                JOIN runs USING (run) WHERE label = ? AND kind = 'delayed')""", label),
            "prompt_events": scalar(db, """
                SELECT COUNT(*) FROM (SELECT DISTINCT c.run, c.event_id FROM candidates c
                JOIN runs USING (run) WHERE label = ? AND kind = 'prompt')""", label),
            # With greedy one-to-one pairing, an event has a pair exactly when some
            # prompt-type candidate has a delayed-type one 0 < dt <= W after it.
            "fake_pair_events": [scalar(db, """
                SELECT COUNT(*) FROM (SELECT DISTINCT p.run, p.event_id FROM candidates p
                JOIN candidates d ON d.run = p.run AND d.event_id = p.event_id
                JOIN runs ON runs.run = p.run
                WHERE label = ? AND p.kind = 'prompt' AND d.kind = 'delayed'
                  AND d.bin > p.bin AND d.bin - p.bin <= ?)""", label, BINS_PER_US * w)
                for w in WINDOWS_US],
            "fates": dict(db.execute("""
                SELECT outcome || ':' || volume
                       || CASE WHEN outcome = 'captured'
                               THEN ':Z' || capture_z || 'A' || capture_a ELSE '' END AS fate,
                       COUNT(*)
                FROM fates JOIN runs USING (run) WHERE label = ? GROUP BY fate ORDER BY fate""",
                (label,)).fetchall()),
            "neutron_captures": scalar(db, """
                SELECT COUNT(*) FROM captures JOIN runs USING (run) WHERE label = ?""", label),
            "cadmium": scalar(db, """
                SELECT COUNT(*) FROM captures JOIN runs USING (run)
                WHERE label = ? AND capture_z = 48""", label),
            "thermal": scalar(db, """
                SELECT COUNT(*) FROM captures JOIN runs USING (run)
                WHERE label = ? AND capture_z = 48 AND pre_capture_kinetic_mev <= 0.05e-6""", label),
            "thermal_cd113": scalar(db, """
                SELECT COUNT(*) FROM captures JOIN runs USING (run)
                WHERE label = ? AND capture_z = 48 AND capture_a = 113
                  AND pre_capture_kinetic_mev <= 0.05e-6""", label),
            "entered_detector": scalar(db, """
                SELECT COUNT(*) FROM (SELECT DISTINCT e.run, e.event_id FROM entries e
                JOIN runs USING (run) WHERE label = ? AND volume IN ('T0:L', 'Target', 'T0:R'))""",
                label),
        }
        result[label] = level
    return result


def e12(db):
    """Recount the E12 cut flow and the 2 x 2 table of coincidence bins."""
    candidates(db, "S1", "S2")
    db.execute("""
        CREATE TABLE flagged AS
        SELECT c.*, kind != 'rejected' AS passed,
               EXISTS (SELECT 1 FROM deposits v WHERE v.run = c.run AND v.event_id = c.event_id
                       AND v.bin = c.bin AND v.detector_id = 'S3') AS vetoed
        FROM candidates c""")
    events = lambda condition: scalar(  # noqa: E731
        db, f"SELECT COUNT(*) FROM (SELECT DISTINCT run, event_id FROM flagged WHERE {condition})")
    return {
        "events": {"coincidence": events("1"), "energy_pass": events("passed"),
                   "vetoed": events("vetoed"), "surviving": events("passed AND NOT vetoed")},
        "coincidence_bins": {
            f"{'pass' if p else 'fail'}_{'vetoed' if v else 'kept'}": scalar(
                db, "SELECT COUNT(*) FROM flagged WHERE passed = ? AND vetoed = ?", p, v)
            for p in (1, 0) for v in (0, 1)},
        "entered": dict(db.execute(
            "SELECT volume, COUNT(DISTINCT run || ':' || event_id) FROM entries GROUP BY volume")),
        "neutron_captures": scalar(db, "SELECT COUNT(*) FROM captures"),
    }


def compare_e11(aggregate, recount):
    """Pair every recounted E11 number with the summarizer's value."""
    checks = []
    for level in aggregate["levels"]:
        mine = recount[level["level"]]
        expected = {
            "delayed_events": level["delayed_events"]["k"],
            "prompt_events": level["prompt_events"]["k"],
            "fake_pair_events": [w["k"] for w in level["fake_pair_events"]],
            "fates": level["fates"],
            "neutron_captures": level["neutron_captures"],
            "cadmium": level["cadmium_captures"]["cadmium"],
            "thermal": level["cadmium_captures"]["thermal"],
            "thermal_cd113": level["cadmium_captures"]["thermal_cd113"],
            "entered_detector": level["entered_detector"]["k"],
        }
        checks += [{"level": level["level"], "quantity": key, "summarizer": value,
                    "sqlite": mine[key], "match": mine[key] == value} for key, value in expected.items()]
    return checks


def compare_e12(aggregate, recount):
    """Pair every recounted E12 number with the summarizer's value."""
    expected = {
        "events": {key: value["k"] for key, value in aggregate["events"].items()},
        "coincidence_bins": aggregate["coincidence_bins"],
        "entered": {key: value["k"] for key, value in aggregate["entered"].items()},
        "neutron_captures": aggregate["neutron_captures"],
    }
    return [{"quantity": key, "summarizer": value, "sqlite": recount[key],
             "match": recount[key] == value} for key, value in expected.items()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=("e11", "e12"))
    parser.add_argument("aggregate", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    aggregate = json.loads(args.aggregate.read_text())
    if args.study == "e11":
        labels = {run["conditions"]["seed"]: level["level"]
                  for level in aggregate["levels"] for run in level["runs"]}
    else:
        labels = {run["conditions"]["seed"]: "e12" for run in aggregate["runs"]}
    runs = []
    for path in args.runs:
        seed = json.loads((path / "conditions.json").read_text())["seed"]
        runs.append((path, labels[seed]))
    if sorted(seed for seed in labels) != sorted(
            json.loads((p / "conditions.json").read_text())["seed"] for p, _ in runs):
        parser.error("The runs do not match the aggregate")
    db = sqlite3.connect(":memory:")
    load(db, runs)
    recount = e11(db) if args.study == "e11" else e12(db)
    checks = (compare_e11 if args.study == "e11" else compare_e12)(aggregate, recount)
    report = {
        "study": args.study.upper(), "sqlite_version": sqlite3.sqlite_version,
        "aggregate": str(args.aggregate), "runs": [str(p) for p, _ in runs],
        "all_match": all(check["match"] for check in checks), "checks": checks,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True)
        output.write("\n")
    print(f"{args.study.upper()}: {sum(c['match'] for c in checks)}/{len(checks)} checks match")
    if not report["all_match"]:
        raise SystemExit("SQLite recount differs from the aggregate")


if __name__ == "__main__":
    main()
