"""Run the fixed E09 correlated-background suite and aggregate it.

Conditions, seeds and judgments are fixed in docs/e09_correlated_background_plan.md.
Usage: python scripts/run_e09_correlated.py [--data-dir data] [--batch-id e09-v1]
"""

import argparse
import json
import math
import re
import shutil
import sys
import tempfile
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy.stats import ks_2samp, kstest

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import EnergyCuts, GenerationConfig
from cowan_reines.correlated_evaluation import (
    ACCIDENTAL, CORRELATED_PREFIX, SIGNAL, accidental_estimate, count_classes,
    on_off_difference, pair_classes, pool_period,
)
from cowan_reines.decay_model import CorrelatedSource, generate_continuous_correlated
from cowan_reines.evaluation import IntervalSelection, evaluate_selection
from cowan_reines.geant4_response import wilson
from cowan_reines.rng import StreamId, seed_material

from formal_statistics import spread
from run_formal_experiments import (
    provenance as formal_provenance, require, sha256, verify_selection, write_csv,
    write_json, write_observations,
)

ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_VERSION = "1.0.0"
E04_EXPERIMENT_ID = 4
TAU_US = 4.0
DURATION_S = 100
BACKGROUND_HZ = 2000
WINDOWS_US = (1, 2, 4, 8, 16, 32)
HIST_EDGES_US = tuple(range(33))
COSMIC_KEY, REACTOR_KEY = 901, 902
TOLERANCE_SIGMA = 3
KS_ALPHA = 0.01 / 12
CLASSES = (SIGNAL, CORRELATED_PREFIX + "cosmic", CORRELATED_PREFIX + "reactor", ACCIDENTAL)


@dataclass(frozen=True)
class Condition:
    """One generation condition of the protocol."""

    seeds: tuple[int, ...]
    signal_hz: float
    cosmic_hz: float
    reactor_hz: float

    def sources(self) -> tuple[CorrelatedSource, ...]:
        """Return the correlated sources in their fixed generation order."""
        candidates = (
            CorrelatedSource("cosmic", self.cosmic_hz, TAU_US, COSMIC_KEY),
            CorrelatedSource("reactor", self.reactor_hz, TAU_US, REACTOR_KEY),
        )
        return tuple(source for source in candidates if source.rate_hz > 0)


CHECK = Condition((42, 43, 44), 100, 0, 0)
CONDITIONS = {
    "cos25": Condition((42, 43, 44), 100, 25, 0),
    "cos100": Condition((42, 43, 44), 100, 100, 0),
    "cos100-rx25": Condition((42, 43, 44), 100, 100, 25),
    "off-cos100": Condition((45, 46, 47), 0, 100, 0),
}
LEVELS = ("cos25", "cos100")
ON_A, ON_B, OFF = "cos100", "cos100-rx25", "off-cos100"


def provenance() -> dict:
    """Extend the formal provenance with the E09 sources and plan."""
    record = formal_provenance()
    for path in (Path(__file__).resolve(), ROOT / "docs/e09_correlated_background_plan.md"):
        record["source_sha256"][str(path.relative_to(ROOT))] = sha256(path)
    return record


def histogram(values: list[float]) -> list[int]:
    """Count time differences in 1 us bins up to 32 us (right edge inclusive at 32)."""
    counts, _ = np.histogram(np.asarray(values, dtype=np.float64), bins=HIST_EDGES_US)
    return counts.tolist()


