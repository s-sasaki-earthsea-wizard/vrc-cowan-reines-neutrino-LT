"""Deterministic checks for the formal experiment driver and references."""

import csv
import importlib
import json
import math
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
