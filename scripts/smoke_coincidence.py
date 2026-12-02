"""Run fixed-size M1 selection smoke checks, not the M2 statistical trials."""

from collections import Counter
from time import perf_counter

from cowan_reines.coincidence import build_candidates, pair_candidates
from cowan_reines.config import GenerationConfig
from cowan_reines.decay_model import generate_continuous, generate_independent
from cowan_reines.models import ObservationDataset

SEED = 42
WINDOWS_US = (1, 2, 4, 8, 16, 32)


def _generate(experiment_id: int) -> ObservationDataset:
    """Generate the planned-size observations once and discard the truth."""
    if experiment_id == 3:
        observed, _ = generate_independent(
            GenerationConfig(), signal_count=100_000, duration_us=64,
            seed=SEED, experiment_id=experiment_id,
        )
    elif experiment_id == 2:
        observed, _ = generate_continuous(
            GenerationConfig(prompt_rate_hz=200, delayed_rate_hz=200),
            duration_s=1_000, seed=SEED, experiment_id=experiment_id,
        )
    elif experiment_id == 4:
        observed, _ = generate_continuous(
            GenerationConfig(
                signal_rate_hz=100, prompt_rate_hz=2_000, delayed_rate_hz=2_000,
            ),
            duration_s=100, seed=SEED, experiment_id=experiment_id,
        )
    else:
        raise ValueError(f"Unsupported smoke experiment: {experiment_id}")
    return observed


def _smoke(experiment_id: int) -> None:
    """Check selection invariants at scale and report elapsed call times."""
    start = perf_counter()
    observed = _generate(experiment_id)
    generation_s = perf_counter() - start
    counts = Counter()
    pair_counts = Counter()
    hit_count = 0
    formation_s = pairing_s = 0.0

    # Each interval is formed once and reused for all six windows.
    for observation in observed.observations:
        hit_count += len(observation.hits)
        tick = perf_counter()
        candidates = build_candidates(
            observation.hits, duration_us=observation.duration_us,
            triad_ids=observed.triad_ids,
        )
        formation_s += perf_counter() - tick
        counts.update(c.classification for c in candidates)
        refs = {c.candidate_id: c for c in candidates}
        hit_ids = {hit.hit_id for hit in observation.hits}
        candidate_hits = {
            hit_id for c in candidates for hit_id in c.candidate_id
        }
        # The ideal generator always emits complete observed two-sided hits.
        assert len(candidate_hits) == 2 * len(candidates)
        assert candidate_hits == hit_ids
        assert len(refs) == len(candidates)

        for window in WINDOWS_US:
            tick = perf_counter()
            pairs = pair_candidates(candidates, window_us=window)
            pairing_s += perf_counter() - tick
            pair_counts[window] += len(pairs)
            used = set()
            for pair in pairs:
                p = refs[pair.prompt_candidate_id]
                d = refs[pair.delayed_candidate_id]
                assert p.classification == "prompt"
                assert d.classification == "delayed"
                assert p.triad_id == d.triad_id
                assert pair.delta_t_us == d.time_us - p.time_us
                assert 0 < pair.delta_t_us <= window
                assert p.candidate_id not in used and d.candidate_id not in used
                used.update((p.candidate_id, d.candidate_id))

    elapsed_s = perf_counter() - start
    print(
        f"E{experiment_id:02d}: intervals={len(observed.observations)}, "
        f"hits={hit_count}, candidates={sum(counts.values())}, "
        f"prompt={counts['prompt']}, delayed={counts['delayed']}, "
        f"rejected={counts['rejected']}"
    )
    print(f"  windows_us={WINDOWS_US}")
    print(f"  pairs={tuple(pair_counts[w] for w in WINDOWS_US)}")
    print(
        f"  generation={generation_s:.3f}s, formation={formation_s:.3f}s, "
        f"pairing(all windows)={pairing_s:.3f}s, elapsed={elapsed_s:.3f}s"
    )


if __name__ == "__main__":
    for experiment_id in (2, 3, 4):
        _smoke(experiment_id)