def run_trial(condition: Condition, seed: int, raw: Path) -> tuple[dict, dict]:
    """Generate once, persist observations and truth, sweep the windows and classify."""
    raw.mkdir()
    cfg = GenerationConfig(
        signal_rate_hz=condition.signal_hz,
        prompt_rate_hz=BACKGROUND_HZ, delayed_rate_hz=BACKGROUND_HZ,
    )
    observed, truth, ledger = generate_continuous_correlated(
        cfg, condition.sources(), duration_s=DURATION_S, seed=seed,
        experiment_id=E04_EXPERIMENT_ID,
    )
    counts = write_observations(raw, observed, truth)
    write_csv(
        raw / "correlated.csv",
        ("parent_id", "source", "prompt_event_id", "delayed_event_id", "time_us", "delay_us"),
        ((c.parent_id, c.source, c.prompt_event_id, c.delayed_event_id, c.time_us, c.delay_us)
         for c in ledger),
    )
    (interval,) = observed.observations
    candidates = build_candidates(
        interval.hits, duration_us=interval.duration_us, triad_ids=observed.triad_ids,
    )
    write_csv(
        raw / "candidates.csv",
        ("observation_id", "left_hit_id", "right_hit_id", "triad_id", "time_us",
         "energy_left_mev", "energy_right_mev", "energy_sum_mev", "classification"),
        ((interval.observation_id, *c.candidate_id, c.triad_id, c.time_us, c.energy_left_mev,
          c.energy_right_mev, c.energy_sum_mev, c.classification) for c in candidates),
    )
    n_prompt = sum(c.classification == "prompt" for c in candidates)
    n_delayed = sum(c.classification == "delayed" for c in candidates)
    parents = defaultdict(int)
    for link in ledger:
        parents[link.source] += 1
    windows, deltas = [], {}
    for window in WINDOWS_US:
        pairs = pair_candidates(candidates, window_us=window)
        selections = [IntervalSelection(interval.observation_id, candidates, pairs)]
        evaluation = evaluate_selection(
            observed, selections, window_us=window, tau_us=TAU_US, truth=truth,
        )
        verify_selection(4, evaluation, selections, window, np.array([]))
        classes = pair_classes(truth, ledger, pairs)
        by_class = count_classes(classes)
        require(set(by_class) <= set(CLASSES), "Unexpected pair class")
        require(by_class[SIGNAL] == evaluation.counts.true_pairs,
                "Signal pairs differ from the common evaluator")
        require(sum(by_class.values()) == evaluation.counts.accepted_pairs, "Pair classes do not balance")
        folder = raw / "selections" / f"w{window}"
        folder.mkdir(parents=True)
        write_csv(
            folder / "pairs.csv",
            ("observation_id", "prompt_left_hit_id", "prompt_right_hit_id",
             "delayed_left_hit_id", "delayed_right_hit_id", "delta_t_us"),
            ((interval.observation_id, *p.prompt_candidate_id, *p.delayed_candidate_id, p.delta_t_us)
             for p in pairs),
        )
        samples = {label: [dt for name, dt in classes if name == label] for label in CLASSES}
        deltas[window] = samples
        mean, variance = accidental_estimate(n_prompt, n_delayed, window, interval.duration_us)
        windows.append({
            "window_us": window,
            "accepted_pairs": evaluation.counts.accepted_pairs,
            "classes": {label: by_class[label] for label in CLASSES},
            "common_evaluator": asdict(evaluation.counts),
            "accidental_estimate": {"mean": mean, "variance": variance},
            "delta_t_histogram_1us": {label: histogram(samples[label]) for label in CLASSES},
        })
    record = {
        "seed": seed,
        "duration_s": DURATION_S,
        "generation": {**asdict(cfg), "correlated_sources": [asdict(s) for s in condition.sources()]},
        "random": [
            {"name": sid.name, "seed_material": seed_material(seed, key, sid)}
            for key, ids in ((E04_EXPERIMENT_ID, range(1, 13)),
                             *((s.stream_key, range(13, 18)) for s in condition.sources()))
            for sid in StreamId if sid.value in ids
        ],
        "counts": {**counts, "correlated_parents": dict(parents),
                   "prompt_candidates": n_prompt, "delayed_candidates": n_delayed},
        "windows": windows,
        "raw_sha256": {str(p.relative_to(raw)): sha256(p) for p in sorted(raw.rglob("*.csv"))},
    }
    return record, deltas


