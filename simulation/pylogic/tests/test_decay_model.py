"""Deterministic tests for the idealized signal and background generators."""

from collections import defaultdict
from dataclasses import fields, replace

import numpy as np
import pytest

from cowan_reines import decay_model
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import (
    generate_continuous,
    generate_independent,
    generate_truth_only,
)
from cowan_reines.models import Hit, validate_truth
from cowan_reines.rng import StreamId, make_rng

SEED = 42
CONFIG = GenerationConfig(
    signal_rate_hz=100, prompt_rate_hz=200, delayed_rate_hz=300
)


def _by_event(observed, truth):
    hits = {
        hit.hit_id: hit
        for observation in observed.observations
        for hit in observation.hits
    }
    grouped = defaultdict(list)
    for row in truth.hit_truth:
        grouped[row.event_id, row.stage].append(hits[row.hit_id])
    return {
        key: sorted(group, key=lambda hit: hit.detector_id)
        for key, group in grouped.items()
    }


def _assert_candidate(hits, time, energies, triad_id="T0"):
    assert len(hits) == 2
    assert [hit.detector_id for hit in hits] == [
        f"{triad_id}:L", f"{triad_id}:R"
    ]
    assert [hit.time_us for hit in hits] == [time, time]
    assert [hit.energy_mev for hit in hits] == list(energies)


def test_truth_only_matches_uncensored_delay_stream():
    observed, truth = generate_truth_only(
        GenerationConfig(), signal_count=32, seed=SEED, experiment_id=1
    )
    expected = make_rng(SEED, 1, StreamId.SIGNAL_DELAY).exponential(4, size=32)
    assert observed.observation_mode == "truth_only"
    assert observed.observations == truth.hit_truth == ()
    assert len(truth.events) == 32
    assert [e.generated_delay_us for e in truth.events] == list(expected)
    for index, event in enumerate(truth.events):
        assert event.event_id == index
        assert event.origin == "signal"
        assert event.observation_id is event.event_time_us is None
        assert event.generated_delay_us > 0
        assert event.source_event_id is event.capture_time_rel_us is None
        assert event.capture_status == "not_applicable"
    assert truth.truth_status == "complete"
    validate_truth(observed, truth)


def test_independent_intervals_and_energy_draw_order():
    config = GenerationConfig()
    count = 16
    observed, truth = generate_independent(
        config, signal_count=count, duration_us=64,
        seed=SEED, experiment_id=3, triad_id="A",
    )
    delays = make_rng(SEED, 3, StreamId.SIGNAL_DELAY).exponential(
        4, size=count
    )
    prompt = make_rng(SEED, 3, StreamId.SIGNAL_PROMPT_ENERGY).uniform(
        0.2, 0.4, size=(count, 2)
    )
    delayed = make_rng(SEED, 3, StreamId.SIGNAL_DELAYED_ENERGY).uniform(
        4, 6, size=count
    ) / 2
    assert observed.observation_mode == "independent"
    assert observed.triad_ids == ("A",)
    assert len(observed.observations) == len(truth.events) == count
    grouped = _by_event(observed, truth)
    for index, (observation, event) in enumerate(
        zip(observed.observations, truth.events, strict=True)
    ):
        assert observation.observation_id == event.observation_id == index
        assert observation.duration_us == 64
        assert event.event_time_us == 0
        assert event.generated_delay_us == delays[index]
        assert set(observation.hits) == set(
            grouped[index, "prompt"] + grouped[index, "delayed"]
        )
        _assert_candidate(grouped[index, "prompt"], 0, prompt[index], "A")
        _assert_candidate(
            grouped[index, "delayed"], delays[index], [delayed[index]] * 2, "A"
        )
    assert all(event.origin == "signal" for event in truth.events)
    validate_truth(observed, truth)


