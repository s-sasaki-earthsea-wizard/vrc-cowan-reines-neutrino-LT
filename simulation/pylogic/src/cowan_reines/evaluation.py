"""Evaluate completed observation-only selections against independent truth."""

import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, fields
from typing import Literal

from .config import validate_window
from .models import (
    Candidate,
    CandidateId,
    EventTruth,
    Observation,
    ObservationDataset,
    Pair,
    TruthDataset,
    validate_id,
    validate_quantity,
    validate_truth,
)

TruthEvaluationStatus = Literal[
    "complete", "unavailable", "incomplete", "not_applicable"
]
TruthUnavailableReason = Literal[
    "truth_not_provided", "incomplete_truth", "calibration_run",
    "duplicate_true_acceptance",
]
FalseCategory = Literal[
    "mixed_or_stage_mismatch", "background_background",
    "signal_background", "different_signal_events",
]
BinEdges = tuple[float, ...]
_BIN_SCALES = (0, 0.25, 0.5, 1, 2, 4, 8)
_MICROSECONDS_PER_SECOND = 1_000_000


@dataclass(frozen=True, slots=True)
class IntervalSelection:
    """Candidates and accepted pairs from one observation and one window."""

    observation_id: int
    candidates: tuple[Candidate, ...]
    pairs: tuple[Pair, ...]

    def __post_init__(self) -> None:
        validate_id(self.observation_id, "observation_id")
        object.__setattr__(self, "candidates", tuple(self.candidates))
        object.__setattr__(self, "pairs", tuple(self.pairs))
        if not all(isinstance(c, Candidate) for c in self.candidates):
            raise TypeError("Expected Candidate records")
        if not all(isinstance(p, Pair) for p in self.pairs):
            raise TypeError("Expected Pair records")


@dataclass(frozen=True, slots=True)
class FalsePairCounts:
    """Mutually exclusive false-pair categories, or unknown counts."""

    mixed_or_stage_mismatch: int | None = None
    background_background: int | None = None
    signal_background: int | None = None
    different_signal_events: int | None = None


@dataclass(frozen=True, slots=True)
class EvaluationCounts:
    """Observed counts and optional truth-dependent counts for a run."""

    prompt_candidates: int
    delayed_candidates: int
    rejected_candidates: int
    eligible_pairs: int
    conflicts: int
    accepted_pairs: int
    generated_signal_events: int | None
    eligible_true_pairs: int | None
    eligible_false_pairs: int | None
    true_pairs: int | None
    false_pairs: int | None
    missed_signal_events: int | None
    false_by_category: FalsePairCounts


@dataclass(frozen=True, slots=True)
class Metric:
    """A ratio retaining its actual numerator, denominator and unit."""

    numerator: int | None
    denominator: int | float | None
    value: float | None
    unit: Literal["1", "Hz"]


@dataclass(frozen=True, slots=True)
class EvaluationMetrics:
    """Three ratios with independent denominators."""

    true_acceptance: Metric
    purity: Metric
    false_pair_rate_hz: Metric


@dataclass(frozen=True, slots=True)
class DelayHistogram:
    """Left-closed bins, with None marking the overflow upper edge."""

    bin_edges_us: tuple[float | None, ...]
    counts: tuple[int, ...]
    total_count: int


@dataclass(frozen=True, slots=True)
class EvaluationHistograms:
    """Observed and optionally truth-resolved delay distributions."""

    observable_true_delay: DelayHistogram | None
    accepted_all: DelayHistogram
    accepted_true: DelayHistogram | None
    accepted_false: DelayHistogram | None


@dataclass(frozen=True, slots=True)
class SelectionEvaluation:
    """Run-wide evaluation of one completed selection."""

    counts: EvaluationCounts
    metrics: EvaluationMetrics
    histograms: EvaluationHistograms
    truth_evaluation_status: TruthEvaluationStatus
    truth_unavailable_reason: TruthUnavailableReason | None
    has_unused_eligible_pair: bool


