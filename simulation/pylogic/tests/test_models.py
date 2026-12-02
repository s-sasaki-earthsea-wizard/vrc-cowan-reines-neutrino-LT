"""Deterministic common data validation and normalization tests."""

import math
from dataclasses import FrozenInstanceError, fields

import numpy as np
import pytest

from cowan_reines.adapters import normalize_id
from cowan_reines.models import (
    MAX_ID,
    Candidate,
    EventTruth,
    Hit,
    HitTruth,
    Observation,
    ObservationDataset,
    Pair,
    TruthDataset,
    validate_truth,
)


@pytest.mark.parametrize("value", [0, MAX_ID, np.int64(10), np.uint64(10)])
def test_normalize_id(value):
    result = normalize_id(value)
    assert type(result) is int
    assert result == int(value)


@pytest.mark.parametrize(
    "value",
    [True, np.bool_(True), 1.0, np.float64(1.0), 1.5, "1", None,
     np.timedelta64(1, "ns"), np.array(1), -1, np.int64(-1),
     MAX_ID + 1, np.uint64(2**63)],
)
def test_normalize_rejects_invalid_ids(value):
    with pytest.raises((TypeError, ValueError)):
        normalize_id(value)


@pytest.mark.parametrize("bad_id", [True, 1.0, np.int64(1), -1, MAX_ID + 1])
def test_hit_requires_canonical_id(bad_id):
    with pytest.raises((TypeError, ValueError)):
        Hit(bad_id, 1.0, "T0:L", 0.3)


def test_hit_has_only_observation_fields_and_is_immutable():
    hit = Hit(1, -0.0, "T0:L", 0)
    assert {field.name for field in fields(Hit)} == {
        "hit_id", "time_us", "detector_id", "energy_mev"
    }
    assert hit.time_us == hit.energy_mev == 0.0
    assert math.copysign(1.0, hit.time_us) == 1.0
    with pytest.raises(FrozenInstanceError):
        hit.hit_id = 2


@pytest.mark.parametrize("bad_value", [True, "1", -1, math.nan, math.inf, -math.inf])
def test_invalid_hit_quantities(bad_value):
    with pytest.raises((TypeError, ValueError)):
        Hit(1, bad_value, "T0:L", 0.3)
    with pytest.raises((TypeError, ValueError)):
        Hit(1, 0, "T0:L", bad_value)


@pytest.mark.parametrize("detector_id", ["T0:M", "L", "T0:L:R", ":L", "α:L"])
def test_invalid_detector(detector_id):
    with pytest.raises(ValueError):
        Hit(1, 0, detector_id, 0.3)


def test_observations_validate_local_and_run_wide_ids():
    first = Hit(1, 0, "T0:L", 0.3)
    other = Hit(1, 1, "T0:R", 0.3)
    with pytest.raises(ValueError, match="Duplicate hit_id"):
        Observation(0, 2, (first, first))
    with pytest.raises(ValueError, match="Duplicate hit_id"):
        Observation(0, 2, (first, other))
    one = Observation(0, 2, (first,))
    two = Observation(1, 2, (other,))
    with pytest.raises(ValueError, match="Duplicate run-wide hit_id"):
        ObservationDataset((one, two), observation_mode="independent")
    with pytest.raises(ValueError, match="Duplicate observation_id"):
        ObservationDataset((one, one), observation_mode="independent")
    # Separate runs have independent ID namespaces.
    assert ObservationDataset((one,)).observations == (one,)
    assert ObservationDataset((two,)).observations == (two,)


def test_observation_is_half_open():
    hit = Hit(1, math.nextafter(2.0, 0.0), "T0:L", 0.3)
    assert Observation(0, 2, (hit,)).hits == (hit,)
    with pytest.raises(ValueError, match="outside observation"):
        Observation(0, 2, (Hit(1, 2, "T0:L", 0.3),))
    with pytest.raises(ValueError):
        Observation(0, 0, (Hit(1, 0, "T0:L", 0.3),))
    assert Observation(0, 0).hits == ()


def test_registered_triads_and_observation_modes():
    observation = Observation(0, 2, (Hit(1, 0, "T1:L", 0.3),))
    with pytest.raises(ValueError, match="Unregistered detector"):
        ObservationDataset((observation,))
    with pytest.raises(ValueError, match="Duplicate triad"):
        ObservationDataset((observation,), triad_ids=("T1", "T1"))
    assert ObservationDataset((observation,), ("T1",))
    assert ObservationDataset((), observation_mode="truth_only")
    for mode in ("continuous", "independent", "invalid"):
        with pytest.raises(ValueError):
            ObservationDataset((), observation_mode=mode)
    with pytest.raises(ValueError):
        ObservationDataset((observation,), observation_mode="truth_only")