def test_independent_censors_delayed_at_end_but_preserves_truth():
    config = GenerationConfig()
    _, reference = generate_truth_only(
        config, signal_count=3, seed=SEED, experiment_id=3
    )
    duration = reference.events[0].generated_delay_us
    observed, truth = generate_independent(
        config, signal_count=3, duration_us=duration,
        seed=SEED, experiment_id=3,
    )
    assert [e.generated_delay_us for e in truth.events] == [
        e.generated_delay_us for e in reference.events
    ]
    grouped = _by_event(observed, truth)
    for event in truth.events:
        assert len(grouped[event.event_id, "prompt"]) == 2
        assert ((event.event_id, "delayed") in grouped) == (
            event.generated_delay_us < duration
        )
    assert (0, "delayed") not in grouped
    assert len(truth.events) == 3
    validate_truth(observed, truth)


def test_continuous_draws_match_each_designated_stream():
    duration_s = 0.125
    duration_us = 125000
    observed, truth = generate_continuous(
        CONFIG, duration_s=duration_s, seed=SEED, experiment_id=4
    )
    assert observed.observation_mode == "continuous"
    assert len(observed.observations) == 1
    assert observed.observations[0].duration_us == duration_us
    grouped = _by_event(observed, truth)

    def rng(stream):
        return make_rng(SEED, 4, stream)

    signal_count = int(rng(StreamId.SIGNAL_COUNT).poisson(100 * duration_s))
    prompt_count = int(
        rng(StreamId.BACKGROUND_PROMPT_COUNT).poisson(200 * duration_s)
    )
    delayed_count = int(
        rng(StreamId.BACKGROUND_DELAYED_COUNT).poisson(300 * duration_s)
    )
    assert len(truth.events) == signal_count + prompt_count + delayed_count
    signal_times = rng(StreamId.SIGNAL_TIME).uniform(
        0, duration_us, size=signal_count
    )
    signal_delays = rng(StreamId.SIGNAL_DELAY).exponential(
        4, size=signal_count
    )
    signal_prompt = rng(StreamId.SIGNAL_PROMPT_ENERGY).uniform(
        0.2, 0.4, size=(signal_count, 2)
    )
    signal_delayed = rng(StreamId.SIGNAL_DELAYED_ENERGY).uniform(
        4, 6, size=signal_count
    ) / 2
    pending_ids = []

    def check_candidate(event, stage, time, energies):
        hits = grouped[event.event_id, stage]
        _assert_candidate(hits, time, energies)
        pending_ids.extend(hit.hit_id for hit in hits)

    for index, event in enumerate(truth.events[:signal_count]):
        assert event.event_id == index
        assert event.origin == "signal"
        assert event.event_time_us == signal_times[index]
        assert event.generated_delay_us == signal_delays[index] > 0
        assert event.background_stage is None
        check_candidate(
            event, "prompt", signal_times[index], signal_prompt[index]
        )
        time = float(signal_times[index]) + float(signal_delays[index])
        if time < duration_us:
            check_candidate(
                event, "delayed", time, [signal_delayed[index]] * 2
            )
        else:
            assert (event.event_id, "delayed") not in grouped

    prompt_times = rng(StreamId.BACKGROUND_PROMPT_TIME).uniform(
        0, duration_us, size=prompt_count
    )
    prompt_energies = rng(StreamId.BACKGROUND_PROMPT_ENERGY).uniform(
        0.2, 0.4, size=(prompt_count, 2)
    )
    delayed_times = rng(StreamId.BACKGROUND_DELAYED_TIME).uniform(
        0, duration_us, size=delayed_count
    )
    delayed_energies = rng(StreamId.BACKGROUND_DELAYED_ENERGY).uniform(
        4, 6, size=delayed_count
    ) / 2
    for stage, start, times, energies in (
        ("prompt", signal_count, prompt_times, prompt_energies),
        (
            "delayed", signal_count + prompt_count,
            delayed_times, delayed_energies,
        ),
    ):
        events = truth.events[start:start + len(times)]
        for index, event in enumerate(events):
            assert event.event_id == start + index
            assert event.origin == "background"
            assert event.background_stage == stage
            assert event.generated_delay_us is None
            assert event.event_time_us == times[index]
            energy = (
                energies[index] if stage == "prompt" else [energies[index]] * 2
            )
            check_candidate(event, stage, times[index], energy)

    hits = observed.observations[0].hits
    expected_ids = rng(StreamId.HIT_ID_ASSIGNMENT).permutation(len(hits))
    assert pending_ids == list(expected_ids)
    assert [hit.hit_id for hit in hits] == list(range(len(hits)))
    assert all(type(hit.hit_id) is int for hit in hits)
    assert all(
        type(hit.time_us) is type(hit.energy_mev) is float for hit in hits
    )
    assert all(event.observation_id == 0 for event in truth.events)
    assert all(e.capture_status == "not_applicable" for e in truth.events)
    assert len(truth.hit_truth) == len(hits)
    assert {field.name for field in fields(Hit)} == {
        "hit_id", "time_us", "detector_id", "energy_mev"
    }
    validate_truth(observed, truth)


