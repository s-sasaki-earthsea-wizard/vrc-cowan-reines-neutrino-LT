"""Run serial E06/E10 neutron transport and save the native output."""

import argparse
import json
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def run(seed, count, output, image, cdcl2_mass_fraction=None, target_composition=None):
    """Publish only completed transport with its conditions and image provenance."""
    if min(seed, count) < 1 or max(seed, count) > 2**31 - 1:
        raise ValueError("Seed and count must be positive 32-bit integers")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True,
    ).strip()
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".e06-") as tmp:
        stage = Path(tmp).resolve()
        native = stage / "native"
        native_args = ["cowan_reines_neutron", str(seed), str(count), "/data/native"]
        if target_composition is not None and cdcl2_mass_fraction is None:
            cdcl2_mass_fraction = 0.005
        if cdcl2_mass_fraction is not None:
            native_args.append(repr(cdcl2_mass_fraction))
        if target_composition is not None:
            native_args.append(target_composition)
        cmd = [
            "docker", "run", "--rm", "--network", "none",
            "--mount", f"type=bind,src={stage},dst=/data", "--entrypoint", "sh",
            image_id, "-ec", '"$@" && cp -r /opt/e05-build /data/native/build',
            "e06", *native_args,
        ]
        log = stage / "transport.log"
        with log.open("wb") as stream:
            proc = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT)
        if proc.returncode:
            print(log.read_text(errors="replace")[-6000:], file=sys.stderr)
            raise RuntimeError(f"Transport failed with exit status {proc.returncode}")
        conditions = json.loads((native / "conditions.json").read_text())
        if (conditions["seed"], conditions["completed"]) != (seed, count):
            raise ValueError("Transport completion manifest mismatch")
        if cdcl2_mass_fraction is not None and conditions["cdcl2_mass_fraction"] != cdcl2_mass_fraction:
            raise ValueError("Transport used an unexpected CdCl2 mass fraction")
        natural = conditions.get("target_composition") == "natural_elements"
        if natural != (target_composition == "natural"):
            raise ValueError("Transport used an unexpected target composition")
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
    print(f"Completed {count} neutron events, seed {seed}, in {elapsed:.2f} s: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=int)
    parser.add_argument("count", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument("--image", default="cowan-reines-e06:11.4.3")
    parser.add_argument("--cdcl2-mass-fraction", type=float,
                        help="CdCl2 mass fraction of the target (default: 0.005, as in E06)")
    parser.add_argument("--target-composition", choices=["isotopes", "natural"],
                        help="'natural' drops the per-isotope workaround (default: isotopes)")
    args = parser.parse_args()
    run(args.seed, args.count, args.output, args.image, args.cdcl2_mass_fraction,
        args.target_composition)