def _bin_edges(tau_us: float) -> BinEdges:
    tau_us = validate_quantity(tau_us, "tau_us", positive=True)
    edges = tuple(tau_us * scale for scale in _BIN_SCALES)
    if (
        not all(math.isfinite(edge) for edge in edges)
        or any(a >= b for a, b in zip(edges, edges[1:]))
    ):
        raise ValueError("Histogram edges must be finite and increasing")
    return edges


def _add_delay(counts: list[int], edges: BinEdges, delay: float) -> None:
    counts[bisect_right(edges, delay) - 1] += 1


def _histogram(edges: BinEdges, counts: list[int]) -> DelayHistogram:
    total = validate_id(sum(counts), "histogram total_count")
    return DelayHistogram((*edges, None), tuple(counts), total)


def _metric(
    numerator: int | None,
    denominator: int | float | None,
    unit: Literal["1", "Hz"],
) -> Metric:
    value = None
    if numerator is not None and denominator is not None and denominator > 0:
        value = validate_quantity(numerator / denominator, "metric value")
    return Metric(numerator, denominator, value, unit)


def _truth_reason(
    observed: ObservationDataset, truth: TruthDataset | None
) -> TruthUnavailableReason | None:
    if truth is None:
        return "truth_not_provided"
    if not isinstance(truth, TruthDataset):
        raise TypeError("Expected a TruthDataset or None")
    # Known references must be sound even if truth is incomplete.
    validate_truth(observed, truth)
    if truth.truth_status == "incomplete":
        return "incomplete_truth"
    if any(event.origin == "calibration" for event in truth.events):
        return "calibration_run"
    return None


def _truth_status(
    reason: TruthUnavailableReason | None,
) -> TruthEvaluationStatus:
    if reason is None:
        return "complete"
    if reason == "truth_not_provided":
        return "unavailable"
    if reason == "incomplete_truth":
        return "incomplete"
    return "not_applicable"


def generated_delay_histogram(
    observed: ObservationDataset,
    truth: TruthDataset | None,
    *,
    tau_us: float,
) -> DelayHistogram | None:
    """Bin all generated signal delays, including unobserved events.

    Args:
        observed: The observation dataset, including truth-only runs.
        truth: The associated truth ledger, or None if unavailable.
        tau_us: Positive histogram scale in microseconds.

    Returns:
        A histogram for complete, applicable truth with all signal delays,
        including a valid zero-count histogram for an empty signal population.
        Otherwise None.

    Raises:
        TypeError: The input types are invalid.
        ValueError: Known truth references or histogram settings are invalid.
    """
    if not isinstance(observed, ObservationDataset):
        raise TypeError("Expected an ObservationDataset")
    edges = _bin_edges(tau_us)
    if truth is None or _truth_reason(observed, truth) is not None:
        return None
    counts = [0] * len(edges)
    for event in truth.events:
        if event.origin == "signal":
            if event.generated_delay_us is None:
                return None
            _add_delay(counts, edges, event.generated_delay_us)
    return _histogram(edges, counts)


def _selection_map(
    observed: ObservationDataset, selections: Iterable[IntervalSelection]
) -> dict[int, IntervalSelection]:
    if observed.observation_mode == "truth_only":
        raise ValueError("Selection is not applicable to truth-only runs")
    by_interval = {}
    for selection in selections:
        if not isinstance(selection, IntervalSelection):
            raise TypeError("Expected IntervalSelection records")
        if selection.observation_id in by_interval:
            raise ValueError("Duplicate selection interval")
        by_interval[selection.observation_id] = selection
    expected_ids = {obs.observation_id for obs in observed.observations}
    if by_interval.keys() != expected_ids:
        raise ValueError("Selections must cover every observation interval")
    return by_interval


