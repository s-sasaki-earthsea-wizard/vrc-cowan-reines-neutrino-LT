"""Summarize the E07 inverse beta decay runs: stage 1, stage 2 and the judgments.

Conditions, seeds, predictions and judgments are fixed in docs/e07_ibd_cadmium_plan.md.
The raw root holds the primaries (e07-v1-primaries-s7SS), the transports
(e07-v1-<level>-s<seed>) and the check runs. Stage 2 observations, truth, candidates
and pairs are written next to them (e07-v1-on-<level>-s7SS, e07-v1-off-s75SS).
Usage: python scripts/summarize_e07_ibd.py RAW_ROOT RESULTS_DIR [--stage-dir LOCAL_DIR]
With --stage-dir, stage 2 files are written on local disk first and copied to the raw
root after their SHA-256 is checked.
The summary stops before writing anything when a plan check (3-5, 7, 8) fails or a run
used another Cd-113 abundance than the natural one.
"""

import argparse
import csv
import hashlib
import json
import math
import platform
import shlex
import subprocess
import sys
import shutil
import tempfile
from pathlib import Path

import numpy as np

from cowan_reines import ibd_response as ibd
from cowan_reines.correlated_evaluation import PeriodCounts, on_off_difference
from cowan_reines.geant4_response import wilson

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_VERSION = "1.0.1"
BATCH = "e07-v1"
LEVELS = (("cd0", 0.0, 1070), ("cd005", 0.09236, 1071), ("cd010", 0.1691, 1072))
RUNS = range(1, 11)
# Plan check 5: the pilot's Geant4 seed, level, Python seed and event count.
PILOT = {"seed": 9072, "fraction": 0.1691, "python_seed": 799, "count": 1000}
OFF_SEEDS = tuple(750 + i for i in RUNS)
TOLERANCE_SIGMA = 3
POISSON_SIGMA = 4
LOW, HIGH = "cd005", "cd010"
E05_PROMPT = (4935, 30000)
E10_DELAYED = (10242, 30000)
STAGE2_FILES = ("hits.csv", "hit_truth.csv", "events.csv")


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                    encoding="utf-8")


def write_csv(path: Path, columns, rows) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def provenance() -> dict:
    """Record the commit and the hashes of the code and plan behind the numbers."""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    sources = [
        *sorted((ROOT / "simulation/pylogic/src/cowan_reines").glob("*.py")),
        Path(__file__).resolve(), ROOT / "scripts/make_e07_primaries.py",
        ROOT / "scripts/run_e07_transport.py", ROOT / "simulation/geant4/cowan_reines_ibd.cc",
        ROOT / "docs/e07_ibd_cadmium_plan.md", ROOT / "pyproject.toml", ROOT / "uv.lock",
    ]
    return {
        "command": shlex.join(sys.orig_argv),
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "software": {"python": platform.python_version(), "numpy": np.__version__,
                     "platform": platform.platform()},
        "source_sha256": {str(p.relative_to(ROOT)): sha256(p) for p in sources},
    }


def raw_manifest(path: Path) -> dict:
    return {str(p.relative_to(path)): sha256(p) for p in sorted(path.rglob("*")) if p.is_file()}


def file_names(path: Path) -> set:
    return {str(p.relative_to(path)) for p in path.rglob("*") if p.is_file()}


def require_natural_cd113(conditions: dict, name: str) -> None:
    """E07 runs use natural Cd; transports made before the Cd-113 option omit the scale."""
    ibd.require(conditions.get("cd113_scale", 1) == 1, f"{name}: Cd-113 abundance is not natural")


def read_times(primaries: Path) -> tuple[list[float], dict]:
    """Return the stage 2 event times and the verified primary metadata."""
    meta = json.loads((primaries / "primaries.json").read_text())
    for name, digest in meta["sha256"].items():
        ibd.require(sha256(primaries / name) == digest, f"{primaries.name}/{name} changed")
    times = []
    with (primaries / "truth.csv").open(newline="") as source:
        for index, row in enumerate(csv.DictReader(source)):
            ibd.require(int(row["event_id"]) == index, "Truth rows out of order")
            times.append(float(row["event_time_us"]))
    ibd.require(len(times) == meta["count"], "Truth count differs from the metadata")
    return times, meta


