"""Verify native E11 and E12 tables and summarize the external-particle studies.

Usage: python scripts/summarize_external.py {e11,e12} OUTPUT RUN...
Protocols: docs/e11_external_neutron_shield_plan.md, docs/e12_cosmic_muon_veto_plan.md.
"""

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from cowan_reines.config import EnergyCuts
from cowan_reines.external_response import BIN_US, WINDOWS_US, read_deposits, select_event, veto_bins
from cowan_reines.geant4_response import require, wilson

from summarize_e06_neutron import THERMAL_MAX_MEV, nonnegative, read_rows, sha256

ANALYSIS_VERSION = "1.0.0"
EVENTS_PER_RUN = 10000
RAW_FILES = (
    "primaries.csv", "fates.csv", "entries.csv", "captures.csv", "deposits.csv", "conditions.json",
    "build/transport-source.tar.gz", "build/datasets.txt", "build/installed.txt",
)
OUTCOMES = ("captured", "escaped", "stopped")
MOMENT_SIGMA = 4
CD113_MIN_THERMAL = 100

# E11: level -> (shield thickness in mm, CdCl2 mass fraction, formal seeds).
E11_LEVELS = {
    "t0": (0, 0.1691, (111001, 111002, 111003)),
    "t500": (500, 0.1691, (111101, 111102, 111103)),
    "t1016": (1016, 0.1691, (111201, 111202, 111203)),
    "nocd": (0, 0.0, (111301, 111302, 111303)),
}
E11_REFERENCE = "t0"
E11_TANKS = {"T0:L": "T0:L", "T0:R": "T0:R"}
E11_DETECTOR_VOLUMES = ("T0:L", "Target", "T0:R")
SOURCE_HALF_X_MM, FACE_HALF_MM = 618, 500
NEUTRON_SOURCE_Y_MM = -1600

# E12: formal seeds and the upper triad with its veto tank.
E12_SEEDS = (112001, 112002, 112003)
E12_LAYERS = ("S1", "A", "S2", "B", "S3")
E12_TANKS = {"S1": "T1:L", "S2": "T1:R"}
E12_VETO = "S3"
TOP_FACE_X_MM, MUON_START_GAP_MM = -946, 4
COS_MEAN, COS_SD = 0.8, math.sqrt(2 / 3 - 0.64)
GEOMETRY_PREDICTION = {"S2": 0.488, "S3": 0.238}


def moment_check(values, expected_mean, expected_sd, label):
    """Compare a sample mean with its expectation within MOMENT_SIGMA standard errors."""
    mean = math.fsum(values) / len(values)
    z = (mean - expected_mean) / (expected_sd / math.sqrt(len(values)))
    require(abs(z) <= MOMENT_SIGMA, f"Source moment out of range: {label} (z = {z:.2f})")
    return {"quantity": label, "mean": mean, "expected": expected_mean, "z": z}


def uniform_moments(values, half, label):
    """Check the mean and mean square of a uniform distribution on (-half, half)."""
    return [
        moment_check(values, 0, half / math.sqrt(3), f"mean {label}"),
        moment_check([v * v for v in values], half**2 / 3, half**2 * math.sqrt(4 / 45),
                     f"mean {label}^2"),
    ]


def check_conditions(raw, study, seed, expected):
    """Check the recorded transport conditions and the build of one run."""
    conditions = json.loads((raw / "conditions.json").read_text())
    require(conditions["study"] == study and conditions["seed"] == seed, "Unexpected study or seed")
    require(conditions["completed"] == EVENTS_PER_RUN, "Unexpected number of transported events")
    for key, value in expected.items():
        require(conditions[key] == value, f"Unexpected condition {key}: {conditions[key]}")
    require((conditions["geant4_version_code"], conditions["physics_list"], conditions["bin_width_us"],
             round(conditions["production_cut_mm"], 12), conditions["world_half_mm"])
            == (1143, "FTFP_BERT_HP", BIN_US, 0.1, 2500), "Transport conditions differ from the plan")
    require("nCapture" in conditions["neutron_processes"]
            and "nKiller" not in conditions["neutron_processes"],
            "Unexpected neutron capture or time-cut process")
    require("/G4NDL4.7.1\n" in (raw / "build/installed.txt").read_text(), "Unexpected G4NDL version")
    return conditions


