"""Verify native E06 tables and summarize the neutron capture study."""

import argparse
import csv
import json
import math
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
from statistics import median

from cowan_reines.geant4_response import require, wilson

FORMAL_SEEDS = (10601, 10602, 10603)
VOLUMES = ("World", "Target", "T0:L", "T0:R")
CATEGORIES = ("cadmium", "other", "uncaptured")
TANK_CLASSES = ("none", "left", "right", "both")
TIME_EDGES_US = (0, 0.5, 1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 2048)
THERMAL_MAX_MEV = 0.05e-6


@dataclass(frozen=True)
class Capture:
    """Record the kinematics and target of a primary neutron capture."""

    time_us: float
    neutron_energy_mev: float
    z: int
    a: int

    @property
    def category(self):
        """Group captures by whether the target nucleus was cadmium."""
        return "cadmium" if self.z == 48 else "other"


def read_rows(path):
    """Stream rows from a native CSV file."""
    with path.open(newline="") as source:
        yield from csv.DictReader(source, strict=True)


def nonnegative(value):
    """Parse a nonnegative, finite native quantity."""
    result = float(value)
    require(math.isfinite(result) and result >= 0, f"Invalid nonnegative quantity: {value}")
    return result


def read_events(path, expected):
    """Validate the terminal ledger and retain the events with a capture."""
    captures = {}
    fates = Counter()
    stop_processes = Counter()
    for event_id, row in enumerate(read_rows(path)):
        outcome = row["outcome"]
        require(int(row["event_id"]) == event_id, "Missing or duplicate primary event")
        require(row["volume"] in VOLUMES and row["process"], "Invalid terminal step")
        require(outcome in ("captured", "escaped", "stopped"), "Unknown neutron outcome")
        time_us = nonnegative(row["time_us"])
        energy = nonnegative(row["pre_end_neutron_energy_mev"])
        fates[outcome] += 1
        if outcome == "captured":
            z, a = int(row["capture_z"]), int(row["capture_a"])
            require(row["process"] == "nCapture" and a >= z >= 1, "Invalid capture nucleus")
            captures[event_id] = Capture(time_us, energy, z, a)
        else:
            require(row["process"] != "nCapture" and not row["capture_z"] and not row["capture_a"],
                    "Capture metadata on an uncaptured event")
            if outcome == "stopped":
                stop_processes[row["process"]] += 1
    require(fates.total() == expected, "Terminal ledger count differs from the completed run")
    return captures, fates, stop_processes


def read_photons(path, captures):
    """Validate photon IDs, emitting events and emitted photon energy."""
    photons = set()
    for row in read_rows(path):
        event_id, track_id = int(row["event_id"]), int(row["track_id"])
        key = (event_id, track_id)
        require(event_id in captures and track_id > 0 and key not in photons,
                "Invalid or duplicate capture photon")
        require(nonnegative(row["energy_mev"]) > 0, "Capture photon has zero energy")
        photons.add(key)
    return photons


def read_deposits(raw, expected, captures, photons):
    """Link deposits to capture photons and verify timing and detector IDs."""
    origins = {}
    for row in read_rows(raw / "capture_deposit_ids.csv"):
        deposit_id = int(row["deposit_id"])
        require(deposit_id >= 0 and deposit_id not in origins, "Duplicate or invalid deposit link")
        origins[deposit_id] = int(row["photon_track_id"])

    tank_bits = {"T0:L": 1, "T0:R": 2}
    tank_masks = [0] * expected
    first_deposit = {}
    for deposit_id, row in enumerate(read_rows(raw / "detector_deposits.csv")):
        event_id, detector = int(row["event_id"]), row["detector_id"]
        require(int(row["deposit_id"]) == deposit_id and 0 <= event_id < expected,
                "Invalid detector deposit ID or event reference")
        require(detector in tank_bits, "Unknown detector tank")
        time = nonnegative(row["time_us"])
        require(nonnegative(row["energy_mev"]) > 0, "Detector deposit has zero energy")
        photon = origins.pop(deposit_id, None)
        if photon is not None:
            require((event_id, photon) in photons, "Deposit refers to an unknown capture photon")
            require(time >= captures[event_id].time_us, "Deposit precedes its capture")
            tank_masks[event_id] |= tank_bits[detector]
            first_deposit[event_id] = min(first_deposit.get(event_id, time), time)
    require(not origins, "Capture photon refers to a missing deposit")
    delays = [time - captures[event_id].time_us for event_id, time in first_deposit.items()]
    return tank_masks, delays


