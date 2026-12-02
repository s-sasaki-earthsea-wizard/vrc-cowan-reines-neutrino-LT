"""Common observation and truth records, independent of NumPy."""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

MAX_ID = 2**53 - 1
TRIAD_PATTERN = re.compile(r"[A-Za-z0-9_-]+")
CandidateId = tuple[int, int]
Classification = Literal["prompt", "delayed", "rejected"]
ObservationMode = Literal["continuous", "independent", "truth_only"]
Stage = Literal["prompt", "delayed", "other"]
CaptureStatus = Literal["captured", "not_captured", "unknown", "not_applicable"]


def validate_id(value: int, name: str) -> int:
    """Validate a canonical Python integer identifier or count."""
    if type(value) is not int:
        raise TypeError(f"{name} must be a Python int")
    if not 0 <= value <= MAX_ID:
        raise ValueError(f"{name} must be between 0 and {MAX_ID}")
    return value


def validate_quantity(value: float, name: str, *, positive: bool = False) -> float:
    """Normalize a finite, non-negative binary64 quantity."""
    if type(value) not in (int, float):
        raise TypeError(f"{name} must be a Python int or float")
    try:
        value = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be finite") from error
    if not math.isfinite(value) or value < 0 or (positive and value == 0):
        raise ValueError(f"Invalid {name}: {value}")
    return 0.0 if value == 0 else value


def validate_triad_id(triad_id: str) -> str:
    """Validate the common triad naming convention."""
    if not isinstance(triad_id, str) or not TRIAD_PATTERN.fullmatch(triad_id):
        raise ValueError(f"Invalid triad ID: {triad_id!r}")
    return triad_id


def validate_triad_ids(triad_ids: Iterable[str]) -> tuple[str, ...]:
    """Validate the registered detector configuration."""
    if isinstance(triad_ids, str):
        raise TypeError("triad_ids must be a collection of triad IDs")
    result = tuple(validate_triad_id(triad_id) for triad_id in triad_ids)
    if len(result) != len(set(result)):
        raise ValueError("Duplicate triad ID")
    return result


def split_detector_id(detector_id: str) -> tuple[str, str]:
    """Return the triad ID and side of an observation detector."""
    if not isinstance(detector_id, str):
        raise TypeError("detector_id must be a string")
    triad_id, _, side = detector_id.rpartition(":")
    validate_triad_id(triad_id)
    if side not in ("L", "R"):
        raise ValueError(f"Invalid detector ID: {detector_id!r}")
    return triad_id, side


def validate_candidate_id(candidate_id: CandidateId) -> None:
    """Validate an ordered pair of distinct observation hit IDs."""
    if not isinstance(candidate_id, tuple) or len(candidate_id) != 2:
        raise TypeError("candidate_id must be a pair of hit IDs")
    left, right = candidate_id
    validate_id(left, "left_hit_id")
    validate_id(right, "right_hit_id")
    if left == right:
        raise ValueError("Candidate hit IDs must be distinct")


@dataclass(frozen=True, slots=True)
class Hit:
    """A single observed detector hit without simulation truth."""

    hit_id: int
    time_us: float
    detector_id: str
    energy_mev: float

    def __post_init__(self) -> None:
        validate_id(self.hit_id, "hit_id")
        split_detector_id(self.detector_id)
        for name in ("time_us", "energy_mev"):
            object.__setattr__(self, name, validate_quantity(getattr(self, name), name))


@dataclass(frozen=True, slots=True)
class Observation:
    """Hits within one independent, half-open observation interval."""

    observation_id: int
    duration_us: float
    hits: tuple[Hit, ...] = ()

    def __post_init__(self) -> None:
        validate_id(self.observation_id, "observation_id")
        object.__setattr__(
            self, "duration_us", validate_quantity(self.duration_us, "duration_us")
        )
        object.__setattr__(self, "hits", tuple(self.hits))
        seen = set()
        for hit in self.hits:
            if not isinstance(hit, Hit):
                raise TypeError("Observation must contain Hit records")
            if hit.hit_id in seen:
                raise ValueError(f"Duplicate hit_id: {hit.hit_id}")
            seen.add(hit.hit_id)
            if hit.time_us >= self.duration_us:
                raise ValueError(f"Hit outside observation: {hit.hit_id}")