def check_overlaps(raw, volumes):
    """Require one passed overlap check per placed volume and no failed one."""
    log = (raw / "transport.log").read_text(errors="replace")
    require(log.count("... OK!") == volumes and "Overlap is detected" not in log,
            f"Detector overlap check did not pass for all {volumes} volumes")


def read_primaries(path):
    """Read the primary ledger, one row per event in event order."""
    rows = []
    for event_id, row in enumerate(read_rows(path)):
        require(int(row["event_id"]) == event_id, "Missing or duplicate primary")
        values = {key: float(row[key]) for key in
                  ("x_mm", "y_mm", "z_mm", "ux", "uy", "uz", "kinetic_mev")}
        require(all(map(math.isfinite, values.values())), "Non-finite primary quantity")
        require(abs(math.hypot(values["ux"], values["uy"], values["uz"]) - 1) < 1e-12,
                "Primary direction is not a unit vector")
        rows.append({"pdg": int(row["pdg"]), **values})
    require(len(rows) == EVENTS_PER_RUN, "Unexpected number of primaries")
    return rows


def read_fates(path, volumes):
    """Validate the terminal ledger of the primaries."""
    fates = []
    for event_id, row in enumerate(read_rows(path)):
        require(int(row["event_id"]) == event_id, "Missing or duplicate fate")
        outcome = row["outcome"]
        require(outcome in OUTCOMES and row["volume"] in volumes and row["process"],
                "Invalid terminal step")
        time_us, energy = nonnegative(row["time_us"]), nonnegative(row["pre_end_kinetic_mev"])
        if outcome == "captured":
            z, a = int(row["capture_z"]), int(row["capture_a"])
            require(row["process"] == "nCapture" and 1 <= z <= a, "Invalid capture record")
        else:
            require(row["capture_z"] == row["capture_a"] == "", "Capture nucleus without a capture")
            z = a = None
        fates.append({"outcome": outcome, "volume": row["volume"], "time_us": time_us,
                      "energy_mev": energy, "z": z, "a": a})
    require(len(fates) == EVENTS_PER_RUN, "Unexpected number of fates")
    return fates


def read_entries(path, layers):
    """Read the first entry of the primary into each layer."""
    entries = defaultdict(dict)
    for row in read_rows(path):
        event_id, volume = int(row["event_id"]), row["volume"]
        require(0 <= event_id < EVENTS_PER_RUN and volume in layers, "Invalid entry record")
        require(volume not in entries[event_id], "Duplicate layer entry")
        entries[event_id][volume] = (nonnegative(row["time_us"]), nonnegative(row["kinetic_mev"]))
    return entries


def read_captures(path, volumes, fates):
    """Read all neutron captures and match the primary's to the terminal ledger."""
    captures = []
    primary = {}
    for row in read_rows(path):
        event_id = int(row["event_id"])
        track, parent = int(row["track_id"]), int(row["parent_id"])
        z, a = int(row["capture_z"]), int(row["capture_a"])
        require(0 <= event_id < EVENTS_PER_RUN and row["volume"] in volumes, "Invalid capture record")
        require(track >= 1 and parent >= 0 and (track == 1) == (parent == 0) and 1 <= z <= a,
                "Invalid capture track or nucleus")
        capture = {"event_id": event_id, "primary": track == 1, "volume": row["volume"],
                   "time_us": nonnegative(row["time_us"]),
                   "energy_mev": nonnegative(row["pre_capture_kinetic_mev"]), "z": z, "a": a}
        captures.append(capture)
        if capture["primary"]:
            require(event_id not in primary, "Primary captured twice")
            primary[event_id] = capture
    for event_id, fate in enumerate(fates):
        capture = primary.get(event_id)
        require((fate["outcome"] == "captured") == (capture is not None),
                "Primary capture missing from one of the ledgers")
        if capture:
            require((capture["volume"], capture["time_us"], capture["z"], capture["a"])
                    == (fate["volume"], fate["time_us"], fate["z"], fate["a"]),
                    "Primary capture differs between the ledgers")
    return captures