def test_continuous_half_open_boundary(monkeypatch):
    # Place three signals near T=10, with delayed times 9, 10 and 11 us.
    def sample_times(rng, count, duration_us):
        return np.array([7.0, 8.0, 9.0]) if count else np.empty(0)

    monkeypatch.setattr(decay_model, "_sample_times", sample_times)
    monkeypatch.setattr(
        decay_model, "_sample_delays", lambda *args: np.full(3, 2.0)
    )
    original_count = decay_model._poisson_count
    monkeypatch.setattr(
        decay_model, "_poisson_count",
        lambda rng, rate, duration: (
            3 if rate else original_count(rng, rate, duration)
        ),
    )
    observed, truth = generate_continuous(
        GenerationConfig(signal_rate_hz=1), duration_s=0.00001,
        seed=SEED, experiment_id=4,
    )
    assert observed.observations[0].duration_us == 10
    assert len(truth.events) == 3
    assert [event.generated_delay_us for event in truth.events] == [2, 2, 2]
    grouped = _by_event(observed, truth)
    assert len(grouped[0, "delayed"]) == 2
    assert grouped[0, "delayed"][0].time_us == 9
    assert (1, "delayed") not in grouped
    assert (2, "delayed") not in grouped
    assert len(observed.observations[0].hits) == 8
    validate_truth(observed, truth)


def test_zero_exponential_samples_are_redrawn():
    class ScriptedRng:
        def __init__(self):
            self.samples = iter(([0, 2, 0], [3, 0], [4]))

        def exponential(self, scale, *, size):
            assert scale == 4
            result = np.array(next(self.samples), dtype=float)
            assert len(result) == size
            return result

    assert list(decay_model._sample_delays(ScriptedRng(), 3, 4)) == [3, 2, 4]


def test_rounded_uniform_endpoint_is_redrawn():
    class ScriptedRng:
        def __init__(self):
            self.samples = iter(([0, 10, 5], [7]))

        def uniform(self, low, high, *, size):
            assert (low, high) == (0, 10)
            result = np.array(next(self.samples), dtype=float)
            assert len(result) == size
            return result

    assert list(decay_model._sample_times(ScriptedRng(), 3, 10)) == [0, 7, 5]


@pytest.mark.parametrize("generator, config, kwargs", [
    (generate_truth_only, GenerationConfig(), {"signal_count": 12}),
    (
        generate_independent, GenerationConfig(),
        {"signal_count": 12, "duration_us": 64},
    ),
    (generate_continuous, CONFIG, {"duration_s": 0.1}),
])
def test_reproducible_runs_and_distinct_seeds(generator, config, kwargs):
    first = generator(config, seed=SEED, experiment_id=3, **kwargs)
    assert first == generator(config, seed=SEED, experiment_id=3, **kwargs)
    assert first != generator(config, seed=43, experiment_id=3, **kwargs)
    assert first != generator(config, seed=SEED, experiment_id=1, **kwargs)