@dataclass(frozen=True, slots=True)
class ObservationDataset:
    """Run-wide observation input with no simulation truth."""

    observations: tuple[Observation, ...]
    triad_ids: tuple[str, ...] = ("T0",)
    observation_mode: ObservationMode = "continuous"

    def __post_init__(self) -> None:
        object.__setattr__(self, "observations", tuple(self.observations))
        object.__setattr__(self, "triad_ids", validate_triad_ids(self.triad_ids))
        count = len(self.observations)
        valid_counts = {
            "continuous": count == 1,
            "independent": count >= 1,
            "truth_only": count == 0,
        }
        if not valid_counts.get(self.observation_mode, False):
            raise ValueError("Invalid observation mode or interval count")
        observation_ids = set()
        hit_ids = set()
        triads = set(self.triad_ids)
        for observation in self.observations:
            if not isinstance(observation, Observation):
                raise TypeError("Expected Observation records")
            if observation.observation_id in observation_ids:
                raise ValueError(
                    f"Duplicate observation_id: {observation.observation_id}"
                )
            observation_ids.add(observation.observation_id)
            for hit in observation.hits:
                if hit.hit_id in hit_ids:
                    raise ValueError(f"Duplicate run-wide hit_id: {hit.hit_id}")
                hit_ids.add(hit.hit_id)
                triad, _ = split_detector_id(hit.detector_id)
                if triad not in triads:
                    raise ValueError(f"Unregistered detector: {hit.detector_id}")


@dataclass(frozen=True, slots=True)
class Candidate:
    """A simultaneous two-sided candidate classified from observations."""

    candidate_id: CandidateId
    triad_id: str
    time_us: float
    energy_left_mev: float
    energy_right_mev: float
    classification: Classification

    def __post_init__(self) -> None:
        validate_candidate_id(self.candidate_id)
        validate_triad_id(self.triad_id)
        for name in ("time_us", "energy_left_mev", "energy_right_mev"):
            object.__setattr__(self, name, validate_quantity(getattr(self, name), name))
        validate_quantity(self.energy_sum_mev, "energy_sum_mev")
        if self.classification not in ("prompt", "delayed", "rejected"):
            raise ValueError("Invalid candidate classification")

    @property
    def energy_sum_mev(self) -> float:
        """Return the sum of the two recorded energies."""
        return self.energy_left_mev + self.energy_right_mev


@dataclass(frozen=True, slots=True)
class Pair:
    """A selected prompt-delayed pair without truth classification."""

    prompt_candidate_id: CandidateId
    delayed_candidate_id: CandidateId
    delta_t_us: float

    def __post_init__(self) -> None:
        validate_candidate_id(self.prompt_candidate_id)
        validate_candidate_id(self.delayed_candidate_id)
        if set(self.prompt_candidate_id) & set(self.delayed_candidate_id):
            raise ValueError("Pair must not reuse hit IDs")
        object.__setattr__(
            self, "delta_t_us",
            validate_quantity(self.delta_t_us, "delta_t_us", positive=True),
        )