def record_common(raw, conditions):
    """Collect the provenance fields shared by every run record."""
    execution = json.loads((raw / "execution.json").read_text())
    return {
        "conditions": conditions,
        "image_id": execution["image_id"],
        "native_command": execution["native_command"],
        "raw_sha256": {name: sha256(raw / name) for name in RAW_FILES},
    }


def fate_label(fate):
    """Describe a terminal step, with the nucleus for a capture."""
    label = f"{fate['outcome']}:{fate['volume']}"
    return f"{label}:Z{fate['z']}A{fate['a']}" if fate["outcome"] == "captured" else label


def cadmium_counts(captures):
    """Count cadmium captures and the Cd-113 share of thermal ones (all neutrons)."""
    cadmium = [c for c in captures if c["z"] == 48]
    thermal = [c for c in cadmium if c["energy_mev"] <= THERMAL_MAX_MEV]
    return {"cadmium": len(cadmium), "thermal": len(thermal),
            "thermal_cd113": sum(c["a"] == 113 for c in thermal),
            "isotopes": dict(sorted(Counter(c["a"] for c in cadmium).items()))}


def ratio_interval(k1, n1, k0, n0):
    """Return the ratio of two independent proportions and a 95 percent interval.

    The Katz log interval is used when both counts are positive; with no events in the
    numerator, the upper limit is the Wilson upper limit divided by the reference fraction.
    """
    require(k0 > 0, "Reference count must be positive")
    p1, p0 = k1 / n1, k0 / n0
    if k1 == 0:
        return {"ratio": 0.0, "ci95": [0.0, wilson(0, n1)["wilson95"][1] / p0],
                "method": "zero numerator: Wilson upper limit / reference fraction"}
    se = math.sqrt(1 / k1 - 1 / n1 + 1 / k0 - 1 / n0)
    ratio = p1 / p0
    return {"ratio": ratio, "ci95": [ratio * math.exp(-1.96 * se), ratio * math.exp(1.96 * se)],
            "method": "Katz log interval"}


def per_seed(counts, n):
    """Describe the seed-to-seed variation of a fraction."""
    values = [k / n for k in counts]
    return {"values": values, "mean": statistics.mean(values), "sample_sd": statistics.stdev(values)}


# --- E11 ---------------------------------------------------------------------------