def check_e04(stage: Path) -> dict:
    """Reproduce the recorded formal-v1 E04 runs without correlated sources."""
    results = []
    for seed in CHECK.seeds:
        record, _ = run_trial(CHECK, seed, stage / f"check-s{seed}")
        saved = read_json(ROOT / f"data/results/formal-v1-E04-s{seed}/metadata.json")
        summary = read_json(ROOT / f"data/results/formal-v1-E04-s{seed}/summary.json")
        expected = saved["raw_artifacts_sha256"]
        produced = {name: digest for name, digest in record["raw_sha256"].items()
                    if name != "correlated.csv"}
        require(produced == expected, f"Seed {seed} does not reproduce the formal-v1 E04 files")
        for window, selection in zip(record["windows"], summary["selections"], strict=True):
            require(window["common_evaluator"] == selection["counts"],
                    f"Seed {seed} does not reproduce the formal-v1 E04 counts")
        results.append({"seed": seed, "files_identical": sorted(expected), "counts_identical": True})
        shutil.rmtree(stage / f"check-s{seed}")
    return {"reference": "formal-v1 E04", "runs": results}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def pooled_window(records: list[dict], index: int) -> dict:
    """Sum the classified counts of one window over seeds."""
    rows = [record["windows"][index] for record in records]
    return {
        "accepted_pairs": sum(row["accepted_pairs"] for row in rows),
        "classes": {label: sum(row["classes"][label] for row in rows) for label in CLASSES},
        "delta_t_histogram_1us": {
            label: [sum(values) for values in zip(*(row["delta_t_histogram_1us"][label] for row in rows))]
            for label in CLASSES
        },
    }


def truncated_exponential_cdf(window: float):
    """Return the exponential CDF conditioned on (0, window]."""
    scale = -math.expm1(-window / TAU_US)
    return lambda x: -np.expm1(-np.asarray(x) / TAU_US) / scale


def level_summary(name: str, records: list[dict], deltas: list[dict]) -> dict:
    """Question 1: purity ceiling, acceptance equality and indistinguishable time shapes."""
    condition = CONDITIONS[name]
    signals = sum(record["counts"]["generated_signal_events"] for record in records)
    parents = sum(record["counts"]["correlated_parents"].get("cosmic", 0) for record in records)
    ceiling = condition.signal_hz / (condition.signal_hz + condition.cosmic_hz)
    windows = []
    for index, window in enumerate(WINDOWS_US):
        pooled = pooled_window(records, index)
        true, corr = pooled["classes"][SIGNAL], pooled["classes"][CORRELATED_PREFIX + "cosmic"]
        p_true, p_corr = true / signals, corr / parents
        se = math.sqrt(p_true * (1 - p_true) / signals + p_corr * (1 - p_corr) / parents)
        z = (p_corr - p_true) / se
        sample = {label: [dt for d in deltas for dt in d[window][label]] for label in CLASSES}
        ks = ks_2samp(sample[SIGNAL], sample[CORRELATED_PREFIX + "cosmic"])
        uniform = kstest(np.asarray(sample[ACCIDENTAL]) / window, "uniform")
        exponential = kstest(sample[SIGNAL], truncated_exponential_cdf(window))
        purities = [r["windows"][index]["classes"][SIGNAL] / r["windows"][index]["accepted_pairs"]
                    for r in records]
        windows.append({
            "window_us": window,
            **pooled,
            "purity": true / pooled["accepted_pairs"],
            "purity_seed_spread": {"values": purities, **spread(purities)},
            "purity_ceiling": ceiling,
            "purity_below_ceiling": true / pooled["accepted_pairs"] <= ceiling,
            "signal_acceptance": wilson(true, signals),
            "correlated_acceptance": wilson(corr, parents),
            "a1": {"z": z, "pass": abs(z) <= TOLERANCE_SIGMA},
            "a2": {"ks_statistic": float(ks.statistic), "p_value": float(ks.pvalue),
                   "method": "scipy.stats.ks_2samp(method='auto')", "alpha": KS_ALPHA,
                   "pass": float(ks.pvalue) >= KS_ALPHA},
            "descriptive": {
                "accidental_vs_uniform_ks_p": float(uniform.pvalue),
                "signal_vs_truncated_exponential_ks_p": float(exponential.pvalue),
            },
        })
    return {"condition": name, "generated_signals": signals, "generated_correlated_parents": parents,
            "windows": windows}


