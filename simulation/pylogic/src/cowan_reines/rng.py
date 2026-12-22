"""Explicit, reproducible random streams for the idealized model."""

from enum import IntEnum

import numpy as np

from .models import validate_id

MAX_SEED_WORD = 2**32 - 1


class StreamId(IntEnum):
    """Stable stream IDs; never renumber existing streams."""

    SIGNAL_COUNT = 1
    SIGNAL_TIME = 2
    SIGNAL_DELAY = 3
    SIGNAL_PROMPT_ENERGY = 4
    SIGNAL_DELAYED_ENERGY = 5
    BACKGROUND_PROMPT_COUNT = 6
    BACKGROUND_PROMPT_TIME = 7
    BACKGROUND_PROMPT_ENERGY = 8
    BACKGROUND_DELAYED_COUNT = 9
    BACKGROUND_DELAYED_TIME = 10
    BACKGROUND_DELAYED_ENERGY = 11
    HIT_ID_ASSIGNMENT = 12
    # Correlated prompt-delayed backgrounds (E09). Each source has its own stream key.
    CORRELATED_COUNT = 13
    CORRELATED_TIME = 14
    CORRELATED_DELAY = 15
    CORRELATED_PROMPT_ENERGY = 16
    CORRELATED_DELAYED_ENERGY = 17
    # Inverse beta decay primaries (E07). Event count and times reuse SIGNAL_COUNT
    # and SIGNAL_TIME.
    IBD_NEUTRINO_ENERGY = 18
    IBD_POSITRON_DIRECTION = 19
    IBD_VERTEX = 20


def seed_material(seed: int, experiment_id: int, stream_id: StreamId) -> list[int]:
    """Return the exact PCG64 initialization material for metadata."""
    validate_id(seed, "seed")
    validate_id(experiment_id, "experiment_id")
    if experiment_id == 0:
        raise ValueError("experiment_id must be positive")
    # SeedSequence expands larger integers into multiple 32-bit words.
    # Restrict each field to one word to avoid ambiguous entropy encoding.
    if seed > MAX_SEED_WORD or experiment_id > MAX_SEED_WORD:
        raise ValueError("seed and experiment_id must fit in 32 bits")
    if not isinstance(stream_id, StreamId):
        raise TypeError("stream_id must be a StreamId")
    return [seed, experiment_id, int(stream_id)]


def make_rng(seed: int, experiment_id: int, stream_id: StreamId) -> np.random.Generator:
    """Construct a fresh independent stream without global random state."""
    sequence = np.random.SeedSequence(seed_material(seed, experiment_id, stream_id))
    return np.random.Generator(np.random.PCG64(sequence))