def test_changing_one_poisson_rate_does_not_change_other_streams():
    def snapshot(config):
        observed, truth = generate_continuous(
            config, duration_s=0.1, seed=SEED, experiment_id=4
        )
        grouped = _by_event(observed, truth)
        by_origin = defaultdict(list)
        for event in truth.events:
            key = (event.origin, event.background_stage)
            hits = tuple(
                (hit.time_us, hit.detector_id, hit.energy_mev)
                for stage in ("prompt", "delayed")
                for hit in grouped.get((event.event_id, stage), ())
            )
            by_origin[key].append((
                event.event_time_us, event.generated_delay_us, hits
            ))
        return by_origin

    original = snapshot(CONFIG)
    for field, changed_key in (
        ("signal_rate_hz", ("signal", None)),
        ("prompt_rate_hz", ("background", "prompt")),
        ("delayed_rate_hz", ("background", "delayed")),
    ):
        altered = snapshot(replace(CONFIG, **{field: 0}))
        assert changed_key not in altered
        assert altered == {
            k: v for k, v in original.items() if k != changed_key
        }


@pytest.mark.parametrize(
    "prompt_rate, delayed_rate", [(200, 0), (0, 200), (200, 200)]
)
def test_background_only_runs(prompt_rate, delayed_rate):
    observed, truth = generate_continuous(
        GenerationConfig(
            prompt_rate_hz=prompt_rate, delayed_rate_hz=delayed_rate
        ),
        duration_s=0.1, seed=SEED, experiment_id=2,
    )
    assert truth.events
    assert all(event.origin == "background" for event in truth.events)
    assert {event.background_stage for event in truth.events} == {
        stage for stage, rate in (
            ("prompt", prompt_rate), ("delayed", delayed_rate)
        )
        if rate > 0
    }
    assert len(observed.observations[0].hits) == 2 * len(truth.events)
    validate_truth(observed, truth)


@pytest.mark.parametrize("config, duration_s", [
    (GenerationConfig(), 1),
    (CONFIG, 0),
])
def test_empty_continuous_runs(config, duration_s):
    observed, truth = generate_continuous(
        config, duration_s=duration_s, seed=SEED, experiment_id=4
    )
    assert len(observed.observations) == 1
    assert observed.observations[0].hits == ()
    assert truth.events == truth.hit_truth == ()
    validate_truth(observed, truth)


def test_truth_only_zero_samples():
    observed, truth = generate_truth_only(
        GenerationConfig(), signal_count=0, seed=SEED, experiment_id=1
    )
    assert observed.observations == truth.events == truth.hit_truth == ()


def test_custom_generation_energies_are_not_selection_cuts():
    config = GenerationConfig(
        prompt_energy_min_mev=0.75, prompt_energy_max_mev=0.75,
        delayed_energy_min_mev=12, delayed_energy_max_mev=12,
    )
    observed, truth = generate_independent(
        config, signal_count=1, duration_us=64, seed=SEED, experiment_id=3
    )
    grouped = _by_event(observed, truth)
    _assert_candidate(grouped[0, "prompt"], 0, [0.75, 0.75])
    _assert_candidate(
        grouped[0, "delayed"], truth.events[0].generated_delay_us, [6, 6]
    )


@pytest.mark.parametrize(
    "duration", [-1, float("nan"), float("inf"), True, "1", 1e308]
)
def test_invalid_continuous_duration(duration):
    with pytest.raises((TypeError, ValueError)):
        generate_continuous(
            CONFIG, duration_s=duration, seed=SEED, experiment_id=4
        )


@pytest.mark.parametrize("count", [-1, True, 1.0, "3", 2**53])
def test_invalid_fixed_count(count):
    for generator, kwargs in (
        (generate_truth_only, {}),
        (generate_independent, {"duration_us": 64}),
    ):
        with pytest.raises((TypeError, ValueError)):
            generator(
                GenerationConfig(), signal_count=count,
                seed=SEED, experiment_id=3, **kwargs
            )


@pytest.mark.parametrize(
    "count, duration", [(0, 64), (1, 0), (1, -1), (1, float("inf"))]
)
def test_invalid_independent_interval(count, duration):
    with pytest.raises(ValueError):
        generate_independent(
            GenerationConfig(), signal_count=count, duration_us=duration,
            seed=SEED, experiment_id=3,
        )


