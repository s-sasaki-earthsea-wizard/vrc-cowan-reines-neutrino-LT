"""Execute the fixed E01–E04 experiment suite and preserve its evidence.

This is the formal-experiment driver, not the general M2-02 bundle reader/CLI.
Usage: python scripts/run_formal_experiments.py [--data-dir data] [--batch-id formal-v1]
"""

import argparse
import csv
import hashlib
import json
import math
import platform
import re
import shlex
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, fields
from pathlib import Path

import numpy as np
import scipy

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import EnergyCuts, GenerationConfig
from cowan_reines.decay_model import (
    generate_continuous, generate_independent, generate_truth_only,
)
from cowan_reines.evaluation import (
    IntervalSelection, evaluate_selection, generated_delay_histogram,
)
from cowan_reines.models import EventTruth, HitTruth
from cowan_reines.rng import StreamId, seed_material

from formal_statistics import (
    SEEDS, TAU_US, WINDOWS_US, e02_reference, e03_reference, e04_reference,
    exponential_judgment, exponential_statistics, spread,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_VERSION = "1.0.0"
SIGNAL_COUNT = 100_000
HIST_COLUMNS = (
    "selection_id", "distribution", "bin_left_us", "bin_right_us",
    "count", "total_count",
)
COUNT_KEYS = (
    "prompt_candidates", "delayed_candidates", "rejected_candidates",
    "eligible_pairs", "conflicts", "accepted_pairs", "generated_signal_events",
    "eligible_true_pairs", "eligible_false_pairs", "true_pairs", "false_pairs",
    "missed_signal_events",
)
METRIC_KEYS = ("true_acceptance", "purity", "false_pair_rate_hz")


def require(condition: bool, message: str) -> None:
    """Reject invalid results even when Python runs with optimization."""
    if not condition:
        raise RuntimeError(message)


def write_json(path: Path, data: dict) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )


def write_csv(path: Path, columns, rows) -> int:
    """Write binary64 round-trip text and return the number of data rows."""
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        count = 0
        for row in rows:
            writer.writerow(row)
            count += 1
    return count


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def provenance() -> dict:
    """Record the base commit and exact source hashes, including dirty files."""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    sources = [
        *sorted((ROOT / "simulation/pylogic/src/cowan_reines").glob("*.py")),
        Path(__file__).resolve(), ROOT / "scripts/formal_statistics.py",
        ROOT / "pyproject.toml", ROOT / "uv.lock",
        ROOT / "docs/python_coincidence_model.md", ROOT / "docs/data_format.md",
    ]
    return {
        "command": [shlex.join(sys.orig_argv)],
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "software": {
            "python": platform.python_version(), "numpy": np.__version__,
            "scipy": scipy.__version__, "platform": platform.platform(),
        },
        "input_artifacts": [],
        "source_sha256": {
            str(path.relative_to(ROOT)): sha256(path) for path in sources
        },
    }


def generate(experiment: int, seed: int):
    """Apply the immutable pre-registered experimental settings."""
    cfg = GenerationConfig()
    args = {"seed": seed, "experiment_id": experiment}
    if experiment == 1:
        observed, truth = generate_truth_only(
            cfg, signal_count=SIGNAL_COUNT, **args,
        )
    elif experiment == 3:
        observed, truth = generate_independent(
            cfg, signal_count=SIGNAL_COUNT, duration_us=64, **args,
        )
    else:
        cfg = (
            GenerationConfig(prompt_rate_hz=200, delayed_rate_hz=200)
            if experiment == 2 else GenerationConfig(
                signal_rate_hz=100, prompt_rate_hz=2000, delayed_rate_hz=2000,
            )
        )
        observed, truth = generate_continuous(
            cfg, duration_s=1000 if experiment == 2 else 100, **args,
        )
    return cfg, observed, truth


