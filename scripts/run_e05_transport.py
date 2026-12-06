"""Run one serial E05 transport in a pinned local container image."""

import argparse
import json
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def run(mode, seed, count, output, image):
    """Publish a native run and its image provenance after normal exit."""
    if min(seed, count) < 1 or max(seed, count) > 2**31 - 1:
        raise ValueError("Seed and count must be positive 32-bit integers")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    image_id = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True,
    ).strip()
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".e05-") as tmp:
        stage = Path(tmp).resolve()
        cmd = [
            "docker", "run", "--rm", "--network", "none",
            "--mount", f"type=bind,src={stage},dst=/data", "--entrypoint", "sh",
            image_id, "-ec",
            'cowan_reines_sim "$@" && cp -r /opt/e05-build /data/native/build',
            "e05", mode, str(seed), str(count), "/data/native",
        ]
        with (stage / "transport.log").open("wb") as log:
            proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
        if proc.returncode:
            print((stage / "transport.log").read_text(errors="replace")[-6000:],
                  file=sys.stderr)
            raise RuntimeError(f"Transport failed with exit status {proc.returncode}")
        native = stage / "native"
        (stage / "transport.log").rename(native / "transport.log")
        meta = json.loads((native / "run.json").read_text())
        if (meta["mode"], meta["seed"], meta["requested"], meta["completed"]) != (
            mode, seed, count, count,
        ):
            raise ValueError("Transport completion manifest mismatch")
        elapsed = time.monotonic() - start
        execution = {
            "image_id": image_id, "image_tag": image, "elapsed_s": elapsed,
            "command": shlex.join(sys.orig_argv),
            "native_command": shlex.join(["cowan_reines_sim", *cmd[-4:]]),
        }
        (native / "execution.json").write_text(json.dumps(execution, indent=2) + "\n")
        output.mkdir()
        native.replace(output)
    print(f"Completed {count} events ({mode}, seed {seed}) in {elapsed:.2f} s: {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["rest", "moving"])
    parser.add_argument("seed", type=int)
    parser.add_argument("count", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument("--image", default="cowan-reines-sim:11.4.3")
    args = parser.parse_args()
    run(args.mode, args.seed, args.count, args.output, args.image)
