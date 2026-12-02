"""Connect real generators to the selection API using observations alone."""

from collections import defaultdict

import pytest

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import (
    generate_continuous,
    generate_independent,
    generate_truth_only,
)
from cowan_reines.models import Pair

SEED = 42
WINDOWS_US = (0, 1, 2, 4, 8, 16, 32)


def _reference_pairs(candidates, window_us):
    """Scan all unused delayed candidates per prompt as a small test oracle."""
    used = set()
    result = []
    prompts = sorted(
        (c for c in candidates if c.classification == "prompt"),
        key=lambda c: (c.time_us, c.candidate_id),
    )
    for prompt in prompts:
        eligible = [
            c for c in candidates
            if c.classification == "delayed"
            and c.triad_id == prompt.triad_id
            and c.candidate_id not in used
            and 0 < c.time_us - prompt.time_us <= window_us
        ]
        if eligible:
            delayed = min(eligible, key=lambda c: (c.time_us, c.candidate_id))
            used.add(delayed.candidate_id)
            result.append(Pair(
                prompt.candidate_id,
                delayed.candidate_id,
                delayed.time_us - prompt.time_us,
            ))
    return tuple(result)


def _check_generated_candidates(observation, triad_ids):
    """Verify hit coverage and references for generated observations."""
    candidates = build_candidates(
        observation.hits, duration_us=observation.duration_us,
        triad_ids=triad_ids,
    )
    # The ideal generator always emits both sides of any observed stage.
    # Group independently by detector and time to check the exact ID pairing.
    groups = defaultdict(list)
    for hit in observation.hits:
        groups[hit.time_us, hit.detector_id].append(hit.hit_id)

    found = set()
    hits_by_id = {hit.hit_id: hit for hit in observation.hits}
    for candidate in candidates:
        left_id, right_id = candidate.candidate_id
        assert not found.intersection(candidate.candidate_id)
        found.update(candidate.candidate_id)
        left, right = hits_by_id[left_id], hits_by_id[right_id]
        assert left.detector_id == f"{candidate.triad_id}:L"
        assert right.detector_id == f"{candidate.triad_id}:R"
        assert left.time_us == right.time_us == candidate.time_us
        assert candidate.energy_left_mev == left.energy_mev
        assert candidate.energy_right_mev == right.energy_mev
        assert candidate.energy_sum_mev == left.energy_mev + right.energy_mev
        left_ids = sorted(groups[candidate.time_us, left.detector_id])
        right_ids = sorted(groups[candidate.time_us, right.detector_id])
        assert left_ids.index(left_id) == right_ids.index(right_id)
        # These tests use the default synthetic generation and energy cuts.
        if (
            0.15 <= left.energy_mev <= 0.50
            and 0.15 <= right.energy_mev <= 0.50
        ):
            expected = "prompt"
        elif (
            left.energy_mev > 0 and right.energy_mev > 0
            and 3 <= left.energy_mev + right.energy_mev <= 11
        ):
            expected = "delayed"
        else:
            expected = "rejected"
        assert candidate.classification == expected
    assert found == set(hits_by_id)
    assert candidates == build_candidates(
        reversed(observation.hits), duration_us=observation.duration_us,
        triad_ids=triad_ids,
    )
    return candidates


def _check_window_sweep(candidates):
    """Check each window against the scan oracle with the same candidates."""
    snapshot = tuple(
        (c.candidate_id, c.triad_id, c.time_us,
         c.energy_left_mev, c.energy_right_mev, c.classification)
        for c in candidates
    )
    results = {}
    for window in WINDOWS_US:
        pairs = pair_candidates(candidates, window_us=window)
        assert pairs == _reference_pairs(candidates, window)
        refs = {c.candidate_id: c for c in candidates}
        used = set()
        for pair in pairs:
            prompt = refs[pair.prompt_candidate_id]
            delayed = refs[pair.delayed_candidate_id]
            assert prompt.classification == "prompt"
            assert delayed.classification == "delayed"
            assert prompt.triad_id == delayed.triad_id
            assert pair.delta_t_us == delayed.time_us - prompt.time_us
            assert 0 < pair.delta_t_us <= window
            for candidate in (prompt, delayed):
                assert not used.intersection(candidate.candidate_id)
                used.update(candidate.candidate_id)
        results[window] = pairs

    assert pair_candidates(candidates, window_us=4) == results[4]
    assert pair_candidates(reversed(candidates), window_us=4) == results[4]
    assert snapshot == tuple(
        (c.candidate_id, c.triad_id, c.time_us,
         c.energy_left_mev, c.energy_right_mev, c.classification)
        for c in candidates
    )
    return results


