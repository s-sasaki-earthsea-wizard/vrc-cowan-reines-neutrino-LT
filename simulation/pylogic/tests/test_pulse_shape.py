"""Deterministic checks for display-only detector waveforms."""

import math
from dataclasses import FrozenInstanceError

import numpy as np
import pytest

from cowan_reines.models import Hit, Observation
from cowan_reines.pulse_shape import PulseShape, render_waveform


SHAPE = PulseShape(rise_us=0.5, decay_us=0.25)


def test_single_hit_shape():
    observation = Observation(1, 4, (Hit(1, 1, "T0:L", 2),))
    times = [0, 0.5, 1, 1.25, 1.5, 1.75, 2]
    actual = render_waveform(
        observation, times, detector_id="T0:L", shape=SHAPE
    )
    np.testing.assert_allclose(
        actual, [0, 0, 0, 1, 2, 2 / math.e, 2 / math.e**2],
        rtol=1e-14, atol=0,
    )
    assert actual.dtype == np.float64


def test_superposition_is_detector_local_and_non_destructive():
    hits = (
        Hit(10, 1.5, "T0:L", 3),
        Hit(3, 1, "T0:R", 20),
        Hit(2, 1, "T0:L", 2),
        Hit(4, 1, "T1:L", 100),
    )
    observation = Observation(1, 4, hits)
    times = np.array([1, 1.25, 1.5, 1.75, 2, 2.25])
    saved = times.copy()
    actual = render_waveform(
        observation, times, detector_id="T0:L", shape=SHAPE
    )
    expected = [
        0, 1, 2, 2 / math.e + 1.5, 2 / math.e**2 + 3,
        2 / math.e**3 + 3 / math.e,
    ]
    np.testing.assert_allclose(actual, expected, rtol=1e-14, atol=0)
    right = render_waveform(
        observation, times, detector_id="T0:R", shape=SHAPE
    )
    np.testing.assert_allclose(
        right, [0, 10, 20, 20 / math.e, 20 / math.e**2, 20 / math.e**3],
        rtol=1e-14, atol=0,
    )
    reversed_observation = Observation(1, 4, tuple(reversed(hits)))
    np.testing.assert_array_equal(
        actual,
        render_waveform(
            reversed_observation, times, detector_id="T0:L", shape=SHAPE
        ),
    )
    np.testing.assert_array_equal(times, saved)
    assert observation.hits == hits
    assert not np.shares_memory(actual, times)


def test_equal_time_hit_id_order_controls_rounding():
    hits = (
        Hit(10, 0, "T0:L", 1e16),
        Hit(1, 0, "T0:L", 1),
        Hit(2, 0, "T0:L", 1),
    )
    actual = render_waveform(
        Observation(1, 1, hits), [0.5], detector_id="T0:L", shape=SHAPE
    )
    assert actual[0] == 1e16 + 2


def test_time_order_precedes_hit_id_in_rounding():
    shape = PulseShape(rise_us=1.0, decay_us=1.0)
    hits = (
        Hit(1, 0.75, "T0:L", 4e16),
        Hit(10, 0.0, "T0:L", 1),
        Hit(11, 0.5, "T0:L", 2),
    )
    actual = render_waveform(
        Observation(1, 2, hits), [1.0], detector_id="T0:L", shape=shape
    )
    assert actual[0] == 1e16 + 2


@pytest.mark.parametrize(
    "hits",
    [(), (Hit(1, 0, "T0:L", 0),), (Hit(1, 0, "T0:R", 3),)],
)
def test_no_contributing_hits(hits):
    result = render_waveform(
        Observation(1, 2, hits), [0, 0.5, 1.75], detector_id="T0:L"
    )
    np.testing.assert_array_equal(result, [0, 0, 0])


def test_empty_time_axis():
    result = render_waveform(Observation(1, 0), [], detector_id="T0:L")
    assert result.shape == (0,)
    assert result.dtype == np.float64


def test_all_samples_strictly_before_hit():
    observation = Observation(1, 5, (Hit(1, 3, "T0:L", 2),))
    actual = render_waveform(
        observation, [0, 1, 2.5], detector_id="T0:L", shape=SHAPE
    )
    np.testing.assert_array_equal(actual, [0, 0, 0])


