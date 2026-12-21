"""Inverse beta decay primaries for E07 (docs/e07_ibd_cadmium_plan.md).

The antineutrino energy follows the Huber (2011) U-235 spectral shape times the
zeroth-order cross section of Vogel and Beacom (1999). The positron angle follows
their Eq. (8). The positron and neutron are then fixed by exact two-body
kinematics on a proton at rest.

Just above the threshold the positron is slower in the centre-of-mass frame than
the centre of mass itself, so backward angles have no solution and forward ones
have two. Energies are therefore drawn from ``single_solution_mev()``, about
1e-6 MeV above the threshold, where every angle has exactly one solution. The
excluded band carries 4.5e-9 of the interaction density.
"""

import math
from dataclasses import dataclass

import numpy as np

# CODATA 2022 mass energy equivalents in MeV (NIST, physics_notes.md R6).
PROTON_MASS_MEV = 938.27208943
NEUTRON_MASS_MEV = 939.56542194
ELECTRON_MASS_MEV = 0.51099895069
# Vector and axial couplings of Vogel and Beacom (1999), below their Eq. (3).
VECTOR_COUPLING = 1.0
AXIAL_COUPLING = 1.26
# Huber (2011), Eq. (22) and Table III, U-235: phi(E) = exp(sum alpha_i E^(i-1)).
HUBER_U235_ALPHA = (4.367, -4.577, 2.100, -5.294e-1, 6.186e-2, -2.777e-3)
MAX_NEUTRINO_ENERGY_MEV = 10.0
# Half sizes of the SingleTriad target in mm (DetectorConstruction.hh).
TARGET_HALF_MM = (38.0, 500.0, 500.0)
# Plan: 33 degrees from the stacking axis (+x, downward) toward the back (+y).
NEUTRINO_TILT_DEG = 33.0
_ENVELOPE_MARGIN = 1.05
_ENVELOPE_GRID = 20001


def threshold_mev() -> float:
    """Return the laboratory threshold of Vogel and Beacom (1999), Eq. (A2)."""
    total = NEUTRON_MASS_MEV + ELECTRON_MASS_MEV
    return (total - PROTON_MASS_MEV) * (total + PROTON_MASS_MEV) / (2 * PROTON_MASS_MEV)


def single_solution_mev() -> float:
    """Return the energy above which every positron angle has one solution.

    It solves A = 2 m_e B in ``positron_energy``: the positron at rest in the
    laboratory when emitted backward.
    """
    me, mp, mn = ELECTRON_MASS_MEV, PROTON_MASS_MEV, NEUTRON_MASS_MEV
    return (2 * me * mp + (mn - mp) * (mn + mp) - me * me) / (2 * (mp - me))


def asymmetry() -> float:
    """Return a^(0) = (f^2 - g^2) / (f^2 + 3 g^2), Vogel and Beacom (1999), Eq. (3)."""
    f2, g2 = VECTOR_COUPLING**2, AXIAL_COUPLING**2
    return (f2 - g2) / (f2 + 3 * g2)


def neutrino_direction() -> np.ndarray:
    """Return the assumed antineutrino direction in detector coordinates."""
    tilt = math.radians(NEUTRINO_TILT_DEG)
    return np.array([math.cos(tilt), math.sin(tilt), 0.0])


def huber_u235_shape(energy_mev):
    """Return the unnormalized U-235 antineutrino spectrum (per MeV per fission)."""
    energy = np.asarray(energy_mev, dtype=float)
    exponent = np.zeros_like(energy)
    for power, alpha in enumerate(HUBER_U235_ALPHA):
        exponent += alpha * energy**power
    return np.exp(exponent)


def zeroth_order_positron(energy_mev):
    """Return E_e^(0) = E_nu - Delta and p_e^(0); p is zero below E_e = m_e."""
    energy = np.asarray(energy_mev, dtype=float) - (NEUTRON_MASS_MEV - PROTON_MASS_MEV)
    momentum = np.sqrt(np.clip(energy * energy - ELECTRON_MASS_MEV**2, 0, None))
    return energy, momentum


def interaction_density(energy_mev):
    """Return phi(E) times the zeroth-order cross-section shape E_e^(0) p_e^(0)."""
    energy = np.asarray(energy_mev, dtype=float)
    positron_energy, positron_momentum = zeroth_order_positron(energy)
    inside = (energy >= single_solution_mev()) & (energy <= MAX_NEUTRINO_ENERGY_MEV)
    return np.where(inside, huber_u235_shape(energy) * positron_energy * positron_momentum, 0.0)


def _envelope() -> float:
    grid = np.linspace(single_solution_mev(), MAX_NEUTRINO_ENERGY_MEV, _ENVELOPE_GRID)
    return _ENVELOPE_MARGIN * float(np.max(interaction_density(grid)))


def sample_neutrino_energies(rng: np.random.Generator, count: int) -> np.ndarray:
    """Draw antineutrino energies by rejection from a flat proposal.

    Raises:
        RuntimeError: If a proposal exceeds the envelope, which would bias the draw.
    """
    low, high = single_solution_mev(), MAX_NEUTRINO_ENERGY_MEV
    envelope = _envelope()
    result = np.empty(count)
    filled = 0
    while filled < count:
        batch = max(1024, 4 * (count - filled))
        energy = rng.uniform(low, high, size=batch)
        density = interaction_density(energy)
        if np.any(density > envelope):
            raise RuntimeError("Rejection envelope is below the interaction density")
        kept = energy[rng.uniform(0, envelope, size=batch) < density][: count - filled]
        result[filled:filled + kept.size] = kept
        filled += kept.size
    return result


