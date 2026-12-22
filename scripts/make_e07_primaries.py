"""Write E07 primaries for cowan_reines_ibd (docs/e07_ibd_cadmium_plan.md).

Modes:
    ibd: inverse beta decays. Without --count the number of events is drawn from
        Poisson(100 Hz x 100 s), and each event also gets a stage 2 time.
    positron: 2 MeV positrons, isotropic (the E05 check).
    neutron: 10 keV neutrons, isotropic (the E10 check).
"""

import argparse
import hashlib
import json
import shlex
import sys
from pathlib import Path

import numpy as np

from cowan_reines import ibd_kinematics as ibd
from cowan_reines.decay_model import _poisson_count, _sample_times
from cowan_reines.rng import StreamId, make_rng

EXPERIMENT_ID = 7
SIGNAL_RATE_HZ = 100.0
DURATION_S = 100.0
DURATION_US = DURATION_S * 1e6
CHECK_ENERGY_MEV = {"positron": 2.0, "neutron": 0.01}
PRIMARY_COLUMNS = "event_id,particle,kinetic_mev,x_mm,y_mm,z_mm,ux,uy,uz"
TRUTH_COLUMNS = ("event_id,event_time_us,neutrino_energy_mev,cos_theta,phi,"
                 "positron_kinetic_mev,neutron_kinetic_mev")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def number(value) -> str:
    """Shortest text that reads back as the same binary64 value."""
    return repr(float(value))


def row(event_id, particle, kinetic, vertex, direction) -> str:
    return ",".join([str(event_id), particle, number(kinetic), *map(number, vertex),
                     *map(number, direction)])


def make(mode: str, seed: int, output: Path, count: int | None) -> dict:
    """Write primaries.csv (and truth.csv for ibd) into a new directory."""
    stream = lambda stream_id: make_rng(seed, EXPERIMENT_ID, stream_id)
    poisson = count is None
    if poisson:
        if mode != "ibd":
            raise ValueError("Only the ibd mode draws a Poisson count")
        count = _poisson_count(stream(StreamId.SIGNAL_COUNT), SIGNAL_RATE_HZ, DURATION_S)
    if count < 1:
        raise ValueError("Expected at least one event")
    output.mkdir(parents=True)
    rows = [PRIMARY_COLUMNS]
    record = {
        "experiment": "E07", "experiment_id": EXPERIMENT_ID, "mode": mode, "seed": seed,
        "count": count, "count_rule": "poisson" if poisson else "fixed",
    }
    if mode == "ibd":
        events = ibd.sample_ibd(stream(StreamId.IBD_NEUTRINO_ENERGY),
                                stream(StreamId.IBD_POSITRON_DIRECTION),
                                stream(StreamId.IBD_VERTEX), count)
        times = (_sample_times(stream(StreamId.SIGNAL_TIME), count, DURATION_US) if poisson
                 else np.zeros(count))
        truth = [TRUTH_COLUMNS]
        for i in range(count):
            vertex = events.vertex_mm[i]
            rows.append(row(i, "e+", events.positron_kinetic_mev[i], vertex,
                            events.positron_direction[i]))
            rows.append(row(i, "neutron", events.neutron_kinetic_mev[i], vertex,
                            events.neutron_direction[i]))
            truth.append(",".join([str(i), *map(number, (
                times[i], events.neutrino_energy_mev[i], events.cos_theta[i], events.phi[i],
                events.positron_kinetic_mev[i], events.neutron_kinetic_mev[i]))]))
        (output / "truth.csv").write_text("\n".join(truth) + "\n")
        record.update({
            "streams": {name: int(StreamId[name]) for name in (
                "SIGNAL_COUNT", "SIGNAL_TIME", "IBD_NEUTRINO_ENERGY", "IBD_POSITRON_DIRECTION",
                "IBD_VERTEX")} if poisson else {name: int(StreamId[name]) for name in (
                "IBD_NEUTRINO_ENERGY", "IBD_POSITRON_DIRECTION", "IBD_VERTEX")},
            "signal_rate_hz": SIGNAL_RATE_HZ if poisson else None,
            "duration_us": DURATION_US if poisson else None,
            "neutrino_direction": ibd.neutrino_direction().tolist(),
            "neutrino_tilt_deg": ibd.NEUTRINO_TILT_DEG,
            "spectrum": "Huber (2011) Eq. (22), Table III, U-235",
            "huber_alpha": list(ibd.HUBER_U235_ALPHA),
            "energy_range_mev": [ibd.single_solution_mev(), ibd.MAX_NEUTRINO_ENERGY_MEV],
            "threshold_mev": ibd.threshold_mev(),
            "couplings": {"f": ibd.VECTOR_COUPLING, "g": ibd.AXIAL_COUPLING},
            "masses_mev": {"proton": ibd.PROTON_MASS_MEV, "neutron": ibd.NEUTRON_MASS_MEV,
                           "electron": ibd.ELECTRON_MASS_MEV},
        })
    else:
        energy = CHECK_ENERGY_MEV[mode]
        directions = ibd.isotropic(stream(StreamId.IBD_POSITRON_DIRECTION), count)
        vertices = ibd.sample_vertices(stream(StreamId.IBD_VERTEX), count)
        particle = "e+" if mode == "positron" else "neutron"
        rows += [row(i, particle, energy, vertices[i], directions[i]) for i in range(count)]
        record.update({"kinetic_mev": energy, "streams": {
            name: int(StreamId[name]) for name in ("IBD_POSITRON_DIRECTION", "IBD_VERTEX")}})
    record["target_half_mm"] = list(ibd.TARGET_HALF_MM)
    (output / "primaries.csv").write_text("\n".join(rows) + "\n")
    record["sha256"] = {path.name: sha256(path) for path in sorted(output.glob("*.csv"))}
    record["command"] = shlex.join([Path(sys.executable).name, *sys.argv])
    (output / "primaries.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["ibd", "positron", "neutron"])
    parser.add_argument("seed", type=int)
    parser.add_argument("output", type=Path, help="new directory")
    parser.add_argument("--count", type=int, help="fixed number of events (required unless ibd)")
    args = parser.parse_args()
    result = make(args.mode, args.seed, args.output, args.count)
    print(f"Wrote {result['count']} {args.mode} events ({result['count_rule']}): {args.output}")
