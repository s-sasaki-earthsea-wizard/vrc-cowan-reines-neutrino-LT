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


def _require(condition: bool, message: str) -> None:
    """Fail a smoke check even when Python assertions are disabled."""
    if not condition:
        raise RuntimeError(message)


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
    _require(result.truth_evaluation_status == "complete", "Incomplete truth")
    _require(not result.has_unused_eligible_pair, "Non-maximal selection")
    # Accepted counts were recorded by the earlier M1 selection smoke.
    _require(
        c.accepted_pairs == EXPECTED_ACCEPTED[experiment],
        "Accepted count differs from the M1 smoke",
    )
    _require(
        max(0, c.eligible_pairs - c.conflicts) <= c.accepted_pairs
        <= c.eligible_pairs,
        "Accepted count outside eligibility bounds",
    )
    _require(
        c.eligible_pairs == c.eligible_true_pairs + c.eligible_false_pairs,
        "Eligible-pair counts do not balance",
    )
    _require(
        c.accepted_pairs == c.true_pairs + c.false_pairs,
        "Accepted-pair counts do not balance",
    )
    _require(
        c.generated_signal_events == c.true_pairs + c.missed_signal_events,
        "Signal counts do not balance",
    )
    _require(
        c.true_pairs <= c.eligible_true_pairs
        and c.false_pairs <= c.eligible_false_pairs,
        "Truth-dependent accepted counts exceed eligible counts",
    )
    _require(
        generated is not None
        and generated.total_count == c.generated_signal_events,
        "Generated delay histogram count mismatch",
    )
    _require(
        result.histograms.accepted_all.total_count == c.accepted_pairs,
        "Accepted histogram count mismatch",
    )
    _require(
        result.histograms.accepted_true is not None
        and result.histograms.accepted_true.total_count == c.true_pairs,
        "True accepted histogram count mismatch",
    )
    _require(
        result.histograms.accepted_false is not None
        and result.histograms.accepted_false.total_count == c.false_pairs,
        "False accepted histogram count mismatch",
    )
    if experiment == 2:
        _require(c.true_pairs == 0, "E02 must have no true accepted pairs")
    if experiment == 3:
        _require(c.false_pairs == 0, "E03 must have no false accepted pairs")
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