def _validate_selection(
    observation: Observation,
    selection: IntervalSelection,
    window_us: float,
) -> None:
    """Check references and recorded quantities without reselecting."""
    hits = {hit.hit_id: hit for hit in observation.hits}
    candidates = {}
    used_hits = set()
    for candidate in selection.candidates:
        left_id, right_id = candidate.candidate_id
        if left_id in used_hits or right_id in used_hits:
            raise ValueError("Candidate reuses an observed hit")
        left, right = hits.get(left_id), hits.get(right_id)
        if left is None or right is None:
            raise ValueError("Candidate references a hit outside its interval")
        if (
            not left.detector_id.endswith(":L")
            or not right.detector_id.endswith(":R")
        ):
            raise ValueError("Candidate hit sides do not match")
        if (
            left.detector_id[:-2] != candidate.triad_id
            or right.detector_id[:-2] != candidate.triad_id
        ):
            raise ValueError("Candidate triad does not match observed hits")
        if (
            left.time_us != candidate.time_us
            or right.time_us != candidate.time_us
        ):
            raise ValueError("Candidate time does not match observed hits")
        if (
            left.energy_mev != candidate.energy_left_mev
            or right.energy_mev != candidate.energy_right_mev
        ):
            raise ValueError("Candidate energies do not match observed hits")
        used_hits.update(candidate.candidate_id)
        candidates[candidate.candidate_id] = candidate

    used = set()
    for pair in selection.pairs:
        p = candidates.get(pair.prompt_candidate_id)
        d = candidates.get(pair.delayed_candidate_id)
        if p is None or d is None:
            raise ValueError("Pair references an unknown candidate")
        if p.classification != "prompt" or d.classification != "delayed":
            raise ValueError("Pair classifications do not match")
        if p.triad_id != d.triad_id:
            raise ValueError("Pair crosses detector triads")
        delta = d.time_us - p.time_us
        if delta != pair.delta_t_us or not 0 < delta <= window_us:
            raise ValueError("Pair time difference or window is invalid")
        if p.candidate_id in used or d.candidate_id in used:
            raise ValueError("Pair reuses a candidate")
        used.update((p.candidate_id, d.candidate_id))


def _choose_two(degree: int) -> int:
    return degree * (degree - 1) // 2


def _eligible_counts(
    candidates: tuple[Candidate, ...],
    used: set[CandidateId],
    window_us: float,
) -> tuple[int, int, bool]:
    """Count eligible edges and conflicts without materializing edges."""
    if window_us == 0:
        return 0, 0, False
    groups = defaultdict(lambda: ([], []))
    for candidate in candidates:
        if candidate.classification == "prompt":
            groups[candidate.triad_id][0].append(candidate)
        elif candidate.classification == "delayed":
            groups[candidate.triad_id][1].append(candidate)

    edges = conflicts = 0
    has_unused = False
    for prompts, delays in groups.values():
        prompts.sort(key=lambda c: c.time_us)
        delays.sort(key=lambda c: c.time_us)
        if not prompts or not delays:
            continue
        # Prefix sums count unmatched delayed endpoints in a prompt's range.
        unused_prefix = [0]
        for delayed in delays:
            unused_prefix.append(
                unused_prefix[-1] + (delayed.candidate_id not in used)
            )
        # Range increments accumulate each delayed endpoint's degree.
        degree_changes = [0] * (len(delays) + 1)
        lo = hi = 0
        for prompt in prompts:
            while lo < len(delays) and delays[lo].time_us <= prompt.time_us:
                lo += 1
            hi = max(hi, lo)
            while (
                hi < len(delays)
                and delays[hi].time_us - prompt.time_us <= window_us
            ):
                hi += 1
            degree = hi - lo
            edges += degree
            conflicts += _choose_two(degree)
            degree_changes[lo] += 1
            degree_changes[hi] -= 1
            if (
                prompt.candidate_id not in used
                and unused_prefix[hi] > unused_prefix[lo]
            ):
                has_unused = True

        degree = 0
        for change in degree_changes[:-1]:
            degree += change
            conflicts += _choose_two(degree)
    return edges, conflicts, has_unused


