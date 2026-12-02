"""Deterministic selection contract tests, drafted before implementation."""

import math
from dataclasses import fields

import pytest


@pytest.fixture
def selection_api():
    """Load the proposed M1-02/M1-04 API once it is implemented."""
    from cowan_reines.models import Hit
    from cowan_reines.coincidence import build_candidates, pair_candidates

    return Hit, build_candidates, pair_candidates


def hit_rows(ids, time_us, energies=(0.3, 0.3), triad="T0"):
    """Create two observation-only hit rows, in L/R order."""
    return [
        (ids[0], time_us, f"{triad}:L", energies[0]),
        (ids[1], time_us, f"{triad}:R", energies[1]),
    ]


def delayed_rows(ids, time_us, triad="T0"):
    """Create two hits satisfying the delayed energy conditions."""
    return hit_rows(ids, time_us, (2.5, 2.5), triad)


def candidates(api, rows, duration_us=16.0, triad_ids=("T0", "T1")):
    """Build candidates for a single independent observation."""
    hit, build_candidates, _ = api
    return build_candidates(
        [hit(*row) for row in rows],
        duration_us=duration_us,
        triad_ids=triad_ids,
    )


def selected(api, rows, window_us=3.0):
    """Return accepted pairs as candidate IDs and recorded delays."""
    _, _, pair_candidates = api
    formed = candidates(api, rows)
    return pair_keys(pair_candidates(formed, window_us=window_us))


def pair_keys(pairs):
    """Project pairs onto the fields defined by the data contract."""
    return [
        (p.prompt_candidate_id, p.delayed_candidate_id, p.delta_t_us)
        for p in pairs
    ]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [(1, 0.0, "T0:L", 0.3)],
        [(1, 0.0, "T0:R", 0.3)],
        [(1, 0.0, "T0:L", 0.3), (2, 0.0, "T1:R", 0.3)],
        [
            (1, 0.0, "T0:L", 0.3),
            (2, math.nextafter(0.0, math.inf), "T0:R", 0.3),
        ],
    ],
    ids=[
        "empty", "left-only", "right-only", "cross-triad", "not-simultaneous"
    ],
)
def test_no_two_sided_candidate(selection_api, rows):
    assert list(candidates(selection_api, rows)) == []
    assert selected(selection_api, rows) == []


@pytest.mark.parametrize(
    "energies, classification",
    [
        ((0.15, 0.15), "prompt"),
        ((0.50, 0.50), "prompt"),
        ((math.nextafter(0.15, 0.0), 0.3), "rejected"),
        ((0.3, math.nextafter(0.15, 0.0)), "rejected"),
        ((math.nextafter(0.50, math.inf), 0.3), "rejected"),
        ((0.3, math.nextafter(0.50, math.inf)), "rejected"),
        ((1.5, 1.5), "delayed"),
        ((5.5, 5.5), "delayed"),
        ((math.nextafter(1.5, 0.0),) * 2, "rejected"),
        ((math.nextafter(5.5, math.inf),) * 2, "rejected"),
        ((0.0, 4.0), "rejected"),
        ((4.0, 0.0), "rejected"),
        ((math.nextafter(0.0, math.inf), 4.0), "delayed"),
        ((0.0, 0.0), "rejected"),
    ],
)
def test_energy_boundaries(selection_api, energies, classification):
    (candidate,) = candidates(selection_api, hit_rows((14, 8), 1.0, energies))
    assert candidate.candidate_id == (14, 8)
    assert candidate.triad_id == "T0"
    assert candidate.time_us == 1.0
    assert candidate.energy_left_mev == energies[0]
    assert candidate.energy_right_mev == energies[1]
    assert candidate.energy_sum_mev == sum(energies)
    assert candidate.classification == classification


