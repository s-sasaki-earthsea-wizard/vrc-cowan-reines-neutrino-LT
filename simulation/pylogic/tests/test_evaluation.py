"""Pre-implementation expectations for the M2-01 evaluation API."""

from dataclasses import replace
import math

import pytest

from cowan_reines.models import (
    Candidate,
    EventTruth,
    Hit,
    HitTruth,
    Observation,
    ObservationDataset,
    Pair,
    TruthDataset,
)


@pytest.fixture(scope="module")
def evaluation():
    # Keep collection possible while the proposed API is not implemented.
    from cowan_reines import evaluation

    return evaluation


def _observation(observation_id, duration, specification, *, offset=0):
    """Construct hand-defined observations and candidates without selection."""
    energies = {"prompt": 0.3, "delayed": 2.5, "rejected": 0.05}
    hits = []
    candidates = []
    for index, (time, classification, triad) in enumerate(specification):
        ids = (offset + 2 * index, offset + 2 * index + 1)
        energy = energies[classification]
        hits.extend(
            Hit(hit_id, time, f"{triad}:{side}", energy)
            for hit_id, side in zip(ids, ("L", "R"), strict=True)
        )
        candidates.append(
            Candidate(ids, triad, time, energy, energy, classification)
        )
    return Observation(observation_id, duration, tuple(hits)), tuple(candidates)


def _pair(candidates, prompt, delayed):
    """Use an explicitly chosen pair, not the production selection algorithm."""
    p, d = candidates[prompt], candidates[delayed]
    return Pair(p.candidate_id, d.candidate_id, d.time_us - p.time_us)


def _source_rows(candidate, event_id, stage):
    return tuple(
        HitTruth(hit_id, event_id, stage)
        for hit_id in candidate.candidate_id
    )


def _mixed_run():
    specification = [
        (1, "prompt", "T0"), (2, "delayed", "T0"),
        (4, "prompt", "T0"), (5, "delayed", "T0"),
        (7, "prompt", "T0"), (8, "delayed", "T0"),
        (10, "prompt", "T0"), (11, "delayed", "T0"),
        (13, "prompt", "T0"), (14, "delayed", "T0"),
        (16, "prompt", "T0"), (18, "rejected", "T0"),
    ]
    observation, candidates = _observation(17, 20, specification)
    events = (
        EventTruth(100, 17, "signal", 1, generated_delay_us=1),
        EventTruth(101, 17, "signal", 7, generated_delay_us=2),
        EventTruth(102, 17, "signal", 10, generated_delay_us=2),
        EventTruth(103, 17, "signal", 7, generated_delay_us=4),
        EventTruth(104, 17, "signal", 13, generated_delay_us=1),
        EventTruth(105, 17, "signal", 16, generated_delay_us=4),
        EventTruth(106, 17, "signal", 19, generated_delay_us=8),
        EventTruth(200, 17, "background", 4, background_stage="prompt"),
        EventTruth(201, 17, "background", 5, background_stage="delayed"),
        EventTruth(202, 17, "background", 8, background_stage="delayed"),
        EventTruth(203, 17, "background", 13, background_stage="prompt"),
        EventTruth(204, 17, "background", 18, background_stage="prompt"),
    )
    sources = (
        (0, 100, "prompt"), (1, 100, "delayed"),
        (2, 200, "prompt"), (3, 201, "delayed"),
        (4, 101, "prompt"), (5, 202, "delayed"),
        (6, 102, "prompt"), (7, 103, "delayed"),
        (9, 104, "delayed"), (10, 105, "prompt"),
        (11, 204, "prompt"),
    )
    rows = [
        row for index, event, stage in sources
        for row in _source_rows(candidates[index], event, stage)
    ]
    left, right = candidates[8].candidate_id
    rows.extend((HitTruth(left, 104, "prompt"), HitTruth(right, 203, "prompt")))
    pairs = tuple(_pair(candidates, i, i + 1) for i in range(0, 10, 2))
    return ObservationDataset((observation,)), candidates, pairs, TruthDataset(
        events, tuple(rows)
    )


def _assert_metric(metric, numerator, denominator, value, unit):
    assert (metric.numerator, metric.denominator, metric.value, metric.unit) == (
        numerator, denominator, value, unit
    )


