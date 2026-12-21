"""Verify model defaults, invalid settings and explicit RNG streams."""

import math
from dataclasses import FrozenInstanceError, asdict

import numpy as np
import pytest

from cowan_reines.adapters import normalize_id
from cowan_reines.config import EnergyCuts, GenerationConfig, validate_window
from cowan_reines.models import Hit, Observation, ObservationDataset
from cowan_reines.rng import StreamId, make_rng, seed_material


def test_default_cuts_match_approved_model():
    cuts = EnergyCuts()
    assert asdict(cuts) == {
        "prompt_min_mev": 0.15,
        "prompt_max_mev": 0.50,
        "delayed_sum_min_mev": 3.0,
        "delayed_sum_max_mev": 11.0,
        "delayed_each_positive": True,
    }
    with pytest.raises(FrozenInstanceError):
        cuts.prompt_min_mev = 1.0
    with pytest.raises(TypeError):
        EnergyCuts(delayed_each_positive=False)


@pytest.mark.parametrize("kwargs", [
    {"prompt_min_mev": 0.6},
    {"delayed_sum_max_mev": 2},
    {"prompt_max_mev": 1.5},
    {"delayed_sum_min_mev": 1.0},
    {"prompt_min_mev": -0.1},
    {"delayed_sum_max_mev": math.inf},
    {"delayed_sum_min_mev": math.nan},
    {"prompt_max_mev": True},
    {"prompt_max_mev": "0.5"},
])
def test_invalid_selection_settings(kwargs):
    with pytest.raises((TypeError, ValueError)):
        EnergyCuts(**kwargs)


def test_non_overlapping_alternative_cuts():
    cuts = EnergyCuts(prompt_max_mev=0.6, delayed_sum_min_mev=1.3)
    assert cuts.prompt_max_mev == 0.6
    assert cuts.delayed_sum_min_mev == 1.3


def test_cuts_touching_at_twice_prompt_min_overlap():
    with pytest.raises(ValueError, match="overlap"):
        EnergyCuts(delayed_sum_min_mev=0.2, delayed_sum_max_mev=0.3)


@pytest.mark.parametrize("kwargs", [
    {"prompt_min_mev": 0, "prompt_max_mev": 0, "delayed_sum_min_mev": 0},
    {"prompt_min_mev": 0, "delayed_sum_min_mev": 0, "delayed_sum_max_mev": 0},
])
def test_zero_energy_ranges_do_not_overlap_positive_delayed(kwargs):
    # Delayed candidates require positive energy in both detectors.
    EnergyCuts(**kwargs)


def test_generation_settings_are_independent_of_cuts():
    config = GenerationConfig()
    assert config.tau_us == 4.0
    assert config.prompt_energy_min_mev == 0.2
    assert config.prompt_energy_max_mev == 0.4
    assert config.delayed_energy_min_mev == 4.0
    assert config.delayed_energy_max_mev == 6.0
    assert config.signal_rate_hz == config.prompt_rate_hz == config.delayed_rate_hz == 0


@pytest.mark.parametrize("kwargs", [
    {"tau_us": 0}, {"tau_us": math.nan}, {"signal_rate_hz": -1},
    {"prompt_rate_hz": math.inf}, {"delayed_rate_hz": True},
    {"prompt_energy_min_mev": 0.5}, {"delayed_energy_max_mev": 2},
])
def test_invalid_generation_config(kwargs):
    with pytest.raises((TypeError, ValueError)):
        GenerationConfig(**kwargs)


@pytest.mark.parametrize("window", [-1.0, math.inf, math.nan, "3", True])
def test_invalid_window(window):
    with pytest.raises((TypeError, ValueError)):
        validate_window(window)


def test_zero_and_positive_windows():
    assert validate_window(0) == 0.0
    assert validate_window(4) == 4.0