def check_e11_run(raw):
    """Verify one native E11 run and count its candidates per event."""
    seed = json.loads((raw / "conditions.json").read_text())["seed"]
    level = next((name for name, (_, _, seeds) in E11_LEVELS.items() if seed in seeds), None)
    require(level is not None, "Run is not part of the E11 protocol")
    shield, salt, _ = E11_LEVELS[level]
    conditions = check_conditions(raw, "e11", seed, {
        "primary": "neutron", "kinetic_energy_mev": 2, "layout": "single_triad",
        "shield_thickness_mm": shield, "shield_material": "G4_WATER", "shield_density_g_cm3": 0.5,
        "cdcl2_mass_fraction": salt, "target_composition": "isotope_components",
    })
    check_overlaps(raw, 4 if shield else 3)
    layers = (("Shield",) if shield else ()) + E11_DETECTOR_VOLUMES
    primaries = read_primaries(raw / "primaries.csv")
    for p in primaries:
        require(p["pdg"] == 2112 and p["kinetic_mev"] == 2 and p["y_mm"] == NEUTRON_SOURCE_Y_MM
                and (p["ux"], p["uy"], p["uz"]) == (0, 1, 0), "Unexpected neutron source")
        require(abs(p["x_mm"]) < SOURCE_HALF_X_MM and abs(p["z_mm"]) < FACE_HALF_MM,
                "Neutron outside the source face")
    moments = (uniform_moments([p["x_mm"] for p in primaries], SOURCE_HALF_X_MM, "x")
               + uniform_moments([p["z_mm"] for p in primaries], FACE_HALF_MM, "z"))
    fates = read_fates(raw / "fates.csv", ("World",) + layers)
    entries = read_entries(raw / "entries.csv", layers)
    captures = read_captures(raw / "captures.csv", ("World",) + layers, fates)
    cadmium = cadmium_counts(captures)
    if salt:
        if cadmium["thermal"] >= CD113_MIN_THERMAL:
            require(20 * cadmium["thermal_cd113"] >= 19 * cadmium["thermal"],
                    f"Thermal Cd-113 check failed: {cadmium}")
    else:
        require(cadmium["cadmium"] == 0, "Cadmium capture in a target without cadmium")
    deposits = read_deposits(raw / "deposits.csv", EVENTS_PER_RUN, E11_TANKS)
    events = []
    next_id = 0
    for event_id in range(EVENTS_PER_RUN):
        selection, next_id = select_event(deposits.get(event_id, ()), E11_TANKS,
                                          first_hit_id=next_id, triad_id="T0")
        kinds = [c for c in selection.candidates if c.classification != "rejected"]
        events.append({
            "delayed": min((c.time_us for c in kinds if c.classification == "delayed"), default=None),
            "prompt": any(c.classification == "prompt" for c in kinds),
            "pairs": [selection.pairs_by_window[w] > 0 for w in WINDOWS_US],
        })
    detector_entries = [min((entries[e][v] for v in E11_DETECTOR_VOLUMES if v in entries[e]),
                            default=None) for e in range(EVENTS_PER_RUN)]
    delayed_by_fate = Counter(fate_label(fates[e]) for e, ev in enumerate(events) if ev["delayed"] is not None)
    record = {
        **record_common(raw, conditions),
        "level": level,
        "source_moments": moments,
        "fates": dict(sorted(Counter(map(fate_label, fates)).items())),
        "entered_shield": sum("Shield" in entries[e] for e in range(EVENTS_PER_RUN)),
        "entered_detector": sum(entry is not None for entry in detector_entries),
        "entered_target": sum("Target" in entries[e] for e in range(EVENTS_PER_RUN)),
        "neutron_captures": len(captures),
        "primary_captures": sum(c["primary"] for c in captures),
        "cadmium_captures": cadmium,
        "delayed_events": sum(ev["delayed"] is not None for ev in events),
        "prompt_events": sum(ev["prompt"] for ev in events),
        "fake_pair_events": [sum(ev["pairs"][i] for ev in events) for i in range(len(WINDOWS_US))],
        "delayed_events_by_primary_fate": dict(sorted(delayed_by_fate.items())),
    }
    samples = {
        "delayed_times_us": [ev["delayed"] for ev in events if ev["delayed"] is not None],
        "detector_entry_mev": [entry[1] for entry in detector_entries if entry is not None],
    }
    return record, samples