def _assert_histogram(histogram, counts):
    assert histogram.bin_edges_us == (0, 1, 2, 4, 8, 16, 32, None)
    assert histogram.counts == counts
    assert histogram.total_count == sum(counts)


def _assert_no_truth_counts(result):
    for name in (
        "generated_signal_events", "eligible_true_pairs", "eligible_false_pairs",
        "true_pairs", "false_pairs", "missed_signal_events",
    ):
        assert getattr(result.counts, name) is None
    for name in (
        "mixed_or_stage_mismatch", "background_background",
        "signal_background", "different_signal_events",
    ):
        assert getattr(result.counts.false_by_category, name) is None
    assert result.histograms.observable_true_delay is None
    assert result.histograms.accepted_true is None
    assert result.histograms.accepted_false is None


def test_all_error_classes_and_missed_events(evaluation):
    observed, candidates, pairs, truth = _mixed_run()
    result = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(17, candidates, pairs),),
        window_us=2, tau_us=4, truth=truth,
    )
    counts = result.counts
    assert (
        counts.prompt_candidates, counts.delayed_candidates,
        counts.rejected_candidates, counts.eligible_pairs, counts.conflicts,
    ) == (6, 5, 1, 5, 0)
    assert (counts.eligible_true_pairs, counts.eligible_false_pairs) == (1, 4)
    assert (
        counts.generated_signal_events, counts.accepted_pairs, counts.true_pairs,
        counts.false_pairs, counts.missed_signal_events,
    ) == (7, 5, 1, 4, 6)
    categories = counts.false_by_category
    assert (
        categories.mixed_or_stage_mismatch, categories.background_background,
        categories.signal_background, categories.different_signal_events,
    ) == (1, 1, 1, 1)
    assert result.truth_evaluation_status == "complete"
    assert result.truth_unavailable_reason is None
    assert result.has_unused_eligible_pair is False
    _assert_metric(result.metrics.true_acceptance, 1, 7, 1 / 7, "1")
    _assert_metric(result.metrics.purity, 1, 5, 1 / 5, "1")
    duration_s = 20 / 1_000_000
    _assert_metric(
        result.metrics.false_pair_rate_hz, 4, duration_s, 4 / duration_s, "Hz"
    )
    _assert_histogram(result.histograms.observable_true_delay, (0, 1, 0, 0, 0, 0, 0))
    _assert_histogram(result.histograms.accepted_true, (0, 1, 0, 0, 0, 0, 0))
    _assert_histogram(result.histograms.accepted_all, (0, 5, 0, 0, 0, 0, 0))
    _assert_histogram(result.histograms.accepted_false, (0, 4, 0, 0, 0, 0, 0))
    generated = evaluation.generated_delay_histogram(observed, truth, tau_us=4)
    _assert_histogram(generated, (0, 2, 2, 2, 1, 0, 0))


def test_competition_counts_all_edges_not_accepted_pairs(evaluation):
    obs, candidates = _observation(
        9, 8, [(1, "prompt", "T0"), (2, "prompt", "T0"),
               (3, "delayed", "T0"), (4, "delayed", "T0")],
    )
    observed = ObservationDataset((obs,))
    events = (
        EventTruth(10, 9, "signal", 1, generated_delay_us=3),
        EventTruth(11, 9, "signal", 2, generated_delay_us=1),
    )
    truth = TruthDataset(
        events, _source_rows(candidates[0], 10, "prompt")
        + _source_rows(candidates[1], 11, "prompt")
        + _source_rows(candidates[2], 11, "delayed")
        + _source_rows(candidates[3], 10, "delayed"),
    )
    wide = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(
            9, candidates, (_pair(candidates, 0, 2), _pair(candidates, 1, 3)),
        ),), window_us=3, tau_us=4, truth=truth,
    )
    narrow = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(
            9, candidates, (_pair(candidates, 1, 2),),
        ),), window_us=1, tau_us=4, truth=truth,
    )
    assert (wide.counts.eligible_pairs, wide.counts.conflicts) == (4, 4)
    assert (wide.counts.eligible_true_pairs, wide.counts.eligible_false_pairs) == (2, 2)
    assert (wide.counts.true_pairs, wide.counts.false_pairs,
            wide.counts.missed_signal_events) == (0, 2, 2)
    assert wide.counts.false_by_category.different_signal_events == 2
    assert wide.has_unused_eligible_pair is False
    assert narrow.has_unused_eligible_pair is False
    assert (narrow.counts.eligible_pairs, narrow.counts.conflicts) == (1, 0)
    assert (narrow.counts.true_pairs, narrow.counts.false_pairs) == (1, 0)
    _assert_histogram(wide.histograms.observable_true_delay, (0, 1, 1, 0, 0, 0, 0))
    assert narrow.histograms.observable_true_delay == wide.histograms.observable_true_delay
    _assert_histogram(wide.histograms.accepted_false, (0, 0, 2, 0, 0, 0, 0))