def _truth_sources(
    truth: TruthDataset,
) -> tuple[dict[int, EventTruth], dict[int, tuple[int, str] | None]]:
    events = {event.event_id: event for event in truth.events}
    sources: dict[int, tuple[int, str] | None] = {}
    for row in truth.hit_truth:
        # validate_truth has already excluded duplicate contribution rows.
        # More than one known contribution makes this hit impure.
        if row.hit_id in sources:
            sources[row.hit_id] = None
        else:
            sources[row.hit_id] = (row.event_id, row.stage)
    return events, sources


def _pure_events(
    candidates: tuple[Candidate, ...],
    events: dict[int, EventTruth],
    sources: dict[int, tuple[int, str] | None],
) -> dict[CandidateId, EventTruth]:
    result = {}
    for candidate in candidates:
        if candidate.classification == "rejected":
            continue
        left_id, right_id = candidate.candidate_id
        left, right = sources[left_id], sources[right_id]
        if (
            left is not None and left == right
            and left[1] == candidate.classification
        ):
            result[candidate.candidate_id] = events[left[0]]
    return result


def _false_category(
    prompt: EventTruth | None, delayed: EventTruth | None
) -> FalseCategory | None:
    if prompt is None or delayed is None:
        return "mixed_or_stage_mismatch"
    if prompt.origin == delayed.origin == "background":
        return "background_background"
    if prompt.origin != delayed.origin:
        return "signal_background"
    if prompt.event_id != delayed.event_id:
        return "different_signal_events"
    return None


def _true_opportunities(
    candidates: tuple[Candidate, ...],
    pure: dict[CandidateId, EventTruth],
    window_us: float,
    edges: BinEdges,
    histogram: list[int],
) -> int:
    """Count true eligible edges and all positive observable true delays."""
    groups = defaultdict(lambda: ([], []))
    for candidate in candidates:
        event = pure.get(candidate.candidate_id)
        if event is not None and event.origin == "signal":
            side = 0 if candidate.classification == "prompt" else 1
            groups[event.event_id, candidate.triad_id][side].append(
                candidate.time_us
            )

    eligible = 0
    for prompts, delays in groups.values():
        if not prompts or not delays:
            continue
        if len(delays) == 1:
            for prompt in prompts:
                delta = delays[0] - prompt
                if delta > 0:
                    _add_delay(histogram, edges, delta)
                    eligible += delta <= window_us
            continue
        delays.sort()
        for prompt in prompts:
            # Search in recorded-difference space, not rounded time sums.
            def delta(delayed: float) -> float:
                return delayed - prompt

            start = bisect_right(delays, 0.0, key=delta)
            eligible += (
                bisect_right(delays, window_us, lo=start, key=delta) - start
            )
            for index, upper in enumerate(edges[1:]):
                end = bisect_left(delays, upper, lo=start, key=delta)
                histogram[index] += end - start
                start = end
            histogram[-1] += len(delays) - start
    return eligible


def _validate_output_counts(counts: EvaluationCounts) -> None:
    for field in fields(counts):
        value = getattr(counts, field.name)
        if field.name != "false_by_category" and value is not None:
            validate_id(value, field.name)
    for field in fields(counts.false_by_category):
        value = getattr(counts.false_by_category, field.name)
        if value is not None:
            validate_id(value, field.name)


