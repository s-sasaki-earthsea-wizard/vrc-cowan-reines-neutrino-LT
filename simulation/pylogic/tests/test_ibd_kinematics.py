"""Tests for the E07 inverse beta decay kinematics (docs/e07_ibd_cadmium_plan.md)."""

import math

import numpy as np
import pytest
from scipy import integrate, stats

from cowan_reines import ibd_kinematics as ibd
from cowan_reines.rng import StreamId, make_rng

ME, MP, MN = ibd.ELECTRON_MASS_MEV, ibd.PROTON_MASS_MEV, ibd.NEUTRON_MASS_MEV


def sample(count, seed=7001):
    return ibd.sample_ibd(make_rng(seed, 7, StreamId.IBD_NEUTRINO_ENERGY),
                          make_rng(seed, 7, StreamId.IBD_POSITRON_DIRECTION),
                          make_rng(seed, 7, StreamId.IBD_VERTEX), count)


class FixedUniform:
    """Stand-in generator whose uniform draws are given values."""

    def __init__(self, values):
        self.values = np.asarray(values, dtype=float)

    def uniform(self, low, high, size):
        assert (low, high) == (0, 1) and size == self.values.shape
        return self.values


def reference_density(energy):
    """Huber (2011) Eq. (22) times E_e p_e of Vogel and Beacom (1999) Eq. (10), written apart."""
    flux = math.exp(4.367 - 4.577 * energy + 2.100 * energy**2 - 0.5294 * energy**3
                    + 0.06186 * energy**4 - 0.002777 * energy**5)
    positron = energy - (939.56542194 - 938.27208943)
    return flux * positron * math.sqrt(max(positron**2 - 0.51099895069**2, 0))


def test_threshold_matches_vogel_beacom_a2():
    assert round(ibd.threshold_mev(), 3) == 1.806


def test_asymmetry_matches_vogel_beacom_eq3():
    assert ibd.asymmetry() == pytest.approx(-0.102, abs=5e-4)


@pytest.mark.parametrize("energy, table, tolerance", [
    (2.0, 1.32, 0.05), (3.0, 0.651, 0.05), (4.0, 0.294, 0.05), (5.0, 0.110, 0.05),
    (6.0, 0.0389, 0.05), (7.0, 0.0114, 0.05), (8.0, 0.00162, 0.10),
])
def test_huber_fit_follows_its_table(energy, table, tolerance):
    # Huber (2011) Table VII, the tabulated spectrum the Table III fit was made to.
    assert ibd.huber_u235_shape(energy) == pytest.approx(table, rel=tolerance)


def test_single_solution_region_starts_just_above_threshold():
    gap = ibd.single_solution_mev() - ibd.threshold_mev()
    assert 0 < gap < 1e-5
    # At its edge a backward positron is at rest in the laboratory.
    edge = np.array([ibd.single_solution_mev()])
    assert ibd.positron_energy(edge, np.array([-1.0])) == pytest.approx(ME, rel=1e-9)


def test_density_is_zero_outside_the_sampled_range():
    energy = np.array([ibd.threshold_mev(), ibd.MAX_NEUTRINO_ENERGY_MEV + 1e-9])
    assert np.all(ibd.interaction_density(energy) == 0)
    assert ibd.interaction_density(4.0) > 0


def test_forward_positron_near_threshold_moves_with_the_centre_of_mass():
    energy = np.array([ibd.single_solution_mev()])
    gamma = (energy[0] + MP) / math.sqrt(MP * MP + 2 * MP * energy[0])
    # At the threshold both products move with the centre of mass; just above it the
    # positron's own speed in that frame adds at most twice the boost.
    total = ibd.positron_energy(energy, np.array([1.0]))[0]
    assert ME * gamma < total < ME * (2 * gamma * gamma - 1) * 1.000001