def check_transport(native: Path, run: ibd.NativeRun, seed: int, fraction: float,
                    primaries_meta: dict) -> dict:
    """Tie one transport to its seed, its level and the primaries it read."""
    execution = json.loads((native / "execution.json").read_text())
    conditions = run.conditions
    ibd.require(conditions["seed"] == seed, "Transport seed differs from the plan")
    ibd.require(conditions["cdcl2_mass_fraction"] == fraction, "Transport level differs")
    ibd.require(execution["primaries_sha256"] == primaries_meta["sha256"],
                "Transport read other primaries")
    return {"image_id": execution["image_id"], "elapsed_s": execution["elapsed_s"],
            "cd_per_h": conditions["cd_per_h"],
            "solution_density_g_cm3": conditions["solution_density_g_cm3"],
            "native_command": execution["native_command"]}


def thermal_check(truth: dict, fraction: float) -> dict:
    """Plan check 7: Cd-113 dominates thermal Cd captures; no Cd capture without Cd."""
    if fraction == 0:
        return {"cadmium_captures": truth["cadmium_captures_all_neutrons"],
                "pass": truth["cadmium_captures_all_neutrons"] == 0}
    thermal, cd113 = truth["thermal_cadmium_captures"], truth["thermal_cadmium_113"]
    return {"thermal": thermal, "cd113": cd113, "fraction": cd113 / thermal if thermal else 0.0,
            "pass": thermal >= 100 and cd113 >= 0.95 * thermal}


def write_stage2(raw: Path, observation: ibd.Stage2Observation, selected: dict) -> dict:
    """Persist one stage 2 interval: hits, truth, and each selection's candidates and pairs."""
    raw.mkdir()
    write_csv(raw / "hits.csv", ("hit_id", "time_us", "detector_id", "energy_mev"),
              ((h.hit_id, repr(h.time_us), h.detector_id, repr(h.energy_mev))
               for h in observation.hits))
    write_csv(raw / "hit_truth.csv", ("hit_id", "event_id", "source"),
              ((hit_id, event, source) for hit_id in sorted(observation.hit_events)
               for event, source in sorted(observation.hit_events[hit_id])))
    write_csv(raw / "events.csv", ("event_id", "origin", "time_us", "background_stage"),
              ((e.event_id, e.origin, repr(e.event_time_us), e.background_stage or "")
               for e in observation.events))
    for name, (candidates, pairs) in selected.items():
        write_csv(raw / f"candidates-{name}.csv",
                  ("left_hit_id", "right_hit_id", "time_us", "energy_left_mev",
                   "energy_right_mev", "classification"),
                  ((*c.candidate_id, repr(c.time_us), repr(c.energy_left_mev),
                    repr(c.energy_right_mev), c.classification) for c in candidates))
        write_csv(raw / f"pairs-{name}.csv",
                  ("prompt_left_hit_id", "prompt_right_hit_id", "delayed_left_hit_id",
                   "delayed_right_hit_id", "delta_t_us"),
                  ((*p.prompt_candidate_id, *p.delayed_candidate_id, repr(p.delta_t_us))
                   for p in pairs))
    return raw_manifest(raw)


def stage2_run(seed: int, raw: Path, run=None, times=None) -> dict:
    observation = ibd.stage2_observation(seed, run, times)
    selections, selected = {}, {}
    for selection in ibd.SELECTIONS:
        record, candidates, pairs, _ = ibd.stage2_counts(observation, selection)
        selections[selection.name] = record
        selected[selection.name] = (candidates, pairs)
    digests = write_stage2(raw, observation, selected)
    return {"seed": seed, "signal_events": observation.signal_events,
            "background_events": observation.background_counts,
            "hits": len(observation.hits), "selections": selections, "raw_sha256": digests}


def pooled_tally(records: list[dict], selection: str) -> ibd.Tally:
    tally = ibd.Tally()
    for record in records:
        tally.merge(ibd.Tally.from_dict(record["stage1"]["selections"][selection]))
    return tally