def test_independent_observations_never_share_eligible_edges(evaluation):
    first, prompts = _observation(7, 10, [(1, "prompt", "T0")])
    second, delays = _observation(3, 10, [(2, "delayed", "T0")], offset=10)
    observed = ObservationDataset((first, second), observation_mode="independent")
    truth = TruthDataset(
        (EventTruth(20, 7, "signal", 1, generated_delay_us=10),
         EventTruth(21, 3, "signal", 0, generated_delay_us=2)),
        _source_rows(prompts[0], 20, "prompt") + _source_rows(delays[0], 21, "delayed"),
    )
    result = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(3, delays, ()),
                   evaluation.IntervalSelection(7, prompts, ())),
        window_us=2, tau_us=4, truth=truth,
    )
    assert (result.counts.eligible_pairs, result.counts.conflicts,
            result.counts.accepted_pairs, result.counts.missed_signal_events) == (0, 0, 0, 2)
    _assert_metric(result.metrics.true_acceptance, 0, 2, 0, "1")
    _assert_metric(result.metrics.purity, 0, 0, None, "1")
    _assert_metric(result.metrics.false_pair_rate_hz, 0, None, None, "Hz")


def test_empty_complete_run_is_not_missing_truth(evaluation):
    observed = ObservationDataset((Observation(0, 0),))
    result = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(0, (), ()),),
        window_us=0, tau_us=4, truth=TruthDataset((), ()),
    )
    assert result.truth_evaluation_status == "complete"
    assert result.truth_unavailable_reason is None
    for field in ("generated_signal_events", "accepted_pairs", "true_pairs",
                  "false_pairs", "missed_signal_events", "eligible_pairs", "conflicts"):
        assert getattr(result.counts, field) == 0
    _assert_metric(result.metrics.true_acceptance, 0, 0, None, "1")
    _assert_metric(result.metrics.purity, 0, 0, None, "1")
    _assert_metric(result.metrics.false_pair_rate_hz, 0, 0, None, "Hz")
    _assert_histogram(result.histograms.accepted_true, (0,) * 7)


@pytest.mark.parametrize("status", ["unavailable", "incomplete"])
def test_unavailable_truth_does_not_erase_observation_counts(evaluation, status):
    observed, candidates, pairs, complete = _mixed_run()
    truth = None if status == "unavailable" else TruthDataset(
        complete.events, complete.hit_truth[:1], truth_status="incomplete"
    )
    result = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(17, candidates, pairs),),
        window_us=2, tau_us=4, truth=truth,
    )
    assert result.truth_evaluation_status == status
    assert result.truth_unavailable_reason == (
        "truth_not_provided" if status == "unavailable" else "incomplete_truth"
    )
    _assert_no_truth_counts(result)
    assert (result.counts.eligible_pairs, result.counts.conflicts,
            result.counts.accepted_pairs) == (5, 0, 5)
    assert result.counts.true_pairs is None
    assert result.counts.false_pairs is None
    assert result.counts.missed_signal_events is None
    assert result.counts.false_by_category.mixed_or_stage_mismatch is None
    _assert_metric(result.metrics.true_acceptance, None, None, None, "1")
    _assert_metric(result.metrics.purity, None, 5, None, "1")
    _assert_metric(result.metrics.false_pair_rate_hz, None, 20 / 1_000_000, None, "Hz")
    _assert_histogram(result.histograms.accepted_all, (0, 5, 0, 0, 0, 0, 0))
    assert result.histograms.accepted_true is None
    assert result.histograms.accepted_false is None
    assert result.histograms.observable_true_delay is None


