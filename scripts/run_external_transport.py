"""Run serial E11 (external neutron) or E12 (cosmic muon) transport and save native output."""

import argparse
import json
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def native_arguments(study, seed, count, shield_mm=None, cdcl2_mass_fraction=None):
    """Return the in-container command line of one transport."""
    if min(seed, count) < 1 or max(seed, count) > 2**31 - 1:
        raise ValueError("Seed and count must be positive 32-bit integers")
    args = ["cowan_reines_external", study, str(seed), str(count), "/data/native"]
    if study == "e11":
        if shield_mm is None or cdcl2_mass_fraction is None:
            raise ValueError("E11 needs a shield thickness and a CdCl2 mass fraction")
        args += [repr(float(shield_mm)), repr(float(cdcl2_mass_fraction))]
    elif study != "e12" or shield_mm is not None or cdcl2_mass_fraction is not None:
        raise ValueError("E12 takes no shield or mass fraction")
    return args


def run(study, seed, count, output, image, shield_mm=None, cdcl2_mass_fraction=None):
    """Publish only completed transport with its conditions and image provenance."""
    native_args = native_arguments(study, seed, count, shield_mm, cdcl2_mass_fraction)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True,
    ).strip()
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=f".{study}-") as tmp:
        stage = Path(tmp).resolve()
        native = stage / "native"
        cmd = [
            "docker", "run", "--rm", "--network", "none",
            "--mount", f"type=bind,src={stage},dst=/data", "--entrypoint", "sh",
            image_id, "-ec", '"$@" && cp -r /opt/e05-build /data/native/build',
            study, *native_args,
        ]
        log = stage / "transport.log"
        with log.open("wb") as stream:
            proc = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT)
        if proc.returncode:
            print(log.read_text(errors="replace")[-6000:], file=sys.stderr)
            raise RuntimeError(f"Transport failed with exit status {proc.returncode}")
        conditions = json.loads((native / "conditions.json").read_text())
        if (conditions["study"], conditions["seed"], conditions["completed"]) != (study, seed, count):
            raise ValueError("Transport completion manifest mismatch")
        if study == "e11" and (conditions["shield_thickness_mm"], conditions["cdcl2_mass_fraction"]) != (
                float(shield_mm), float(cdcl2_mass_fraction)):
            raise ValueError("Transport used an unexpected shield or CdCl2 mass fraction")
        log.rename(native / log.name)
        elapsed = time.monotonic() - start
        execution = {
            "image_id": image_id,
            "image_tag": image,
            "elapsed_s": elapsed,
            "command": shlex.join([Path(sys.executable).name, *sys.argv]),
            "native_command": shlex.join(native_args),
        }
        (native / "execution.json").write_text(json.dumps(execution, indent=2) + "\n")
        output.mkdir()
        native.replace(output)
    print(f"Completed {count} {study} events, seed {seed}, in {elapsed:.2f} s: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", choices=["e11", "e12"])
    parser.add_argument("seed", type=int)
    parser.add_argument("count", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument("--image", default="cowan-reines-e11:11.4.3")
    parser.add_argument("--shield-mm", type=float, help="E11 shield thickness in mm")
    parser.add_argument("--cdcl2-mass-fraction", type=float, help="E11 CdCl2 mass fraction")
    args = parser.parse_args()
    run(args.study, args.seed, args.count, args.output, args.image, args.shield_mm,
        args.cdcl2_mass_fraction)
