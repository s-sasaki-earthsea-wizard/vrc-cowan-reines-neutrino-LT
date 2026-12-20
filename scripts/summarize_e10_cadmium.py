"""Verify native E10 tables and summarize how cadmium changes the delayed signal."""

import argparse
import json
from bisect import bisect_right
from pathlib import Path
from statistics import median

from cowan_reines.config import EnergyCuts
from cowan_reines.geant4_response import require, wilson

from summarize_e06_neutron import (
    THERMAL_MAX_MEV, read_deposits, read_events, read_photons, read_rows, sha256,
)

# CdCl2 mass fraction of each level and its formal seeds (docs/e10_cadmium_dependence_plan.md).
LEVELS = {
    0.0: (11001, 11002, 11003),
    0.005: (11101, 11102, 11103),
    0.0484: (11201, 11202, 11203),
    0.1691: (11301, 11302, 11303),
}
EVENTS_PER_RUN = 10000
WINDOWS_US = (1, 2, 4, 8, 16, 32)
CURVE_EDGES_US = tuple(i / 4 for i in range(4 * 40 + 1))
REFERENCE_TIME_US = 11
# Added after the formal runs: the window that keeps this percentage of the delayed signals.
KEPT_PERCENT = 80
RAW_FILES = (
    "events.csv", "capture_photons.csv", "detector_deposits.csv", "capture_deposit_ids.csv",
    "conditions.json", "build/transport-source.tar.gz", "build/datasets.txt", "build/installed.txt",
)


def delayed_times(raw, cuts=EnergyCuts()):
    """Return the first deposit time of each event that meets the delayed energy cut.

    Only deposits from primary capture photons count. Energies are summed per tank over
    the whole event; both tanks must be positive and their sum must lie inside the cut.
    """
    linked = {int(row["deposit_id"]) for row in read_rows(raw / "capture_deposit_ids.csv")}
    energy, first = {}, {}
    for row in read_rows(raw / "detector_deposits.csv"):
        if int(row["deposit_id"]) not in linked:
            continue
        event_id, time_us = int(row["event_id"]), float(row["time_us"])
        tanks = energy.setdefault(event_id, {"T0:L": 0.0, "T0:R": 0.0})
        tanks[row["detector_id"]] += float(row["energy_mev"])
        first[event_id] = min(first.get(event_id, time_us), time_us)
    return {
        event_id: first[event_id] for event_id, tanks in energy.items()
        if min(tanks.values()) > 0
        and cuts.delayed_sum_min_mev <= sum(tanks.values()) <= cuts.delayed_sum_max_mev
    }


def check_run(raw):
    """Verify one native run; return its record, capture times and delayed times."""
    conditions = json.loads((raw / "conditions.json").read_text())
    salt, seed = conditions["cdcl2_mass_fraction"], conditions["seed"]
    require(salt in LEVELS and seed in LEVELS[salt], "Run is not part of the E10 protocol")
    require(conditions["completed"] == EVENTS_PER_RUN, "Unexpected number of transported events")
    require((conditions["geant4_version_code"], conditions["physics_list"], conditions["energy_keV"],
             conditions["production_cut_mm"]) == (1143, "FTFP_BERT_HP", 10, 0.1),
            "Transport conditions differ from E06")
    require("nCapture" in conditions["neutron_processes"] and "nKiller" not in conditions["neutron_processes"],
            "Unexpected neutron capture or time-cut process")
    require("/G4NDL4.7.1\n" in (raw / "build/installed.txt").read_text(), "Unexpected G4NDL version")
    log = (raw / "transport.log").read_text(errors="replace")
    require(log.count("... OK!") == 3, "Detector overlap check did not pass for all three tanks")

    captures, fates, stop_processes = read_events(raw / "events.csv", EVENTS_PER_RUN)
    photons = read_photons(raw / "capture_photons.csv", captures)
    read_deposits(raw, EVENTS_PER_RUN, captures, photons)
    cadmium = [capture for capture in captures.values() if capture.z == 48]
    thermal = [capture for capture in cadmium if capture.neutron_energy_mev <= THERMAL_MAX_MEV]
    cd113 = sum(capture.a == 113 for capture in thermal)
    if salt:
        require(len(thermal) >= 100 and 20 * cd113 >= 19 * len(thermal),
                f"Thermal Cd-113 check failed: {cd113}/{len(thermal)}")
    else:
        require(not cadmium, "Cadmium capture in a target without cadmium")
    delayed = delayed_times(raw)
    require(delayed.keys() <= captures.keys(), "Delayed signal without a capture")
    execution = json.loads((raw / "execution.json").read_text())
    record = {
        "conditions": conditions,
        "image_id": execution["image_id"],
        "native_command": execution["native_command"],
        "raw_sha256": {name: sha256(raw / name) for name in RAW_FILES},
        "fates": dict(fates),
        "stop_processes": dict(stop_processes),
        "cadmium_captures": len(cadmium),
        "thermal_cadmium": {"n": len(thermal), "cd113": cd113},
        "delayed": len(delayed),
    }
    times = {
        "cadmium": [capture.time_us for capture in cadmium],
        "all": [capture.time_us for capture in captures.values()],
    }
    return record, times, list(delayed.values())