@pytest.mark.parametrize(
    "prompt_time, delayed_time, window_us, accepted",
    [
        (0.0, 0.0, 3.0, False),
        (0.0, math.nextafter(0.0, math.inf), 3.0, True),
        (0.0, math.nextafter(3.0, 0.0), 3.0, True),
        (0.0, 3.0, 3.0, True),
        (0.0, math.nextafter(3.0, math.inf), 3.0, False),
        (1.0, math.nextafter(1.0, 0.0), 3.0, False),
        (1.0, 2.0, 0.0, False),
    ],
)
def test_time_window_boundaries(
    selection_api, prompt_time, delayed_time, window_us, accepted
):
    rows = hit_rows((1, 2), prompt_time) + delayed_rows((3, 4), delayed_time)
    expected = (
        [((1, 2), (3, 4), delayed_time - prompt_time)] if accepted else []
    )
    assert selected(selection_api, rows, window_us) == expected


@pytest.mark.parametrize(
    "prompt_time, delayed_time, window_us, accepted",
    [
        # 0.1 + 0.2 rounds up to 0.30000000000000004, but the recorded
        # difference is 0.20000000000000004 > W.
        (0.1, 0.1 + 0.2, 0.2, False),
        # 0.18 + 0.81 rounds down to 0.99, but the recorded difference
        # 0.9900000000000001 - 0.18 equals W exactly.
        (0.18, 0.9900000000000001, 0.81, True),
    ],
    ids=["sum-rounds-up", "sum-rounds-down"],
)
def test_window_uses_recorded_difference(
    selection_api, prompt_time, delayed_time, window_us, accepted
):
    """Compare t_d - t_p with W, not t_d with the rounded t_p + W."""
    rows = hit_rows((1, 2), prompt_time) + delayed_rows((3, 4), delayed_time)
    expected = (
        [((1, 2), (3, 4), delayed_time - prompt_time)] if accepted else []
    )
    assert selected(selection_api, rows, window_us) == expected


@pytest.mark.parametrize(
    "window_us", [-1.0, math.nan, math.inf, -math.inf, "3"]
)
def test_invalid_window(selection_api, window_us):
    with pytest.raises((TypeError, ValueError)):
        selected(selection_api, [], window_us)


def test_numeric_id_order_and_no_energy_rematching(selection_api):
    rows = [
        (10, 0.0, "T0:L", 2.5),
        (8, 0.0, "T0:R", 0.3),
        (2, 0.0, "T0:L", 0.3),
        (3, 0.0, "T0:R", 2.5),
        (30, 0.0, "T0:L", 0.3),
    ]
    result = candidates(selection_api, rows)
    assert {c.candidate_id: c.classification for c in result} == {
        (2, 3): "rejected",
        (10, 8): "rejected",
    }
    assert selected(selection_api, rows) == []


@pytest.mark.parametrize("reverse", [False, True])
def test_multiple_events_and_input_order(selection_api, reverse):
    rows = (
        hit_rows((1, 2), 0.0)
        + hit_rows((3, 4), 1.0)
        + delayed_rows((5, 6), 2.0)
        + delayed_rows((7, 8), 3.0)
    )
    if reverse:
        rows.reverse()
    assert selected(selection_api, rows) == [
        ((1, 2), (5, 6), 2.0),
        ((3, 4), (7, 8), 2.0),
    ]


def test_competing_prompt_candidates_do_not_reuse_delayed(selection_api):
    rows = (
        hit_rows((1, 2), 0.0)
        + hit_rows((3, 4), 1.0)
        + delayed_rows((5, 6), 2.0)
    )
    assert selected(selection_api, rows) == [((1, 2), (5, 6), 2.0)]


def test_competing_delayed_candidates_do_not_reuse_prompt(selection_api):
    rows = (
        hit_rows((1, 2), 0.0)
        + delayed_rows((3, 4), 1.0)
        + delayed_rows((5, 6), 2.0)
    )
    assert selected(selection_api, rows) == [((1, 2), (3, 4), 1.0)]