def test_invalid_complete_truth_is_not_silently_marked_incomplete(evaluation):
    observed, candidates, pairs, truth = _mixed_run()
    broken = replace(truth, hit_truth=truth.hit_truth[:-1])
    with pytest.raises(ValueError):
        evaluation.evaluate_selection(
            observed, (evaluation.IntervalSelection(17, candidates, pairs),),
            window_us=2, tau_us=4, truth=broken,
        )


def test_two_true_pairs_for_same_signal_make_truth_evaluation_inapplicable(evaluation):
    obs, candidates = _observation(
        4, 8, [(1, "prompt", "T0"), (2, "delayed", "T0"),
               (3, "prompt", "T0"), (4, "delayed", "T0")],
    )
    truth = TruthDataset(
        (EventTruth(5, 4, "signal", 1, generated_delay_us=1),),
        tuple(row for candidate in candidates
              for row in _source_rows(candidate, 5, candidate.classification)),
    )
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,)),
        (evaluation.IntervalSelection(
            4, candidates, (_pair(candidates, 0, 1), _pair(candidates, 2, 3))
        ),), window_us=1, tau_us=4, truth=truth,
    )
    assert result.truth_evaluation_status == "not_applicable"
    assert result.truth_unavailable_reason == "duplicate_true_acceptance"
    _assert_no_truth_counts(result)
    assert result.counts.accepted_pairs == 2
    assert result.counts.eligible_pairs == 2
    assert result.counts.conflicts == 0
    _assert_metric(result.metrics.true_acceptance, None, None, None, "1")
    _assert_metric(result.metrics.purity, None, 2, None, "1")
    _assert_metric(result.metrics.false_pair_rate_hz, None, 8 / 1_000_000, None, "Hz")
    assert result.counts.true_pairs is None
    assert result.counts.false_pairs is None
    assert result.metrics.true_acceptance.value is None
    _assert_histogram(result.histograms.accepted_all, (0, 2, 0, 0, 0, 0, 0))


def test_truth_only_generated_delay_bins_include_boundaries_and_overflow(evaluation):
    observed = ObservationDataset((), observation_mode="truth_only")
    values = (0.5, 1, 2, 4, 8, 16, 32, 64)
    truth = TruthDataset(
        tuple(EventTruth(i, None, "signal", None, generated_delay_us=delay)
              for i, delay in enumerate(values)), (),
    )
    _assert_histogram(
        evaluation.generated_delay_histogram(observed, truth, tau_us=4),
        (1, 1, 1, 1, 1, 1, 2),
    )
    with pytest.raises(ValueError):
        evaluation.evaluate_selection(
            observed, (), window_us=2, tau_us=4, truth=truth
        )


def test_exact_recorded_difference_and_unused_edges(evaluation):
    obs, candidates = _observation(
        9, 2, [(0.1, "prompt", "T0"), (0.1, "delayed", "T0"),
               (0.30000000000000004, "delayed", "T0"),
               (0.2, "delayed", "T1"), (0.25, "delayed", "T0")],
    )
    # The 0.300... delayed lies beyond W when the recorded values are subtracted.
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,), triad_ids=("T0", "T1")),
        (evaluation.IntervalSelection(9, candidates, ()),),
        window_us=0.2, tau_us=4,
    )
    assert (result.counts.eligible_pairs, result.counts.conflicts) == (1, 0)
    assert result.has_unused_eligible_pair is True


def test_background_only_has_defined_zero_purity(evaluation):
    obs, candidates = _observation(
        6, 8, [(1, "prompt", "T0"), (2, "delayed", "T0")]
    )
    truth = TruthDataset(
        (EventTruth(1, 6, "background", 1, background_stage="prompt"),
         EventTruth(2, 6, "background", 2, background_stage="delayed")),
        _source_rows(candidates[0], 1, "prompt")
        + _source_rows(candidates[1], 2, "delayed"),
    )
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,)),
        (evaluation.IntervalSelection(6, candidates, (_pair(candidates, 0, 1),)),),
        window_us=1, tau_us=4, truth=truth,
    )
    assert result.counts.false_by_category.background_background == 1
    _assert_metric(result.metrics.true_acceptance, 0, 0, None, "1")
    _assert_metric(result.metrics.purity, 0, 1, 0, "1")


