"""Use a separate Python process as the referee. Only WAVs cross the pipes."""

import argparse
import subprocess
import sys
from pathlib import Path

from callbywav import Client, Clip, wire

HERE = Path(__file__).resolve().parent


def run(target_ms, left, right):
    """Send two recordings to a local referee in another process."""
    client = Client.load(HERE / "photo_finish.json")
    call = client.request(
        "/photo-finish",
        1,
        left=Clip(wire.samples(left.read_bytes())),
        right=Clip(wire.samples(right.read_bytes())),
        target_ms=target_ms,
    )
    reply = subprocess.check_output(  # noqa: S603 - fixed bundled script
        [sys.executable, str(HERE / "photo_finish.py")], input=call.wav
    )
    return call.receive(reply)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-ms", type=int, default=700)
    for side, word in [("left", "practice"), ("right", "three")]:
        parser.add_argument(
            f"--{side}", type=Path, default=HERE / "fixtures" / f"{word}.wav"
        )
    args = parser.parse_args()
    result = run(args.target_ms, args.left, args.right)
    print(f"Target {args.target_ms} ms")
    for side in ("left", "right"):
        ms = result[side + "_samples"] / 16
        print(f"{side:5}  {getattr(args, side).name}  {ms:g} ms")
    print("Winner", result["winner"])
