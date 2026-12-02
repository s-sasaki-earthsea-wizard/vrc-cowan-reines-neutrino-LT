"""Normalize trusted NumPy integer scalars at the generation boundary."""

import numpy as np

from .models import validate_id


def normalize_id(value: int | np.integer) -> int:
    """Convert an integer scalar without coercing floats or booleans."""
    if type(value) is int or (
        isinstance(value, np.integer) and value.dtype.kind in ("i", "u")
    ):
        return validate_id(int(value), "identifier")
    raise TypeError("Identifier must be a Python or NumPy integer")