@dataclass(frozen=True, slots=True)
class EventTruth:
    """A generated event record, including events without observed hits."""

    event_id: int
    observation_id: int | None
    origin: Literal["signal", "background", "calibration"]
    event_time_us: float | None
    background_stage: Literal["prompt", "delayed"] | None = None
    generated_delay_us: float | None = None
    source_event_id: int | None = None
    capture_status: CaptureStatus = "not_applicable"
    capture_time_rel_us: float | None = None

    def __post_init__(self) -> None:
        validate_id(self.event_id, "event_id")
        for name in ("observation_id", "source_event_id"):
            value = getattr(self, name)
            if value is not None:
                validate_id(value, name)
        for name in ("event_time_us", "generated_delay_us", "capture_time_rel_us"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(
                    self, name,
                    validate_quantity(
                        value, name, positive=name == "generated_delay_us"
                    ),
                )
        if self.origin not in ("signal", "background", "calibration"):
            raise ValueError("Invalid event origin")
        if (self.observation_id is None) != (self.event_time_us is None):
            raise ValueError(
                "Observation ID and event time must both be present or absent"
            )
        if self.origin == "background":
            if self.background_stage not in ("prompt", "delayed"):
                raise ValueError("Background event requires a stage")
        elif self.background_stage is not None:
            raise ValueError("Non-background event cannot have a background stage")
        if self.origin != "signal" and self.generated_delay_us is not None:
            raise ValueError("Generated delay is only applicable to signal events")
        if self.capture_status not in (
            "captured", "not_captured", "unknown", "not_applicable"
        ):
            raise ValueError("Invalid capture status")
        captured = self.capture_status == "captured"
        if captured != (self.capture_time_rel_us is not None):
            raise ValueError("Capture time must be present only for a captured event")


@dataclass(frozen=True, slots=True)
class HitTruth:
    """One known contribution from a generated event to an observed hit."""

    hit_id: int
    event_id: int
    stage: Stage

    def __post_init__(self) -> None:
        validate_id(self.hit_id, "hit_id")
        validate_id(self.event_id, "event_id")
        if self.stage not in ("prompt", "delayed", "other"):
            raise ValueError("Invalid truth stage")


@dataclass(frozen=True, slots=True)
class TruthDataset:
    """Evaluation-only records associated with one observation dataset."""

    events: tuple[EventTruth, ...]
    hit_truth: tuple[HitTruth, ...]
    truth_status: Literal["complete", "incomplete"] = "complete"

    def __post_init__(self) -> None:
        object.__setattr__(self, "events", tuple(self.events))
        object.__setattr__(self, "hit_truth", tuple(self.hit_truth))
        if not all(isinstance(event, EventTruth) for event in self.events):
            raise TypeError("Expected EventTruth records")
        if not all(isinstance(row, HitTruth) for row in self.hit_truth):
            raise TypeError("Expected HitTruth records")
        if self.truth_status not in ("complete", "incomplete"):
            raise ValueError("Invalid truth status")


def validate_truth(observed: ObservationDataset, truth: TruthDataset) -> None:
    """Validate run-wide truth references without exposing truth to selection."""
    observations = {item.observation_id: item for item in observed.observations}
    hit_observations = {
        hit.hit_id: observation.observation_id
        for observation in observed.observations
        for hit in observation.hits
    }
    events = {}
    source_ids = set()
    for event in truth.events:
        if event.event_id in events:
            raise ValueError(f"Duplicate event_id: {event.event_id}")
        events[event.event_id] = event
        if event.source_event_id is not None:
            if event.source_event_id in source_ids:
                raise ValueError(f"Duplicate source_event_id: {event.source_event_id}")
            source_ids.add(event.source_event_id)
        if observed.observation_mode == "truth_only":
            if event.observation_id is not None:
                raise ValueError("Truth-only event cannot reference an observation")
        else:
            observation = observations.get(event.observation_id)
            if observation is None or event.event_time_us is None:
                raise ValueError(f"Unknown event observation: {event.observation_id}")
            if event.event_time_us >= observation.duration_us:
                raise ValueError(f"Event outside observation: {event.event_id}")
    contributions = set()
    attributed_hits = set()
    for row in truth.hit_truth:
        key = (row.hit_id, row.event_id, row.stage)
        if key in contributions:
            raise ValueError(f"Duplicate truth contribution: {key}")
        contributions.add(key)
        event = events.get(row.event_id)
        if row.hit_id not in hit_observations or event is None:
            raise ValueError(f"Unknown hit or event in truth contribution: {key}")
        if hit_observations[row.hit_id] != event.observation_id:
            raise ValueError(f"Cross-observation truth contribution: {key}")
        if event.origin == "background" and row.stage != event.background_stage:
            raise ValueError(f"Background truth stage mismatch: {key}")
        attributed_hits.add(row.hit_id)
    if truth.truth_status == "complete" and attributed_hits != set(hit_observations):
        raise ValueError("Complete truth must cover every observed hit")