def write_observations(raw: Path, observed, truth) -> dict:
    """Persist generated observations and independent truth before selection."""
    intervals = observed.observations
    origins = Counter((e.origin, e.background_stage) for e in truth.events)
    n_obs = write_csv(
        raw / "observations.csv", ("observation_id", "duration_us"),
        ((o.observation_id, o.duration_us) for o in intervals),
    )
    n_hits = write_csv(
        raw / "hits.csv",
        ("observation_id", "hit_id", "time_us", "detector_id", "energy_mev"),
        ((o.observation_id, h.hit_id, h.time_us, h.detector_id, h.energy_mev)
         for o in intervals for h in o.hits),
    )
    for filename, cls, records in (
        ("events.csv", EventTruth, truth.events),
        ("hit_truth.csv", HitTruth, truth.hit_truth),
    ):
        names = tuple(f.name for f in fields(cls))
        n = write_csv(
            raw / filename, names,
            (tuple(getattr(record, name) for name in names) for record in records),
        )
        require(n == len(records), f"Incorrect row count: {filename}")
    require(n_obs == len(intervals), "Observation row count mismatch")
    require(n_hits == sum(len(o.hits) for o in intervals), "Hit row count mismatch")
    return {
        "observation_count": n_obs, "observed_hits": n_hits,
        "generated_signal_events": origins["signal", None],
        "generated_background_prompt_candidates": origins["background", "prompt"],
        "generated_background_delayed_candidates": origins["background", "delayed"],
        "generated_calibration_events": origins["calibration", None],
    }


def hist_rows(selection_id, name, histogram):
    """Encode all bins, including the overflow and zero-count bins."""
    if histogram is None:
        return []
    require(sum(histogram.counts) == histogram.total_count, "Histogram mismatch")
    return [
        (selection_id, name, left, right, count, histogram.total_count)
        for left, right, count in zip(
            histogram.bin_edges_us[:-1], histogram.bin_edges_us[1:],
            histogram.counts, strict=True,
        )
    ]


def verify_selection(experiment, result, selections, window_us, delays) -> None:
    """Check deterministic acceptance invariants before publishing a result."""
    c = result.counts
    require(result.truth_evaluation_status == "complete", "Truth unavailable")
    require(not result.has_unused_eligible_pair, "Selection is not maximal")
    require(max(0, c.eligible_pairs - c.conflicts) <= c.accepted_pairs
            <= c.eligible_pairs, "Matching bounds violated")
    require(c.eligible_pairs == c.eligible_true_pairs + c.eligible_false_pairs,
            "Eligibility counts do not balance")
    require(c.accepted_pairs == c.true_pairs + c.false_pairs,
            "Accepted counts do not balance")
    require(c.generated_signal_events == c.true_pairs + c.missed_signal_events,
            "Signal counts do not balance")
    require(c.true_pairs <= c.eligible_true_pairs
            and c.false_pairs <= c.eligible_false_pairs, "Truth bounds violated")
    require(sum(asdict(c.false_by_category).values()) == c.false_pairs,
            "False pair categories do not balance")
    for selection in selections:
        ids = [cid for pair in selection.pairs
               for cid in (pair.prompt_candidate_id, pair.delayed_candidate_id)]
        require(len(ids) == len(set(ids)), "Candidate reused")
        require(all(0 < p.delta_t_us <= window_us for p in selection.pairs),
                "Accepted pair outside window")
    for histogram, expected in (
        (result.histograms.accepted_all, c.accepted_pairs),
        (result.histograms.accepted_true, c.true_pairs),
        (result.histograms.accepted_false, c.false_pairs),
    ):
        require(histogram.total_count == expected, "Accepted histogram mismatch")
    if experiment == 2:
        require(c.true_pairs == 0, "E02 contains a true pair")
    if experiment == 3:
        require(c.false_pairs == 0 and c.conflicts == 0, "E03 has competition")
        require(c.true_pairs == int(np.count_nonzero(delays <= window_us)),
                "E03 differs from direct independent-delay count")


