"""Recount the E07 aggregate from the raw CSV files with SQLite alone.

The counting rules are written here in SQL from docs/e07_ibd_cadmium_plan.md, without
the Python selector or summarizer.

Stage 1, from the native deposits: sum each tank per event in 0.125 us bins below 64 us;
a candidate needs both tanks in one bin. Main gates: prompt 0.15-0.50 MeV in each tank;
delayed both tanks positive and sum 3-11 MeV. Historical gates: prompt 0.2-0.6 MeV;
delayed both tanks at least 0.2 MeV and sum 3-11 MeV. Greedy pairing makes the first pair
of an event the earliest prompt with a delayed 0 < dk <= 240 bins after it, paired with
the earliest such delayed. Truth: primary neutron fates and E10's capture condition.

Stage 2, from the saved hits: within each bin and tank, hits are taken in hit-ID order and
the n-th left hit pairs with the n-th right hit. Pairs are read from the saved selection;
a pair is a signal pair when all its hits come from one signal event. The pairs are not
built again here: a pair the selector missed, or a wrong partner within the window, would
pass unseen as long as the saved file agrees with the aggregate.

The aggregate must hold the runs and stages its plan fixes, each run once: e07-v1 three
levels, each with stage 2 ON, and the OFF runs (Python seeds 751-760); e07-cd113-v1
(docs/e07_cd113_substitution_plan.md) two cells, stage 1 only. Other batches are refused.
Usage: python scripts/verify_e07_sqlite.py AGGREGATE RAW_ROOT OUTPUT
"""

import argparse
import csv
import json
import sqlite3
from pathlib import Path

# The runs each plan fixes: level label -> Geant4 seed prefix (seeds prefix01-prefix10,
# Python seeds 701-710), and the OFF seeds of stage 2 (None: the plan has stage 1 only).
PLANS = {
    "e07-v1": {"levels": {"cd0": 1070, "cd005": 1071, "cd010": 1072},
               "off": list(range(751, 761))},
    "e07-cd113-v1": {"levels": {"m010c005": 1073, "m005c010": 1074}, "off": None},
}
RANGES = {"0-30": (1, 241), "0.75-7": (6, 56), "11-25": (88, 200), "0.75-30": (6, 241)}
GATES = {
    "main": "CASE WHEN l.e BETWEEN 0.15 AND 0.50 AND r.e BETWEEN 0.15 AND 0.50 THEN 'prompt' "
            "WHEN l.e > 0 AND r.e > 0 AND l.e + r.e BETWEEN 3 AND 11 THEN 'delayed' "
            "ELSE 'rejected' END",
    "historical": "CASE WHEN l.e BETWEEN 0.2 AND 0.6 AND r.e BETWEEN 0.2 AND 0.6 THEN 'prompt' "
                  "WHEN l.e >= 0.2 AND r.e >= 0.2 AND l.e + r.e BETWEEN 3 AND 11 THEN 'delayed' "
                  "ELSE 'rejected' END",
}


def load(db, table, path, columns):
    """Load the named columns of a CSV file; empty fields become NULL."""
    db.execute(f"CREATE TABLE {table} ({', '.join(columns)})")
    names = [column.split()[0] for column in columns]
    with path.open(newline="") as source:
        reader = csv.DictReader(source)
        db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(names))})",
                       ([row[n] if row[n] != "" else None for n in names] for row in reader))


def scalar(db, sql, *args):
    return db.execute(sql, args).fetchone()[0]


