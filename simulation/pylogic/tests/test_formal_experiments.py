"""Deterministic checks for the formal experiment driver and references."""

import csv
import importlib
import json
import math
import shlex
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import (
    generate_continuous, generate_independent, generate_truth_only,
)


@pytest.fixture
def modules(monkeypatch):
    root = Path(__file__).resolve().parents[3]
    monkeypatch.syspath_prepend(str(root / "scripts"))
    return (
        importlib.import_module("formal_statistics"),
        importlib.import_module("run_formal_experiments"),
    )


@pytest.mark.parametrize("n,p,tail", [
    (3, Fraction(1, 2), Fraction(1, 8)),
    (6, Fraction(1, 2), Fraction(1, 64)),
    (12, Fraction(1, 4), Fraction(1, 100)),
    (12, Fraction(3, 4), Fraction(1, 100)),
    (10, Fraction(0), Fraction(1, 100)),
    (10, Fraction(1), Fraction(1, 100)),
    (0, Fraction(1, 2), Fraction(1, 10)),
])
def test_integer_prediction_against_exact_enumeration(modules, n, p, tail):
    stats, _ = modules
    mass = [math.comb(n, k) * p**k * (1-p)**(n-k) for k in range(n+1)]
    lower = max(k for k in range(n+1) if sum(mass[:k]) <= tail)
    upper = min(k for k in range(n+1) if sum(mass[k+1:]) <= tail)
    assert stats.binomial_prediction(n, float(p), float(tail)) == (lower, upper)


@pytest.mark.parametrize("w", (1, 2, 4, 8, 16, 32))
def test_formal_binomial_endpoints(modules, w):
    stats, _ = modules
    ref = stats.e03_reference(w, 300_000)
    assert all(p <= stats.ALPHA / 2 for p in ref["strict_tail_probabilities"])
    assert all(p > stats.ALPHA / 2 for p in ref["adjacent_tail_probabilities"])


def test_exponential_mean_cdf_and_gamma_n1(modules):
    stats, _ = modules
    x = np.array([4 * math.log(2), 4 * math.log(4)])
    got = stats.exponential_statistics(x[::-1])
    assert got["sum_us"] == pytest.approx(4 * math.log(8))
    assert got["mean_us"] == pytest.approx(2 * math.log(8))
    assert got["cdf_max_absolute_difference"] == pytest.approx(.5)
    assert got["mean_standard_error_us"] == pytest.approx(4 / math.sqrt(2))
    judgment = stats.exponential_judgment(stats.exponential_statistics(x[:1]))
    assert judgment["gamma_sum_prediction_us"] == pytest.approx([
        -4 * math.log1p(-stats.ALPHA / 2), -4 * math.log(stats.ALPHA / 2),
    ])
    assert judgment["dkw_bound"] == pytest.approx(math.sqrt(math.log(2 / stats.ALPHA) / 2))


def test_exponential_upper_cdf_difference(modules):
    stats, _ = modules
    result = stats.exponential_statistics(np.array([4 * math.log(4 / 3)]))
    assert result["cdf_max_absolute_difference"] == pytest.approx(.75)


def test_exponential_judgment_includes_boundaries(modules):
    stats, _ = modules
    base = stats.exponential_statistics(np.array([4.0]))
    judgment = stats.exponential_judgment(base)
    lo, hi = judgment["gamma_sum_prediction_us"]
    dkw = judgment["dkw_bound"]
    for total, difference, mean_pass, cdf_pass in (
        (lo, dkw, True, True),
        (hi, 0.0, True, True),
        (math.nextafter(lo, -math.inf), math.nextafter(dkw, math.inf), False, False),
        (math.nextafter(hi, math.inf), dkw, False, True),
        (lo, math.nextafter(dkw, math.inf), True, False),
    ):
        got = stats.exponential_judgment({
            **base, "sum_us": total, "cdf_max_absolute_difference": difference,
        })
        assert got["mean_pass"] is mean_pass
        assert got["cdf_pass"] is cdf_pass


@pytest.mark.parametrize("delays", ([], [0], [-1], [math.nan], [math.inf]))
def test_invalid_exponential_delay(modules, delays):
    stats, _ = modules
    with pytest.raises(ValueError):
        stats.exponential_statistics(np.array(delays))


