"""Return a phrase followed by the same samples in reverse order."""

import argparse
from array import array
from pathlib import Path
from typing import Annotated

from pydantic import Field

from callbywav import App, Client, Clip, Recording, wire

app = App(schema=11)
# Leave space for two copies, the pause and the control tones in a 120 s reply.
Phrase = Annotated[Recording, Field(max_length=55 * 32000)]
Pause = Annotated[int, Field(ge=0, le=2000)]


@app.route("/boomerang", operation=1)
def boomerang(phrase: Phrase, pause_ms: Pause = 200) -> Recording:
    """Append a pause and the original samples in reverse order."""
    samples = array("h", phrase)
    samples.reverse()
    return phrase + bytes(32 * pause_ms) + samples.tobytes()


def main():
    """Run a local call and optionally save its extracted recording."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source",
        nargs="?",
        type=Path,
        default=Path(__file__).parent / "fixtures" / "practice.wav",
    )
    parser.add_argument("--pause-ms", type=int)
    parser.add_argument(
        "--save", type=Path, help="Write the extracted clip to a new WAV"
    )
    options = parser.parse_args()
    client = Client(app.manifest())
    args = {"phrase": Clip(wire.samples(options.source.read_bytes()))}
    if options.pause_ms is not None:
        args["pause_ms"] = options.pause_ms
    try:
        call = client.request("/boomerang", 1, **args)
    except ValueError:
        parser.error("Use a clip of at most 55 seconds and a pause of 0 to 2000 ms.")
    reply = app.serve(call.wav)
    output = call.receive(reply)["result"]
    print("Request fields", [row[0] for row in wire.decode(call.wav)[4]])
    print("Output", len(output) // 2, "samples")
    if options.save:
        with options.save.open("xb") as file:
            file.write(wire.wav(output))


if __name__ == "__main__":
    main()