def test_simultaneous_candidates_break_ties_by_numeric_id(selection_api):
    rows = (
        hit_rows((10, 11), 0.0)
        + hit_rows((2, 3), 0.0)
        + delayed_rows((30, 31), 2.0)
        + delayed_rows((4, 5), 2.0)
    )
    assert selected(selection_api, rows) == [
        ((2, 3), (4, 5), 2.0),
        ((10, 11), (30, 31), 2.0),
    ]


def test_skip_zero_delay_and_select_later_candidate(selection_api):
    rows = (
        hit_rows((1, 2), 0.0)
        + delayed_rows((3, 4), 0.0)
        + delayed_rows((5, 6), 3.0)
    )
    assert selected(selection_api, rows) == [((1, 2), (5, 6), 3.0)]


def test_pairing_requires_same_triad(selection_api):
    rows = (
        hit_rows((1, 2), 0.0, triad="T0")
        + delayed_rows((3, 4), 1.0, triad="T1")
        + delayed_rows((5, 6), 2.0, triad="T0")
    )
    assert selected(selection_api, rows) == [((1, 2), (5, 6), 2.0)]


def test_pairs_follow_global_prompt_order_across_triads(selection_api):
    """Return pairs in global (time_us, candidate_id) prompt order.

    The T1 prompt at 0.0 precedes all T0 prompts, so grouping the output
    by triad changes the order. At 1.0, (2, 10) < (3, 1) only when
    candidate IDs compare the left hit ID first.
    """
    rows = (
        hit_rows((7, 8), 0.0, triad="T1")
        + delayed_rows((40, 41), 0.5, triad="T1")
        + hit_rows((2, 10), 1.0, triad="T0")
        + delayed_rows((20, 21), 2.0, triad="T0")
        + hit_rows((3, 1), 1.0, triad="T1")
        + delayed_rows((30, 31), 2.0, triad="T1")
    )
    assert selected(selection_api, rows) == [
        ((7, 8), (40, 41), 0.5),
        ((2, 10), (20, 21), 1.0),
        ((3, 1), (30, 31), 1.0),
    ]


def test_energy_rejected_candidates_are_not_paired(selection_api):
    rows = (
        hit_rows((1, 2), 0.0, (0.6, 0.3))
        + hit_rows((3, 4), 1.0)
        + hit_rows((5, 6), 2.0, (0.0, 5.0))
        + delayed_rows((7, 8), 3.0)
    )
    assert selected(selection_api, rows) == [((3, 4), (7, 8), 2.0)]


@pytest.mark.parametrize(
    "rows",
    [
        hit_rows((1, 2), 0.0),
        delayed_rows((3, 4), 2.0),
        hit_rows((1, 2), 0.0) + [(3, 2.0, "T0:L", 2.5)],
        [(1, 0.0, "T0:R", 0.3)] + delayed_rows((3, 4), 2.0),
    ],
    ids=["prompt-only", "delayed-only", "missing-delayed", "missing-prompt"],
)
def test_missing_signal_hits(selection_api, rows):
    assert selected(selection_api, rows) == []


def test_reselection_starts_with_unused_candidates(selection_api):
    rows = (
        hit_rows((1, 2), 0.0)
        + hit_rows((3, 4), 1.0)
        + delayed_rows((5, 6), 2.0)
    )
    _, _, pair_candidates = selection_api
    formed = candidates(selection_api, rows)
    narrow = pair_keys(pair_candidates(formed, window_us=1.0))
    wide = pair_keys(pair_candidates(formed, window_us=3.0))
    narrow_again = pair_keys(pair_candidates(formed, window_us=1.0))
    assert narrow == narrow_again == [((3, 4), (5, 6), 1.0)]
    assert wide == [((1, 2), (5, 6), 2.0)]


