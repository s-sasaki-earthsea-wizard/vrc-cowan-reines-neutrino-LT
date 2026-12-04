"""Check planned-size evaluation at one seed and window, not formal trials."""

from time import perf_counter

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import generate_continuous, generate_independent
from cowan_reines.evaluation import (
    IntervalSelection, evaluate_selection, generated_delay_histogram,
)

SEED = 42
WINDOW_US = 4
EXPECTED_ACCEPTED = {2: 163, 3: 63_048, 4: 8_072}


def _smoke(experiment: int) -> None:
    """Check count conservation and scalable aggregation without saving data."""
    start = perf_counter()
    if experiment == 3:
        observed, truth = generate_independent(
            GenerationConfig(), signal_count=100_000, duration_us=64,
            seed=SEED, experiment_id=3,
        )
    else:
        config = (
            GenerationConfig(prompt_rate_hz=200, delayed_rate_hz=200)
            if experiment == 2 else GenerationConfig(
                signal_rate_hz=100, prompt_rate_hz=2_000,
                delayed_rate_hz=2_000,
            )
        )
        observed, truth = generate_continuous(
            config, duration_s=1_000 if experiment == 2 else 100,
            seed=SEED, experiment_id=experiment,
        )
    selections = []
    for interval in observed.observations:
        candidates = build_candidates(
            interval.hits, duration_us=interval.duration_us,
            triad_ids=observed.triad_ids,
        )
        pairs = pair_candidates(candidates, window_us=WINDOW_US)
        selections.append(
            IntervalSelection(interval.observation_id, candidates, pairs)
        )
    selection_s = perf_counter() - start
    start = perf_counter()
    result = evaluate_selection(
        observed, selections, window_us=WINDOW_US, tau_us=4, truth=truth,
    )
    evaluation_s = perf_counter() - start
    generated = generated_delay_histogram(observed, truth, tau_us=4)
    c = result.counts
    assert result.truth_evaluation_status == "complete"
    assert not result.has_unused_eligible_pair
    # Accepted counts were recorded by the earlier M1 selection smoke.
    assert c.accepted_pairs == EXPECTED_ACCEPTED[experiment]
    assert max(0, c.eligible_pairs - c.conflicts) <= c.accepted_pairs
    assert c.accepted_pairs <= c.eligible_pairs
    assert c.eligible_pairs == c.eligible_true_pairs + c.eligible_false_pairs
    assert c.accepted_pairs == c.true_pairs + c.false_pairs
    assert c.generated_signal_events == c.true_pairs + c.missed_signal_events
    assert c.true_pairs <= c.eligible_true_pairs
    assert c.false_pairs <= c.eligible_false_pairs
    assert generated.total_count == c.generated_signal_events
    assert result.histograms.accepted_all.total_count == c.accepted_pairs
    assert result.histograms.accepted_true.total_count == c.true_pairs
    assert result.histograms.accepted_false.total_count == c.false_pairs
    if experiment == 2:
        assert c.true_pairs == 0
    if experiment == 3:
        assert c.false_pairs == 0
    print(
        f"E{experiment:02d} smoke: intervals={len(selections):,} "
        f"candidates={sum(len(s.candidates) for s in selections):,} "
        f"X={c.eligible_pairs:,} C={c.conflicts:,} K={c.accepted_pairs:,} "
        f"generation+selection={selection_s:.3f}s "
        f"evaluation={evaluation_s:.3f}s"
    )


if __name__ == "__main__":
    print(f"Scale smoke only: seed={SEED}, window_us={WINDOW_US}")
    for experiment in (2, 3, 4):
        _smoke(experiment)