@pytest.mark.parametrize(
    "prompt_sources",
    ["wrong_stage", "multiple_stages", "multiple_stages_other_first"],
)
def test_same_event_with_impure_stage_is_not_true(evaluation, prompt_sources):
    obs, candidates = _observation(
        6, 8, [(1, "prompt", "T0"), (2, "delayed", "T0")]
    )
    if prompt_sources == "wrong_stage":
        rows = _source_rows(candidates[0], 1, "delayed")
    elif prompt_sources == "multiple_stages":
        rows = _source_rows(candidates[0], 1, "prompt") + (
            HitTruth(candidates[0].candidate_id[0], 1, "other"),
        )
    else:
        rows = (
            HitTruth(candidates[0].candidate_id[0], 1, "other"),
        ) + _source_rows(candidates[0], 1, "prompt")
    truth = TruthDataset(
        (EventTruth(1, 6, "signal", 1, generated_delay_us=1),),
        rows + _source_rows(candidates[1], 1, "delayed"),
    )
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,)),
        (evaluation.IntervalSelection(6, candidates, (_pair(candidates, 0, 1),)),),
        window_us=1, tau_us=4, truth=truth,
    )
    assert (result.counts.true_pairs, result.counts.false_pairs) == (0, 1)
    assert result.counts.false_by_category.mixed_or_stage_mismatch == 1
    assert result.counts.eligible_true_pairs == 0


def test_calibration_run_does_not_have_signal_background_metrics(evaluation):
    obs, candidates = _observation(
        6, 8, [(1, "prompt", "T0"), (2, "delayed", "T0")]
    )
    truth = TruthDataset(
        (EventTruth(1, 6, "calibration", 1),),
        _source_rows(candidates[0], 1, "prompt")
        + _source_rows(candidates[1], 1, "delayed"),
    )
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,)),
        (evaluation.IntervalSelection(6, candidates, (_pair(candidates, 0, 1),)),),
        window_us=1, tau_us=4, truth=truth,
    )
    assert result.truth_evaluation_status == "not_applicable"
    assert result.truth_unavailable_reason == "calibration_run"
    _assert_no_truth_counts(result)
    assert result.counts.accepted_pairs == 1
    _assert_histogram(result.histograms.accepted_all, (0, 1, 0, 0, 0, 0, 0))
    assert result.counts.true_pairs is None
    assert result.counts.false_pairs is None


@pytest.mark.parametrize("fault", [
    "unknown_interval", "missing_interval", "duplicate_interval",
    "wrong_energy", "missing_candidate", "reused_pair", "wrong_delta", "outside_window",
])
def test_structural_errors_are_rejected_without_truth(evaluation, fault):
    observed, candidates, pairs, _ = _mixed_run()
    interval_id = 17
    window = 2
    if fault == "unknown_interval":
        interval_id = 99
    elif fault == "wrong_energy":
        candidates = (replace(candidates[0], energy_left_mev=0.4),) + candidates[1:]
    elif fault == "missing_candidate":
        candidates = candidates[1:]
    elif fault == "reused_pair":
        pairs += (pairs[0],)
    elif fault == "wrong_delta":
        pairs = (replace(pairs[0], delta_t_us=0.5),) + pairs[1:]
    elif fault == "outside_window":
        window = 0.5
    with pytest.raises(ValueError):
        interval = evaluation.IntervalSelection(interval_id, candidates, pairs)
        selections = (interval,)
        if fault == "missing_interval":
            selections = ()
        elif fault == "duplicate_interval":
            selections += (interval,)
        evaluation.evaluate_selection(
            observed, selections, window_us=window, tau_us=4, truth=None
        )


@pytest.mark.parametrize("tau", [0, -1, float("nan"), float("inf"), 1e308, 5e-324])
def test_invalid_histogram_grid_is_rejected(evaluation, tau):
    observed = ObservationDataset((Observation(1, 0),))
    with pytest.raises(ValueError):
        evaluation.evaluate_selection(
            observed, (evaluation.IntervalSelection(1, (), ()),),
            window_us=0, tau_us=tau, truth=None,
        )