def run_trial(experiment: int, seed: int, run_id: str, raw: Path, results: Path,
              source: dict) -> tuple[dict, np.ndarray]:
    """Generate once, persist raw records, sweep windows and summarize."""
    raw.mkdir()
    results.mkdir()
    cfg, observed, truth = generate(experiment, seed)
    counts = write_observations(raw, observed, truth)
    delays = np.array([e.generated_delay_us for e in truth.events
                       if e.origin == "signal"], dtype=np.float64)
    generated = generated_delay_histogram(observed, truth, tau_us=TAU_US)
    require(generated.total_count == counts["generated_signal_events"],
            "Generated histogram mismatch")
    rows = hist_rows(None, "generated_delay", generated)
    generation_stats = exponential_statistics(delays) if len(delays) else None
    candidates = tuple(
        (o.observation_id, build_candidates(
            o.hits, duration_us=o.duration_us, triad_ids=observed.triad_ids,
        ))
        for o in observed.observations
    )
    n_candidates = write_csv(
        raw / "candidates.csv",
        ("observation_id", "left_hit_id", "right_hit_id", "triad_id", "time_us",
         "energy_left_mev", "energy_right_mev", "energy_sum_mev", "classification"),
        ((oid, *c.candidate_id, c.triad_id, c.time_us, c.energy_left_mev,
          c.energy_right_mev, c.energy_sum_mev, c.classification)
         for oid, cs in candidates for c in cs),
    )
    settings, summaries = [], []
    previous = None
    observable = None
    for window in WINDOWS_US if experiment != 1 else ():
        selection_id = f"w{window}"
        selections = [
            IntervalSelection(oid, cs, pair_candidates(cs, window_us=window))
            for oid, cs in candidates
        ]
        evaluation = evaluate_selection(
            observed, selections, window_us=window, tau_us=TAU_US, truth=truth,
        )
        verify_selection(experiment, evaluation, selections, window, delays)
        c = evaluation.counts
        require(n_candidates == c.prompt_candidates + c.delayed_candidates
                + c.rejected_candidates, "Candidate row count mismatch")
        if experiment == 3 and previous is not None:
            require(c.true_pairs >= previous, "E03 acceptance decreased")
        previous = c.true_pairs
        folder = raw / "selections" / selection_id
        folder.mkdir(parents=True)
        n_pairs = write_csv(
            folder / "pairs.csv",
            ("observation_id", "prompt_left_hit_id", "prompt_right_hit_id",
             "delayed_left_hit_id", "delayed_right_hit_id", "delta_t_us"),
            ((s.observation_id, *p.prompt_candidate_id, *p.delayed_candidate_id,
              p.delta_t_us) for s in selections for p in s.pairs),
        )
        require(n_pairs == c.accepted_pairs, "Pair row count mismatch")
        if observable is None:
            observable = evaluation.histograms.observable_true_delay
            rows.extend(hist_rows(None, "observable_true_delay", observable))
        else:
            require(observable == evaluation.histograms.observable_true_delay,
                    "Observable true delay changed with the window")
        for name in ("accepted_all", "accepted_true", "accepted_false"):
            rows.extend(hist_rows(selection_id, name, getattr(evaluation.histograms, name)))
        reference = (
            e02_reference(window) if experiment == 2 else
            e03_reference(window, counts["generated_signal_events"]) if experiment == 3
            else e04_reference(window)
        )
        settings.append({
            "selection_id": selection_id, "window_us": window,
            "rule_version": "m0-02-v1", "energy_cuts": asdict(EnergyCuts()),
        })
        summaries.append({
            "selection_id": selection_id, "counts": asdict(c),
            "metrics": asdict(evaluation.metrics),
            "validation": {
                "deterministic_pass": True,
                "has_unused_eligible_pair": evaluation.has_unused_eligible_pair,
                "reference_per_seed": reference,
                "statistical_judgment": "pooled_only" if experiment != 4 else "descriptive_only",
            },
        })
        print(f"  W={window:2} us: X={c.eligible_pairs}, K={c.accepted_pairs}, "
              f"true={c.true_pairs}, false={c.false_pairs}", flush=True)
        del selections, evaluation

    streams = {1: (3,), 3: (3, 4, 5, 12)}.get(experiment, tuple(range(1, 13)))
    metadata = {
        "schema_version": SCHEMA_VERSION, "run_id": run_id,
        "experiment_id": f"E{experiment:02}", "run_kind": "simulation",
        "model": {"kind": "python_ideal", "version": "m0-02-v1",
                  "energy_definition": "synthetic_observed"},
        "observation_mode": observed.observation_mode,
        "total_observation_time_s": (
            None if experiment == 1 else math.fsum(
                o.duration_us for o in observed.observations) / 1e6
        ),
        "triad_ids": list(observed.triad_ids), "counts": counts,
        "parameters": {
            "generation": {
                **asdict(cfg),
                "event_count_method": "fixed" if experiment in (1, 3) else "poisson",
                "fixed_signal_count": SIGNAL_COUNT if experiment in (1, 3) else None,
                "event_placement": {1: "none", 3: "independent_at_zero"}.get(
                    experiment, "uniform_conditional_on_count"),
                "delay_distribution": "exponential_strictly_positive",
                "prompt_energy_distribution": "independent_uniform_per_tank",
                "delayed_energy_distribution": "uniform_total_split_equally",
                "interval_end": "exclusive",
            },
            "response": {
                "aggregation": "none", "bin_width_us": None,
                "time_origin": "observation_start", "extra_response": "none",
                "in_interval_detection_efficiency": 1,
                "time_resolution": "exact_recorded_binary64",
            },
            "background": {
                "method": "independent_poisson_effective_candidates",
                "prompt_rate_hz": cfg.prompt_rate_hz, "delayed_rate_hz": cfg.delayed_rate_hz,
                "energy_distribution": "same_as_corresponding_signal_stage",
                "placement": "uniform_conditional_on_count",
                "overlay_level": "observed_hits",
            },
            "hit_id_assignment": {
                "method": "none" if experiment == 1 else "run_wide_random_permutation",
                "stream": None if experiment == 1 else "HIT_ID_ASSIGNMENT",
            },
        },
        "random": {"seed": seed, "streams": [
            {"name": sid.name, "algorithm": "PCG64/SeedSequence",
             "seed_material": seed_material(seed, experiment, sid)}
            for sid in StreamId if sid.value in streams
        ], "draw_order_specification": "docs/m1_03_generation.md"},
        "provenance": source,
        "truth_status": truth.truth_status, "selection_settings": settings,
    }
    summary = {
        "schema_version": SCHEMA_VERSION, "run_id": run_id,
        "generation_statistics": generation_stats, "selections": summaries,
    }
    write_csv(results / "histograms.csv", HIST_COLUMNS, rows)
    write_json(results / "summary.json", summary)
    # These hashes permit verification even when raw files are not committed.
    metadata["raw_artifacts_sha256"] = {
        str(p.relative_to(raw)): sha256(p) for p in sorted(raw.rglob("*.csv"))
    }
    write_json(raw / "metadata.json", metadata)
    write_json(results / "metadata.json", metadata)
    return summary, delays