def rates(records: list[dict], index: int, label: str) -> tuple[int, float]:
    """Return the pooled count of one class and its exposure in seconds."""
    return (sum(r["windows"][index]["classes"][label] for r in records),
            math.fsum(r["duration_s"] for r in records))


def period(records: list[dict], index: int):
    """Pool the observed counts of a reactor period for one window."""
    rows = [r["windows"][index] for r in records]
    return pool_period(
        [r["duration_s"] for r in records], [row["accepted_pairs"] for row in rows],
        [(row["accidental_estimate"]["mean"], row["accidental_estimate"]["variance"]) for row in rows],
    )


def subtraction_summary(by_condition: dict[str, list[dict]]) -> list[dict]:
    """Question 2: what the on-minus-off subtraction removes and what remains."""
    result = []
    on_a, on_b, off = by_condition[ON_A], by_condition[ON_B], by_condition[OFF]
    cosmic = CORRELATED_PREFIX + "cosmic"
    for index, window in enumerate(WINDOWS_US):
        entry = {"window_us": window}
        off_period = period(off, index)
        k_cos_off, t_off = rates(off, index, cosmic)
        for name, records in ((ON_A, on_a), (ON_B, on_b)):
            difference = on_off_difference(period(records, index), off_period)
            k_true, t_on = rates(records, index, SIGNAL)
            k_rx, _ = rates(records, index, CORRELATED_PREFIX + "reactor")
            k_cos, _ = rates(records, index, cosmic)
            r_true, r_rx = k_true / t_on, k_rx / t_on
            sigma = difference["accidental_subtracted_sigma_hz"]
            excess = difference["accidental_subtracted_hz"] - r_true
            cosmic_diff = k_cos / t_on - k_cos_off / t_off
            cosmic_sigma = math.sqrt(k_cos / t_on**2 + k_cos_off / t_off**2)
            lam_on = BACKGROUND_HZ + CONDITIONS[name].signal_hz + CONDITIONS[name].cosmic_hz \
                + CONDITIONS[name].reactor_hz
            lam_off = BACKGROUND_HZ + CONDITIONS[OFF].cosmic_hz
            per_seed = [
                (a["windows"][index]["accepted_pairs"] - b["windows"][index]["accepted_pairs"])
                / a["duration_s"]
                for a, b in zip(records, off, strict=True)
            ]
            judgments = {"b1": {"z": cosmic_diff / cosmic_sigma,
                                "pass": abs(cosmic_diff) <= TOLERANCE_SIGMA * cosmic_sigma}}
            if name == ON_A:
                judgments["b2"] = {"z": excess / sigma, "pass": abs(excess) <= TOLERANCE_SIGMA * sigma}
            else:
                remainder = excess - r_rx
                judgments["b3"] = {
                    "excess_z": excess / sigma, "remainder_z": remainder / sigma,
                    "pass": excess > TOLERANCE_SIGMA * sigma
                    and abs(remainder) <= TOLERANCE_SIGMA * sigma,
                }
            entry[name] = {
                **difference,
                "signal_pairs_hz": r_true, "reactor_correlated_pairs_hz": r_rx,
                "cosmic_pairs_on_hz": k_cos / t_on, "cosmic_pairs_off_hz": k_cos_off / t_off,
                "cosmic_difference_hz": cosmic_diff, "cosmic_difference_sigma_hz": cosmic_sigma,
                "raw_minus_signal_hz": difference["raw_hz"] - r_true,
                "predicted_accidental_residual_hz": window * 1e-6 * (lam_on**2 - lam_off**2),
                "seed_pair_raw_differences_hz": {"values": per_seed, **spread(per_seed)},
                "judgments": judgments,
            }
        result.append(entry)
    return result