def test_positron_energy_is_close_to_the_zeroth_order_value():
    energy = np.linspace(2, 10, 9)
    for cosine in (-1.0, 0.0, 1.0):
        total = ibd.positron_energy(energy, np.full_like(energy, cosine))
        # The difference is the neutron recoil, at most (2 E_nu)^2 / 2 M_n.
        recoil = (energy - (MN - MP)) - total
        assert np.all(recoil > 0) and np.all(recoil < 2 * energy * energy / MN)
    # Recoil takes more energy from a backward positron than from a forward one.
    forward = ibd.positron_energy(energy, np.ones_like(energy))
    backward = ibd.positron_energy(energy, -np.ones_like(energy))
    assert np.all(forward > backward)


def test_positron_energy_rejects_energies_below_threshold():
    with pytest.raises(ValueError, match="threshold"):
        ibd.positron_energy(np.array([ibd.threshold_mev()]), np.array([0.0]))


def test_cos_theta_inverse_cdf_reaches_both_ends():
    speed = np.array([0.0, 0.5, 1.0, 1.0, 0.5])
    cosine = ibd.sample_cos_theta(FixedUniform([0.0, 0.0, 0.0, 1.0, 1.0]), speed)
    assert cosine == pytest.approx([-1, -1, -1, 1, 1], abs=1e-15)
    uniform = np.linspace(0, 1, 101)
    for speed in (0.0, 1.0):
        cosine = ibd.sample_cos_theta(FixedUniform(uniform), np.full(101, speed))
        slope = ibd.asymmetry() * speed
        cdf = (cosine + 1 + slope * (cosine * cosine - 1) / 2) / 2
        assert cdf == pytest.approx(uniform, abs=1e-14)


def test_neutrino_direction_matches_plan():
    # Plan, primaries item 4: (cos 33 deg, sin 33 deg, 0), with +x down and -y toward the reactor.
    direction = ibd.neutrino_direction()
    tilt = math.radians(33.0)
    assert direction == pytest.approx([math.cos(tilt), math.sin(tilt), 0.0], abs=1e-12)
    assert direction[0] > 0 and direction[1] > 0 and direction[2] == 0.0


def test_conservation_and_neutron_mass():
    events = sample(20000)
    energy = events.neutrino_energy_mev
    assert np.all(energy >= ibd.threshold_mev()) and np.all(energy <= ibd.MAX_NEUTRINO_ENERGY_MEV)
    axis = ibd.neutrino_direction()
    total = events.positron_kinetic_mev + ME
    momentum = np.sqrt(events.positron_kinetic_mev * (events.positron_kinetic_mev + 2 * ME))
    balance = energy[:, None] * axis - momentum[:, None] * events.positron_direction
    assert np.max(np.abs(balance - events.neutron_momentum_mev)) < 1e-9
    initial = energy + MP
    final = total + MN + events.neutron_kinetic_mev
    assert np.max(np.abs(initial - final)) < 1e-9
    # Invariant mass in kinetic form avoids cancelling two squares of 939 MeV.
    kinetic = events.neutron_kinetic_mev
    squared = np.sum(events.neutron_momentum_mev**2, axis=1)
    assert np.max(np.abs(kinetic * (kinetic + 2 * MN) - squared)) < 1e-9
    # The unsquared relation fixes the sign of the root.
    a = (MP - MN) * (MP + MN) + ME * ME + 2 * MP * energy
    residual = 2 * (energy + MP) * total - a - 2 * energy * events.cos_theta * momentum
    assert np.max(np.abs(residual)) < 1e-6
    cosine = np.einsum("ij,j->i", events.positron_direction, axis)
    assert cosine == pytest.approx(events.cos_theta, abs=1e-12)
    for vectors in (events.positron_direction, events.neutron_direction):
        assert np.linalg.norm(vectors, axis=1) == pytest.approx(1, abs=1e-12)


def test_neutron_energies_match_r3_appendix_ii():
    events = sample(20000)
    kinetic_kev = events.neutron_kinetic_mev * 1e3
    # R3 p. 173: a 3 MeV antineutrino gives a neutron of at most 12 keV. A backward
    # positron gives the most, (E_nu + p_e)^2 / 2 M_n.
    near = np.abs(events.neutrino_energy_mev - 3) < 0.05
    assert near.sum() > 100
    assert 10 < kinetic_kev[near].max() < 12.5
    limit_kev = (2 * ibd.MAX_NEUTRINO_ENERGY_MEV)**2 / (2 * MN) * 1e3
    assert kinetic_kev.min() > 0.5 and kinetic_kev.max() < limit_kev


