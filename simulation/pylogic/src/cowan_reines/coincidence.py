"""Observation-only candidate formation and delayed coincidence selection."""

from collections import defaultdict, deque
from collections.abc import Iterable
from itertools import groupby
from operator import attrgetter

from .config import EnergyCuts, validate_window
from .models import (
    Candidate,
    Classification,
    Hit,
    Observation,
    Pair,
    split_detector_id,
    validate_triad_ids,
)


def _classify(left: float, right: float, cuts: EnergyCuts) -> Classification:
    """Classify a two-sided energy deposit using disjoint energy cuts."""
    if (
        cuts.prompt_min_mev <= left <= cuts.prompt_max_mev
        and cuts.prompt_min_mev <= right <= cuts.prompt_max_mev
    ):
        return "prompt"
    total = left + right
    if (
        left > 0
        and right > 0
        and cuts.delayed_sum_min_mev <= total <= cuts.delayed_sum_max_mev
    ):
        return "delayed"
    return "rejected"


def build_candidates(
    hits: Iterable[Hit],
    *,
    duration_us: float,
    triad_ids: Iterable[str],
    energy_cuts: EnergyCuts = EnergyCuts(),
) -> tuple[Candidate, ...]:
    """Form and classify two-sided candidates in one observation interval.

    Args:
        hits: Observed hits from a single interval, in any order.
        duration_us: Exclusive upper endpoint of the interval in microseconds.
        triad_ids: Registered detector triads.
        energy_cuts: Immutable energy selection settings.

    Returns:
        Candidates, including rejected ones, sorted by (time_us, candidate_id).

    Raises:
        TypeError: If records or selection settings have unexpected types.
        ValueError: If IDs, detector registration or quantities are invalid.
    """
    if not isinstance(energy_cuts, EnergyCuts):
        raise TypeError("Expected EnergyCuts settings")
    registered = set(validate_triad_ids(triad_ids))
    # Reuse the interval validation without exposing an observation ID to
    # candidate formation. The caller retains the actual interval identity.
    observation = Observation(0, duration_us, tuple(hits))
    ordered = sorted(observation.hits, key=attrgetter("time_us", "hit_id"))
    result = []
    for time_us, simultaneous in groupby(ordered, key=attrgetter("time_us")):
        sides: dict[str, tuple[list[Hit], list[Hit]]] = {}
        for hit in simultaneous:
            triad, side = split_detector_id(hit.detector_id)
            if triad not in registered:
                raise ValueError(f"Unregistered detector: {hit.detector_id}")
            if triad not in sides:
                sides[triad] = ([], [])
            sides[triad][0 if side == "L" else 1].append(hit)

        # Each side is already ordered by numerical hit ID. Pair in that
        # order without looking at energy; unmatched hits form no candidate.
        for triad, (left_hits, right_hits) in sides.items():
            for left, right in zip(left_hits, right_hits):
                result.append(
                    Candidate(
                        candidate_id=(left.hit_id, right.hit_id),
                        triad_id=triad,
                        time_us=time_us,
                        energy_left_mev=left.energy_mev,
                        energy_right_mev=right.energy_mev,
                        classification=_classify(
                            left.energy_mev, right.energy_mev, energy_cuts
                        ),
                    )
                )

    result.sort(key=attrgetter("time_us", "candidate_id"))
    return tuple(result)


def pair_candidates(
    candidates: Iterable[Candidate], *, window_us: float
) -> tuple[Pair, ...]:
    """Greedily pair observed candidates within one observation interval.

    Args:
        candidates: Candidates from one interval, in any order. The caller
            must keep intervals separate.
        window_us: Inclusive upper bound on the positive recorded time
            difference in microseconds.

    Returns:
        Accepted pairs in global prompt (time_us, candidate_id) order.

    Raises:
        TypeError: If records or the window have unexpected types.
        ValueError: If the window is invalid or candidate hit IDs are reused.
    """
    window_us = validate_window(window_us)
    seen_hits: set[int] = set()
    prompts = []
    delayed: dict[str, deque[Candidate]] = defaultdict(deque)
    for candidate in candidates:
        if not isinstance(candidate, Candidate):
            raise TypeError("Expected Candidate records")
        for hit_id in candidate.candidate_id:
            if hit_id in seen_hits:
                raise ValueError(f"Repeated candidate hit_id: {hit_id}")
            seen_hits.add(hit_id)
        if candidate.classification == "prompt":
            prompts.append(candidate)
        elif candidate.classification == "delayed":
            delayed[candidate.triad_id].append(candidate)

    if window_us == 0:
        return ()

    order = attrgetter("time_us", "candidate_id")
    for triad, queue in delayed.items():
        delayed[triad] = deque(sorted(queue, key=order))

    result = []
    for prompt in sorted(prompts, key=order):
        queue = delayed.get(prompt.triad_id)
        if not queue:
            continue

        # Prompts are chronological, so these non-positive differences
        # cannot become positive for any subsequent prompt in this triad.
        while queue and queue[0].time_us <= prompt.time_us:
            queue.popleft()
        if not queue:
            continue

        # Compare the recorded subtraction, not a rounded prompt + window.
        delta = queue[0].time_us - prompt.time_us
        if 0 < delta <= window_us:
            partner = queue.popleft()
            result.append(
                Pair(prompt.candidate_id, partner.candidate_id, delta)
            )
        # If the earliest remaining delayed is too late, all later ones
        # are too late as well. Keep it available for the next prompt.

    return tuple(result)
