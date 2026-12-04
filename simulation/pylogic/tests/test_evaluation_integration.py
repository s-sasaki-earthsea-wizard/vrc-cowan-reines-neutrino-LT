"""Check evaluation against small, independent exhaustive graph calculations."""

import math
import random
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import product

import pytest

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import (
    generate_continuous,
    generate_independent,
    generate_truth_only,
)
from cowan_reines.evaluation import (
    IntervalSelection,
    evaluate_selection,
    generated_delay_histogram,
)
from cowan_reines.models import (
    Candidate, EventTruth, Hit, HitTruth, Observation, ObservationDataset,
    TruthDataset,
)

SEED = 42
WINDOWS = (0, 1, 2, 4, 8, 16, 32)
EDGES = (0, 1, 2, 4, 8, 16, 32, math.inf)
CATEGORIES = (
    "mixed_or_stage_mismatch", "background_background", "signal_background",
    "different_signal_events",
)


def _histogram_counts(samples):
    """Count each bin by a direct predicate rather than binary search."""
    return tuple(
        sum(low <= value < high for value in samples)
        for low, high in zip(EDGES, EDGES[1:])
    )


def _reference_category(prompt, delayed, origins, contributions):
    """Independently classify a pair from all contributing truth rows."""
    parents = []
    for candidate in (prompt, delayed):
        rows = set()
        for hit in candidate.candidate_id:
            rows.update(contributions[hit])
        if len(rows) != 1:
            return CATEGORIES[0]
        event, stage = next(iter(rows))
        if stage != candidate.classification:
            return CATEGORIES[0]
        parents.append(event)
    a, b = parents
    if origins[a] == origins[b] == "background":
        return CATEGORIES[1]
    if {origins[a], origins[b]} == {"signal", "background"}:
        return CATEGORIES[2]
    if a != b:
        return CATEGORIES[3]
    return a