def poisson_checks(by_condition: dict[str, list[dict]]) -> list[dict]:
    """Check the generated parent counts against rate times exposure."""
    checks = []
    for name, records in by_condition.items():
        for source in CONDITIONS[name].sources():
            observed = sum(r["counts"]["correlated_parents"].get(source.name, 0) for r in records)
            expected = source.rate_hz * DURATION_S * len(records)
            checks.append({"condition": name, "source": source.name, "observed": observed,
                           "expected": expected,
                           "pass": abs(observed - expected) <= 4 * math.sqrt(expected)})
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--batch-id", default="e09-v1")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.batch_id):
        parser.error("Invalid batch ID")
    data = args.data_dir
    raw_root = data / "raw" / args.batch_id
    results = data / "results" / args.batch_id
    run_ids = {name: [f"{args.batch_id}-{name}-s{seed}" for seed in c.seeds]
               for name, c in CONDITIONS.items()}
    raw_root.mkdir(parents=True, exist_ok=True)
    if results.exists() or any((raw_root / r).exists() for ids in run_ids.values() for r in ids):
        parser.error("Output already exists; choose a new batch ID")
    source = provenance()
    with (tempfile.TemporaryDirectory(prefix=".e09-", dir=raw_root) as raw_temp,
          tempfile.TemporaryDirectory(prefix=".e09-", dir=data / "results") as results_temp):
        raw_stage, results_stage = Path(raw_temp), Path(results_temp)
        print("Checking the E04 reproduction", flush=True)
        check = check_e04(raw_stage)
        by_condition, deltas = {}, {}
        for name, condition in CONDITIONS.items():
            by_condition[name], deltas[name] = [], []
            for seed, run_id in zip(condition.seeds, run_ids[name], strict=True):
                print(f"Running {run_id}", flush=True)
                record, delta = run_trial(condition, seed, raw_stage / run_id)
                record["run_id"] = run_id
                by_condition[name].append(record)
                deltas[name].append(delta)
        require(source == provenance(), "Source changed during the E09 suite")
        levels = [level_summary(name, by_condition[name], deltas[name]) for name in LEVELS]
        subtraction = subtraction_summary(by_condition)
        poisson = poisson_checks(by_condition)
        judgments = {
            "a1": all(w["a1"]["pass"] for level in levels for w in level["windows"]),
            "a2": all(w["a2"]["pass"] for level in levels for w in level["windows"]),
            "b1": all(e[n]["judgments"]["b1"]["pass"] for e in subtraction for n in (ON_A, ON_B)),
            "b2": all(e[ON_A]["judgments"]["b2"]["pass"] for e in subtraction),
            "b3": all(e[ON_B]["judgments"]["b3"]["pass"] for e in subtraction),
            "poisson_counts": all(c["pass"] for c in poisson),
            "e04_reproduced": True,
        }
        batch = results_stage / args.batch_id
        batch.mkdir()
        write_json(batch / "aggregate.json", {
            "analysis_version": ANALYSIS_VERSION, "experiment_id": "E09", "batch_id": args.batch_id,
            "model": "python_ideal_with_correlated_backgrounds",
            "plan": "docs/e09_correlated_background_plan.md",
            "tau_us": TAU_US, "duration_s_per_run": DURATION_S, "windows_us": list(WINDOWS_US),
            "energy_cuts": asdict(EnergyCuts()), "tolerance_sigma": TOLERANCE_SIGMA,
            "conditions": {name: asdict(c) for name, c in CONDITIONS.items()},
            "e04_check": check, "poisson_checks": poisson,
            "question_1_levels": levels, "question_2_subtraction": subtraction,
            "judgments": judgments, "all_judgments_pass": all(judgments.values()),
            "runs": [record for records in by_condition.values() for record in records],
            "provenance": source,
        })
        require(not results.exists(), "Output collision")
        for ids in run_ids.values():
            for run_id in ids:
                (raw_stage / run_id).rename(raw_root / run_id)
        batch.rename(results)
    print(f"Saved {results / 'aggregate.json'}; judgments: {judgments}", flush=True)
    if not all(judgments.values()):
        print("One or more pre-registered judgments failed; evidence preserved.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