def test_e02_finite_end_reference(modules):
    stats, _ = modules
    w = Fraction(32, 1_000_000)
    t = 1000
    mu = 200**2 * (w*t - w*w/2)
    extra = 200**2 * 400 * (w*w*t - 2*w**3/3)
    ref = stats.e02_reference(32, 3)
    assert ref["expected_eligible_pairs"] == pytest.approx(float(3*mu))
    assert ref["variance_eligible_pairs"] == pytest.approx(float(3*(mu+extra)))
    assert ref["expected_conflicts"] == pytest.approx(float(3*extra/2))
    assert ref["expected_accepted_bounds"] == pytest.approx([
        float(3*(mu-extra/2)), float(3*mu),
    ])
    assert ref["occupancy"] == pytest.approx(.0064)
    sd = math.sqrt(float(3 * (mu + extra)))
    assert ref["sd_eligible_pairs"] == pytest.approx(sd)
    assert ref["eligible_count_4sd_bounds"] == pytest.approx([
        float(3 * mu) - 4 * sd, float(3 * mu) + 4 * sd,
    ])


@pytest.mark.parametrize("w", (1, 4, 32))
def test_e04_reference_with_independent_quadrature(modules, w):
    from scipy.integrate import quad

    stats, _ = modules
    # Integrate the rising intensity deficit in dimensionless delayed time.
    # The omitted exponential tail above x=80 is negligible (<2e-35).
    tau = 4e-6
    width = w / 1e6
    edge, _ = quad(lambda x: min(width, x*tau) * math.exp(-x),
                   0, 80, points=[width/tau], epsabs=1e-15)
    expected_false = 2100**2 * (width*100 - width**2/2) - 2100*100*tau*edge
    # Direct endpoint split of the true-pair integral.
    ramp, _ = quad(lambda x: -math.expm1(-x), 0, width/tau)
    expected_true = 100 * ((100-width)*-math.expm1(-width/tau) + tau*ramp)
    result = stats.e04_reference(w)
    assert result["expected_eligible_true_pairs"] == pytest.approx(expected_true, rel=1e-13)
    assert result["expected_eligible_false_pairs"] == pytest.approx(expected_false, rel=1e-13)
    pooled = stats.e04_reference(w, trials=3)
    assert pooled["expected_eligible_true_pairs"] == pytest.approx(3 * expected_true, rel=1e-13)
    assert pooled["expected_eligible_false_pairs"] == pytest.approx(3 * expected_false, rel=1e-13)
    assert pooled["edge_corrected_eligible_probability"] == pytest.approx(expected_true / 10_000, rel=1e-13)
    assert pooled["expected_generated_signal_events"] == 30_000
    assert pooled["ideal_probability"] == pytest.approx(-math.expm1(-width / tau))


def test_spread_handles_undefined_values(modules):
    stats, _ = modules
    assert stats.spread([None, None]) == {
        "defined_seed_count": 0, "mean": None, "sample_sd": None,
    }
    assert stats.spread([None, 3]) == {
        "defined_seed_count": 1, "mean": 3, "sample_sd": None,
    }
    assert stats.spread([1, 2, 3]) == {
        "defined_seed_count": 3, "mean": 2, "sample_sd": 1,
    }