def _check_against_reference(observed, selections, truth, window):
    """Exhaustively count edges, conflicts, origin categories and delays."""
    origins = {event.event_id: event.origin for event in truth.events}
    contributions = defaultdict(set)
    for row in truth.hit_truth:
        contributions[row.hit_id].add((row.event_id, row.stage))

    classes = Counter()
    x = conflicts = x_true = 0
    unused_edge = False
    accepted_delays, true_delays, false_delays, observable_delays = [], [], [], []
    true_events = []
    false_categories = Counter()

    for interval in selections:
        refs = {c.candidate_id: c for c in interval.candidates}
        classes.update(c.classification for c in refs.values())
        used = {
            candidate_id for pair in interval.pairs
            for candidate_id in (pair.prompt_candidate_id, pair.delayed_candidate_id)
        }
        degrees = Counter()
        for a, b in product(refs.values(), repeat=2):
            delay = b.time_us - a.time_us
            if not (
                a.classification == "prompt" and b.classification == "delayed"
                and a.triad_id == b.triad_id and delay > 0
            ):
                continue
            category = _reference_category(a, b, origins, contributions)
            true = isinstance(category, int)
            if true:
                observable_delays.append(delay)
            if delay <= window:
                x += 1
                x_true += true
                degrees[a.candidate_id] += 1
                degrees[b.candidate_id] += 1
                if a.candidate_id not in used and b.candidate_id not in used:
                    unused_edge = True
        conflicts += sum(math.comb(degree, 2) for degree in degrees.values())
        for pair in interval.pairs:
            category = _reference_category(
                refs[pair.prompt_candidate_id], refs[pair.delayed_candidate_id],
                origins, contributions,
            )
            accepted_delays.append(pair.delta_t_us)
            if isinstance(category, int):
                true_events.append(category)
                true_delays.append(pair.delta_t_us)
            else:
                false_categories[category] += 1
                false_delays.append(pair.delta_t_us)

    actual = evaluate_selection(
        observed, selections, window_us=window, tau_us=4, truth=truth,
    )
    no_truth = evaluate_selection(
        observed, selections, window_us=window, tau_us=4,
    )
    counts = actual.counts
    for stage in ("prompt", "delayed", "rejected"):
        assert getattr(counts, f"{stage}_candidates") == classes[stage]
    assert (counts.eligible_pairs, counts.conflicts, counts.accepted_pairs) == (
        x, conflicts, len(accepted_delays)
    )
    assert actual.has_unused_eligible_pair is unused_edge
    assert actual.histograms.accepted_all.counts == _histogram_counts(accepted_delays)
    assert actual.histograms.accepted_all == no_truth.histograms.accepted_all
    assert no_truth.counts.eligible_pairs == x
    assert no_truth.counts.conflicts == conflicts
    assert no_truth.counts.accepted_pairs == counts.accepted_pairs
    assert no_truth.has_unused_eligible_pair is unused_edge

    if len(set(true_events)) != len(true_events):
        assert actual.truth_evaluation_status == "not_applicable"
        assert actual.truth_unavailable_reason == "duplicate_true_acceptance"
        assert counts.true_pairs is None
        assert counts.eligible_true_pairs is None
        return actual

    assert actual.truth_evaluation_status == "complete"
    ns = sum(origin == "signal" for origin in origins.values())
    nok, nerr = len(true_events), len(false_delays)
    assert (counts.generated_signal_events, counts.true_pairs,
            counts.false_pairs, counts.missed_signal_events) == (
        ns, nok, nerr, ns - nok
    )
    assert (counts.eligible_true_pairs, counts.eligible_false_pairs) == (
        x_true, x - x_true
    )
    assert tuple(getattr(counts.false_by_category, key) for key in CATEGORIES) == (
        tuple(false_categories[key] for key in CATEGORIES)
    )
    assert actual.histograms.observable_true_delay.counts == _histogram_counts(observable_delays)
    assert actual.histograms.accepted_true.counts == _histogram_counts(true_delays)
    assert actual.histograms.accepted_false.counts == _histogram_counts(false_delays)
    duration_s = (
        observed.observations[0].duration_us / 1_000_000
        if observed.observation_mode == "continuous" else None
    )
    for metric, numerator, denominator, unit in (
        (actual.metrics.true_acceptance, nok, ns, "1"),
        (actual.metrics.purity, nok, len(accepted_delays), "1"),
        (actual.metrics.false_pair_rate_hz, nerr, duration_s, "Hz"),
    ):
        assert (metric.numerator, metric.denominator, metric.unit) == (
            numerator, denominator, unit
        )
        assert metric.value == (
            numerator / denominator if denominator else None
        )
    return actual


def _select(observed, formed, window):
    return tuple(
        IntervalSelection(obs.observation_id, candidates, pair_candidates(
            candidates, window_us=window
        ))
        for obs, candidates in zip(observed.observations, formed, strict=True)
    )


@pytest.mark.parametrize("experiment", [2, 3, 4])
def test_generated_evaluation_matches_exhaustive_reference(experiment):
    if experiment == 3:
        observed, truth = generate_independent(
            GenerationConfig(), signal_count=64, duration_us=8,
            seed=SEED, experiment_id=3,
        )
    else:
        observed, truth = generate_continuous(
            GenerationConfig(
                signal_rate_hz=5_000 if experiment == 4 else 0,
                prompt_rate_hz=20_000, delayed_rate_hz=20_000,
            ),
            duration_s=0.005, seed=SEED, experiment_id=experiment, triad_id="A",
        )
    formed = tuple(
        build_candidates(obs.hits, duration_us=obs.duration_us,
                         triad_ids=observed.triad_ids)
        for obs in observed.observations
    )
    original_observable = None
    previous_accepted = 0
    for window in WINDOWS:
        selections = _select(observed, formed, window)
        result = _check_against_reference(observed, selections, truth, window)
        assert result.truth_evaluation_status == "complete"
        assert not result.has_unused_eligible_pair
        counts = result.counts
        assert max(0, counts.eligible_pairs - counts.conflicts) <= counts.accepted_pairs
        assert counts.accepted_pairs <= counts.eligible_pairs
        if experiment == 3:
            assert counts.false_pairs == 0
            assert counts.accepted_pairs >= previous_accepted
            previous_accepted = counts.accepted_pairs
        if experiment == 2:
            assert counts.true_pairs == counts.generated_signal_events == 0
        if original_observable is None:
            original_observable = result.histograms.observable_true_delay
        assert result.histograms.observable_true_delay == original_observable
        # Changing input order does not change results.
        assert evaluate_selection(
            observed, tuple(reversed(selections)), window_us=window, tau_us=4,
            truth=truth,
        ) == result
    generated = generated_delay_histogram(observed, truth, tau_us=4)
    assert generated.counts == _histogram_counts(
        [event.generated_delay_us for event in truth.events if event.origin == "signal"]
    )
    assert result.counts.accepted_pairs > 0
    if experiment == 3:
        assert result.counts.missed_signal_events > 0
    if experiment == 4:
        assert result.counts.true_pairs > 0 and result.counts.false_pairs > 0