def test_independent_observations_are_selected_separately(selection_api):
    prompt_observation = hit_rows((1, 2), 0.0)
    delayed_observation = delayed_rows((3, 4), 2.0)
    assert selected(selection_api, prompt_observation) == []
    assert selected(selection_api, delayed_observation) == []
    # The selector cannot tell observations apart; the caller must split
    # them, because the same hits in one call would form a pair.
    assert selected(
        selection_api, prompt_observation + delayed_observation
    ) == [((1, 2), (3, 4), 2.0)]


def test_background_only_pair_needs_no_truth(selection_api):
    # These are two unrelated background candidates, not one signal event.
    rows = hit_rows((19, 7), 1.0) + delayed_rows((29, 8), 2.0)
    hit, _, _ = selection_api
    assert {f.name for f in fields(hit)} == {
        "hit_id", "time_us", "detector_id", "energy_mev"
    }
    assert selected(selection_api, rows) == [((19, 7), (29, 8), 1.0)]


@pytest.mark.parametrize(
    "rows",
    [
        hit_rows((1, 2), 0.0) + delayed_rows((1, 3), 2.0),
        # An identical row must not be silently deduplicated.
        hit_rows((1, 2), 0.0) + hit_rows((1, 2), 0.0)[:1],
    ],
    ids=["different-content", "identical-row"],
)
def test_duplicate_hit_id_is_invalid(selection_api, rows):
    with pytest.raises((TypeError, ValueError)):
        candidates(selection_api, rows)


@pytest.mark.parametrize(
    "row",
    [
        (-1, 1.0, "T0:L", 0.3),
        (2**53, 1.0, "T0:L", 0.3),
        (1.5, 1.0, "T0:L", 0.3),
        (1.0, 1.0, "T0:L", 0.3),
        (True, 1.0, "T0:L", 0.3),
        ("1", 1.0, "T0:L", 0.3),
        (1, -1.0, "T0:L", 0.3),
        (1, 16.0, "T0:L", 0.3),
        (1, math.nan, "T0:L", 0.3),
        (1, math.inf, "T0:L", 0.3),
        (1, "1", "T0:L", 0.3),
        (1, 1.0, "T0:L", -1.0),
        (1, 1.0, "T0:L", math.nan),
        (1, 1.0, "T0:L", -math.inf),
        (1, 1.0, "T0:L", math.inf),
        (1, 1.0, "T0:L", "0.3"),
        (1, 1.0, "T0:L", None),
        (1, 1.0, "T0:M", 0.3),
        (1, 1.0, "T2:L", 0.3),
    ],
)
def test_invalid_hit(selection_api, row):
    with pytest.raises((TypeError, ValueError)):
        candidates(selection_api, [row])


def test_negative_zero_is_zero(selection_api):
    """Treat -0.0 time and energy as valid values equal to 0.0."""
    rows = [(1, -0.0, "T0:L", -0.0), (2, 0.0, "T0:R", 4.0)]
    (candidate,) = candidates(selection_api, rows)
    assert candidate.time_us == 0.0
    # A zero-energy side fails the delayed `> 0` condition.
    assert candidate.classification == "rejected"


@pytest.mark.parametrize("duration_us", [-1.0, math.nan, math.inf])
def test_invalid_observation_duration(selection_api, duration_us):
    with pytest.raises((TypeError, ValueError)):
        candidates(selection_api, [], duration_us=duration_us)


def test_zero_duration_observation(selection_api):
    assert list(candidates(selection_api, [], duration_us=0.0)) == []
    with pytest.raises((TypeError, ValueError)):
        candidates(selection_api, hit_rows((1, 2), 0.0), duration_us=0.0)


def test_maximum_id_and_last_observable_time(selection_api):
    time_us = math.nextafter(16.0, 0.0)
    (candidate,) = candidates(
        selection_api, hit_rows((2**53 - 1, 0), time_us)
    )
    assert candidate.candidate_id == (2**53 - 1, 0)
    assert candidate.time_us == time_us