def stage1(native: Path) -> dict:
    db = sqlite3.connect(":memory:")
    load(db, "deposits", native / "deposits.csv",
         ("event_id INTEGER", "detector_id TEXT", "time_us REAL", "energy_mev REAL",
          "capture_photon_track_id INTEGER"))
    load(db, "fates", native / "fates.csv",
         ("event_id INTEGER", "particle TEXT", "outcome TEXT", "volume TEXT", "time_us REAL",
          "capture_z INTEGER"))
    events = scalar(db, "SELECT COUNT(DISTINCT event_id) FROM fates")
    db.execute("""CREATE TABLE bins AS SELECT event_id, detector_id, CAST(time_us * 8 AS INTEGER) AS k,
                  SUM(energy_mev) AS e FROM deposits WHERE time_us < 64
                  GROUP BY event_id, detector_id, k""")
    db.execute("CREATE INDEX bin_key ON bins (event_id, k, detector_id)")
    result = {"events": events}
    for name, gate in GATES.items():
        db.execute(f"""CREATE TABLE c_{name} AS SELECT l.event_id, l.k, {gate} AS kind
                       FROM bins l JOIN bins r ON r.event_id = l.event_id AND r.k = l.k
                       WHERE l.detector_id = 'T0:L' AND r.detector_id = 'T0:R'""")
        db.execute(f"CREATE INDEX c_{name}_key ON c_{name} (event_id, kind, k)")
        db.execute(f"""CREATE TABLE first_{name} AS
            WITH options AS (
                SELECT p.event_id, p.k AS pk,
                       (SELECT MIN(d.k) FROM c_{name} d WHERE d.event_id = p.event_id
                        AND d.kind = 'delayed' AND d.k > p.k AND d.k <= p.k + 240) AS dk
                FROM c_{name} p WHERE p.kind = 'prompt')
            SELECT event_id, MIN(pk) AS pk FROM options WHERE dk IS NOT NULL GROUP BY event_id""")
        db.execute(f"""CREATE TABLE pairs_{name} AS SELECT f.event_id, (SELECT MIN(d.k) FROM c_{name} d
                       WHERE d.event_id = f.event_id AND d.kind = 'delayed' AND d.k > f.pk) - f.pk AS dk
                       FROM first_{name} f""")
        counts = {
            "prompt_events": scalar(db, f"SELECT COUNT(DISTINCT event_id) FROM c_{name} "
                                        "WHERE kind = 'prompt'"),
            "delayed_events": scalar(db, f"SELECT COUNT(DISTINCT event_id) FROM c_{name} "
                                         "WHERE kind = 'delayed'"),
            "paired_events": scalar(db, f"SELECT COUNT(*) FROM pairs_{name}"),
            "first_pair_ranges": {r: scalar(db, f"SELECT COUNT(*) FROM pairs_{name} "
                                                "WHERE dk >= ? AND dk < ?", *bounds)
                                  for r, bounds in RANGES.items()},
            "sum_bins": scalar(db, f"SELECT COALESCE(SUM(dk), 0) FROM pairs_{name} "
                                   "WHERE dk >= 6 AND dk < 56"),
            "sum_bins_squared": scalar(db, f"SELECT COALESCE(SUM(dk * dk), 0) FROM pairs_{name} "
                                           "WHERE dk >= 6 AND dk < 56"),
        }
        result[name] = counts
    window = """FROM fates WHERE particle = 'neutron' AND outcome = 'captured' AND volume = 'Target'
                AND capture_z = 48 AND time_us >= 0.75 AND time_us < 7"""
    result["target_captured"] = scalar(db, "SELECT COUNT(*) FROM fates WHERE particle = 'neutron' "
                                           "AND outcome = 'captured' AND volume = 'Target'")
    result["target_cadmium_0.75_7us"] = scalar(db, f"SELECT COUNT(*) {window}")
    sums = f"""WITH ev AS (SELECT event_id {window}),
               s AS (SELECT ev.event_id,
                     COALESCE(SUM(CASE WHEN d.detector_id = 'T0:L' THEN d.energy_mev END), 0) AS l,
                     COALESCE(SUM(CASE WHEN d.detector_id = 'T0:R' THEN d.energy_mev END), 0) AS r
                     FROM ev LEFT JOIN deposits d ON d.event_id = ev.event_id
                     AND d.capture_photon_track_id IS NOT NULL GROUP BY ev.event_id)"""
    result["capture_condition_met"] = {
        "main": scalar(db, f"{sums} SELECT COUNT(*) FROM s WHERE l > 0 AND r > 0 "
                           "AND l + r BETWEEN 3 AND 11"),
        "historical": scalar(db, f"{sums} SELECT COUNT(*) FROM s WHERE l >= 0.2 AND r >= 0.2 "
                                 "AND l + r BETWEEN 3 AND 11"),
    }
    db.close()
    return result


