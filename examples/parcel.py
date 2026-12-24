"""Mail an acoustic request to yourself inside a second request."""

from typing import NamedTuple

from repeat import app as practice
from repeat import request

from callbywav import App, Clip, Recording, wire

parcel = App(schema=8)


class Receipt(NamedTuple):
    """Report the sample count and return the enclosed recording."""

    samples: int
    enclosed: Recording


@parcel.route("/parcel", operation=1)
def deliver(enclosed: Recording) -> Receipt:
    """Preserve every sample without dispatching an inner call."""
    return Receipt(len(enclosed) // 2, enclosed)


def main():
    """Check that a nested request survives a round trip."""
    inner = request()
    outer = parcel.request("/parcel", 17, enclosed=Clip(wire.samples(inner.wav)))
    receipt = outer.receive(parcel.serve(outer.wav))
    recovered = wire.wav(receipt["enclosed"])
    if recovered != inner.wav:
        raise ValueError("Enclosed request changed")
    print("Recovered", receipt["samples"], "samples byte for byte")
    # Only the recipient chooses to execute the recovered message.
    print(inner.receive(practice.serve(recovered))["summary"])


if __name__ == "__main__":
    main()