def pooled_truth(records: list[dict]) -> dict:
    keys = ("events", "primary_neutron_captured", "primary_neutron_captured_by_11us",
            "target_captured", "target_captured_by_11us", "target_cadmium_0.75_7us",
            "cadmium_captures_all_neutrons", "thermal_cadmium_captures", "thermal_cadmium_113")
    truth = {key: sum(r["stage1"]["truth"][key] for r in records) for key in keys}
    for key in ("outcomes", "primary_neutron_capture_nuclei", "capture_condition_met"):
        merged: dict[str, int] = {}
        for record in records:
            for name, value in record["stage1"]["truth"][key].items():
                merged[name] = merged.get(name, 0) + value
        truth[key] = dict(sorted(merged.items()))
    return truth


def fraction(k: int, n: int) -> dict:
    return wilson(k, n)


def strip_histograms(record: dict) -> None:
    """Drop per-run delay histograms once pooled; the pooled ones are kept."""
    for selection in record.get("stage1", {}).get("selections", {}).values():
        selection.pop("delta_t_histogram")
    stage2 = record.get("stage2_on", record)
    for selection in stage2["selections"].values():
        selection.pop("delta_t_histogram")


def stage1_level(records: list[dict]) -> dict:
    truth = pooled_truth(records)
    n = truth["events"]
    result = {"truth": truth}
    for selection in ibd.SELECTIONS:
        tally = pooled_tally(records, selection.name)
        ibd.require(tally.events == n, "Stage 1 events differ from the truth")
        count = tally.ranges[ibd.SIGNAL_RANGE]
        mean = ibd.sample_mean(count, tally.sum_bins, tally.sum_bins_squared) if count > 1 else None
        result[selection.name] = {
            **tally.as_dict(),
            "fractions": {
                "prompt": fraction(tally.prompt_events, n),
                "delayed": fraction(tally.delayed_events, n),
                **{f"pairs_{name}": fraction(tally.ranges[name], n) for name in ibd.RANGES},
            },
            "m1_us": None if mean is None else {"mean": mean[0], "sigma": math.sqrt(mean[1])},
        }
    target = truth["target_captured"]
    window = truth["target_cadmium_0.75_7us"]
    result["r3_factors"] = {
        "eps1_target_capture": fraction(target, n),
        "eps2_cadmium_0.75_7us": fraction(window, target) if target else None,
        "eps3_capture_condition": {name: fraction(k, window) if window else None
                                   for name, k in truth["capture_condition_met"].items()},
        "captured_by_11us_all": fraction(truth["primary_neutron_captured_by_11us"],
                                         truth["primary_neutron_captured"]),
        "captured_by_11us_target": fraction(truth["target_captured_by_11us"], target)
        if target else None,
    }
    return result


def pooled_stage2(records: list[dict], selection: str) -> dict:
    """Sum one selection's stage 2 counts over runs."""
    rows = [r["selections"][selection] for r in records]
    ranges = {name: {key: sum(row["ranges"][name][key] for row in rows)
                     for key in ("accepted", "signal", "accidental")} for name in ibd.RANGES}
    accidental = {name: {key: math.fsum(row["accidental_estimate"][name][key] for row in rows)
                         for key in ("mean", "variance")} for name in ibd.RANGES}
    return {
        "runs": len(rows), "duration_s": ibd.STAGE2_DURATION_S * len(rows),
        **{key: sum(row[key] for row in rows) for key in (
            "prompt_candidates", "delayed_candidates", "rejected_candidates", "accepted_pairs",
            "early_pairs", "early_pairs_with_later_delayed")},
        "ranges": ranges, "accidental_estimate": accidental,
        "sum_bins": {key: sum(row["sum_bins"][key] for row in rows) for key in ("all", "signal")},
        "sum_bins_squared": {key: sum(row["sum_bins_squared"][key] for row in rows)
                             for key in ("all", "signal")},
        "delta_t_histogram": [sum(v) for v in zip(*(row["delta_t_histogram"] for row in rows))],
    }


def period(pooled: dict, name: str) -> PeriodCounts:
    return PeriodCounts(pooled["duration_s"], pooled["ranges"][name]["accepted"],
                        pooled["accidental_estimate"][name]["mean"],
                        pooled["accidental_estimate"][name]["variance"])