def summarize_e11_level(level, runs, reference=None):
    """Pool the three seeds of one E11 level; every denominator is the generated neutrons."""
    shield, salt, seeds = E11_LEVELS[level]
    require(tuple(record["conditions"]["seed"] for record, _ in runs) == seeds,
            f"Expected exactly the prescribed seeds for level {level}")
    n = EVENTS_PER_RUN * len(runs)
    total = lambda key: sum(record[key] for record, _ in runs)  # noqa: E731
    delayed = [t for _, samples in runs for t in samples["delayed_times_us"]]
    energies = [e for _, samples in runs for e in samples["detector_entry_mev"]]
    fates, by_fate = Counter(), Counter()
    cadmium = Counter()
    for record, _ in runs:
        fates.update(record["fates"])
        by_fate.update(record["delayed_events_by_primary_fate"])
        cadmium.update({k: v for k, v in record["cadmium_captures"].items() if k != "isotopes"})
    summary = {
        "level": level, "shield_thickness_mm": shield, "cdcl2_mass_fraction": salt,
        "seeds": list(seeds), "generated": n,
        "delayed_events": wilson(total("delayed_events"), n),
        "delayed_events_per_seed": per_seed([r["delayed_events"] for r, _ in runs], EVENTS_PER_RUN),
        "prompt_events": wilson(total("prompt_events"), n),
        "fake_pair_events": [
            {"window_us": w, **wilson(sum(r["fake_pair_events"][i] for r, _ in runs), n)}
            for i, w in enumerate(WINDOWS_US)
        ],
        "median_first_delayed_us": statistics.median(delayed) if delayed else None,
        "entered_shield": wilson(total("entered_shield"), n),
        "entered_detector": wilson(total("entered_detector"), n),
        "entered_target": wilson(total("entered_target"), n),
        "median_detector_entry_mev": statistics.median(energies) if energies else None,
        "detector_entry_below_1ev": sum(e < 1e-6 for e in energies),
        "fates": dict(sorted(fates.items())),
        "delayed_events_by_primary_fate": dict(sorted(by_fate.items())),
        "neutron_captures": total("neutron_captures"),
        "cadmium_captures": dict(cadmium),
        "runs": [record for record, _ in runs],
    }
    if reference is not None:
        summary["delayed_ratio_to_unshielded"] = ratio_interval(
            summary["delayed_events"]["k"], n, reference["delayed_events"]["k"], reference["generated"])
    return summary, delayed


def aggregate_e11(paths):
    """Verify every E11 run and summarize the four levels."""
    runs = sorted(map(check_e11_run, paths), key=lambda item: item[0]["conditions"]["seed"])
    require(len({record["image_id"] for record, _ in runs}) == 1, "Transport image differs across runs")
    require(len(runs) == sum(len(seeds) for _, _, seeds in E11_LEVELS.values()), "Missing E11 runs")
    by_level = {level: [run for run in runs if run[0]["level"] == level] for level in E11_LEVELS}
    reference, _ = summarize_e11_level(E11_REFERENCE, by_level[E11_REFERENCE])
    levels, delayed_times = [], {}
    for level in E11_LEVELS:
        summary, times = summarize_e11_level(
            level, by_level[level], None if level == E11_REFERENCE else reference)
        levels.append(summary)
        delayed_times[level] = sorted(times)
    named = {summary["level"]: summary for summary in levels}
    ratio = lambda level: named[level]["delayed_ratio_to_unshielded"]  # noqa: E731
    predictions = {
        "unshielded_delayed_fraction_5_to_15_percent": {
            "observed": named["t0"]["delayed_events"], "range": [0.05, 0.15],
            "point_in_range": 0.05 <= named["t0"]["delayed_events"]["fraction"] <= 0.15},
        "unshielded_fake_pairs_at_most_1_percent": {
            "observed_max_fraction": max(w["fraction"] for w in named["t0"]["fake_pair_events"]),
            "point_in_range": all(w["fraction"] <= 0.01 for w in named["t0"]["fake_pair_events"])},
        "shield_500_ratio_1_30_to_1_3": {
            **ratio("t500"), "range": [1 / 30, 1 / 3],
            "point_in_range": 1 / 30 <= ratio("t500")["ratio"] <= 1 / 3},
        "shield_1016_ratio_below_1_10": {
            **ratio("t1016"), "range": [0, 0.1], "point_in_range": ratio("t1016")["ratio"] < 0.1},
        "no_cadmium_ratio_at_most_1_10": {
            **ratio("nocd"), "range": [0, 0.1], "point_in_range": ratio("nocd")["ratio"] <= 0.1},
    }
    return {
        "analysis_version": ANALYSIS_VERSION,
        "analysis_sha256": {name: sha256(Path(__file__).with_name(name))
                            for name in ("summarize_external.py", "summarize_e06_neutron.py")},
        "experiment_id": "E11", "batch_id": "e11-v1",
        "plan": "docs/e11_external_neutron_shield_plan.md",
        "primary_metric": "events with at least one delayed-type candidate",
        "energy_cuts": asdict(EnergyCuts()),
        "windows_us": list(WINDOWS_US), "bin_width_us": BIN_US,
        "thermal_max_mev": THERMAL_MAX_MEV,
        "levels": levels, "predictions": predictions,
        "delayed_times_us": delayed_times,
    }


