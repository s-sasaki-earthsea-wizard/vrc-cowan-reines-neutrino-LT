"""Truth-based classification and on/off subtraction for correlated backgrounds (E09).

Selection never sees anything defined here. The functions run after the common
observation-only selector, on its accepted pairs and on observed candidate counts.
"""

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .decay_model import CorrelatedTruth
from .models import CandidateId, Pair, TruthDataset

SIGNAL = "signal"
ACCIDENTAL = "accidental"
CORRELATED_PREFIX = "correlated:"


def pair_classes(
    truth: TruthDataset,
    ledger: Iterable[CorrelatedTruth],
    pairs: Iterable[Pair],
) -> list[tuple[str, float]]:
    """Classify each accepted pair by the generated events behind its candidates.

    A pair is ``signal`` when both candidates are pure and come from the prompt and
    delayed stages of one signal event, and ``correlated:<source>`` when they come
    from the prompt and delayed events of one correlated parent. Every other pair,
    including one with a mixed candidate, is ``accidental``.

    Args:
        truth: Complete generation truth of the run.
        ledger: Correlated-parent links returned by the generator.
        pairs: Accepted pairs from the observation-only selector.

    Returns:
        The class and recorded time difference of every pair, in input order.
    """
    if truth.truth_status != "complete":
        raise ValueError("Pair classes need complete truth")
    contributions: dict[int, set[tuple[int, str]]] = defaultdict(set)
    for row in truth.hit_truth:
        contributions[row.hit_id].add((row.event_id, row.stage))
    origins = {event.event_id: event.origin for event in truth.events}
    parents: dict[int, tuple[int, str, str]] = {}
    for link in ledger:
        parents[link.prompt_event_id] = (link.parent_id, link.source, "prompt")
        if link.delayed_event_id is not None:
            parents[link.delayed_event_id] = (link.parent_id, link.source, "delayed")

    def pure(candidate: CandidateId, stage: str) -> int | None:
        sources = set().union(*(contributions[hit_id] for hit_id in candidate))
        if len(sources) != 1:
            return None
        event_id, recorded = next(iter(sources))
        return event_id if recorded == stage else None

    result = []
    for pair in pairs:
        prompt = pure(pair.prompt_candidate_id, "prompt")
        delayed = pure(pair.delayed_candidate_id, "delayed")
        label = ACCIDENTAL
        if prompt is not None and delayed is not None:
            if prompt == delayed and origins[prompt] == "signal":
                label = SIGNAL
            else:
                first, second = parents.get(prompt), parents.get(delayed)
                if (first and second and first[0] == second[0]
                        and (first[2], second[2]) == ("prompt", "delayed")):
                    label = CORRELATED_PREFIX + first[1]
        result.append((label, pair.delta_t_us))
    return result


def count_classes(classes: Iterable[tuple[str, float]]) -> Counter:
    """Count pairs per class."""
    return Counter(label for label, _ in classes)


def accidental_estimate(
    prompt_candidates: int, delayed_candidates: int, window_us: float, duration_us: float
) -> tuple[float, float]:
    """Estimate accidental pairs from observed candidate counts alone.

    The finite-interval expectation of M0-02 section 6.2,
    ``r_p r_d (w T - w^2 / 2)``, with each rate replaced by its observed count over
    the interval. The variance treats both counts as Poisson.

    Returns:
        The expected number of accidental pairs and its variance.
    """
    if duration_us <= 0 or not 0 <= window_us <= duration_us:
        raise ValueError("Expected 0 <= window <= positive duration")
    exposure = (window_us * duration_us - window_us**2 / 2) / duration_us**2
    mean = prompt_candidates * delayed_candidates * exposure
    variance = 0.0
    if prompt_candidates and delayed_candidates:
        variance = mean**2 * (1 / prompt_candidates + 1 / delayed_candidates)
    return mean, variance


@dataclass(frozen=True, slots=True)
class PeriodCounts:
    """Observed counts of one reactor period, pooled over its runs."""

    duration_s: float
    accepted_pairs: int
    accidental_mean: float
    accidental_variance: float


def pool_period(
    durations_s: Sequence[float],
    accepted: Sequence[int],
    estimates: Sequence[tuple[float, float]],
) -> PeriodCounts:
    """Pool the runs of one period; estimates are (mean, variance) per run."""
    if not (len(durations_s) == len(accepted) == len(estimates)) or not durations_s:
        raise ValueError("Expected matching, non-empty per-run sequences")
    return PeriodCounts(
        math.fsum(durations_s), sum(accepted),
        math.fsum(mean for mean, _ in estimates),
        math.fsum(variance for _, variance in estimates),
    )


def on_off_difference(on: PeriodCounts, off: PeriodCounts) -> dict:
    """Return the raw and accidental-subtracted on-minus-off rates in Hz.

    Uncertainties treat the accepted counts as Poisson and add the variance of the
    accidental estimate for the subtracted difference.
    """
    raw = on.accepted_pairs / on.duration_s - off.accepted_pairs / off.duration_s
    raw_variance = on.accepted_pairs / on.duration_s**2 + off.accepted_pairs / off.duration_s**2
    corrected = (
        (on.accepted_pairs - on.accidental_mean) / on.duration_s
        - (off.accepted_pairs - off.accidental_mean) / off.duration_s
    )
    corrected_variance = raw_variance + (
        on.accidental_variance / on.duration_s**2 + off.accidental_variance / off.duration_s**2
    )
    return {
        "raw_hz": raw, "raw_sigma_hz": math.sqrt(raw_variance),
        "accidental_subtracted_hz": corrected,
        "accidental_subtracted_sigma_hz": math.sqrt(corrected_variance),
        "on_accidental_estimate_hz": on.accidental_mean / on.duration_s,
        "off_accidental_estimate_hz": off.accidental_mean / off.duration_s,
    }