def stage2_level(on: dict, off: dict) -> dict:
    """R3's side-band method and the E09 on-off difference for one level and selection."""
    signal_k = on["ranges"][ibd.SIGNAL_RANGE]["accepted"]
    side_k = on["ranges"][ibd.SIDE_RANGE]["accepted"]
    net_on = ibd.r3_net(signal_k, side_k)
    net_off = ibd.r3_net(off["ranges"][ibd.SIGNAL_RANGE]["accepted"],
                         off["ranges"][ibd.SIDE_RANGE]["accepted"])
    m2 = None
    if signal_k - side_k * ibd.SIDE_SCALE > 0:
        mean, variance = ibd.r3_mean(signal_k, on["sum_bins"]["all"],
                                     on["sum_bins_squared"]["all"], side_k)
        m2 = {"mean": mean, "sigma": math.sqrt(variance)}
    true_signal = on["ranges"][ibd.SIGNAL_RANGE]["signal"]
    true_mean = None
    if true_signal > 1:
        mean, variance = ibd.sample_mean(true_signal, on["sum_bins"]["signal"],
                                         on["sum_bins_squared"]["signal"])
        true_mean = {"mean": mean, "sigma": math.sqrt(variance)}
    side_signal = on["ranges"][ibd.SIDE_RANGE]["signal"]
    return {
        "r3_net_on": {"value": net_on[0], "sigma": math.sqrt(net_on[1])},
        "r3_net_off": {"value": net_off[0], "sigma": math.sqrt(net_off[1])},
        "r3_net_on_minus_off": {"value": net_on[0] - net_off[0],
                                "sigma": math.sqrt(net_on[1] + net_off[1])},
        "m2_us": m2,
        "true_signal_mean_0.75_7_us": true_mean,
        "true_signal_pairs_in_side_band": side_signal,
        "r3_oversubtraction": side_signal * ibd.SIDE_SCALE,
        "r3_oversubtraction_relative": side_signal * ibd.SIDE_SCALE / true_signal
        if true_signal else None,
        "signal_to_accidental_0.75_7": true_signal / on["ranges"][ibd.SIGNAL_RANGE]["accidental"]
        if on["ranges"][ibd.SIGNAL_RANGE]["accidental"] else None,
        "accidental_on_over_off_0.75_7": (
            on["ranges"][ibd.SIGNAL_RANGE]["accidental"] / on["duration_s"])
        / (off["ranges"][ibd.SIGNAL_RANGE]["accepted"] / off["duration_s"]),
        "d_acc": {name: on_off_difference(period(on, name), period(off, name))
                  for name in ("0-30", ibd.SIGNAL_RANGE)},
    }


def judge(stage1: dict, stage2: dict) -> dict:
    """The eight pre-registered judgments of the plan (main selection only)."""
    def diff(a, b):
        return a["mean"] - b["mean"], math.hypot(a["sigma"], b["sigma"])

    s1, s2 = stage1, stage2
    dm1, sigma_dm1 = diff(s1[LOW]["main"]["m1_us"], s1[HIGH]["main"]["m1_us"])
    dm2, sigma_dm2 = diff(s2[LOW]["main"]["m2_us"], s2[HIGH]["main"]["m2_us"])

    def count_ratio(name):
        a, b = s1[HIGH]["main"]["ranges"][name], s1[LOW]["main"]["ranges"][name]
        value, variance = ibd.ratio(a, a, b, b)
        return value, math.sqrt(variance)

    r1_short, sigma_short = count_ratio(ibd.SIGNAL_RANGE)
    r1_long, sigma_long = count_ratio("0-30")
    a, b = s2[HIGH]["main"]["r3_net_on"], s2[LOW]["main"]["r3_net_on"]
    r2_short, var = ibd.ratio(a["value"], a["sigma"] ** 2, b["value"], b["sigma"] ** 2)
    sigma_r2_short = math.sqrt(var)
    a, b = s2[HIGH]["main"]["d_acc"]["0-30"], s2[LOW]["main"]["d_acc"]["0-30"]
    r2_long, var = ibd.ratio(a["accidental_subtracted_hz"], a["accidental_subtracted_sigma_hz"] ** 2,
                             b["accidental_subtracted_hz"], b["accidental_subtracted_sigma_hz"] ** 2)
    sigma_r2_long = math.sqrt(var)
    net0 = s2["cd0"]["main"]["r3_net_on"]
    dacc0 = s2["cd0"]["main"]["d_acc"][ibd.SIGNAL_RANGE]
    t = TOLERANCE_SIGMA
    return {
        "q1a": {"delta_m1_us": dm1, "sigma_us": sigma_dm1, "z": dm1 / sigma_dm1,
                "pass": dm1 > t * sigma_dm1},
        "q1b": {"delta_m2_us": dm2, "sigma_us": sigma_dm2, "difference_us": dm2 - dm1,
                "z": (dm2 - dm1) / sigma_dm2, "pass": abs(dm2 - dm1) <= t * sigma_dm2},
        "q2a": {"ratio": r1_short, "sigma": sigma_short, "z": (r1_short - 1) / sigma_short,
                "pass": r1_short - 1 > t * sigma_short},
        "q2b": {"ratio": r1_long, "sigma": sigma_long, "z": (r1_long - 1) / sigma_long,
                "pass": abs(r1_long - 1) <= t * sigma_long},
        "q2c": {"ratio": r2_short, "sigma": sigma_r2_short, "z": (r2_short - 1) / sigma_r2_short,
                "pass": r2_short - 1 > t * sigma_r2_short},
        "q2d": {"ratio": r2_long, "sigma": sigma_r2_long, "z": (r2_long - 1) / sigma_r2_long,
                "pass": abs(r2_long - 1) <= t * sigma_r2_long},
        "q3a": {"net": net0["value"], "sigma": net0["sigma"], "z": net0["value"] / net0["sigma"],
                "pass": abs(net0["value"]) <= t * net0["sigma"]},
        "q3b": {"d_acc_hz": dacc0["accidental_subtracted_hz"],
                "sigma_hz": dacc0["accidental_subtracted_sigma_hz"],
                "z": dacc0["accidental_subtracted_hz"] / dacc0["accidental_subtracted_sigma_hz"],
                "pass": abs(dacc0["accidental_subtracted_hz"])
                <= t * dacc0["accidental_subtracted_sigma_hz"]},
    }