def test_incomplete_truth_still_rejects_invalid_references(evaluation):
    observed, candidates, pairs, complete = _mixed_run()
    broken_incomplete = TruthDataset(
        complete.events,
        (HitTruth(9999, 100, "prompt"),),
        truth_status="incomplete",
    )
    with pytest.raises(ValueError):
        evaluation.evaluate_selection(
            observed, (evaluation.IntervalSelection(17, candidates, pairs),),
            window_us=2, tau_us=4, truth=broken_incomplete,
        )


def test_false_pair_asymmetry_and_multi_background_mixture(evaluation):
    obs, candidates = _observation(
        6, 20,
        [
            (1, "prompt", "T0"), (2, "delayed", "T0"),
            (5, "prompt", "T0"), (6, "delayed", "T0"),
            (9, "prompt", "T0"), (10, "delayed", "T0"),
        ],
    )
    events = (
        EventTruth(1, 6, "background", 1, background_stage="prompt"),
        EventTruth(2, 6, "signal", 1, generated_delay_us=1),
        EventTruth(3, 6, "signal", 5, generated_delay_us=1),
        EventTruth(4, 6, "background", 9, background_stage="prompt"),
        EventTruth(5, 6, "background", 9, background_stage="prompt"),
        EventTruth(6, 6, "background", 10, background_stage="delayed"),
    )
    rows = (
        _source_rows(candidates[0], 1, "prompt")
        + _source_rows(candidates[1], 2, "delayed")
        + _source_rows(candidates[2], 3, "prompt")
        + _source_rows(candidates[3], 3, "prompt")
        + (HitTruth(candidates[4].candidate_id[0], 4, "prompt"),
           HitTruth(candidates[4].candidate_id[1], 5, "prompt"))
        + _source_rows(candidates[5], 6, "delayed")
    )
    truth = TruthDataset(events, rows)
    pairs = (_pair(candidates, 0, 1), _pair(candidates, 2, 3), _pair(candidates, 4, 5))
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,)),
        (evaluation.IntervalSelection(6, candidates, pairs),),
        window_us=2, tau_us=4, truth=truth,
    )
    cat = result.counts.false_by_category
    assert (
        cat.mixed_or_stage_mismatch, cat.background_background,
        cat.signal_background, cat.different_signal_events,
    ) == (2, 0, 1, 0)


@pytest.mark.parametrize("fault", [
    "reused_hit", "swapped_sides", "wrong_triad", "wrong_time",
    "wrong_right_energy", "wrong_pair_classification", "cross_triad_pair",
    "shared_prompt_pair", "negative_window",
])
def test_additional_structural_errors_are_rejected(evaluation, fault):
    obs, candidates = _observation(
        1, 10,
        [(1, "prompt", "T0"), (2, "delayed", "T0"),
         (2.5, "delayed", "T0"), (2, "delayed", "T1"),
         (2, "rejected", "T0"), (1, "prompt", "T0")],
    )
    observed = ObservationDataset((obs,), triad_ids=("T0", "T1"))
    pairs = (_pair(candidates, 0, 1),)
    window = 2
    if fault == "reused_hit":
        dup = Candidate(
            (candidates[0].candidate_id[0], candidates[5].candidate_id[1]),
            "T0", 1, 0.3, 0.3, "prompt",
        )
        candidates = candidates + (dup,)
        pairs = ()
    elif fault == "swapped_sides":
        left, right = candidates[0].candidate_id
        candidates = (replace(candidates[0], candidate_id=(right, left)),) + candidates[1:]
        pairs = ()
    elif fault == "wrong_triad":
        candidates = (replace(candidates[0], triad_id="T1"),) + candidates[1:]
        pairs = ()
    elif fault == "wrong_time":
        candidates = (replace(candidates[0], time_us=1.5),) + candidates[1:]
        pairs = ()
    elif fault == "wrong_right_energy":
        candidates = (replace(candidates[0], energy_right_mev=0.4),) + candidates[1:]
    elif fault == "wrong_pair_classification":
        pairs = (_pair(candidates, 0, 4),)
    elif fault == "cross_triad_pair":
        pairs = (_pair(candidates, 0, 3),)
    elif fault == "shared_prompt_pair":
        pairs = (_pair(candidates, 0, 1), _pair(candidates, 0, 2))
    elif fault == "negative_window":
        pairs = ()
        window = -1
    with pytest.raises(ValueError):
        evaluation.evaluate_selection(
            observed, (evaluation.IntervalSelection(1, candidates, pairs),),
            window_us=window, tau_us=4, truth=None,
        )