def test_custom_energy_cuts(selection_api):
    from cowan_reines.config import EnergyCuts

    hit, build_candidates, pair_candidates = selection_api
    rows = (
        hit_rows((1, 2), 0.0, (0.6, 0.8))
        + hit_rows((3, 4), 1.0, (2.0, 4.0))
        + hit_rows((5, 6), 2.0, (0.0, 6.0))
        + hit_rows((7, 8), 3.0, (0.3, 0.3))
    )
    formed = build_candidates(
        (hit(*row) for row in rows),
        duration_us=4,
        triad_ids=iter(("T0",)),
        energy_cuts=EnergyCuts(
            prompt_min_mev=0.6, prompt_max_mev=0.8,
            delayed_sum_min_mev=6, delayed_sum_max_mev=6,
        ),
    )
    assert [c.classification for c in formed] == [
        "prompt", "delayed", "rejected", "rejected"
    ]
    assert pair_keys(pair_candidates(iter(formed), window_us=1)) == [
        ((1, 2), (3, 4), 1.0)
    ]


@pytest.mark.parametrize("cuts", [None, {}, "default"])
def test_invalid_energy_cuts_with_empty_hits(selection_api, cuts):
    _, build_candidates, _ = selection_api
    with pytest.raises(TypeError):
        build_candidates([], duration_us=0, triad_ids=("T0",), energy_cuts=cuts)


@pytest.mark.parametrize("triad_ids", ["T0", ("T0", "T0"), ("bad:triad",)])
def test_invalid_detector_registration_with_empty_hits(selection_api, triad_ids):
    with pytest.raises((TypeError, ValueError)):
        candidates(selection_api, [], triad_ids=triad_ids)


def test_unregistered_one_sided_hit(selection_api):
    with pytest.raises(ValueError):
        candidates(selection_api, [(1, 0.0, "T2:L", 0.3)])


def test_invalid_hit_record(selection_api):
    _, build_candidates, _ = selection_api
    with pytest.raises(TypeError):
        build_candidates([object()], duration_us=16, triad_ids=("T0",))


def test_nonfinite_candidate_energy_sum(selection_api):
    rows = hit_rows((1, 2), 0.0, (1e308, 1e308))
    with pytest.raises(ValueError):
        candidates(selection_api, rows)


def test_candidate_order_across_triads_and_times(selection_api):
    rows = (
        hit_rows((10, 1), 1, triad="T0")
        + hit_rows((2, 9), 1, triad="T1")
        + hit_rows((15, 16), 0, triad="T1")
    )
    expected = [(15, 16), (2, 9), (10, 1)]
    for ordered in (rows, list(reversed(rows))):
        formed = candidates(selection_api, ordered)
        assert [c.candidate_id for c in formed] == expected


@pytest.mark.parametrize("window_us", [0, 3])
@pytest.mark.parametrize(
    "other_id, classification",
    [
        ((1, 2), "prompt"),
        ((1, 3), "delayed"),
        ((4, 2), "rejected"),
        ((3, 1), "prompt"),
        ((2, 4), "delayed"),
    ],
)
def test_candidate_hit_reuse_is_invalid(
    selection_api, window_us, other_id, classification
):
    from cowan_reines.models import Candidate

    _, _, pair_candidates = selection_api
    first = Candidate((1, 2), "T0", 0, 0.3, 0.3, "prompt")
    energies = {
        "prompt": (0.3, 0.3),
        "delayed": (2.5, 2.5),
        "rejected": (0.0, 0.0),
    }[classification]
    other = Candidate(other_id, "T0", 1, *energies, classification)
    with pytest.raises(ValueError):
        pair_candidates([first, other], window_us=window_us)


def test_identical_rejected_candidate_is_invalid(selection_api):
    _, _, pair_candidates = selection_api
    (candidate,) = candidates(
        selection_api, hit_rows((1, 2), 0, (0, 0))
    )
    with pytest.raises(ValueError):
        pair_candidates([candidate, candidate], window_us=0)