def sample_cos_theta(rng: np.random.Generator, positron_speed) -> np.ndarray:
    """Draw cos(theta) from 1 + a^(0) v cos(theta), Vogel and Beacom (1999), Eq. (8).

    The inverse of the CDF is written in the form that stays finite as a v -> 0.
    """
    speed = np.asarray(positron_speed, dtype=float)
    half_slope = asymmetry() * speed / 2
    uniform = rng.uniform(0, 1, size=speed.shape)
    constant = 1 - half_slope - 2 * uniform
    return -2 * constant / (1 + np.sqrt(1 - 4 * half_slope * constant))


def positron_energy(neutrino_energy_mev, cos_theta):
    """Solve the exact positron total energy for a given laboratory angle.

    Energy and momentum conservation with the proton at rest give
    2 B E_e - A = 2 C p_e, with A = s + m_e^2 - M_n^2, B = E_nu + M_p and
    C = E_nu cos(theta). When A >= 2 m_e B the positron outruns the centre of
    mass, and the root with + C is the only physical one for every angle.

    Raises:
        ValueError: Below ``single_solution_mev()``.
    """
    energy = np.asarray(neutrino_energy_mev, dtype=float)
    cosine = np.asarray(cos_theta, dtype=float)
    me, mp, mn = ELECTRON_MASS_MEV, PROTON_MASS_MEV, NEUTRON_MASS_MEV
    a = (mp - mn) * (mp + mn) + me * me + 2 * mp * energy
    b = energy + mp
    c = energy * cosine
    if np.any(a < 2 * me * b * (1 - 1e-12)):
        raise ValueError("Energy is below the single-solution region above threshold")
    denominator = b * b - c * c
    # Rounding can make a zero discriminant slightly negative at the region's edge.
    discriminant = np.clip(a * a - 4 * me * me * denominator, 0, None)
    return (a * b + c * np.sqrt(discriminant)) / (2 * denominator)


def _basis(axis: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([0.0, 0.0, 1.0]) if abs(axis[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    first = np.cross(helper, axis)
    first /= np.linalg.norm(first)
    return first, np.cross(axis, first)


def rotate(axis: np.ndarray, cos_theta, phi) -> np.ndarray:
    """Return unit vectors at polar angle theta and azimuth phi about ``axis``."""
    first, second = _basis(axis)
    cosine = np.asarray(cos_theta, dtype=float)
    sine = np.sqrt(np.clip((1 - cosine) * (1 + cosine), 0, None))
    angle = np.asarray(phi, dtype=float)
    return ((sine * np.cos(angle))[:, None] * first + (sine * np.sin(angle))[:, None] * second
            + cosine[:, None] * axis)


def isotropic(rng: np.random.Generator, count: int) -> np.ndarray:
    """Return isotropic unit vectors from one cos(theta) and one phi per vector."""
    cosine = rng.uniform(-1, 1, size=count)
    angle = rng.uniform(0, 2 * math.pi, size=count)
    return rotate(np.array([0.0, 0.0, 1.0]), cosine, angle)


def sample_vertices(rng: np.random.Generator, count: int) -> np.ndarray:
    """Return points uniform in the target box, in mm."""
    half = np.array(TARGET_HALF_MM)
    return rng.uniform(-half, half, size=(count, 3))


@dataclass(frozen=True)
class IbdSample:
    """Truth and primaries of inverse beta decays, one row per event."""

    neutrino_energy_mev: np.ndarray
    cos_theta: np.ndarray
    phi: np.ndarray
    positron_kinetic_mev: np.ndarray
    positron_direction: np.ndarray
    neutron_kinetic_mev: np.ndarray
    neutron_direction: np.ndarray
    neutron_momentum_mev: np.ndarray
    vertex_mm: np.ndarray


def sample_ibd(energy_rng: np.random.Generator, direction_rng: np.random.Generator,
               vertex_rng: np.random.Generator, count: int,
               axis: np.ndarray | None = None) -> IbdSample:
    """Sample ``count`` inverse beta decays with separate random streams.

    Args:
        energy_rng: Stream for the antineutrino energy.
        direction_rng: Stream for the positron angle and azimuth.
        vertex_rng: Stream for the interaction point.
        count: Number of events.
        axis: Antineutrino direction; the plan's assumption when omitted.
    """
    axis = neutrino_direction() if axis is None else np.asarray(axis, dtype=float)
    if not math.isclose(float(np.linalg.norm(axis)), 1.0, abs_tol=1e-12):
        raise ValueError("Antineutrino direction must be a unit vector")
    energy = sample_neutrino_energies(energy_rng, count)
    zeroth_energy, zeroth_momentum = zeroth_order_positron(energy)
    cosine = sample_cos_theta(direction_rng, zeroth_momentum / zeroth_energy)
    phi = direction_rng.uniform(0, 2 * math.pi, size=count)
    total = positron_energy(energy, cosine)
    momentum = np.sqrt((total - ELECTRON_MASS_MEV) * (total + ELECTRON_MASS_MEV))
    positron_direction = rotate(axis, cosine, phi)
    neutron_momentum = energy[:, None] * axis - momentum[:, None] * positron_direction
    neutron_kinetic = energy - total - (NEUTRON_MASS_MEV - PROTON_MASS_MEV)
    if np.any(neutron_kinetic <= 0):
        raise ValueError("Non-positive neutron kinetic energy")
    norm = np.linalg.norm(neutron_momentum, axis=1)
    return IbdSample(energy, cosine, phi, total - ELECTRON_MASS_MEV, positron_direction,
                     neutron_kinetic, neutron_momentum / norm[:, None], neutron_momentum,
                     sample_vertices(vertex_rng, count))
