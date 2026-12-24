"""Replay the two reference requests through a compiled route."""

import argparse
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

from pydantic import Field
from typing_extensions import TypedDict

from callbywav import Accept, App, Clip, Encoded, Sound, Speech, wire

FIXTURES = Path(__file__).with_name("fixtures")
PATH = "/practice/repeat"
FORWARD = wire.tone(2) * 6 + wire.tone(8) * 6
REVERSE = wire.tone(8) * 6 + wire.tone(2) * 6
Choice = Literal["forward", "reverse"]
Direction = Annotated[
    Choice,
    Accept(
        enum={0: "forward", 1: "reverse"},
        sounds={FORWARD: "forward", REVERSE: "reverse"},
    ),
]
Count = Annotated[int, Field(ge=1, le=5)]
Copies = Annotated[Count, Accept(value=True, speech="digit", error="count")]
Phrase = Annotated[
    bytes, Field(min_length=2, max_length=320000), Accept(clip=True, error="mode")
]


class Summary(TypedDict):
    """Describe how the phrase was transformed."""

    copies: Count
    direction: Choice


class Result(NamedTuple):
    """Return the summary alongside the complete output recording."""

    summary: Summary
    output: Annotated[bytes, Accept(clip=True)]


app = App(schema=7)


@app.route(PATH, operation=1)
def repeat(direction: Direction, copies: Copies, phrase: Phrase) -> Result:
    """Repeat a phrase with a fixed gap, optionally reversing each copy."""
    if direction == "reverse":
        phrase = b"".join(phrase[i : i + 2] for i in range(len(phrase) - 2, -1, -2))
    return Result(
        {"direction": direction, "copies": copies}, bytes(6400).join([phrase] * copies)
    )


def fixture(name):
    """Read a bundled reference WAV by stem."""
    return (FIXTURES / f"{name}.wav").read_bytes()


def request(spoken=False):
    """Rebuild the reference request with exact or spoken copy count."""
    return app.request(
        PATH,
        42,
        direction=Sound(FORWARD),
        copies=Speech(wire.samples(fixture("three"))) if spoken else Encoded(3),
        phrase=Clip(wire.samples(fixture("practice"))),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speech", action="store_true")
    parser.add_argument(
        "--save", type=Path, help="New directory for request, reply and output WAVs"
    )
    options = parser.parse_args()
    if options.speech:
        from digits import asr

        app.recognizers["digit"] = asr
    packet = request(options.speech)
    reply = app.serve(packet.wav)
    result = packet.receive(reply)
    print(result["summary"], len(result["output"]) // 2, "samples")
    print(
        "Seconds",
        len(wire.samples(packet.wav)) / 32000,
        len(wire.samples(reply)) / 32000,
    )
    if options.save:
        options.save.mkdir(parents=True)
        packet.save(options.save / "request.wav")
        (options.save / "reply.wav").write_bytes(reply)
        (options.save / "output.wav").write_bytes(wire.wav(result["output"]))
