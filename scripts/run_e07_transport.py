"""Run one E07 inverse beta decay transport and save the native output.

The primaries come from scripts/make_e07_primaries.py. The output directory gets the
native tables, conditions.json, the transport log, the build provenance and a copy of the
primaries and their metadata.
"""

import argparse
import hashlib
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(seed: int, primaries: Path, output: Path, image: str, cdcl2_mass_fraction: float) -> None:
    """Publish only a completed transport with its inputs and image provenance."""
    if not 1 <= seed <= 2**31 - 1:
        raise ValueError("Seed must be a positive 32-bit integer")
    if output.exists():
        raise FileExistsError(output)
    metadata = json.loads((primaries / "primaries.json").read_text())
    if metadata["sha256"]["primaries.csv"] != sha256(primaries / "primaries.csv"):
        raise ValueError("primaries.csv does not match its metadata")
    output.parent.mkdir(parents=True, exist_ok=True)
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True,
    ).strip()
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".e07-") as tmp:
        stage = Path(tmp).resolve()
        inputs = stage / "inputs"
        shutil.copytree(primaries, inputs)
        native_args = ["cowan_reines_ibd", str(seed), "/data/inputs/primaries.csv", "/data/native",
                       repr(cdcl2_mass_fraction)]
        cmd = [
            "docker", "run", "--rm", "--network", "none",
            "--mount", f"type=bind,src={stage},dst=/data", "--entrypoint", "sh",
            image_id, "-ec", '"$@" && cp -r /opt/e05-build /data/native/build',
            "e07", *native_args,
        ]
        log = stage / "transport.log"
        with log.open("wb") as stream:
            proc = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT)
        if proc.returncode:
            print(log.read_text(errors="replace")[-6000:], file=sys.stderr)
            raise RuntimeError(f"Transport failed with exit status {proc.returncode}")
        native = stage / "native"
        conditions = json.loads((native / "conditions.json").read_text())
        if (conditions["seed"], conditions["completed"]) != (seed, metadata["count"]):
            raise ValueError("Transport completion manifest mismatch")
        if conditions["cdcl2_mass_fraction"] != cdcl2_mass_fraction:
            raise ValueError("Transport used an unexpected CdCl2 mass fraction")
        log.rename(native / log.name)
        inputs.rename(native / "inputs")
        execution = {
            "image_id": image_id,
            "image_tag": image,
            "elapsed_s": time.monotonic() - start,
            "command": shlex.join([Path(sys.executable).name, *sys.argv]),
            "native_command": shlex.join(native_args),
            "primaries_sha256": metadata["sha256"],
        }
        (native / "execution.json").write_text(json.dumps(execution, indent=2) + "\n")
        output.mkdir()
        native.replace(output)
    print(f"Completed {metadata['count']} events, seed {seed}, CdCl2 {cdcl2_mass_fraction}, "
          f"in {execution['elapsed_s']:.1f} s: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=int, help="Geant4 seed")
    parser.add_argument("primaries", type=Path, help="directory from make_e07_primaries.py")
    parser.add_argument("output", type=Path, help="new directory")
    parser.add_argument("cdcl2_mass_fraction", type=float)
    parser.add_argument("--image", default="cowan-reines-e07:11.4.3")
    args = parser.parse_args()
    run(args.seed, args.primaries, args.output, args.image, args.cdcl2_mass_fraction)