def test_independent_observations_aggregate_each_interval(evaluation):
    obs1, cands1 = _observation(1, 10, [(1, "prompt", "T0"), (2, "delayed", "T0")])
    obs2, cands2 = _observation(2, 10, [(1, "prompt", "T0"), (3, "delayed", "T0")], offset=10)
    observed = ObservationDataset((obs1, obs2), observation_mode="independent")
    truth = TruthDataset(
        (EventTruth(10, 1, "signal", 1, generated_delay_us=1),
         EventTruth(20, 2, "background", 1, background_stage="prompt"),
         EventTruth(21, 2, "background", 3, background_stage="delayed")),
        _source_rows(cands1[0], 10, "prompt") + _source_rows(cands1[1], 10, "delayed")
        + _source_rows(cands2[0], 20, "prompt") + _source_rows(cands2[1], 21, "delayed"),
    )
    result = evaluation.evaluate_selection(
        observed,
        (evaluation.IntervalSelection(2, cands2, (_pair(cands2, 0, 1),)),
         evaluation.IntervalSelection(1, cands1, (_pair(cands1, 0, 1),))),
        window_us=2, tau_us=4, truth=truth,
    )
    assert (result.counts.eligible_pairs, result.counts.accepted_pairs,
            result.counts.true_pairs, result.counts.false_pairs) == (2, 2, 1, 1)
    _assert_metric(result.metrics.false_pair_rate_hz, 1, None, None, "Hz")
    _assert_histogram(result.histograms.accepted_all, (0, 1, 1, 0, 0, 0, 0))


def test_single_accepted_pair_among_two_pure_pairs_remains_complete(evaluation):
    obs, candidates = _observation(
        4, 8, [(1, "prompt", "T0"), (2, "delayed", "T0"),
               (3, "prompt", "T0"), (4, "delayed", "T0")],
    )
    truth = TruthDataset(
        (EventTruth(5, 4, "signal", 1, generated_delay_us=1),),
        tuple(row for candidate in candidates
              for row in _source_rows(candidate, 5, candidate.classification)),
    )
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,)),
        (evaluation.IntervalSelection(4, candidates, (_pair(candidates, 0, 1),)),),
        window_us=1, tau_us=4, truth=truth,
    )
    assert result.truth_evaluation_status == "complete"
    assert result.truth_unavailable_reason is None
    assert (result.counts.true_pairs, result.counts.eligible_true_pairs) == (1, 2)
    assert result.has_unused_eligible_pair is True


@pytest.mark.parametrize("status", [
    "absent", "incomplete", "calibration", "missing_delay",
    "background_only", "empty", "bad_reference", "incomplete_bad_reference",
])
def test_generated_delay_histogram_applicability(evaluation, status):
    observed = ObservationDataset((Observation(1, 10),))
    if status == "absent":
        truth = None
    elif status == "incomplete":
        truth = TruthDataset(
            (EventTruth(1, 1, "signal", 1, generated_delay_us=1),), (),
            truth_status="incomplete",
        )
    elif status == "calibration":
        truth = TruthDataset((EventTruth(1, 1, "calibration", 1),), ())
    elif status == "missing_delay":
        truth = TruthDataset(
            (EventTruth(1, 1, "signal", 1),
             EventTruth(2, 1, "signal", 2, generated_delay_us=1)), (),
        )
    elif status == "background_only":
        truth = TruthDataset(
            (EventTruth(1, 1, "background", 1, background_stage="prompt"),), ()
        )
    elif status == "empty":
        truth = TruthDataset((), ())
    else:
        truth = TruthDataset(
            (EventTruth(1, 1, "signal", 1, generated_delay_us=1),),
            (HitTruth(9999, 1, "prompt"),),
            truth_status="incomplete" if status.startswith("incomplete") else "complete",
        )
        with pytest.raises(ValueError):
            evaluation.generated_delay_histogram(observed, truth, tau_us=4)
        return
    actual = evaluation.generated_delay_histogram(observed, truth, tau_us=4)
    if status in ("background_only", "empty"):
        _assert_histogram(actual, (0,) * 7)
    else:
        assert actual is None


