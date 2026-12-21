"""Count cadmium capture isotopes with and without the per-isotope workaround (E06 check).

Geant4 11.4.3 picks the capture isotope by abundance alone when an element holds several
isotopes (Bugzilla 2782, fixed in 11.5.0), so the E06 target registers one element per
isotope. This check transports the same seeds with natural elements instead.
Usage: python scripts/summarize_e06_natural.py OUTPUT RUN...
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from cowan_reines.geant4_response import require, wilson

from summarize_e06_neutron import THERMAL_MAX_MEV, read_deposits, read_events, read_photons, sha256
from summarize_e10_cadmium import delayed_times

CD113_NATURAL_ABUNDANCE = 0.1222  # docs/physics_notes.md section 2, [R8]
COMPOSITIONS = {"natural_elements", "isotope_components"}
RAW_FILES = ("events.csv", "capture_photons.csv", "detector_deposits.csv",
             "capture_deposit_ids.csv", "conditions.json")


def check_run(raw):
    """Verify one E06 run and count its cadmium captures by isotope."""
    conditions = json.loads((raw / "conditions.json").read_text())
    composition = conditions.get("target_composition", "isotope_components")
    require(composition in COMPOSITIONS, "Unknown target composition")
    require((conditions["geant4_version_code"], conditions["physics_list"], conditions["energy_keV"])
            == (1143, "FTFP_BERT_HP", 10), "Transport conditions differ from E06")
    require(abs(conditions["cdcl2_mass_fraction"] - 0.005) < 1e-15, "Expected the E06 target")
    require("/G4NDL4.7.1\n" in (raw / "build/installed.txt").read_text(), "Unexpected G4NDL version")
    count = conditions["completed"]
    captures, fates, _ = read_events(raw / "events.csv", count)
    photons = read_photons(raw / "capture_photons.csv", captures)
    read_deposits(raw, count, captures, photons)
    cadmium = [c for c in captures.values() if c.z == 48]
    thermal = [c for c in cadmium if c.neutron_energy_mev <= THERMAL_MAX_MEV]
    execution = json.loads((raw / "execution.json").read_text())
    return {
        "run": raw.name, "seed": conditions["seed"], "generated": count,
        "target_composition": composition,
        "image_id": execution["image_id"], "native_command": execution["native_command"],
        "fates": dict(sorted(fates.items())),
        "cadmium_captures": len(cadmium),
        "cadmium_isotopes": dict(sorted(Counter(c.a for c in cadmium).items())),
        "thermal_cadmium_cd113": wilson(sum(c.a == 113 for c in thermal), len(thermal)),
        "cadmium_cd113": wilson(sum(c.a == 113 for c in cadmium), len(cadmium)),
        "delayed": wilson(len(delayed_times(raw)), count),
        "raw_sha256": {name: sha256(raw / name) for name in RAW_FILES},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("runs", type=Path, nargs="+")
    args = parser.parse_args()
    report = {
        "check": "E06 cadmium capture isotopes without the per-isotope workaround",
        "analysis_sha256": {name: sha256(Path(__file__).with_name(name)) for name in (
            "summarize_e06_natural.py", "summarize_e06_neutron.py", "summarize_e10_cadmium.py")},
        "thermal_max_mev": THERMAL_MAX_MEV,
        "cd113_natural_abundance": CD113_NATURAL_ABUNDANCE,
        "delayed_condition": "as in E10: capture-photon deposits in both tanks, sum 3-11 MeV",
        "runs": sorted(map(check_run, args.runs), key=lambda r: (r["seed"], r["target_composition"])),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