def sha256(path):
    """Hash a saved run artifact without loading it into memory."""
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def check_run(raw, count):
    """Return verified counts, timing samples and provenance for one run."""
    conditions = json.loads((raw / "conditions.json").read_text())
    require(conditions["completed"] == count, "Unexpected number of transported events")
    require(conditions["geant4_version_code"] == 1143 and conditions["physics_list"] == "FTFP_BERT_HP",
            "Unexpected Geant4 version or physics list")
    require(conditions["energy_keV"] == 10 and conditions["production_cut_mm"] == 0.1,
            "Unexpected source energy or production cut")
    require("nCapture" in conditions["neutron_processes"] and "nKiller" not in conditions["neutron_processes"],
            "Unexpected neutron capture or time-cut process")
    installed = (raw / "build/installed.txt").read_text()
    require(any(line.startswith("G4NDL INSTALLED ") and line.endswith("/G4NDL4.7.1")
                for line in installed.splitlines()), "Expected the installed G4NDL version")
    captures, fates, stop_processes = read_events(raw / "events.csv", count)
    require(stop_processes.keys() <= set(conditions["neutron_processes"]),
            "Unexpected primary termination process")
    photons = read_photons(raw / "capture_photons.csv", captures)
    masks, first_delays = read_deposits(raw, count, captures, photons)

    classes = {category: dict.fromkeys(TANK_CLASSES, 0) for category in CATEGORIES}
    times = {"cadmium": [], "other": []}
    isotopes = Counter()
    thermal_count, thermal_cd113 = 0, 0
    for event_id, mask in enumerate(masks):
        capture = captures.get(event_id)
        category = capture.category if capture else "uncaptured"
        classes[category][TANK_CLASSES[mask]] += 1
        if capture is not None:
            times[category].append(capture.time_us)
            isotopes[f"{capture.z}-{capture.a}"] += 1
            if capture.z == 48 and capture.neutron_energy_mev <= THERMAL_MAX_MEV:
                thermal_count += 1
                thermal_cd113 += capture.a == 113
    require(thermal_count >= 100 and 20 * thermal_cd113 >= 19 * thermal_count,
            f"Thermal Cd-113 check failed: {thermal_cd113}/{thermal_count}")
    photons_per_event = {event_id for event_id, _ in photons}
    execution = json.loads((raw / "execution.json").read_text())
    file_names = (
        "events.csv", "capture_photons.csv", "detector_deposits.csv", "capture_deposit_ids.csv",
        "conditions.json", "build/transport-source.tar.gz", "build/datasets.txt", "build/installed.txt",
    )
    run = {
        "conditions": conditions, "image_id": execution["image_id"], "native_command": execution["native_command"],
        "raw_sha256": {name: sha256(raw / name) for name in file_names},
        "fates": dict(fates),
        "stop_processes": dict(stop_processes),
        "tank_counts": classes,
        "capture_isotopes": dict(isotopes),
        "captures_without_logged_photons": len(captures.keys() - photons_per_event),
        "thermal_cadmium": {"n": thermal_count, "cd113": thermal_cd113},
    }
    return run, times, first_delays


def aggregate(paths, pilot):
    """Summarize the requested protocol after verifying each complete native run."""
    count = 1000 if pilot else 10000
    expected_seeds = (9061,) if pilot else FORMAL_SEEDS
    runs = sorted((check_run(path, count) for path in paths), key=lambda item: item[0]["conditions"]["seed"])
    require(tuple(run["conditions"]["seed"] for run, _, _ in runs) == expected_seeds,
            "Expected exactly the protocol's prescribed seeds")
    require(len({run["image_id"] for run, _, _ in runs}) == 1, "Transport image differs across seeds")
    n = count * len(runs)
    classes = {
        category: {
            side: sum(run["tank_counts"][category][side] for run, _, _ in runs)
            for side in TANK_CLASSES
        }
        for category in CATEGORIES
    }
    timing = {}
    for category in ("cadmium", "other"):
        times = [time for _, samples, _ in runs for time in samples[category]]
        histogram = Counter(bisect_right(TIME_EDGES_US, time) - 1 for time in times)
        timing[category] = {
            "median_capture_us": median(times) if times else None,
            "bins": [histogram[i] for i in range(len(TIME_EDGES_US) - 1)],
            "overflow": histogram[len(TIME_EDGES_US) - 1],
        }
    delays = [delay for _, _, samples in runs for delay in samples]
    return {
        "analysis_version": "1.0.0",
        "analysis_sha256": sha256(Path(__file__)),
        "experiment_id": "E06",
        "batch_id": "e06-pilot" if pilot else "e06-v1",
        "runs": [run for run, _, _ in runs],
        "generated": n,
        "captured": wilson(n - sum(classes["uncaptured"].values()), n),
        "cadmium": wilson(sum(classes["cadmium"].values()), n),
        "both_tanks": wilson(sum(group["both"] for group in classes.values()), n),
        "tank_counts": classes,
        "capture_time_edges_us": TIME_EDGES_US,
        "capture_timing": timing,
        "first_deposit_after_capture_us": {
            "count": len(delays), "median": median(delays) if delays else None,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    report = aggregate(args.runs, args.pilot)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