def test_rng_seed_material_and_reproducibility():
    stream = StreamId.SIGNAL_DELAY
    assert seed_material(42, 3, stream) == [42, 3, 3]
    a = make_rng(42, 3, stream)
    b = make_rng(42, 3, stream)
    expected = np.random.Generator(np.random.PCG64(np.random.SeedSequence([42, 3, 3])))
    assert np.array_equal(a.random(16), b.random(16))
    assert np.array_equal(make_rng(42, 3, stream).random(16), expected.random(16))


def test_other_streams_cannot_advance_signal_sequence():
    rng = make_rng(42, 3, StreamId.SIGNAL_DELAY)
    first = rng.random(8)
    make_rng(42, 3, StreamId.BACKGROUND_PROMPT_TIME).random(100)
    second = rng.random(8)
    assert np.array_equal(np.concatenate((first, second)), make_rng(42, 3, StreamId.SIGNAL_DELAY).random(16))
    assert not np.array_equal(first, make_rng(42, 1, StreamId.SIGNAL_DELAY).random(8))
    assert not np.array_equal(first, make_rng(43, 3, StreamId.SIGNAL_DELAY).random(8))
    assert not np.array_equal(first, make_rng(42, 3, StreamId.SIGNAL_TIME).random(8))


def test_stream_ids_unique_and_fixed():
    # IDs 1-12 are the E01-E04 streams; E09 appended 13-17 and E07 18-20 without renumbering.
    assert [member.value for member in StreamId] == list(range(1, 21))
    assert StreamId.HIT_ID_ASSIGNMENT == 12
    assert [member.name for member in StreamId if member.value > 12] == [
        "CORRELATED_COUNT", "CORRELATED_TIME", "CORRELATED_DELAY",
        "CORRELATED_PROMPT_ENERGY", "CORRELATED_DELAYED_ENERGY",
        "IBD_NEUTRINO_ENERGY", "IBD_POSITRON_DIRECTION", "IBD_VERTEX",
    ]


@pytest.mark.parametrize("seed, experiment, stream", [
    (-1, 1, StreamId.SIGNAL_COUNT),
    (True, 1, StreamId.SIGNAL_COUNT),
    (42, 0, StreamId.SIGNAL_COUNT),
    (42, 1, 1),
])
def test_invalid_rng_parameters(seed, experiment, stream):
    with pytest.raises((TypeError, ValueError)):
        make_rng(seed, experiment, stream)


@pytest.mark.parametrize("seed, experiment", [
    (2**32 + 5, 1),
    (5, 2**32 + 1),
    (2**32, 1),
    (0, 2**32),
])
def test_seed_material_rejects_multiword_values(seed, experiment):
    # The first two would both encode as [5, 1, 1, 3] in SeedSequence.
    with pytest.raises(ValueError, match="32 bits"):
        seed_material(seed, experiment, StreamId.SIGNAL_DELAY)
    with pytest.raises(ValueError, match="32 bits"):
        make_rng(seed, experiment, StreamId.SIGNAL_DELAY)


@pytest.mark.parametrize("seed, experiment", [(0, 1), (2**32 - 1, 2**32 - 1)])
def test_seed_material_accepts_32_bit_limits(seed, experiment):
    stream = StreamId.SIGNAL_DELAY
    assert seed_material(seed, experiment, stream) == [seed, experiment, 3]
    expected = np.random.Generator(
        np.random.PCG64(np.random.SeedSequence([seed, experiment, 3]))
    )
    assert np.array_equal(
        make_rng(seed, experiment, stream).random(4), expected.random(4)
    )


def test_numpy_permutation_integrates_with_run_wide_validation():
    ids = make_rng(42, 3, StreamId.HIT_ID_ASSIGNMENT).permutation(10)
    hits = tuple(Hit(normalize_id(i), 0, "T0:L", 0.3) for i in ids)
    dataset = ObservationDataset(
        (Observation(0, 1, hits[:5]), Observation(1, 1, hits[5:])),
        observation_mode="independent",
    )
    assert {hit.hit_id for obs in dataset.observations for hit in obs.hits} == set(range(10))
