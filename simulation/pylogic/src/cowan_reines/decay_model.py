"""Generate synthetic two-sided signal and independent background hits.

This is the idealized M0-02 model, not a detector transport simulation.
Observations and evaluation truth are returned separately.
"""

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from .adapters import normalize_id
from .config import GenerationConfig
from .models import (
    EventTruth,
    Hit,
    HitTruth,
    Observation,
    ObservationDataset,
    ObservationMode,
    TruthDataset,
    validate_id,
    validate_quantity,
    validate_triad_id,
    validate_truth,
)
from .rng import StreamId, make_rng, seed_material

MICROSECONDS_PER_SECOND = 1_000_000
GeneratedStage = Literal["prompt", "delayed"]


@dataclass(frozen=True, slots=True)
class _PendingHit:
    """Internal hit with its origin, before run-wide ID assignment."""

    observation_id: int
    event_id: int
    stage: GeneratedStage
    time_us: float
    side: str
    energy_mev: float


def _validate_run(
    config: GenerationConfig, seed: int, experiment_id: int, triad_id: str
) -> None:
    if not isinstance(config, GenerationConfig):
        raise TypeError("config must be a GenerationConfig")
    validate_triad_id(triad_id)
    seed_material(seed, experiment_id, StreamId.SIGNAL_DELAY)


def _fixed_count_only(config: GenerationConfig) -> None:
    if any((
        config.signal_rate_hz, config.prompt_rate_hz, config.delayed_rate_hz
    )):
        raise ValueError("Fixed-count generation requires zero rates")


def _sample_delays(
    rng: np.random.Generator, count: int, tau_us: float
) -> np.ndarray:
    """Draw positive exponential delays, including redraws of exact zeros."""
    delays = rng.exponential(tau_us, size=count)
    if not np.all(np.isfinite(delays)):
        raise ValueError("Generated delays must be finite")
    zero = delays == 0
    while np.any(zero):
        delays[zero] = rng.exponential(
            tau_us, size=int(np.count_nonzero(zero))
        )
        if not np.all(np.isfinite(delays)):
            raise ValueError("Generated delays must be finite")
        zero = delays == 0
    return delays


def _sample_times(
    rng: np.random.Generator, count: int, duration_us: float
) -> np.ndarray:
    """Sample half-open interval times, redrawing rounded upper endpoints."""
    times = rng.uniform(0, duration_us, size=count)
    outside = times >= duration_us
    while np.any(outside):
        times[outside] = rng.uniform(
            0, duration_us, size=int(np.count_nonzero(outside))
        )
        outside = times >= duration_us
    return times


def _poisson_count(
    rng: np.random.Generator, rate_hz: float, duration_s: float
) -> int:
    mean = rate_hz * duration_s
    if not math.isfinite(mean):
        raise ValueError("Expected event count must be finite")
    return normalize_id(rng.poisson(mean))


def _sample_prompt_energies(
    rng: np.random.Generator, count: int, config: GenerationConfig
) -> np.ndarray:
    return rng.uniform(
        config.prompt_energy_min_mev,
        config.prompt_energy_max_mev,
        size=(count, 2),
    )


def _sample_delayed_energies(
    rng: np.random.Generator, count: int, config: GenerationConfig
) -> np.ndarray:
    return rng.uniform(
        config.delayed_energy_min_mev,
        config.delayed_energy_max_mev,
        size=count,
    ) / 2


def _append_candidate(
    pending: list[_PendingHit],
    observation_id: int,
    event_id: int,
    stage: GeneratedStage,
    time_us: float,
    left_energy: float,
    right_energy: float,
) -> None:
    pending.extend((
        _PendingHit(
            observation_id, event_id, stage, time_us, "L", left_energy
        ),
        _PendingHit(
            observation_id, event_id, stage, time_us, "R", right_energy
        ),
    ))


def _append_signals(
    events: list[EventTruth],
    pending: list[_PendingHit],
    times: np.ndarray,
    duration_us: float,
    config: GenerationConfig,
    seed: int,
    experiment_id: int,
    *,
    independent: bool,
) -> None:
    count = len(times)
    delays = _sample_delays(
        make_rng(seed, experiment_id, StreamId.SIGNAL_DELAY),
        count, config.tau_us,
    )
    prompt_energies = _sample_prompt_energies(
        make_rng(seed, experiment_id, StreamId.SIGNAL_PROMPT_ENERGY),
        count, config,
    )
    delayed_energies = _sample_delayed_energies(
        make_rng(seed, experiment_id, StreamId.SIGNAL_DELAYED_ENERGY),
        count, config,
    )
    for index in range(count):
        event_id = len(events)
        observation_id = index if independent else 0
        time_us = float(times[index])
        delay_us = float(delays[index])
        events.append(EventTruth(
            event_id, observation_id, "signal", time_us,
            generated_delay_us=delay_us,
        ))
        _append_candidate(
            pending, observation_id, event_id, "prompt", time_us,
            float(prompt_energies[index, 0]), float(prompt_energies[index, 1]),
        )
        delayed_time = time_us + delay_us
        if not math.isfinite(delayed_time):
            raise ValueError("Generated delayed time must be finite")
        if delayed_time < duration_us:
            energy = float(delayed_energies[index])
            _append_candidate(
                pending, observation_id, event_id, "delayed", delayed_time,
                energy, energy,
            )


