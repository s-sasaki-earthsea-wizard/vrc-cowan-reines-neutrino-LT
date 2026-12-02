"""Immutable generation and selection settings for the idealized model."""

from dataclasses import dataclass, field

from .models import validate_quantity


def _validate_range(lower: float, upper: float, name: str) -> None:
    if lower > upper:
        raise ValueError(f"Invalid {name} range")


@dataclass(frozen=True, slots=True)
class EnergyCuts:
    """Observation-only energy conditions from M0-02 section 4.2."""

    prompt_min_mev: float = 0.15
    prompt_max_mev: float = 0.50
    delayed_sum_min_mev: float = 3.0
    delayed_sum_max_mev: float = 11.0
    delayed_each_positive: bool = field(default=True, init=False)

    def __post_init__(self) -> None:
        for name in (
            "prompt_min_mev", "prompt_max_mev",
            "delayed_sum_min_mev", "delayed_sum_max_mev",
        ):
            object.__setattr__(self, name, validate_quantity(getattr(self, name), name))
        _validate_range(self.prompt_min_mev, self.prompt_max_mev, "prompt energy")
        _validate_range(
            self.delayed_sum_min_mev, self.delayed_sum_max_mev, "delayed energy"
        )
        # Validate separation in the same binary64 sum used for candidates.
        prompt_low = 2 * self.prompt_min_mev
        prompt_high = 2 * self.prompt_max_mev
        if (
            self.prompt_max_mev > 0
            and self.delayed_sum_max_mev > 0
            and prompt_high >= self.delayed_sum_min_mev
            and prompt_low <= self.delayed_sum_max_mev
        ):
            raise ValueError("Prompt and delayed energy conditions overlap")


@dataclass(frozen=True, slots=True)
class GenerationConfig:
    """Synthetic generation parameters, distinct from selection cuts."""

    tau_us: float = 4.0
    signal_rate_hz: float = 0.0
    prompt_rate_hz: float = 0.0
    delayed_rate_hz: float = 0.0
    prompt_energy_min_mev: float = 0.2
    prompt_energy_max_mev: float = 0.4
    delayed_energy_min_mev: float = 4.0
    delayed_energy_max_mev: float = 6.0

    def __post_init__(self) -> None:
        for name in self.__dataclass_fields__:
            object.__setattr__(
                self, name,
                validate_quantity(
                    getattr(self, name), name, positive=name == "tau_us"
                ),
            )
        _validate_range(
            self.prompt_energy_min_mev, self.prompt_energy_max_mev,
            "prompt generation energy",
        )
        _validate_range(
            self.delayed_energy_min_mev, self.delayed_energy_max_mev,
            "delayed generation energy",
        )


def validate_window(window_us: float) -> float:
    """Validate a non-negative coincidence window in microseconds."""
    return validate_quantity(window_us, "window_us")