@pytest.mark.parametrize("window_us", [0, 3])
def test_invalid_candidate_record(selection_api, window_us):
    _, _, pair_candidates = selection_api
    with pytest.raises(TypeError):
        pair_candidates([object()], window_us=window_us)


def test_pairing_accepts_unsorted_candidates_without_mutating(selection_api):
    rows = (
        delayed_rows((7, 8), 0)
        + hit_rows((1, 2), 1)
        + hit_rows((3, 4), 4)
        + delayed_rows((5, 6), 5)
        + delayed_rows((9, 10), 6)
    )
    _, _, pair_candidates = selection_api
    formed = list(reversed(candidates(selection_api, rows)))
    snapshot = formed.copy()
    assert pair_keys(pair_candidates(formed, window_us=1)) == [
        ((3, 4), (5, 6), 1.0)
    ]
    assert formed == snapshot


def test_simultaneous_hit_pairing_sorts_sides_independently(selection_api):
    """Sort L and R by numeric ID when they arrive in opposite orders."""
    rows = [
        (10, 0.0, "T0:L", 2.5),
        (3, 0.0, "T0:R", 2.5),
        (2, 0.0, "T0:L", 0.3),
        (8, 0.0, "T0:R", 0.3),
    ]
    result = candidates(selection_api, rows)
    assert [(c.candidate_id, c.classification) for c in result] == [
        ((2, 3), "rejected"),
        ((10, 8), "rejected"),
    ]


def test_custom_energy_cuts_reject_outside_custom_bounds(selection_api):
    from cowan_reines.config import EnergyCuts

    hit, build_candidates, _ = selection_api
    rows = (
        hit_rows((1, 2), 0.0, (0.3, 0.7))
        + hit_rows((3, 4), 1.0, (0.7, 0.3))
        + hit_rows((5, 6), 2.0, (2.0, 3.0))
        + hit_rows((7, 8), 3.0, (3.0, 4.0))
    )
    formed = build_candidates(
        (hit(*row) for row in rows),
        duration_us=4,
        triad_ids=("T0",),
        energy_cuts=EnergyCuts(
            prompt_min_mev=0.6, prompt_max_mev=0.8,
            delayed_sum_min_mev=6, delayed_sum_max_mev=6,
        ),
    )
    assert [c.classification for c in formed] == [
        "rejected", "rejected", "rejected", "rejected"
    ]


def test_candidate_hit_reuse_across_triads_is_invalid(selection_api):
    from cowan_reines.models import Candidate

    _, _, pair_candidates = selection_api
    first = Candidate((1, 2), "T0", 0.0, 0.3, 0.3, "prompt")
    other = Candidate((1, 3), "T1", 1.0, 2.5, 2.5, "delayed")
    with pytest.raises(ValueError):
        pair_candidates([first, other], window_us=3.0)


def test_unsorted_simultaneous_candidates_break_ties_by_left_id_numerically(
    selection_api,
):
    """Use numeric (left, right) IDs for unsorted simultaneous inputs."""
    from cowan_reines.models import Candidate

    _, _, pair_candidates = selection_api
    # Prompt and delayed ties both oppose right-first and string ordering.
    unsorted = [
        Candidate((10, 1), "T0", 0.0, 0.3, 0.3, "prompt"),
        Candidate((2, 9), "T0", 0.0, 0.3, 0.3, "prompt"),
        Candidate((11, 4), "T0", 1.0, 2.5, 2.5, "delayed"),
        Candidate((3, 20), "T0", 1.0, 2.5, 2.5, "delayed"),
    ]
    assert pair_keys(pair_candidates(unsorted, window_us=2.0)) == [
        ((2, 9), (3, 20), 1.0),
        ((10, 1), (11, 4), 1.0),
    ]