def poisson(observed: int, expected: float) -> dict:
    return {"observed": observed, "expected": expected,
            "z": (observed - expected) / math.sqrt(expected),
            "pass": abs(observed - expected) <= POISSON_SIGMA * math.sqrt(expected)}


def pilot_check(raw_root: Path) -> dict:
    """Plan check 5: both pilot transports hold a formal run's files and ran as planned."""
    files = file_names(raw_root / f"{BATCH}-{LEVELS[-1][0]}-s{LEVELS[-1][2] * 100 + RUNS[0]}")
    _, reference = read_times(raw_root / f"{BATCH}-check-primaries-s{PILOT['python_seed']}")
    pilots = [raw_root / f"{BATCH}-pilot-{x}-s{PILOT['seed']}" for x in "ab"]
    manifests = [raw_manifest(pilot) for pilot in pilots]
    for pilot, manifest in zip(pilots, manifests):
        ibd.require(set(manifest) == files, f"{pilot.name}: files differ from a formal run")
        _, meta = read_times(pilot / "inputs")
        ibd.require(meta["seed"] == PILOT["python_seed"] and meta["count"] == PILOT["count"]
                    and meta["sha256"] == reference["sha256"], f"{pilot.name}: other primaries")
        run = ibd.read_native(pilot)
        check_transport(pilot, run, PILOT["seed"], PILOT["fraction"], meta)
        require_natural_cd113(run.conditions, pilot.name)
    differing = sorted(name for name in manifests[0].keys() | manifests[1].keys()
                       if manifests[0].get(name) != manifests[1].get(name))
    return {"files_differing": differing, "pass": differing == ["execution.json"]}