def stage2(raw: Path) -> dict:
    db = sqlite3.connect(":memory:")
    load(db, "hits", raw / "hits.csv",
         ("hit_id INTEGER PRIMARY KEY", "time_us REAL", "detector_id TEXT", "energy_mev REAL"))
    load(db, "hit_truth", raw / "hit_truth.csv", ("hit_id INTEGER", "event_id INTEGER"))
    db.execute("CREATE INDEX truth_key ON hit_truth (hit_id)")
    load(db, "events", raw / "events.csv", ("event_id INTEGER PRIMARY KEY", "origin TEXT"))
    db.execute("""CREATE TABLE ranked AS SELECT hit_id, time_us, detector_id, energy_mev AS e,
                  ROW_NUMBER() OVER (PARTITION BY time_us, detector_id ORDER BY hit_id) AS n
                  FROM hits""")
    db.execute("CREATE INDEX ranked_key ON ranked (time_us, n, detector_id)")
    result = {}
    for name, gate in GATES.items():
        db.execute(f"""CREATE TABLE c_{name} AS SELECT l.hit_id AS left_id, r.hit_id AS right_id,
                       l.time_us, {gate} AS kind FROM ranked l JOIN ranked r
                       ON r.time_us = l.time_us AND r.n = l.n
                       WHERE l.detector_id = 'T0:L' AND r.detector_id = 'T0:R'""")
        db.execute(f"CREATE INDEX c_{name}_key ON c_{name} (left_id, right_id)")
        kinds = dict(db.execute(f"SELECT kind, COUNT(*) FROM c_{name} GROUP BY kind"))
        load(db, f"saved_{name}", raw / f"candidates-{name}.csv",
             ("left_hit_id INTEGER", "right_hit_id INTEGER", "classification TEXT"))
        unmatched = scalar(db, f"""SELECT COUNT(*) FROM c_{name} c LEFT JOIN saved_{name} s
                                   ON s.left_hit_id = c.left_id AND s.right_hit_id = c.right_id
                                   AND s.classification = c.kind WHERE s.left_hit_id IS NULL""")
        load(db, f"p_{name}", raw / f"pairs-{name}.csv",
             ("prompt_left_hit_id INTEGER", "prompt_right_hit_id INTEGER",
              "delayed_left_hit_id INTEGER", "delayed_right_hit_id INTEGER", "delta_t_us REAL"))
        db.execute(f"""CREATE TABLE q_{name} AS SELECT p.rowid AS pair,
            CAST(ROUND((d.time_us - c.time_us) * 8) AS INTEGER) AS dk,
            c.kind AS prompt_kind, d.kind AS delayed_kind, d.time_us - c.time_us AS dt, p.delta_t_us
            FROM p_{name} p
            JOIN c_{name} c ON c.left_id = p.prompt_left_hit_id AND c.right_id = p.prompt_right_hit_id
            JOIN c_{name} d ON d.left_id = p.delayed_left_hit_id AND d.right_id = p.delayed_right_hit_id""")
        bad = scalar(db, f"""SELECT COUNT(*) FROM q_{name} WHERE prompt_kind != 'prompt'
                             OR delayed_kind != 'delayed' OR dt != delta_t_us OR dk < 1 OR dk > 240""")
        joined = scalar(db, f"SELECT COUNT(*) FROM q_{name}")
        db.execute(f"""CREATE TABLE s_{name} AS WITH members AS (
                SELECT p.rowid AS pair, h.event_id FROM p_{name} p JOIN hit_truth h
                ON h.hit_id IN (p.prompt_left_hit_id, p.prompt_right_hit_id,
                                p.delayed_left_hit_id, p.delayed_right_hit_id)),
            grouped AS (SELECT pair, COUNT(DISTINCT event_id) AS n, MIN(event_id) AS event_id
                        FROM members GROUP BY pair)
            SELECT g.pair, (g.n = 1 AND e.origin = 'signal') AS signal
            FROM grouped g JOIN events e ON e.event_id = g.event_id""")
        ranges = {}
        for label, (low, high) in RANGES.items():
            rows = dict(db.execute(f"""SELECT s.signal, COUNT(*) FROM q_{name} q JOIN s_{name} s
                                       USING (pair) WHERE q.dk >= ? AND q.dk < ? GROUP BY s.signal""",
                                   (low, high)))
            ranges[label] = {"accepted": rows.get(0, 0) + rows.get(1, 0), "signal": rows.get(1, 0),
                             "accidental": rows.get(0, 0)}
        result[name] = {
            "prompt_candidates": kinds.get("prompt", 0), "delayed_candidates": kinds.get("delayed", 0),
            "rejected_candidates": kinds.get("rejected", 0),
            "candidates_not_in_saved_file": unmatched,
            "accepted_pairs": scalar(db, f"SELECT COUNT(*) FROM p_{name}"),
            "pairs_with_known_candidates": joined, "invalid_pairs": bad, "ranges": ranges,
        }
    db.close()
    return result