# --- E12 ---------------------------------------------------------------------------

def check_e12_run(raw):
    """Verify one native E12 run and classify its upper-triad coincidences."""
    seed = json.loads((raw / "conditions.json").read_text())["seed"]
    require(seed in E12_SEEDS, "Run is not part of the E12 protocol")
    conditions = check_conditions(raw, "e12", seed, {
        "primary": "mu- (even event), mu+ (odd event)", "kinetic_energy_mev": 4000,
        "layout": "two_triads", "shield_thickness_mm": 0, "cdcl2_mass_fraction": 0.1691,
        "target_composition": "isotope_components",
    })
    check_overlaps(raw, len(E12_LAYERS))
    primaries = read_primaries(raw / "primaries.csv")
    top = []
    for event_id, p in enumerate(primaries):
        require(p["pdg"] == (13 if event_id % 2 == 0 else -13), "Muon charge does not alternate")
        require(p["kinetic_mev"] == 4000 and p["ux"] > 0, "Unexpected muon source")
        step = MUON_START_GAP_MM / p["ux"]
        y, z = p["y_mm"] + p["uy"] * step, p["z_mm"] + p["uz"] * step
        require(abs(p["x_mm"] + p["ux"] * step - TOP_FACE_X_MM) < 1e-9
                and abs(y) < FACE_HALF_MM + 1e-9 and abs(z) < FACE_HALF_MM + 1e-9,
                "Muon does not cross the top face")
        top.append((y, z))
    moments = ([moment_check([p["ux"] for p in primaries], COS_MEAN, COS_SD, "mean cos(theta)")]
               + uniform_moments([y for y, _ in top], FACE_HALF_MM, "y at top face")
               + uniform_moments([z for _, z in top], FACE_HALF_MM, "z at top face"))
    fates = read_fates(raw / "fates.csv", ("World",) + E12_LAYERS)
    entries = read_entries(raw / "entries.csv", E12_LAYERS)
    require(all("S1" in entries[e] for e in range(EVENTS_PER_RUN)), "A muon missed the top tank")
    captures = read_captures(raw / "captures.csv", ("World",) + E12_LAYERS, fates)
    deposits = read_deposits(raw / "deposits.csv", EVENTS_PER_RUN, ("S1", "S2", "S3"))
    flags = Counter()
    table = Counter()
    survivors = []
    next_id = 0
    for event_id in range(EVENTS_PER_RUN):
        items = deposits.get(event_id, ())
        selection, next_id = select_event(items, E12_TANKS, first_hit_id=next_id, triad_id="T1")
        vetoed_bins = veto_bins(items, E12_VETO)
        event = Counter()
        for candidate in selection.candidates:
            passed = candidate.classification != "rejected"
            vetoed = round(candidate.time_us / BIN_US) in vetoed_bins
            table[("pass" if passed else "fail", "vetoed" if vetoed else "kept")] += 1
            event.update({"coincidence": 1, "energy_pass": passed, "vetoed": vetoed,
                          "surviving": passed and not vetoed})
            if passed and not vetoed:
                survivors.append({
                    "seed": seed, "event_id": event_id, "time_us": candidate.time_us,
                    "classification": candidate.classification,
                    "energy_left_mev": candidate.energy_left_mev,
                    "energy_right_mev": candidate.energy_right_mev,
                    "muon_entered": [v for v in E12_LAYERS if v in entries[event_id]],
                    "neutron_captures": [
                        {k: c[k] for k in ("volume", "time_us", "z", "a")}
                        for c in captures if c["event_id"] == event_id],
                })
        flags.update(key for key, value in event.items() if value)
    record = {
        **record_common(raw, conditions),
        "source_moments": moments,
        "muon_charge": dict(Counter("mu-" if p["pdg"] == 13 else "mu+" for p in primaries)),
        "fates": dict(sorted(Counter(map(fate_label, fates)).items())),
        "entered": {v: sum(v in entries[e] for e in range(EVENTS_PER_RUN)) for v in E12_LAYERS},
        "events": {key: flags[key] for key in ("coincidence", "energy_pass", "vetoed", "surviving")},
        "coincidence_bins": {f"{a}_{b}": table[(a, b)] for a in ("pass", "fail")
                             for b in ("kept", "vetoed")},
        "neutron_captures": len(captures),
        "neutron_captures_by_nucleus": dict(sorted(Counter(
            f"{c['volume']}:Z{c['z']}A{c['a']}" for c in captures).items())),
        "events_with_neutron_capture": len({c["event_id"] for c in captures}),
    }
    return record, survivors


