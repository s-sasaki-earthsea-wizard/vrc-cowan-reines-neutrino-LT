"""Pre-registered E01–E04 statistical references (M0-02 sections 6–8)."""

import math
import statistics

import numpy as np
from scipy.stats import binom, gamma

ALPHA = 0.01 / 8
TAU_US = 4.0
SEEDS = (42, 43, 44)
WINDOWS_US = (1, 2, 4, 8, 16, 32)


def exponential_statistics(delays: np.ndarray) -> dict:
    """Compute uncensored E01 statistics, including both empirical CDF sides."""
    x = np.sort(np.asarray(delays, dtype=np.float64))
    n = len(x)
    if not n or np.any(~np.isfinite(x)) or np.any(x <= 0):
        raise ValueError("Expected positive finite E01 delays")
    total = math.fsum(x)
    cdf = -np.expm1(-x / TAU_US)
    ranks = np.arange(1, n + 1) / n
    distance = float(max(np.max(ranks - cdf), np.max(cdf - (ranks - 1 / n))))
    return {
        "sample_count": n, "sum_us": total, "mean_us": total / n,
        "mean_standard_error_us": TAU_US / math.sqrt(n),
        "cdf_max_absolute_difference": distance,
    }


def exponential_judgment(stats: dict) -> dict:
    """Apply the two pooled E01 tests, not a per-seed significance test."""
    n = stats["sample_count"]
    lower, upper = gamma.ppf([ALPHA / 2, 1 - ALPHA / 2], n, scale=TAU_US)
    bound = math.sqrt(math.log(2 / ALPHA) / (2 * n))
    return {
        "alpha": ALPHA,
        "gamma_sum_prediction_us": [float(lower), float(upper)],
        "mean_pass": bool(lower <= stats["sum_us"] <= upper),
        "dkw_bound": bound,
        "cdf_pass": stats["cdf_max_absolute_difference"] <= bound,
    }


def binomial_prediction(n: int, p: float, tail: float) -> tuple[int, int]:
    """Find integer endpoints by the specified strict-tail probability rules.

    Binary search avoids ambiguity at a discrete quantile's equality boundary.
    SciPy evaluates the CDF and survival function without a normal approximation.
    """
    if n < 0 or not 0 <= p <= 1 or not 0 < tail < 0.5:
        raise ValueError("Invalid binomial prediction parameters")
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if binom.cdf(mid - 1, n, p) <= tail:
            lo = mid
        else:
            hi = mid - 1
    lower = lo
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        if binom.sf(mid, n, p) <= tail:
            hi = mid
        else:
            lo = mid + 1
    upper = lo
    return lower, upper


def e03_reference(window_us: float, n: int) -> dict:
    """Return the independent-signal probability and exact prediction range."""
    p = -math.expm1(-window_us / TAU_US)
    lower, upper = binomial_prediction(n, p, ALPHA / 2)
    return {
        "probability": p,
        "standard_error": math.sqrt(p * (1 - p) / n),
        "expected_count": n * p,
        "prediction_count": [lower, upper],
        "strict_tail_probabilities": [
            float(binom.cdf(lower - 1, n, p)), float(binom.sf(upper, n, p)),
        ],
        "adjacent_tail_probabilities": [
            float(binom.cdf(lower, n, p)) if lower < n else None,
            float(binom.sf(upper - 1, n, p)) if upper > 0 else None,
        ],
        "alpha": ALPHA,
    }


def e02_reference(window_us: float, trials: int = 1) -> dict:
    """Return finite-observation Poisson-process pair and conflict references."""
    w, t, rp, rd = window_us / 1e6, 1000, 200, 200
    mu = rp * rd * (w * t - w * w / 2)
    j = w * w * t - 2 * w**3 / 3
    extra = rp * rd * (rp + rd) * j
    expected = trials * mu
    variance = trials * (mu + extra)
    sigma = math.sqrt(variance)
    return {
        "expected_eligible_pairs": expected,
        "variance_eligible_pairs": variance,
        "sd_eligible_pairs": sigma,
        "expected_conflicts": trials * extra / 2,
        "expected_accepted_bounds": [max(0, expected - trials * extra / 2), expected],
        "occupancy": max(rp, rd) * w,
        "eligible_count_4sd_bounds": [expected - 4 * sigma, expected + 4 * sigma],
    }


def e04_reference(window_us: float, trials: int = 1) -> dict:
    """Return finite-end-corrected references before one-to-one matching."""
    w, t, tau = window_us / 1e6, 100, TAU_US / 1e6
    rs, rp, rd = 100, 2000, 2000
    p = -math.expm1(-w / tau)
    true = rs * ((t - w) * p + w - tau * p)
    # Integrate over delayed time u: min(w, u) * lambda_d(u).
    integral_exp = tau * tau * p - w * tau * math.exp(-t / tau)
    false = (rs + rp) * ((rs + rd) * (w * t - w * w / 2) - rs * integral_exp)
    return {
        "ideal_probability": p,
        "edge_corrected_eligible_probability": true / (rs * t),
        "expected_eligible_true_pairs": trials * true,
        "expected_eligible_false_pairs": trials * false,
        "expected_generated_signal_events": trials * rs * t,
    }


def spread(values: list[float | int | None]) -> dict:
    """Describe independent-seed variation, excluding undefined values."""
    valid = [v for v in values if v is not None]
    return {
        "defined_seed_count": len(valid),
        "mean": statistics.mean(valid) if valid else None,
        "sample_sd": statistics.stdev(valid) if len(valid) >= 2 else None,
    }