def test_vertices_fill_the_target():
    vertex = sample(20000).vertex_mm
    assert np.all(np.abs(vertex) <= np.array(ibd.TARGET_HALF_MM))
    assert np.abs(vertex).max(axis=0) == pytest.approx(ibd.TARGET_HALF_MM, rel=0.01)


def test_energy_distribution_follows_the_interaction_density():
    energy = ibd.sample_neutrino_energies(make_rng(7002, 7, StreamId.IBD_NEUTRINO_ENERGY), 200000)
    edges = np.linspace(ibd.threshold_mev(), ibd.MAX_NEUTRINO_ENERGY_MEV, 41)
    observed, _ = np.histogram(energy, edges)
    weights = np.array([integrate.quad(reference_density, lo, hi)[0]
                        for lo, hi in zip(edges[:-1], edges[1:])])
    expected = weights / weights.sum() * energy.size
    keep = expected >= 5
    tail = ~keep
    observed = np.r_[observed[keep], observed[tail].sum()]
    expected = np.r_[expected[keep], expected[tail].sum()]
    assert stats.chisquare(observed, expected).pvalue >= 1e-3


def test_angular_distribution_follows_eq8():
    count, speed = 200000, 0.98
    cosine = ibd.sample_cos_theta(make_rng(7003, 7, StreamId.IBD_POSITRON_DIRECTION),
                                  np.full(count, speed))
    edges = np.linspace(-1, 1, 21)
    observed, _ = np.histogram(cosine, edges)
    slope = ibd.asymmetry() * speed
    expected = ((edges[1:] - edges[:-1]) + slope * (edges[1:]**2 - edges[:-1]**2) / 2) / 2 * count
    assert stats.chisquare(observed, expected).pvalue >= 1e-3
    mean_error = math.sqrt(1 / 3) / math.sqrt(count)
    assert abs(cosine.mean() - slope / 3) < 5 * mean_error


def test_same_seeds_reproduce_the_sample():
    first, second = sample(500), sample(500)
    for name in first.__dataclass_fields__:
        assert np.array_equal(getattr(first, name), getattr(second, name))
    assert not np.array_equal(first.neutrino_energy_mev, sample(500, seed=7004).neutrino_energy_mev)


def test_rejects_a_direction_that_is_not_a_unit_vector():
    with pytest.raises(ValueError, match="unit vector"):
        ibd.sample_ibd(*(make_rng(1, 7, s) for s in (StreamId.IBD_NEUTRINO_ENERGY,
                                                      StreamId.IBD_POSITRON_DIRECTION,
                                                      StreamId.IBD_VERTEX)), 3, axis=[1, 1, 0])


def test_isotropic_directions_have_no_preferred_axis():
    directions = ibd.isotropic(make_rng(7005, 7, StreamId.IBD_POSITRON_DIRECTION), 100000)
    assert np.linalg.norm(directions, axis=1) == pytest.approx(1, abs=1e-12)
    assert np.all(np.abs(directions.mean(axis=0)) < 5 * math.sqrt(1 / 3 / 100000))


def test_sample_ibd_angular_distribution():
    # Plan check 2 on the generated events, not only on the sampler at one speed. The density
    # 1 + a v cos(theta) is linear in v, so a mixture of speeds follows the mean speed exactly.
    events = sample(200_000, seed=7001)
    energy = events.neutrino_energy_mev - (MN - MP)
    speed = np.sqrt(1 - (ME / energy) ** 2)
    slope = (1 - 1.26**2) / (1 + 3 * 1.26**2) * speed.mean()
    observed, edges = np.histogram(events.cos_theta, bins=np.linspace(-1, 1, 21))
    expected = energy.size * np.diff(edges / 2 + slope * edges**2 / 4)
    assert stats.chisquare(observed, expected).pvalue >= 1e-3
