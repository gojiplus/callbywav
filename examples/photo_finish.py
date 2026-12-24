"""Which recording finishes closest to the target time?"""

import sys
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

from pydantic import Field

from callbywav import App, Recording

app = App(schema=10)
Milliseconds = Annotated[int, Field(ge=1, le=60000)]
CONTRACT = Path(__file__).with_name("photo_finish.json")


class Score(NamedTuple):
    """Report the closer clip and both lengths in samples."""

    winner: Literal["left", "right", "tie"]
    left_samples: int
    right_samples: int


@app.route("/photo-finish", operation=1)
def compare(left: Recording, right: Recording, target_ms: Milliseconds) -> Score:
    """Compare distances from the target including recorded silence."""
    target = 16 * target_ms
    a, b = len(left) // 2, len(right) // 2
    difference = abs(a - target) - abs(b - target)
    winner = "left" if difference < 0 else "right" if difference > 0 else "tie"
    return Score(winner, a, b)


if __name__ == "__main__":
    if sys.argv[1:] == ["--publish"]:
        app.publish(CONTRACT)
    else:
        app.verify(CONTRACT)
        sys.stdout.buffer.write(app.serve(sys.stdin.buffer.read()))