def _append_background(
    events: list[EventTruth],
    pending: list[_PendingHit],
    duration_s: float,
    duration_us: float,
    config: GenerationConfig,
    seed: int,
    experiment_id: int,
    *,
    stage: GeneratedStage,
) -> None:
    if stage == "prompt":
        rate = config.prompt_rate_hz
        count_stream = StreamId.BACKGROUND_PROMPT_COUNT
        time_stream = StreamId.BACKGROUND_PROMPT_TIME
        energy_stream = StreamId.BACKGROUND_PROMPT_ENERGY
    else:
        rate = config.delayed_rate_hz
        count_stream = StreamId.BACKGROUND_DELAYED_COUNT
        time_stream = StreamId.BACKGROUND_DELAYED_TIME
        energy_stream = StreamId.BACKGROUND_DELAYED_ENERGY

    count = _poisson_count(
        make_rng(seed, experiment_id, count_stream), rate, duration_s
    )
    times = _sample_times(
        make_rng(seed, experiment_id, time_stream), count, duration_us
    )
    energy_rng = make_rng(seed, experiment_id, energy_stream)
    if stage == "prompt":
        energies = _sample_prompt_energies(energy_rng, count, config)
    else:
        energies = _sample_delayed_energies(energy_rng, count, config)

    for index, time in enumerate(times):
        event_id = len(events)
        time_us = float(time)
        events.append(EventTruth(
            event_id, 0, "background", time_us, background_stage=stage
        ))
        if stage == "prompt":
            left, right = map(float, energies[index])
        else:
            left = right = float(energies[index])
        _append_candidate(pending, 0, event_id, stage, time_us, left, right)


def _assemble_run(
    events: list[EventTruth],
    pending: list[_PendingHit],
    duration_us: float,
    observation_count: int,
    mode: ObservationMode,
    seed: int,
    experiment_id: int,
    triad_id: str,
) -> tuple[ObservationDataset, TruthDataset]:
    # Assign once across all origins and observations.
    id_rng = make_rng(seed, experiment_id, StreamId.HIT_ID_ASSIGNMENT)
    ids = id_rng.permutation(len(pending))
    grouped: list[list[Hit]] = [[] for _ in range(observation_count)]
    hit_truth = []
    for raw_id, item in zip(ids, pending, strict=True):
        hit_id = normalize_id(raw_id)
        grouped[item.observation_id].append(Hit(
            hit_id, item.time_us, f"{triad_id}:{item.side}", item.energy_mev
        ))
        hit_truth.append(HitTruth(hit_id, item.event_id, item.stage))

    # Do not expose generation order through the observation row order.
    observations = tuple(
        Observation(
            index, duration_us, tuple(sorted(hits, key=lambda hit: hit.hit_id))
        )
        for index, hits in enumerate(grouped)
    )
    observed = ObservationDataset(observations, (triad_id,), mode)
    truth = TruthDataset(tuple(events), tuple(hit_truth))
    validate_truth(observed, truth)
    return observed, truth


def generate_continuous(
    config: GenerationConfig,
    *,
    duration_s: float,
    seed: int,
    experiment_id: int,
    triad_id: str = "T0",
) -> tuple[ObservationDataset, TruthDataset]:
    """Generate one continuous observation with Poisson signal/backgrounds.

    Args:
        config: Synthetic generation parameters, with rates in Hz.
        duration_s: Non-negative observation duration in seconds.
        seed: Non-negative 32-bit run seed.
        experiment_id: Positive 32-bit identifier for RNG separation.
        triad_id: Identifier of the single detector triad.

    Returns:
        Observation dataset and separate complete generation truth.
    """
    _validate_run(config, seed, experiment_id, triad_id)
    duration_s = validate_quantity(duration_s, "duration_s")
    duration_us = validate_quantity(
        duration_s * MICROSECONDS_PER_SECOND, "duration_us"
    )
    events: list[EventTruth] = []
    pending: list[_PendingHit] = []
    count = _poisson_count(
        make_rng(seed, experiment_id, StreamId.SIGNAL_COUNT),
        config.signal_rate_hz,
        duration_s,
    )
    times = _sample_times(
        make_rng(seed, experiment_id, StreamId.SIGNAL_TIME), count, duration_us
    )
    _append_signals(
        events, pending, times, duration_us, config, seed, experiment_id,
        independent=False,
    )
    for stage in ("prompt", "delayed"):
        _append_background(
            events, pending, duration_s, duration_us, config,
            seed, experiment_id, stage=stage,
        )
    return _assemble_run(
        events, pending, duration_us, 1, "continuous",
        seed, experiment_id, triad_id,
    )