def test_defaults_and_setting_immutability():
    shape = PulseShape()
    assert shape.rise_us == 0.1
    assert shape.decay_us == 0.2
    with pytest.raises(FrozenInstanceError):
        shape.rise_us = 1
    actual = render_waveform(
        Observation(1, 1, (Hit(1, 0, "T0:L", 2),)),
        [0.05, 0.1, 0.3], detector_id="T0:L",
    )
    np.testing.assert_allclose(actual, [1, 2, 2 / math.e], rtol=1e-14)


@pytest.mark.parametrize("field", ["rise_us", "decay_us"])
@pytest.mark.parametrize("value", [0, -1, math.nan, math.inf, -math.inf])
def test_invalid_shape_quantities(field, value):
    with pytest.raises(ValueError):
        PulseShape(**{field: value})


@pytest.mark.parametrize("field", ["rise_us", "decay_us"])
@pytest.mark.parametrize("value", [True, "0.2", np.float32(0.2)])
def test_invalid_shape_types(field, value):
    with pytest.raises(TypeError):
        PulseShape(**{field: value})


@pytest.mark.parametrize(
    "times",
    [
        [[0, 1]], 0.5, [-0.1], [2], [3], [1, 0], [1, 1],
        [math.nan], [math.inf], [-math.inf],
    ],
)
def test_invalid_sample_times(times):
    with pytest.raises(ValueError):
        render_waveform(Observation(1, 2), times, detector_id="T0:L")


@pytest.mark.parametrize("times", [["1"], [True], [1 + 0j], [None]])
def test_nonreal_sample_times(times):
    with pytest.raises(TypeError):
        render_waveform(Observation(1, 2), times, detector_id="T0:L")


@pytest.mark.parametrize("dtype", [np.int64, np.uint8, np.float32])
def test_integer_and_float32_sample_times_are_accepted(dtype):
    observation = Observation(1, 4, (Hit(1, 1, "T0:L", 2),))
    times = np.array([0, 1, 2], dtype=dtype)
    actual = render_waveform(
        observation, times, detector_id="T0:L", shape=SHAPE
    )
    np.testing.assert_allclose(
        actual, [0, 0, 2 / math.e**2], rtol=1e-14, atol=0
    )
    assert actual.dtype == np.float64
    assert not np.shares_memory(actual, times)


def test_timedelta_sample_times_are_rejected():
    times = np.array([0, 1], dtype="timedelta64[us]")
    with pytest.raises(TypeError):
        render_waveform(Observation(1, 2), times, detector_id="T0:L")


def test_last_representable_time_inside_observation():
    times = np.array([0, np.nextafter(2.0, 0.0)])
    result = render_waveform(Observation(1, 2), times, detector_id="T0:L")
    np.testing.assert_array_equal(result, [0, 0])


def test_invalid_arguments_even_with_empty_time_axis():
    with pytest.raises(TypeError):
        render_waveform((), [], detector_id="T0:L")
    with pytest.raises(TypeError):
        render_waveform(Observation(1, 0), [], detector_id="T0:L", shape=None)
    with pytest.raises(ValueError):
        render_waveform(Observation(1, 0), [], detector_id="T0:X")


def test_overlapping_pulses_reject_nonfinite_sum():
    observation = Observation(
        1, 2,
        (Hit(1, 0, "T0:L", 1e308), Hit(2, 0, "T0:L", 1e308)),
    )
    with pytest.raises(ValueError):
        render_waveform(observation, [0.5], detector_id="T0:L", shape=SHAPE)


def test_large_decay_ratio_yields_zero_not_nan():
    shape = PulseShape(rise_us=0.5, decay_us=1e-308)
    observation = Observation(1, 101, (Hit(1, 0, "T0:L", 2),))
    actual = render_waveform(
        observation, [0, 0.5, 100], detector_id="T0:L", shape=shape
    )
    np.testing.assert_array_equal(actual, [0, 2, 0])