def test_generated_truth_only_histogram_matches_direct_bins():
    observed, truth = generate_truth_only(
        GenerationConfig(), signal_count=256, seed=SEED, experiment_id=1,
    )
    result = generated_delay_histogram(observed, truth, tau_us=4)
    assert result.total_count == 256
    assert result.counts == _histogram_counts(
        [event.generated_delay_us for event in truth.events]
    )


def test_multi_pulse_truth_counts_against_randomized_exhaustive_graphs():
    # Multiple pure candidates per signal exercise the range-bin path.
    rng = random.Random(SEED)
    for run in range(20):
        observations, formed, events, rows = [], [], [], []
        next_hit = 0
        for observation_id in (7, 3):
            hits, candidates = [], []
            parents = (observation_id * 10, observation_id * 10 + 1)
            events.extend(
                EventTruth(event, observation_id, "signal", 0)
                for event in parents
            )
            for index in range(24):
                stage = rng.choice(("prompt", "delayed", "rejected"))
                triad = rng.choice(("T0", "T1"))
                time = rng.choice((0, 0.1, 0.3, 0.30000000000000004,
                                   1, 2, 3, 4, 8, 16, 32, 64))
                parent = rng.choice(parents)
                energy = {"prompt": 0.3, "delayed": 2.5, "rejected": 0.05}[stage]
                ids = (next_hit, next_hit + 1)
                next_hit += 2
                for hit_id, side in zip(ids, ("L", "R"), strict=True):
                    hits.append(Hit(hit_id, time, f"{triad}:{side}", energy))
                    rows.append(HitTruth(
                        hit_id, parent, stage if stage != "rejected" else "other"
                    ))
                candidates.append(Candidate(ids, triad, time, energy, energy, stage))
            rng.shuffle(candidates)
            observations.append(Observation(observation_id, 80, tuple(hits)))
            formed.append(tuple(candidates))
        observed = ObservationDataset(
            tuple(observations), triad_ids=("T0", "T1"),
            observation_mode="independent",
        )
        truth = TruthDataset(tuple(events), tuple(rows))
        for window in (0, 0.2, 1, 4, 32):
            selections = _select(observed, formed, window)
            _check_against_reference(observed, selections, truth, window)
            # No accepted pairs: the truth opportunities remain applicable.
            _check_against_reference(
                observed, tuple(replace(s, pairs=()) for s in selections),
                truth, window,
            )


def test_dense_graph_counts_without_storing_all_edges():
    count = 2_000
    hits, candidates = [], []
    for stage, time, energy, offset in (
        ("prompt", 1, 0.3, 0), ("delayed", 2, 2.5, 2 * count),
    ):
        for i in range(count):
            ids = (offset + 2 * i, offset + 2 * i + 1)
            hits.extend(Hit(hit_id, time, f"T0:{side}", energy)
                        for hit_id, side in zip(ids, ("L", "R"), strict=True))
            candidates.append(Candidate(ids, "T0", time, energy, energy, stage))
    observed = ObservationDataset((Observation(1, 3, tuple(hits)),))
    result = evaluate_selection(
        observed, (IntervalSelection(1, tuple(candidates), ()),),
        window_us=1, tau_us=4,
    )
    assert result.counts.eligible_pairs == count**2
    assert result.counts.conflicts == 2 * count * math.comb(count, 2)
    assert result.has_unused_eligible_pair