def check_plan(aggregate):
    """Refuse an aggregate whose runs or stage 2 records differ from what its plan fixes."""
    batch = aggregate["batch_id"]
    if batch not in PLANS:
        raise SystemExit(f"Unknown E07 batch {batch}")
    plan = PLANS[batch]
    planned = sorted((label, 700 + i, prefix * 100 + i, f"{batch}-{label}-s{prefix * 100 + i}")
                     for label, prefix in plan["levels"].items() for i in range(1, 11))
    held = sorted((label, run["python_seed"], run["seed"], run["run_id"])
                  for label, runs in aggregate["runs"].items() for run in runs)
    if held != planned:
        missing = sorted(set(planned) - set(held))
        extra = sorted(set(held) - set(planned))
        raise SystemExit(f"{batch}: runs differ from the plan ({len(held)} held, "
                         f"{len(planned)} planned; missing {missing}, unplanned {extra})")
    runs = [run for runs in aggregate["runs"].values() for run in runs]
    on = sum("stage2_on" in run for run in runs)
    off = [off["seed"] for off in aggregate.get("off_runs", [])]
    expected = plan["off"]
    if expected is None:
        if on or "off_runs" in aggregate:
            raise SystemExit(f"{batch} has stage 1 only, but the aggregate holds stage 2 records")
    elif on != len(runs) or off != expected:
        raise SystemExit(f"{batch}: stage 2 records missing ({on}/{len(runs)} ON runs, "
                         f"OFF seeds {off}, expected {expected})")


def compare(checks, run_id, quantity, summarizer, sqlite):
    checks.append({"run_id": run_id, "quantity": quantity, "summarizer": summarizer,
                   "sqlite": sqlite, "match": summarizer == sqlite})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aggregate", type=Path)
    parser.add_argument("raw_root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    aggregate = json.loads(args.aggregate.read_text())
    check_plan(aggregate)
    checks = []
    for label, runs in aggregate["runs"].items():
        for run in runs:
            print(f"Recounting {run['run_id']}", flush=True)
            mine = stage1(args.raw_root / run["run_id"])
            theirs = run["stage1"]
            compare(checks, run["run_id"], "stage1_events", theirs["truth"]["events"], mine["events"])
            for name in GATES:
                selection = theirs["selections"][name]
                expected = {key: selection[key] for key in (
                    "prompt_events", "delayed_events", "paired_events", "first_pair_ranges")}
                if selection["multi_pair_events"] == 0:
                    expected |= {"sum_bins": selection["sum_bins"],
                                 "sum_bins_squared": selection["sum_bins_squared"]}
                got = {key: mine[name][key] for key in expected}
                compare(checks, run["run_id"], f"stage1_{name}", expected, got)
            for key in ("target_captured", "target_cadmium_0.75_7us", "capture_condition_met"):
                compare(checks, run["run_id"], f"stage1_truth_{key}", theirs["truth"][key], mine[key])
            if "stage2_on" in run:
                on_id = f"{aggregate['batch_id']}-on-{label}-s{run['python_seed']}"
                check_stage2(checks, on_id, run["stage2_on"], stage2(args.raw_root / on_id))
    for off in aggregate.get("off_runs", []):
        off_id = f"{aggregate['batch_id']}-off-s{off['seed']}"
        print(f"Recounting {off_id}", flush=True)
        check_stage2(checks, off_id, off, stage2(args.raw_root / off_id))
    report = {"study": "E07", "sqlite_version": sqlite3.sqlite_version,
              "aggregate": str(args.aggregate), "all_match": all(c["match"] for c in checks),
              "checks": checks}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True)
        output.write("\n")
    print(f"E07: {sum(c['match'] for c in checks)}/{len(checks)} checks match")
    if not report["all_match"]:
        raise SystemExit("SQLite recount differs from the aggregate")


def check_stage2(checks, run_id, record, mine):
    for name in GATES:
        theirs = record["selections"][name]
        keys = ("prompt_candidates", "delayed_candidates", "rejected_candidates", "accepted_pairs")
        compare(checks, run_id, f"stage2_{name}_counts", {k: theirs[k] for k in keys},
                {k: mine[name][k] for k in keys})
        compare(checks, run_id, f"stage2_{name}_ranges", theirs["ranges"], mine[name]["ranges"])
        compare(checks, run_id, f"stage2_{name}_pair_integrity",
                {"candidates_not_in_saved_file": 0, "invalid_pairs": 0,
                 "pairs_with_known_candidates": theirs["accepted_pairs"]},
                {k: mine[name][k] for k in ("candidates_not_in_saved_file", "invalid_pairs",
                                            "pairs_with_known_candidates")})


if __name__ == "__main__":
    main()
