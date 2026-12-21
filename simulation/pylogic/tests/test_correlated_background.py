"""Tests for the E09 correlated-background generator and its evaluation."""

import math

import pytest

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import GenerationConfig
from cowan_reines.correlated_evaluation import (
    ACCIDENTAL, CORRELATED_PREFIX, SIGNAL, PeriodCounts, accidental_estimate, count_classes,
    on_off_difference, pair_classes, pool_period,
)
from cowan_reines.decay_model import (
    CorrelatedSource, CorrelatedTruth, generate_continuous, generate_continuous_correlated,
)
from cowan_reines.evaluation import IntervalSelection, evaluate_selection
from cowan_reines.models import EventTruth, HitTruth, Pair, TruthDataset, validate_truth

CONFIG = GenerationConfig(signal_rate_hz=100, prompt_rate_hz=2000, delayed_rate_hz=2000)
COSMIC = CorrelatedSource("cosmic", 100, 4.0, 901)
REACTOR = CorrelatedSource("reactor", 25, 4.0, 902)


def generate(sources, seed=42, duration_s=0.5):
    return generate_continuous_correlated(
        CONFIG, sources, duration_s=duration_s, seed=seed, experiment_id=4)


def test_without_sources_matches_the_e04_generator():
    observed, truth, ledger = generate(())
    assert (observed, truth) == generate_continuous(CONFIG, duration_s=0.5, seed=42, experiment_id=4)
    assert ledger == ()


def test_parents_link_a_prompt_and_a_delayed_background_event():
    observed, truth, ledger = generate((COSMIC,))
    validate_truth(observed, truth)
    events = {event.event_id: event for event in truth.events}
    assert 0 < len(ledger) == len({link.parent_id for link in ledger})
    for link in ledger:
        prompt = events[link.prompt_event_id]
        assert (prompt.origin, prompt.background_stage, prompt.event_time_us) == (
            "background", "prompt", link.time_us)
        assert link.delay_us > 0
        if link.delayed_event_id is None:
            assert link.time_us + link.delay_us >= 0.5e6
            continue
        delayed = events[link.delayed_event_id]
        assert (delayed.origin, delayed.background_stage) == ("background", "delayed")
        assert delayed.event_time_us == link.time_us + link.delay_us


def test_sources_have_their_own_streams():
    _, plain, _ = generate(())
    _, cosmic, cosmic_ledger = generate((COSMIC,))
    _, both, both_ledger = generate((COSMIC, REACTOR))
    signals = lambda truth: [e for e in truth.events if e.origin == "signal"]  # noqa: E731
    assert signals(plain) == signals(cosmic) == signals(both)
    same = [(l.time_us, l.delay_us) for l in both_ledger if l.source == "cosmic"]
    assert same == [(l.time_us, l.delay_us) for l in cosmic_ledger]
    assert any(l.source == "reactor" for l in both_ledger)
    assert generate((COSMIC, REACTOR))[2] == both_ledger


@pytest.mark.parametrize("sources, message", [
    ((COSMIC, CorrelatedSource("cosmic", 1, 4.0, 903)), "distinct"),
    ((COSMIC, CorrelatedSource("other", 1, 4.0, 901)), "distinct"),
    ((CorrelatedSource("cosmic", 1, 4.0, 4),), "experiment ID"),
])
def test_rejects_ambiguous_sources(sources, message):
    with pytest.raises(ValueError, match=message):
        generate(sources)


@pytest.mark.parametrize("kwargs", [
    {"rate_hz": -1}, {"tau_us": 0}, {"name": ""}, {"stream_key": -1},
])
def test_rejects_invalid_source(kwargs):
    values = {"name": "cosmic", "rate_hz": 1, "tau_us": 4.0, "stream_key": 901} | kwargs
    with pytest.raises((ValueError, TypeError)):
        CorrelatedSource(**values)


def test_pair_classes_agree_with_the_common_evaluator():
    observed, truth, ledger = generate((COSMIC, REACTOR), duration_s=1)
    (interval,) = observed.observations
    candidates = build_candidates(interval.hits, duration_us=interval.duration_us, triad_ids=("T0",))
    for window in (1, 8, 32):
        pairs = pair_candidates(candidates, window_us=window)
        evaluation = evaluate_selection(
            observed, [IntervalSelection(0, candidates, pairs)], window_us=window, tau_us=4.0,
            truth=truth)
        classes = pair_classes(truth, ledger, pairs)
        counts = count_classes(classes)
        assert counts[SIGNAL] == evaluation.counts.true_pairs
        assert sum(counts.values()) == len(pairs)
        assert counts[CORRELATED_PREFIX + "cosmic"] > 0 and counts[CORRELATED_PREFIX + "reactor"] > 0
        assert [dt for _, dt in classes] == [pair.delta_t_us for pair in pairs]