def generate_independent(
    config: GenerationConfig,
    *,
    signal_count: int,
    duration_us: float,
    seed: int,
    experiment_id: int,
    triad_id: str = "T0",
) -> tuple[ObservationDataset, TruthDataset]:
    """Generate one signal at time zero in each independent interval.

    Args:
        config: Synthetic generation parameters; all rates must be zero.
        signal_count: Positive number of independent intervals.
        duration_us: Positive duration of each interval in microseconds.
        seed: Non-negative 32-bit run seed.
        experiment_id: Positive 32-bit identifier for RNG separation.
        triad_id: Identifier of the single detector triad.

    Returns:
        Independent observation dataset and separate complete truth.
    """
    _validate_run(config, seed, experiment_id, triad_id)
    _fixed_count_only(config)
    validate_id(signal_count, "signal_count")
    if signal_count == 0:
        raise ValueError("Independent generation requires at least one signal")
    duration_us = validate_quantity(duration_us, "duration_us", positive=True)

    events: list[EventTruth] = []
    pending: list[_PendingHit] = []
    _append_signals(
        events, pending, np.zeros(signal_count), duration_us, config, seed,
        experiment_id, independent=True,
    )
    return _assemble_run(
        events, pending, duration_us, signal_count, "independent", seed,
        experiment_id, triad_id,
    )


def generate_truth_only(
    config: GenerationConfig,
    *,
    signal_count: int,
    seed: int,
    experiment_id: int,
    triad_id: str = "T0",
) -> tuple[ObservationDataset, TruthDataset]:
    """Generate uncensored delays without observation intervals or hits.

    Args:
        config: Synthetic generation parameters; all rates must be zero.
        signal_count: Non-negative number of signal events.
        seed: Non-negative 32-bit run seed.
        experiment_id: Positive 32-bit identifier for RNG separation.
        triad_id: Identifier of the registered detector triad.

    Returns:
        Empty truth-only observation dataset and generated event truth.
    """
    _validate_run(config, seed, experiment_id, triad_id)
    _fixed_count_only(config)
    validate_id(signal_count, "signal_count")
    delays = _sample_delays(
        make_rng(seed, experiment_id, StreamId.SIGNAL_DELAY),
        signal_count, config.tau_us,
    )
    observed = ObservationDataset((), (triad_id,), "truth_only")
    truth = TruthDataset(tuple(
        EventTruth(
            index, None, "signal", None, generated_delay_us=float(delay)
        )
        for index, delay in enumerate(delays)
    ), ())
    validate_truth(observed, truth)
    return observed, truth


@dataclass(frozen=True, slots=True)
class CorrelatedSource:
    """A Poisson source of prompt-delayed pairs that are not neutrino signals (E09).

    Each parent event makes a prompt-like candidate and, after an exponential delay, a
    delayed-like candidate, drawn from the same energy distributions as the signal.

    Attributes:
        name: Label kept in the evaluation-only ledger, never in observations.
        rate_hz: Parent event rate in Hz.
        tau_us: Mean delay in microseconds.
        stream_key: Positive 32-bit key that separates this source's random streams.
    """

    name: str
    rate_hz: float
    tau_us: float
    stream_key: int

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("Correlated source requires a name")
        object.__setattr__(self, "rate_hz", validate_quantity(self.rate_hz, "rate_hz"))
        object.__setattr__(
            self, "tau_us", validate_quantity(self.tau_us, "tau_us", positive=True)
        )
        seed_material(0, self.stream_key, StreamId.CORRELATED_COUNT)


@dataclass(frozen=True, slots=True)
class CorrelatedTruth:
    """Evaluation-only link between the two background events of one parent."""

    parent_id: int
    source: str
    prompt_event_id: int
    delayed_event_id: int | None
    time_us: float
    delay_us: float