def single_particle_checks(raw_root: Path) -> dict:
    """Plan checks 3-5: E05 and E10 references and the repeated pilot."""
    def compare(k, n, reference):
        k0, n0 = reference
        p, p0 = k / n, k0 / n0
        se = math.sqrt(p * (1 - p) / n + p0 * (1 - p0) / n0)
        return {"k": k, "n": n, "reference_k": k0, "reference_n": n0, "z": (p - p0) / se,
                "pass": abs(p - p0) <= TOLERANCE_SIGMA * se}

    positron = ibd.read_native(raw_root / f"{BATCH}-check-positron-s107901")
    require_natural_cd113(positron.conditions, "Positron check")
    tally = ibd.stage1(positron, 107901)["selections"]["main"]
    neutron = ibd.read_native(raw_root / f"{BATCH}-check-neutron-s107911")
    require_natural_cd113(neutron.conditions, "Neutron check")
    delayed = 0
    for deposits in neutron.deposits:
        sums = {tank: math.fsum(d.energy_mev for d in deposits
                                if d.source == "capture" and d.detector_id == tank)
                for tank in ibd.TANKS}
        delayed += ibd.capture_condition(sums["T0:L"], sums["T0:R"], None)
    return {
        "positron_prompt_vs_e05": compare(tally["prompt_events"], positron.count, E05_PROMPT),
        "neutron_delayed_vs_e10": compare(delayed, neutron.count, E10_DELAYED),
        "pilot_repeat": pilot_check(raw_root),
        "native_checks": {"positron": positron.checks, "neutron": neutron.checks},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw_root", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--stage-dir", type=Path, help="local directory for stage 2 files")
    args = parser.parse_args()
    raw_root, results = args.raw_root, args.results
    on_ids = [f"{BATCH}-on-{label}-s{700 + i}" for label, _, _ in LEVELS for i in RUNS]
    off_ids = [f"{BATCH}-off-s{seed}" for seed in OFF_SEEDS]
    if results.exists() or any((raw_root / r).exists() for r in on_ids + off_ids):
        parser.error("Output already exists; choose a new batch")
    results.parent.mkdir(parents=True, exist_ok=True)
    source = provenance()
    print("Checking the single-particle references and the pilot", flush=True)
    checks = single_particle_checks(raw_root)
    for name in ("positron_prompt_vs_e05", "neutron_delayed_vs_e10", "pilot_repeat"):
        ibd.require(checks[name]["pass"], f"Plan check failed before stage 1: {name}")
    for label, _, prefix in LEVELS:
        for i in RUNS:
            native = raw_root / f"{BATCH}-{label}-s{prefix * 100 + i}"
            require_natural_cd113(json.loads((native / "conditions.json").read_text()), native.name)
    primaries = {i: read_times(raw_root / f"{BATCH}-primaries-s{700 + i}") for i in RUNS}
    with tempfile.TemporaryDirectory(prefix=".e07-", dir=args.stage_dir or raw_root) as temp:
        stage = Path(temp)
        records = {label: [] for label, _, _ in LEVELS}
        for label, cdcl2, prefix in LEVELS:
            for i in RUNS:
                seed, python_seed = prefix * 100 + i, 700 + i
                native = raw_root / f"{BATCH}-{label}-s{seed}"
                print(f"Stage 1 and 2: {native.name}", flush=True)
                times, meta = primaries[i]
                run = ibd.read_native(native)
                transport = check_transport(native, run, seed, cdcl2, meta)
                stage1 = ibd.stage1(run, seed)
                thermal = thermal_check(stage1["truth"], cdcl2)
                ibd.require(thermal["pass"], f"{native.name}: thermal cadmium check failed")
                on = stage2_run(python_seed, stage / f"{BATCH}-on-{label}-s{python_seed}", run, times)
                records[label].append({
                    "run_id": native.name, "seed": seed, "python_seed": python_seed,
                    "transport": transport, "native_checks": run.checks,
                    "thermal_check": thermal,
                    "stage1": stage1, "stage2_on": on, "raw_sha256": raw_manifest(native),
                })
        off = []
        for seed in OFF_SEEDS:
            print(f"Stage 2 OFF: seed {seed}", flush=True)
            off.append(stage2_run(seed, stage / f"{BATCH}-off-s{seed}"))
        ibd.require(source == provenance(), "Source changed during the summary")

        stage1_levels = {label: stage1_level(records[label]) for label, _, _ in LEVELS}
        stage2_levels = {}
        pooled = {"off": {s.name: pooled_stage2(off, s.name) for s in ibd.SELECTIONS}}
        for label, _, _ in LEVELS:
            pooled[label] = {s.name: pooled_stage2([r["stage2_on"] for r in records[label]], s.name)
                             for s in ibd.SELECTIONS}
            stage2_levels[label] = {s.name: stage2_level(pooled[label][s.name],
                                                         pooled["off"][s.name])
                                    for s in ibd.SELECTIONS}
        judgments = judge(stage1_levels, stage2_levels)
        for item in [r for rs in records.values() for r in rs] + off:
            strip_histograms(item)
        signal_total = sum(len(primaries[i][0]) for i in RUNS)
        expected_bg = ibd.BACKGROUND_HZ * ibd.STAGE2_DURATION_S * len(RUNS)
        on_bg = [r["stage2_on"]["background_events"] for r in records[LEVELS[0][0]]]
        prerequisite = {
            **checks,
            "poisson": {
                "signal_events": poisson(signal_total, 100 * ibd.STAGE2_DURATION_S * len(RUNS)),
                **{f"on_background_{s}": poisson(sum(b[s] for b in on_bg), expected_bg)
                   for s in ("prompt", "delayed")},
                **{f"off_background_{s}": poisson(sum(r["background_events"][s] for r in off),
                                                  expected_bg) for s in ("prompt", "delayed")},
            },
            "thermal_cadmium": {r["run_id"]: r["thermal_check"]
                                for rs in records.values() for r in rs},
            "on_background_shared": all(
                [r["stage2_on"]["background_events"] for r in records[label]] == on_bg
                for label, _, _ in LEVELS),
        }
        failed = [f"poisson.{name}" for name, item in prerequisite["poisson"].items()
                  if not item["pass"]]
        if not prerequisite["on_background_shared"]:
            failed.append("on_background_shared")
        ibd.require(not failed, f"Plan checks failed: {', '.join(failed)}")
        aggregate = {
            "analysis_version": ANALYSIS_VERSION, "experiment_id": "E07", "batch_id": BATCH,
            "plan": "docs/e07_ibd_cadmium_plan.md",
            "levels": [{"label": label, "cdcl2_mass_fraction": cdcl2,
                        "geant4_seeds": [prefix * 100 + i for i in RUNS]}
                       for label, cdcl2, prefix in LEVELS],
            "python_seeds": {"on": [700 + i for i in RUNS], "off": list(OFF_SEEDS)},
            "bin_width_us": ibd.BIN_US, "window_us": ibd.WINDOW_US,
            "ranges_bins": ibd.RANGES, "side_scale": ibd.SIDE_SCALE,
            "flat_mean_us": ibd.FLAT_MEAN_US, "background_hz": ibd.BACKGROUND_HZ,
            "selections": {s.name: {"prompt_mev": [s.cuts.prompt_min_mev, s.cuts.prompt_max_mev],
                                    "delayed_sum_mev": [s.cuts.delayed_sum_min_mev,
                                                        s.cuts.delayed_sum_max_mev],
                                    "delayed_each_min_mev": s.delayed_each_min_mev}
                           for s in ibd.SELECTIONS},
            "prerequisite_checks": prerequisite,
            "stage1": stage1_levels,
            "stage2": {"pooled": pooled, "levels": stage2_levels},
            "judgments": judgments,
            "all_judgments_pass": all(j["pass"] for j in judgments.values()),
            "runs": {label: records[label] for label, _, _ in LEVELS},
            "off_runs": off,
            "provenance": source,
        }
        recorded = {f"{BATCH}-on-{label}-s{r['python_seed']}": r["stage2_on"]["raw_sha256"]
                    for label, rs in records.items() for r in rs}
        recorded |= {f"{BATCH}-off-s{r['seed']}": r["raw_sha256"] for r in off}
        # The results appear only when everything was written; a failure leaves no directory.
        with tempfile.TemporaryDirectory(prefix=".e07-", dir=results.parent) as results_temp:
            results_stage = Path(results_temp) / results.name
            results_stage.mkdir()
            write_json(results_stage / "aggregate.json", aggregate)
            for run_id in on_ids + off_ids:
                if args.stage_dir is None:
                    (stage / run_id).rename(raw_root / run_id)
                    continue
                # Copy under a hidden name, check every file, then expose it.
                hidden = raw_root / f".{run_id}"
                shutil.copytree(stage / run_id, hidden)
                ibd.require(raw_manifest(hidden) == recorded[run_id], f"Copy of {run_id} differs")
                hidden.rename(raw_root / run_id)
            results_stage.rename(results)
    print(f"Saved {results / 'aggregate.json'}", flush=True)
    for name, item in judgments.items():
        print(f"{name}: {'pass' if item['pass'] else 'FAIL'} {item}")


if __name__ == "__main__":
    main()