def test_incomplete_takes_precedence_over_calibration(evaluation):
    observed = ObservationDataset((Observation(1, 10),))
    truth = TruthDataset(
        (EventTruth(1, 1, "calibration", 1),), (), truth_status="incomplete"
    )
    result = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(1, (), ()),),
        window_us=0, tau_us=4, truth=truth,
    )
    assert result.truth_evaluation_status == "incomplete"
    assert result.truth_unavailable_reason == "incomplete_truth"


def test_generated_delay_adjacent_bins(evaluation):
    observed = ObservationDataset((), observation_mode="truth_only")
    values = tuple(
        value for edge in (1, 2, 4, 8, 16, 32)
        for value in (math.nextafter(edge, 0), edge, math.nextafter(edge, math.inf))
    )
    truth = TruthDataset(
        tuple(EventTruth(i, None, "signal", None, generated_delay_us=value)
              for i, value in enumerate(values)), (),
    )
    _assert_histogram(
        evaluation.generated_delay_histogram(observed, truth, tau_us=4),
        (1, 3, 3, 3, 3, 3, 2),
    )


def test_generated_delay_checks_invalid_tau_without_truth(evaluation):
    observed = ObservationDataset((), observation_mode="truth_only")
    with pytest.raises(ValueError):
        evaluation.generated_delay_histogram(observed, None, tau_us=0)


def test_zero_window_with_candidates_preserves_observable_truth(evaluation):
    obs, candidates = _observation(
        1, 10, [(1, "prompt", "T0"), (2, "delayed", "T0")]
    )
    truth = TruthDataset(
        (EventTruth(1, 1, "signal", 1, generated_delay_us=1),),
        _source_rows(candidates[0], 1, "prompt")
        + _source_rows(candidates[1], 1, "delayed"),
    )
    result = evaluation.evaluate_selection(
        ObservationDataset((obs,)),
        (evaluation.IntervalSelection(1, candidates, ()),),
        window_us=0, tau_us=4, truth=truth,
    )
    assert result.counts.eligible_pairs == result.counts.eligible_true_pairs == 0
    assert result.counts.conflicts == 0
    assert result.has_unused_eligible_pair is False
    _assert_histogram(result.histograms.observable_true_delay, (0, 1, 0, 0, 0, 0, 0))


def test_reordering_observations_and_truth_preserves_evaluation(evaluation):
    observed, candidates, pairs, truth = _mixed_run()
    original = evaluation.evaluate_selection(
        observed, (evaluation.IntervalSelection(17, candidates, pairs),),
        window_us=2, tau_us=4, truth=truth,
    )
    obs = observed.observations[0]
    shuffled = evaluation.evaluate_selection(
        replace(observed, observations=(replace(obs, hits=tuple(reversed(obs.hits))),)),
        (evaluation.IntervalSelection(17, reversed(candidates), reversed(pairs)),),
        window_us=2, tau_us=4,
        truth=replace(truth, events=tuple(reversed(truth.events)),
                      hit_truth=tuple(reversed(truth.hit_truth))),
    )
    assert original == shuffled


def test_invalid_metric_overflow_is_not_serializable(evaluation):
    obs, candidates = _observation(
        1, 1e-310, [(0, "prompt", "T0"), (5e-311, "delayed", "T0")]
    )
    truth = TruthDataset(
        (EventTruth(1, 1, "background", 0, background_stage="prompt"),
         EventTruth(2, 1, "background", 5e-311, background_stage="delayed")),
        _source_rows(candidates[0], 1, "prompt")
        + _source_rows(candidates[1], 2, "delayed"),
    )
    with pytest.raises(ValueError):
        evaluation.evaluate_selection(
            ObservationDataset((obs,)),
            (evaluation.IntervalSelection(1, candidates, (_pair(candidates, 0, 1),)),),
            window_us=1, tau_us=4, truth=truth,
        )