def _append_correlated(
    events: list[EventTruth],
    pending: list[_PendingHit],
    ledger: list[CorrelatedTruth],
    source: CorrelatedSource,
    duration_s: float,
    duration_us: float,
    config: GenerationConfig,
    seed: int,
) -> None:
    def stream(stream_id: StreamId) -> np.random.Generator:
        return make_rng(seed, source.stream_key, stream_id)

    count = _poisson_count(stream(StreamId.CORRELATED_COUNT), source.rate_hz, duration_s)
    times = _sample_times(stream(StreamId.CORRELATED_TIME), count, duration_us)
    delays = _sample_delays(stream(StreamId.CORRELATED_DELAY), count, source.tau_us)
    prompt_energies = _sample_prompt_energies(
        stream(StreamId.CORRELATED_PROMPT_ENERGY), count, config
    )
    delayed_energies = _sample_delayed_energies(
        stream(StreamId.CORRELATED_DELAYED_ENERGY), count, config
    )
    for index in range(count):
        time_us = float(times[index])
        delay_us = float(delays[index])
        prompt_id = len(events)
        events.append(EventTruth(
            prompt_id, 0, "background", time_us, background_stage="prompt"
        ))
        _append_candidate(
            pending, 0, prompt_id, "prompt", time_us,
            float(prompt_energies[index, 0]), float(prompt_energies[index, 1]),
        )
        delayed_time = time_us + delay_us
        if not math.isfinite(delayed_time):
            raise ValueError("Generated delayed time must be finite")
        delayed_id = None
        if delayed_time < duration_us:
            delayed_id = len(events)
            events.append(EventTruth(
                delayed_id, 0, "background", delayed_time, background_stage="delayed"
            ))
            energy = float(delayed_energies[index])
            _append_candidate(
                pending, 0, delayed_id, "delayed", delayed_time, energy, energy
            )
        ledger.append(CorrelatedTruth(
            len(ledger), source.name, prompt_id, delayed_id, time_us, delay_us
        ))


def generate_continuous_correlated(
    config: GenerationConfig,
    sources: tuple[CorrelatedSource, ...],
    *,
    duration_s: float,
    seed: int,
    experiment_id: int,
    triad_id: str = "T0",
) -> tuple[ObservationDataset, TruthDataset, tuple[CorrelatedTruth, ...]]:
    """Generate a continuous observation with additional correlated backgrounds.

    Signals and independent backgrounds use exactly the streams of
    ``generate_continuous``; without sources the two functions agree. Each
    correlated parent becomes one prompt and, if inside the interval, one delayed
    background event. Their link is returned separately for evaluation only.

    Args:
        config: Synthetic generation parameters, with rates in Hz.
        sources: Correlated sources, appended in this order after the backgrounds.
        duration_s: Non-negative observation duration in seconds.
        seed: Non-negative 32-bit run seed.
        experiment_id: Positive 32-bit identifier of the signal and background streams.
        triad_id: Identifier of the single detector triad.

    Returns:
        Observations, complete truth, and the correlated-parent ledger.
    """
    _validate_run(config, seed, experiment_id, triad_id)
    sources = tuple(sources)
    if not all(isinstance(source, CorrelatedSource) for source in sources):
        raise TypeError("Expected CorrelatedSource records")
    if len({source.name for source in sources}) != len(sources) or len(
        {source.stream_key for source in sources}
    ) != len(sources):
        raise ValueError("Correlated sources need distinct names and stream keys")
    if experiment_id in {source.stream_key for source in sources}:
        raise ValueError("A stream key must differ from the experiment ID")
    duration_s = validate_quantity(duration_s, "duration_s")
    duration_us = validate_quantity(
        duration_s * MICROSECONDS_PER_SECOND, "duration_us"
    )
    events: list[EventTruth] = []
    pending: list[_PendingHit] = []
    count = _poisson_count(
        make_rng(seed, experiment_id, StreamId.SIGNAL_COUNT),
        config.signal_rate_hz,
        duration_s,
    )
    times = _sample_times(
        make_rng(seed, experiment_id, StreamId.SIGNAL_TIME), count, duration_us
    )
    _append_signals(
        events, pending, times, duration_us, config, seed, experiment_id,
        independent=False,
    )
    for stage in ("prompt", "delayed"):
        _append_background(
            events, pending, duration_s, duration_us, config,
            seed, experiment_id, stage=stage,
        )
    ledger: list[CorrelatedTruth] = []
    for source in sources:
        _append_correlated(
            events, pending, ledger, source, duration_s, duration_us, config, seed
        )
    observed, truth = _assemble_run(
        events, pending, duration_us, 1, "continuous",
        seed, experiment_id, triad_id,
    )
    return observed, truth, tuple(ledger)