def aggregate_e12(paths):
    """Verify every E12 run and summarize the cut flow."""
    runs = sorted(map(check_e12_run, paths), key=lambda item: item[0]["conditions"]["seed"])
    require(tuple(record["conditions"]["seed"] for record, _ in runs) == E12_SEEDS,
            "Expected exactly the prescribed E12 seeds")
    require(len({record["image_id"] for record, _ in runs}) == 1, "Transport image differs across runs")
    n = EVENTS_PER_RUN * len(runs)
    records = [record for record, _ in runs]
    events = {key: wilson(sum(r["events"][key] for r in records), n)
              for key in ("coincidence", "energy_pass", "vetoed", "surviving")}
    seeds = {key: per_seed([r["events"][key] for r in records], EVENTS_PER_RUN) for key in events}
    bins = {key: sum(r["coincidence_bins"][key] for r in records) for key in records[0]["coincidence_bins"]}
    entered = {v: wilson(sum(r["entered"][v] for r in records), n) for v in E12_LAYERS}
    coincidences = events["coincidence"]["k"]
    vetoed_share = wilson(events["vetoed"]["k"], coincidences)
    energy_share = wilson(events["energy_pass"]["k"], coincidences)
    captures = Counter()
    for r in records:
        captures.update(r["neutron_captures_by_nucleus"])
    return {
        "analysis_version": ANALYSIS_VERSION,
        "analysis_sha256": {name: sha256(Path(__file__).with_name(name))
                            for name in ("summarize_external.py", "summarize_e06_neutron.py")},
        "experiment_id": "E12", "batch_id": "e12-v1",
        "plan": "docs/e12_cosmic_muon_veto_plan.md",
        "triad": {"left": "S1", "right": "S2", "veto": E12_VETO},
        "bin_width_us": BIN_US, "generated": n,
        "events": events, "events_per_seed": seeds,
        "vetoed_among_coincidences": vetoed_share,
        "energy_pass_among_coincidences": energy_share,
        "coincidence_bins": bins,
        "entered": entered,
        "neutron_captures": sum(r["neutron_captures"] for r in records),
        "events_with_neutron_capture": sum(r["events_with_neutron_capture"] for r in records),
        "neutron_captures_by_nucleus": dict(sorted(captures.items())),
        "survivors": [s for _, survivors in runs for s in survivors],
        "predictions": {
            "coincidence_about_49_percent": {"observed": events["coincidence"]["fraction"],
                                             "geometry_s2": GEOMETRY_PREDICTION["S2"]},
            "veto_removes_about_49_percent_of_coincidences": {
                "observed": vetoed_share["fraction"],
                "geometry_s3_over_s2": GEOMETRY_PREDICTION["S3"] / GEOMETRY_PREDICTION["S2"]},
            "energy_cut_removes_almost_all": {"observed_pass_share": energy_share["fraction"]},
            "surviving_at_most_0_1_percent": {
                "observed": events["surviving"], "point_in_range": events["surviving"]["fraction"] <= 0.001},
            "geometry_entry_fractions": {v: {"observed": entered[v]["fraction"], "geometry": p}
                                         for v, p in GEOMETRY_PREDICTION.items()},
        },
        "runs": records,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=("e11", "e12"))
    parser.add_argument("output", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    report = (aggregate_e11 if args.study == "e11" else aggregate_e12)(args.runs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