@pytest.mark.parametrize(
    "field", ["signal_rate_hz", "prompt_rate_hz", "delayed_rate_hz"]
)
def test_fixed_count_modes_reject_rates(field):
    config = replace(GenerationConfig(), **{field: 1})
    with pytest.raises(ValueError):
        generate_truth_only(config, signal_count=1, seed=SEED, experiment_id=1)
    with pytest.raises(ValueError):
        generate_independent(
            config, signal_count=1, duration_us=64, seed=SEED, experiment_id=3
        )


@pytest.mark.parametrize("overrides", [
    {"seed": -1}, {"experiment_id": 0}, {"triad_id": "T0:L"}, {"config": None},
])
def test_invalid_run_settings(overrides):
    kwargs = {
        "config": GenerationConfig(), "duration_s": 1,
        "seed": SEED, "experiment_id": 4,
    }
    with pytest.raises((TypeError, ValueError)):
        generate_continuous(**(kwargs | overrides))


def test_continuous_initializes_each_stream_once(monkeypatch):
    initialized = []

    def tracking_rng(seed, experiment_id, stream):
        initialized.append(stream)
        return make_rng(seed, experiment_id, stream)

    monkeypatch.setattr(decay_model, "make_rng", tracking_rng)
    generate_continuous(CONFIG, duration_s=0.1, seed=SEED, experiment_id=4)
    assert initialized == [stream for stream in StreamId if stream <= StreamId.HIT_ID_ASSIGNMENT]


def test_correlated_initializes_each_stream_once_per_key(monkeypatch):
    initialized = []

    def tracking_rng(seed, experiment_id, stream):
        initialized.append((experiment_id, stream))
        return make_rng(seed, experiment_id, stream)

    monkeypatch.setattr(decay_model, "make_rng", tracking_rng)
    sources = (decay_model.CorrelatedSource("cosmic", 10, 4.0, 901),
               decay_model.CorrelatedSource("reactor", 10, 4.0, 902))
    decay_model.generate_continuous_correlated(
        CONFIG, sources, duration_s=0.1, seed=SEED, experiment_id=4)
    base = [stream for stream in StreamId if stream < StreamId.HIT_ID_ASSIGNMENT]
    correlated = [stream for stream in StreamId
                  if StreamId.CORRELATED_COUNT <= stream <= StreamId.CORRELATED_DELAYED_ENERGY]
    assert initialized == [
        *((4, stream) for stream in base),
        *((901, stream) for stream in correlated),
        *((902, stream) for stream in correlated),
        (4, StreamId.HIT_ID_ASSIGNMENT),
    ]


def test_independent_hit_ids_are_permuted_across_intervals():
    observed, truth = generate_independent(
        GenerationConfig(), signal_count=8, duration_us=64,
        seed=SEED, experiment_id=3,
    )
    grouped = _by_event(observed, truth)
    pending_ids = [
        hit.hit_id
        for event in truth.events
        for stage in ("prompt", "delayed")
        for hit in grouped.get((event.event_id, stage), ())
    ]
    rng = make_rng(SEED, 3, StreamId.HIT_ID_ASSIGNMENT)
    assert pending_ids == list(rng.permutation(len(pending_ids)))
    all_ids = [
        hit.hit_id
        for observation in observed.observations
        for hit in observation.hits
    ]
    assert sorted(all_ids) == list(range(len(pending_ids)))


def test_nonfinite_delay_is_a_generation_failure():
    class InvalidRng:
        def exponential(self, scale, *, size):
            return np.full(size, float("inf"))

    with pytest.raises(ValueError, match="finite"):
        decay_model._sample_delays(InvalidRng(), 1, 4)


def test_nonfinite_expected_count_is_a_generation_failure():
    with pytest.raises(ValueError, match="Expected event count"):
        generate_continuous(
            GenerationConfig(signal_rate_hz=1e308),
            duration_s=10, seed=SEED, experiment_id=4,
        )