@pytest.mark.parametrize(
    "config, experiment_id",
    [
        (GenerationConfig(signal_rate_hz=20_000), 4),
        (GenerationConfig(prompt_rate_hz=20_000, delayed_rate_hz=20_000), 2),
        (GenerationConfig(
            signal_rate_hz=5_000,
            prompt_rate_hz=20_000,
            delayed_rate_hz=20_000,
        ), 4),
    ],
    ids=["signal-only", "background-only", "mixed"],
)
def test_continuous_generated_observations(config, experiment_id):
    # High synthetic rates make competition observable even in a short test.
    observed, _ = generate_continuous(
        config, duration_s=0.005, seed=SEED, experiment_id=experiment_id,
        triad_id="A",
    )
    (observation,) = observed.observations
    formed = _check_generated_candidates(observation, observed.triad_ids)

    assert {c.classification for c in formed} == {"prompt", "delayed"}
    results = _check_window_sweep(formed)
    # In the background-only case, these pairs are accidental, but the
    # selector must accept them by exactly the same observation rules.
    assert results[32]


def test_independent_generated_observations_with_missing_delayed():
    observed, _ = generate_independent(
        GenerationConfig(), signal_count=32, duration_us=1,
        seed=SEED, experiment_id=3,
    )
    intervals_with_delayed = set()
    intervals_without_delayed = set()
    hit_observations = {}
    all_candidates = []
    for observation in observed.observations:
        obs_id = observation.observation_id
        for hit in observation.hits:
            assert hit.hit_id not in hit_observations
            hit_observations[hit.hit_id] = obs_id
        candidates = _check_generated_candidates(
            observation, observed.triad_ids
        )
        results = _check_window_sweep(candidates)
        all_candidates.extend(candidates)
        if len(observation.hits) == 2:
            intervals_without_delayed.add(obs_id)
            assert len(candidates) == 1
            assert candidates[0].classification == "prompt"
            assert not any(results.values())
        else:
            assert len(observation.hits) == 4
            intervals_with_delayed.add(obs_id)
            prompt, delayed = candidates
            assert prompt.classification == "prompt"
            assert delayed.classification == "delayed"
            for window, pairs in results.items():
                expected = (
                    (Pair(prompt.candidate_id, delayed.candidate_id,
                          delayed.time_us - prompt.time_us),)
                    if 0 < delayed.time_us - prompt.time_us <= window else ()
                )
                assert pairs == expected
                for pair in pairs:
                    assert {
                        hit_observations[hit_id]
                        for hit_id in (
                            *pair.prompt_candidate_id,
                            *pair.delayed_candidate_id,
                        )
                    } == {obs_id}

    assert intervals_with_delayed
    assert intervals_without_delayed
    # Flattening valid run-wide candidate IDs is not a safe per-interval call:
    # this fixed input actually permits cross-interval matches if partitioning
    # is skipped. No generator truth is needed to check interval identity.
    assert any(
        hit_observations[pair.prompt_candidate_id[0]]
        != hit_observations[pair.delayed_candidate_id[0]]
        for pair in pair_candidates(all_candidates, window_us=32)
    )


@pytest.mark.parametrize("duration_s", [0, 0.005])
def test_empty_generated_continuous_observations(duration_s):
    observed, _ = generate_continuous(
        GenerationConfig(), duration_s=duration_s,
        seed=SEED, experiment_id=2,
    )
    (observation,) = observed.observations
    formed = _check_generated_candidates(observation, observed.triad_ids)
    assert formed == ()
    assert not any(_check_window_sweep(formed).values())


def test_truth_only_generator_has_no_observation_to_select():
    observed, _ = generate_truth_only(
        GenerationConfig(), signal_count=8, seed=SEED, experiment_id=1,
    )
    assert observed.observations == ()