def hand_truth():
    """Signal 0; parent 0 = events 1 (prompt) and 2 (delayed); background 3 (delayed)."""
    events = (
        EventTruth(0, 0, "signal", 1.0, generated_delay_us=2.0),
        EventTruth(1, 0, "background", 10.0, background_stage="prompt"),
        EventTruth(2, 0, "background", 12.0, background_stage="delayed"),
        EventTruth(3, 0, "background", 13.0, background_stage="delayed"),
    )
    hits = (
        HitTruth(0, 0, "prompt"), HitTruth(1, 0, "prompt"),
        HitTruth(2, 0, "delayed"), HitTruth(3, 0, "delayed"),
        HitTruth(4, 1, "prompt"), HitTruth(5, 1, "prompt"),
        HitTruth(6, 2, "delayed"), HitTruth(7, 2, "delayed"),
        HitTruth(8, 3, "delayed"), HitTruth(9, 3, "delayed"),
        HitTruth(9, 2, "delayed"),
    )
    ledger = (CorrelatedTruth(0, "cosmic", 1, 2, 10.0, 2.0),)
    return TruthDataset(events, hits), ledger


@pytest.mark.parametrize("prompt, delayed, expected", [
    ((0, 1), (2, 3), SIGNAL),
    ((4, 5), (6, 7), CORRELATED_PREFIX + "cosmic"),
    ((0, 1), (6, 7), ACCIDENTAL),          # signal prompt, correlated delayed
    ((4, 5), (8, 9), ACCIDENTAL),          # delayed candidate mixes two events
    ((4, 5), (2, 3), ACCIDENTAL),          # correlated prompt, signal delayed
    ((2, 3), (6, 7), ACCIDENTAL),          # wrong stage on the prompt side
    ((0, 5), (2, 3), ACCIDENTAL),          # prompt candidate mixes two events
])
def test_pair_classes_by_hand(prompt, delayed, expected):
    truth, ledger = hand_truth()
    [(label, dt)] = pair_classes(truth, ledger, [Pair(prompt, delayed, 2.5)])
    assert (label, dt) == (expected, 2.5)


def test_pair_classes_need_complete_truth():
    truth, ledger = hand_truth()
    incomplete = TruthDataset(truth.events, truth.hit_truth, truth_status="incomplete")
    with pytest.raises(ValueError, match="complete"):
        pair_classes(incomplete, ledger, [])


def test_accidental_estimate_is_the_finite_interval_expectation():
    mean, variance = accidental_estimate(200, 300, 10, 1000)
    exposure = (10 * 1000 - 10**2 / 2) / 1000**2
    assert mean == pytest.approx(200 * 300 * exposure)
    assert variance == pytest.approx(mean**2 * (1 / 200 + 1 / 300))
    assert accidental_estimate(0, 300, 10, 1000) == (0.0, 0.0)
    for args in ((1, 1, 10, 0), (1, 1, -1, 100), (1, 1, 101, 100)):
        with pytest.raises(ValueError):
            accidental_estimate(*args)


def test_on_off_difference_and_pooling():
    on = pool_period([100, 200], [1000, 2000], [(100, 4), (200, 9)])
    assert on == PeriodCounts(300, 3000, 300, 13)
    off = PeriodCounts(300, 1500, 150, 3)
    result = on_off_difference(on, off)
    assert result["raw_hz"] == pytest.approx(5)
    assert result["raw_sigma_hz"] == pytest.approx(math.sqrt(4500) / 300)
    assert result["accidental_subtracted_hz"] == pytest.approx((2700 - 1350) / 300)
    assert result["accidental_subtracted_sigma_hz"] == pytest.approx(math.sqrt(4500 + 16) / 300)
    assert (result["on_accidental_estimate_hz"], result["off_accidental_estimate_hz"]) == (1, 0.5)
    with pytest.raises(ValueError):
        pool_period([1], [1, 2], [(0, 0)])
    with pytest.raises(ValueError):
        pool_period([], [], [])