def evaluate_selection(
    observed: ObservationDataset,
    selections: Iterable[IntervalSelection],
    *,
    window_us: float,
    tau_us: float,
    truth: TruthDataset | None = None,
) -> SelectionEvaluation:
    """Evaluate an existing selection without changing candidates or pairs.

    Args:
        observed: A continuous or independent observation dataset.
        selections: One record per observation, including empty intervals.
        window_us: Inclusive upper bound on positive recorded time differences.
        tau_us: Positive scale of the delay histogram bins.
        truth: Optional associated truth ledger and hit contributions.

    Returns:
        Counts, metrics, histograms and truth applicability for this window.

    Raises:
        TypeError: Input records or settings have unexpected types.
        ValueError: Invalid references, quantities, counts, or selection scope.
    """
    if not isinstance(observed, ObservationDataset):
        raise TypeError("Expected an ObservationDataset")
    window_us = validate_window(window_us)
    edges = _bin_edges(tau_us)
    by_interval = _selection_map(observed, selections)

    # Validate all scopes before evaluating truth or computing metrics.
    for observation in observed.observations:
        _validate_selection(
            observation, by_interval[observation.observation_id], window_us
        )
    reason = _truth_reason(observed, truth)
    events, sources = {}, {}
    if truth is not None and reason is None:
        events, sources = _truth_sources(truth)

    count_classes = Counter()
    false_classes = Counter()
    eligible = conflicts = accepted = eligible_true = 0
    accepted_signals = set()
    has_unused = duplicate = False
    observed_delays = [0] * len(edges)
    accepted_delays = [0] * len(edges)
    true_delays = [0] * len(edges)
    false_delays = [0] * len(edges)

    for observation in observed.observations:
        selection = by_interval[observation.observation_id]
        candidates = selection.candidates
        used = {
            candidate_id for pair in selection.pairs
            for candidate_id in (
                pair.prompt_candidate_id, pair.delayed_candidate_id
            )
        }
        count_classes.update(c.classification for c in candidates)
        x, c, unused = _eligible_counts(candidates, used, window_us)
        eligible += x
        conflicts += c
        has_unused |= unused
        accepted += len(selection.pairs)
        for pair in selection.pairs:
            _add_delay(accepted_delays, edges, pair.delta_t_us)

        if reason is not None:
            continue
        pure = _pure_events(candidates, events, sources)
        eligible_true += _true_opportunities(
            candidates, pure, window_us, edges, observed_delays
        )
        for pair in selection.pairs:
            prompt = pure.get(pair.prompt_candidate_id)
            delayed = pure.get(pair.delayed_candidate_id)
            category = _false_category(prompt, delayed)
            if category is None:
                # A true classification implies two pure signal parents.
                event_id = prompt.event_id
                duplicate |= event_id in accepted_signals
                accepted_signals.add(event_id)
                _add_delay(true_delays, edges, pair.delta_t_us)
            else:
                false_classes[category] += 1
                _add_delay(false_delays, edges, pair.delta_t_us)

    if duplicate:
        reason = "duplicate_true_acceptance"

    if reason is None:
        ns = sum(event.origin == "signal" for event in events.values())
        nok = len(accepted_signals)
        nerr = accepted - nok
        nmiss = ns - nok
        eligible_false = eligible - eligible_true
        categories = FalsePairCounts(
            false_classes["mixed_or_stage_mismatch"],
            false_classes["background_background"],
            false_classes["signal_background"],
            false_classes["different_signal_events"],
        )
        if (
            not 0 <= nok <= ns or not 0 <= nok <= eligible_true
            or not 0 <= nerr <= eligible_false
            or sum(false_classes.values()) != nerr
        ):
            raise ValueError("Inconsistent truth-dependent counts")
        truth_histograms = (
            _histogram(edges, observed_delays),
            _histogram(edges, true_delays),
            _histogram(edges, false_delays),
        )
    else:
        ns = nok = nerr = nmiss = eligible_true = eligible_false = None
        categories = FalsePairCounts()
        truth_histograms = (None, None, None)

    counts = EvaluationCounts(
        count_classes["prompt"], count_classes["delayed"],
        count_classes["rejected"], eligible, conflicts, accepted,
        ns, eligible_true, eligible_false, nok, nerr, nmiss, categories,
    )
    _validate_output_counts(counts)
    duration_s = (
        observed.observations[0].duration_us / _MICROSECONDS_PER_SECOND
        if observed.observation_mode == "continuous" else None
    )
    metrics = EvaluationMetrics(
        _metric(nok, ns, "1"),
        _metric(nok, accepted, "1"),
        _metric(nerr, duration_s, "Hz"),
    )
    histograms = EvaluationHistograms(
        truth_histograms[0], _histogram(edges, accepted_delays),
        truth_histograms[1], truth_histograms[2],
    )
    return SelectionEvaluation(
        counts, metrics, histograms, _truth_status(reason), reason, has_unused
    )