def aggregate(experiment: int, trials: list[dict], delays: list[np.ndarray]) -> dict:
    """Pool counts and preserve seed-resolved dispersion and judgments."""
    result = {"experiment_id": f"E{experiment:02}", "run_ids": [
        trial["run_id"] for trial in trials
    ]}
    if experiment == 1:
        stats = exponential_statistics(np.concatenate(delays))
        result["generation_statistics"] = stats
        result["judgment"] = exponential_judgment(stats)
        result["pass"] = result["judgment"]["mean_pass"] and result["judgment"]["cdf_pass"]
        return result

    result["windows"] = []
    for i, w in enumerate(WINDOWS_US):
        selections = [trial["selections"][i] for trial in trials]
        counts = {key: sum(s["counts"][key] for s in selections) for key in COUNT_KEYS}
        counts["false_by_category"] = {
            key: sum(s["counts"]["false_by_category"][key] for s in selections)
            for key in selections[0]["counts"]["false_by_category"]
        }
        metrics = {}
        for key in METRIC_KEYS:
            values = [s["metrics"][key] for s in selections]
            num = sum(v["numerator"] for v in values)
            den = (None if any(v["denominator"] is None for v in values)
                   else sum(v["denominator"] for v in values))
            metrics[key] = {
                "numerator": num, "denominator": den,
                "value": num / den if den else None, "unit": values[0]["unit"],
                **spread([v["value"] for v in values]),
            }
        seed_spread = {
            key: spread([s["counts"][key] for s in selections])
            for key in COUNT_KEYS
        }
        judgment = {"deterministic_pass": all(
            s["validation"]["deterministic_pass"] for s in selections)}
        if experiment == 2:
            reference = e02_reference(w, len(trials))
            lo, hi = reference["eligible_count_4sd_bounds"]
            x, c, k = (counts[key] for key in ("eligible_pairs", "conflicts", "accepted_pairs"))
            applicable = reference["expected_eligible_pairs"] >= 100 and reference["occupancy"] <= 0.01
            lower_k = max(0, lo - c)
            judgment.update({
                "applicable": applicable,
                "eligible_count_pass": lo <= x <= hi if applicable else None,
                "accepted_consistency_bounds": [lower_k, hi],
                "accepted_consistency_pass": lower_k <= k <= hi if applicable else None,
                "unaccepted_eligible_pairs": x - k,
            })
        elif experiment == 3:
            reference = e03_reference(w, counts["generated_signal_events"])
            lo, hi = reference["prediction_count"]
            judgment["binomial_pass"] = lo <= counts["true_pairs"] <= hi
        else:
            reference = e04_reference(w, len(trials))
            judgment["statistical_judgment"] = "descriptive_only"
        result["windows"].append({
            "window_us": w, "counts": counts, "metrics": metrics,
            "count_seed_spread": seed_spread, "reference": reference, "judgment": judgment,
        })
    result["pass"] = all(
        win["judgment"]["deterministic_pass"] and
        (win["judgment"].get("eligible_count_pass", True) is True) and
        (win["judgment"].get("accepted_consistency_pass", True) is True) and
        win["judgment"].get("binomial_pass", True)
        for win in result["windows"]
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--batch-id", default="formal-v1")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.batch_id):
        parser.error("Invalid batch ID")
    data = args.data_dir.resolve()
    raw, results = data / "raw", data / "results"
    raw.mkdir(parents=True, exist_ok=True)
    results.mkdir(parents=True, exist_ok=True)
    run_ids = [f"{args.batch_id}-E{e:02}-s{s}" for e in range(1, 5) for s in SEEDS]
    final_paths = [results / args.batch_id, *(raw / r for r in run_ids),
                   *(results / r for r in run_ids)]
    if any(p.exists() for p in final_paths):
        parser.error("Output already exists; choose a new batch ID")
    source = provenance()
    aggregates = []
    # Stage on each destination filesystem, including separately mounted raw data.
    # Publish the batch manifest only after all trials.
    with (
        tempfile.TemporaryDirectory(prefix=".formal-", dir=raw) as raw_temp,
        tempfile.TemporaryDirectory(prefix=".formal-", dir=results) as results_temp,
    ):
        raw_stage, results_stage = Path(raw_temp), Path(results_temp)
        for experiment in range(1, 5):
            summaries, delays = [], []
            for seed in SEEDS:
                run_id = f"{args.batch_id}-E{experiment:02}-s{seed}"
                print(f"Running {run_id}", flush=True)
                summary, delay = run_trial(
                    experiment, seed, run_id, raw_stage / run_id,
                    results_stage / run_id, source,
                )
                summaries.append(summary)
                if experiment == 1:
                    delays.append(delay)
            aggregates.append(aggregate(experiment, summaries, delays))
            print(f"E{experiment:02} judgment: {aggregates[-1]['pass']}", flush=True)
        require(source == provenance(), "Source changed during the formal suite")
        batch = results_stage / args.batch_id
        batch.mkdir()
        write_json(batch / "aggregate.json", {
            "aggregation_version": "1.0.0", "batch_id": args.batch_id,
            "model": "python_ideal", "tau_us": TAU_US, "seeds": list(SEEDS),
            "windows_us": list(WINDOWS_US), "experiments": aggregates,
            "all_preregistered_checks_pass": all(e["pass"] for e in aggregates),
            "provenance": source,
        })
        # Check for collisions again; never silently overwrite an existing bundle.
        require(not any(p.exists() for p in final_paths), "Output collision")
        for run_id in run_ids:
            (raw_stage / run_id).rename(raw / run_id)
            (results_stage / run_id).rename(results / run_id)
        batch.rename(results / args.batch_id)
    print(f"Saved completed batch: {results / args.batch_id}", flush=True)
    if not all(e["pass"] for e in aggregates):
        print("One or more pre-registered checks failed; evidence preserved.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