def test_candidate_and_pair_validate_ids_and_recorded_values():
    candidate = Candidate((2, 1), "T0", 0, 0.3, 0.3, "prompt")
    assert candidate.energy_sum_mev == 0.6
    assert candidate.candidate_id == (2, 1)
    assert Pair((2, 1), (3, 4), 4).delta_t_us == 4.0
    with pytest.raises(ValueError):
        Candidate((2, 2), "T0", 0, 0.3, 0.3, "prompt")
    with pytest.raises(ValueError):
        Candidate((2, 1), "T0", 0, 1e308, 1e308, "rejected")
    with pytest.raises(ValueError):
        Pair((2, 1), (1, 3), 4)
    with pytest.raises(ValueError):
        Pair((2, 1), (3, 4), 0)


@pytest.fixture
def observed():
    return ObservationDataset(
        (
            Observation(0, 4, (Hit(1, 0, "T0:L", 0.3),)),
            Observation(1, 4, (Hit(2, 0, "T0:R", 0.3),)),
        ),
        observation_mode="independent",
    )


@pytest.fixture
def events():
    return (
        EventTruth(1, 0, "signal", 0, generated_delay_us=5),
        EventTruth(2, 1, "background", 0, background_stage="prompt"),
        EventTruth(3, 0, "signal", 1, generated_delay_us=9),
    )


def test_complete_truth_keeps_unobserved_events(observed, events):
    truth = TruthDataset(events, (HitTruth(1, 1, "prompt"), HitTruth(2, 2, "prompt")))
    validate_truth(observed, truth)
    assert len(truth.events) == 3
    assert not hasattr(observed, "events")
    assert not hasattr(observed, "hit_truth")


@pytest.mark.parametrize("rows", [
    (HitTruth(9, 1, "prompt"),),
    (HitTruth(1, 99, "prompt"),),
    (HitTruth(1, 2, "prompt"),),
    (HitTruth(2, 2, "delayed"),),
    (HitTruth(1, 1, "prompt"), HitTruth(1, 1, "prompt")),
])
def test_invalid_truth_references(observed, events, rows):
    with pytest.raises(ValueError):
        validate_truth(observed, TruthDataset(events, rows, "incomplete"))


def test_incomplete_truth_not_mistaken_for_complete(observed, events):
    row = HitTruth(1, 1, "prompt")
    validate_truth(observed, TruthDataset(events, (row,), "incomplete"))
    with pytest.raises(ValueError, match="cover every observed hit"):
        validate_truth(observed, TruthDataset(events, (row,)))


def test_truth_event_constraints(observed, events):
    with pytest.raises(ValueError, match="Duplicate event_id"):
        validate_truth(observed, TruthDataset(events + (events[0],), (), "incomplete"))
    with pytest.raises(ValueError, match="outside observation"):
        validate_truth(observed, TruthDataset((EventTruth(9, 0, "signal", 4),), (), "incomplete"))
    with pytest.raises(ValueError, match="Unknown event observation"):
        validate_truth(observed, TruthDataset((EventTruth(9, 9, "signal", 0),), (), "incomplete"))
    with pytest.raises(ValueError):
        EventTruth(9, 0, "background", 0)
    with pytest.raises(ValueError):
        EventTruth(9, 0, "signal", 0, generated_delay_us=0)
    with pytest.raises(ValueError):
        EventTruth(9, 0, "signal", 0, capture_status="captured")


@pytest.mark.parametrize("kwargs, message", [
    ({"origin": "signal", "background_stage": "prompt"},
     "Non-background event cannot have a background stage"),
    ({"origin": "background", "background_stage": "prompt",
      "generated_delay_us": 1},
     "Generated delay is only applicable to signal events"),
])
def test_event_truth_rejects_inapplicable_fields(kwargs, message):
    with pytest.raises(ValueError, match=message):
        EventTruth(9, 0, event_time_us=0, **kwargs)


def test_candidate_rejects_unknown_classification():
    with pytest.raises(ValueError, match="Invalid candidate classification"):
        Candidate((2, 1), "T0", 0, 0.3, 0.3, "signal")


def test_triad_ids_reject_single_string():
    with pytest.raises(TypeError, match="collection of triad IDs"):
        ObservationDataset((), triad_ids="T0", observation_mode="truth_only")


def test_duplicate_source_event_id(observed):
    events = (
        EventTruth(1, 0, "calibration", 0, source_event_id=7),
        EventTruth(2, 1, "calibration", 0, source_event_id=7),
    )
    with pytest.raises(ValueError, match="Duplicate source_event_id"):
        validate_truth(observed, TruthDataset(events, (), "incomplete"))


def test_truth_only_data_has_no_observation():
    observed = ObservationDataset((), observation_mode="truth_only")
    event = EventTruth(0, None, "signal", None, generated_delay_us=4)
    validate_truth(observed, TruthDataset((event,), ()))
    with pytest.raises(ValueError):
        validate_truth(observed, TruthDataset((EventTruth(0, 0, "signal", 0),), ()))