def cumulative(times, edges):
    """Count the samples at or before each edge."""
    ordered = sorted(times)
    return [bisect_right(ordered, edge) for edge in edges]


def window_keeping(times, percent):
    """Return the shortest observed time by which at least this percentage has occurred."""
    ordered = sorted(times)
    return ordered[-(-percent * len(ordered) // 100) - 1]


def summarize_level(salt, runs):
    """Pool the three seeds of one cadmium level; all denominators are generated neutrons."""
    require(tuple(record["conditions"]["seed"] for record, _, _ in runs) == LEVELS[salt],
            f"Expected exactly the prescribed seeds for CdCl2 mass fraction {salt}")
    n = EVENTS_PER_RUN * len(runs)
    captures = [time for _, times, _ in runs for time in times["all"]]
    cadmium = [time for _, times, _ in runs for time in times["cadmium"]]
    delayed = [time for _, _, times in runs for time in times]
    return {
        "cdcl2_mass_fraction": salt,
        "cd_per_h": runs[0][0]["conditions"]["cd_per_h"],
        "solution_density_g_cm3": runs[0][0]["conditions"]["solution_density_g_cm3"],
        "generated": n,
        "captured": wilson(len(captures), n),
        "cadmium": wilson(len(cadmium), n),
        "median_capture_us": median(captures),
        "median_cadmium_capture_us": median(cadmium) if cadmium else None,
        "captured_by_reference_time": wilson(
            cumulative(captures, (REFERENCE_TIME_US,))[0], len(captures)),
        "delayed": wilson(len(delayed), n),
        "median_delayed_us": median(delayed) if delayed else None,
        "window_keeping_percent_us": None if not delayed else {
            "pooled": window_keeping(delayed, KEPT_PERCENT),
            "per_seed": [window_keeping(times, KEPT_PERCENT) for _, _, times in runs],
        },
        "delayed_within_window": [wilson(k, n) for k in cumulative(delayed, WINDOWS_US)],
        "delayed_cumulative": cumulative(delayed, CURVE_EDGES_US),
        "runs": [record for record, _, _ in runs],
    }


def aggregate(paths):
    """Verify every run of the protocol and summarize the four cadmium levels."""
    runs = sorted(map(check_run, paths), key=lambda item: item[0]["conditions"]["seed"])
    require(len({record["image_id"] for record, _, _ in runs}) == 1, "Transport image differs across runs")
    levels = [
        summarize_level(salt, [run for run in runs
                               if run[0]["conditions"]["cdcl2_mass_fraction"] == salt])
        for salt in LEVELS
    ]
    return {
        "analysis_version": "1.1.0",
        "analysis_sha256": {name: sha256(Path(__file__).with_name(name))
                            for name in ("summarize_e10_cadmium.py", "summarize_e06_neutron.py")},
        "experiment_id": "E10",
        "batch_id": "e10-v1",
        "delayed_condition": {
            "source": "primary capture photons, summed per tank over the event",
            "sum_min_mev": EnergyCuts().delayed_sum_min_mev,
            "sum_max_mev": EnergyCuts().delayed_sum_max_mev,
            "time": "first such deposit after the neutron is generated",
        },
        "windows_us": WINDOWS_US,
        "reference_time_us": REFERENCE_TIME_US,
        "kept_percent": KEPT_PERCENT,
        "curve_edges_us": CURVE_EDGES_US,
        "levels": levels,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    report = aggregate(args.runs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