@pytest.mark.parametrize("experiment", (1, 2, 3, 4))
def test_small_trial_writes_common_tables(modules, monkeypatch, tmp_path, experiment):
    _, runner = modules
    cfg = GenerationConfig(
        prompt_rate_hz=200 if experiment in (2, 4) else 0,
        delayed_rate_hz=200 if experiment in (2, 4) else 0,
        signal_rate_hz=100 if experiment == 4 else 0,
    )
    if experiment == 1:
        observed, truth = generate_truth_only(cfg, signal_count=64, seed=42, experiment_id=1)
    elif experiment == 3:
        observed, truth = generate_independent(
            cfg, signal_count=64, duration_us=64, seed=42, experiment_id=3,
        )
    else:
        observed, truth = generate_continuous(
            cfg, duration_s=.1, seed=42, experiment_id=experiment,
        )

    calls = []
    def generate(e, seed):
        calls.append((e, seed))
        return cfg, observed, truth

    monkeypatch.setattr(runner, "generate", generate)
    raw, results = tmp_path / "raw", tmp_path / "results"
    summary, delays = runner.run_trial(experiment, 42, "test-run", raw, results, {})
    assert calls == [(experiment, 42)]
    meta = json.loads((raw / "metadata.json").read_text())
    assert (raw / "metadata.json").read_bytes() == (results / "metadata.json").read_bytes()
    assert meta["counts"]["generated_signal_events"] == len(delays)
    assert len(summary["selections"]) == (0 if experiment == 1 else 6)
    for rel_path, digest in meta["raw_artifacts_sha256"].items():
        assert runner.sha256(raw / rel_path) == digest
    with (raw / "events.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len(truth.events)
    for row, ev in zip(rows, truth.events, strict=True):
        assert int(row["event_id"]) == ev.event_id
        if ev.generated_delay_us is not None:
            assert float(row["generated_delay_us"]) == ev.generated_delay_us
        else:
            assert row["generated_delay_us"] == ""
    with (raw / "hits.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    expected = [(o.observation_id, h) for o in observed.observations for h in o.hits]
    for row, (oid, hit) in zip(rows, expected, strict=True):
        assert int(row["observation_id"]) == oid
        assert int(row["hit_id"]) == hit.hit_id
        assert float(row["time_us"]) == hit.time_us
        assert float(row["energy_mev"]) == hit.energy_mev
    for selection in summary["selections"]:
        with (raw / "selections" / selection["selection_id"] / "pairs.csv").open(newline="") as f:
            assert len(list(csv.DictReader(f))) == selection["counts"]["accepted_pairs"]


    expected_totals = {("", "generated_delay"): len(delays)}
    if experiment != 1:
        durations = {o.observation_id: o.duration_us for o in observed.observations}
        observable_count = sum(
            e.origin == "signal"
            and 0 < (e.event_time_us + e.generated_delay_us) - e.event_time_us
            and e.event_time_us + e.generated_delay_us < durations[e.observation_id]
            for e in truth.events
        )
        expected_totals["", "observable_true_delay"] = observable_count
    for selection in summary["selections"]:
        for distribution, key in (
            ("accepted_all", "accepted_pairs"),
            ("accepted_true", "true_pairs"),
            ("accepted_false", "false_pairs"),
        ):
            expected_totals[selection["selection_id"], distribution] = selection["counts"][key]
    groups = defaultdict(list)
    with (results / "histograms.csv").open(newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == [
            "selection_id", "distribution", "bin_left_us", "bin_right_us",
            "count", "total_count",
        ]
        for row in reader:
            groups[row["selection_id"], row["distribution"]].append(row)
    assert set(groups) == set(expected_totals)
    for key, rows in groups.items():
        assert [float(r["bin_left_us"]) for r in rows] == [0, 1, 2, 4, 8, 16, 32]
        assert [
            float(r["bin_right_us"]) if r["bin_right_us"] else None
            for r in rows
        ] == [1, 2, 4, 8, 16, 32, None]
        assert all(int(r["total_count"]) == expected_totals[key] for r in rows)
        assert sum(int(r["count"]) for r in rows) == expected_totals[key]


def _aggregate_trial(seed, windows, signal_count, true_counts, false_counts, duration, *,
                     eligible_counts=None, conflicts=None, deterministic_pass=True):
    """Construct independent, compact summaries for testing pool decisions."""
    selections = []
    for index, (window, nt, nf) in enumerate(zip(windows, true_counts, false_counts, strict=True)):
        accepted = nt + nf
        eligible = eligible_counts[index] if eligible_counts is not None else accepted
        conflict = conflicts[index] if conflicts is not None else 0
        def metric(num, den, unit):
            return {
                "numerator": num, "denominator": den,
                "value": num / den if den else None, "unit": unit,
            }
        selections.append({
            "selection_id": f"w{window}",
            "counts": {
                "prompt_candidates": max(accepted, signal_count),
                "delayed_candidates": max(accepted, signal_count),
                "rejected_candidates": 0,
                "eligible_pairs": eligible,
                "conflicts": conflict,
                "accepted_pairs": accepted,
                "generated_signal_events": signal_count,
                "eligible_true_pairs": nt,
                "eligible_false_pairs": eligible - nt,
                "true_pairs": nt,
                "false_pairs": nf,
                "missed_signal_events": signal_count - nt,
                "false_by_category": {
                    "mixed_or_stage_mismatch": 0, "background_background": nf,
                    "signal_background": 0, "different_signal_events": 0,
                },
            },
            "metrics": {
                "true_acceptance": metric(nt, signal_count, "1"),
                "purity": metric(nt, accepted, "1"),
                "false_pair_rate_hz": metric(nf, duration, "Hz"),
            },
            "validation": {"deterministic_pass": deterministic_pass},
        })
    return {"run_id": f"seed-{seed}", "selections": selections}


def test_aggregate_e02_pass_fail_and_inapplicable(modules):
    _, runner = modules
    windows = (1, 2, 4, 8, 16, 32)
    trials = [
        _aggregate_trial(seed, windows, 0, [0]*6, [40*w+delta for w in windows], 1000)
        for seed, delta in zip((42, 43, 44), (-1, 0, 1), strict=True)
    ]
    pooled = runner.aggregate(2, trials, [])
    assert pooled["pass"] is True
    assert pooled["run_ids"] == ["seed-42", "seed-43", "seed-44"]
    for w, row in zip(windows, pooled["windows"], strict=True):
        assert row["counts"]["eligible_pairs"] == 120*w
        assert row["counts"]["accepted_pairs"] == 120*w
        assert row["counts"]["false_by_category"]["background_background"] == 120*w
        assert row["judgment"]["eligible_count_pass"] is True
        assert row["judgment"]["accepted_consistency_pass"] is True
        assert row["judgment"]["applicable"] is True
        assert row["count_seed_spread"]["accepted_pairs"] == {
            "defined_seed_count": 3, "mean": 40*w, "sample_sd": 1,
        }
        assert row["metrics"]["true_acceptance"]["value"] is None
        rate = row["metrics"]["false_pair_rate_hz"]
        assert rate["numerator"] == 120*w
        assert rate["denominator"] == 3000
        assert rate["value"] == pytest.approx(120*w / 3000)
    small = runner.aggregate(2, trials[:1], [])
    assert small["pass"] is False
    assert small["windows"][0]["judgment"]["applicable"] is False
    assert small["windows"][0]["judgment"]["eligible_count_pass"] is None
    failed = runner.aggregate(2, [
        _aggregate_trial(s, windows, 0, [0]*6, [0]*6, 1000)
        for s in (42, 43, 44)
    ], [])
    assert failed["pass"] is False
    assert failed["windows"][0]["judgment"]["eligible_count_pass"] is False
    assert failed["windows"][0]["judgment"]["accepted_consistency_pass"] is False


def test_aggregate_e02_high_occupancy_not_applicable(modules, monkeypatch):
    _, runner = modules
    monkeypatch.setattr(runner, "WINDOWS_US", (64,))
    trials = [_aggregate_trial(s, (64,), 0, [0], [2560], 1000) for s in (42, 43, 44)]
    pooled = runner.aggregate(2, trials, [])
    assert pooled["pass"] is False
    assert pooled["windows"][0]["judgment"]["applicable"] is False
    assert pooled["windows"][0]["judgment"]["eligible_count_pass"] is None


def test_aggregate_e03_pass_and_fail_with_independent_denominator(modules):
    _, runner = modules
    windows = (1, 2, 4, 8, 16, 32)
    true_counts = [22, 39, 63, 86, 98, 100]
    trials = [
        _aggregate_trial(s, windows, 100, true_counts, [0]*6, None)
        for s in (42, 43, 44)
    ]
    pooled = runner.aggregate(3, trials, [])
    assert pooled["pass"] is True
    for nt, row in zip(true_counts, pooled["windows"], strict=True):
        assert row["counts"]["true_pairs"] == 3*nt
        assert row["metrics"]["true_acceptance"]["value"] == nt / 100
        assert row["metrics"]["purity"]["value"] == 1.0
        assert row["metrics"]["false_pair_rate_hz"] == {
            "numerator": 0, "denominator": None, "value": None, "unit": "Hz",
            "defined_seed_count": 0, "mean": None, "sample_sd": None,
        }
        assert row["judgment"]["binomial_pass"] is True
    failed = runner.aggregate(3, [
        _aggregate_trial(s, windows, 100, [0]*6, [0]*6, None)
        for s in (42, 43, 44)
    ], [])
    assert failed["pass"] is False
    assert failed["windows"][-1]["judgment"]["binomial_pass"] is False


def test_aggregate_e04_descriptive_and_deterministic_decision(modules):
    _, runner = modules
    windows = (1, 2, 4, 8, 16, 32)
    trials = [
        _aggregate_trial(42, windows, 100, [50]*6, [50]*6, 100),
        _aggregate_trial(43, windows, 200, [140]*6, [20]*6, 100),
        _aggregate_trial(44, windows, 300, [240]*6, [20]*6, 100),
    ]
    pooled = runner.aggregate(4, trials, [])
    assert pooled["pass"] is True
    row = pooled["windows"][0]
    assert row["counts"]["true_pairs"] == 430
    assert row["metrics"]["true_acceptance"]["value"] == 430/600
    assert row["metrics"]["true_acceptance"]["mean"] == pytest.approx(2/3)
    assert row["metrics"]["true_acceptance"]["sample_sd"] == pytest.approx(
        math.sqrt(sum((x - 2/3)**2 for x in (.5, .7, .8)) / 2)
    )
    assert row["judgment"] == {
        "deterministic_pass": True, "statistical_judgment": "descriptive_only",
    }
    trials[1]["selections"][0]["validation"]["deterministic_pass"] = False
    assert runner.aggregate(4, trials, [])["pass"] is False


def test_provenance_command_preserves_argument_boundaries(modules, monkeypatch):
    _, runner = modules
    argv = ["python", "-u", "scripts/run_formal_experiments.py", "--data-dir",
            "/tmp/my dir 'quoted'"]
    monkeypatch.setattr(sys, "orig_argv", argv)
    command = runner.provenance()["command"]
    assert len(command) == 1
    assert shlex.split(command[0]) == argv


def test_formal_stages_rename_within_destination_roots(modules, monkeypatch, tmp_path):
    """Simulate distinct raw and result filesystems without requiring a mount."""
    _, runner = modules
    data = tmp_path / "formal output"
    raw = data / "raw"
    results = data / "results"
    raw.mkdir(parents=True)
    results.mkdir()
    monkeypatch.setattr(sys, "argv", ["run_formal_experiments.py", "--data-dir", str(data)])
    monkeypatch.setattr(runner, "SEEDS", (42,))
    monkeypatch.setattr(runner, "provenance", lambda: {"fixed": True})

    def trial(experiment, seed, run_id, raw_dir, results_dir, source):
        raw_dir.mkdir()
        results_dir.mkdir()
        (raw_dir / "record").write_text(run_id)
        (results_dir / "record").write_text(run_id)
        return {"run_id": run_id}, np.array([4.0])

    monkeypatch.setattr(runner, "run_trial", trial)
    monkeypatch.setattr(runner, "aggregate", lambda e, s, d: {"pass": True})
    original_rename = Path.rename
    calls = []

    def rename(src, dest):
        # Fail if a result is staged in raw or vice versa.
        src_root = raw if src.is_relative_to(raw) else results
        dest_root = raw if Path(dest).is_relative_to(raw) else results
        if src_root != dest_root:
            raise OSError("simulated cross-device rename")
        calls.append(Path(dest))
        return original_rename(src, dest)

    monkeypatch.setattr(Path, "rename", rename)
    runner.main()
    assert calls[-1] == results / "formal-v1"
    assert len(calls) == 9
    for e in range(1, 5):
        run_id = f"formal-v1-E{e:02}-s42"
        assert (raw / run_id / "record").read_text() == run_id
        assert (results / run_id / "record").read_text() == run_id
    assert json.loads((results / "formal-v1" / "aggregate.json").read_text())[
        "all_preregistered_checks_pass"
    ]
    assert not list(raw.glob(".formal-*"))
    assert not list(results.glob(".formal-*"))
