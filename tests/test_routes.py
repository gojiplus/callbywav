from typing import Annotated, NamedTuple

import pytest

from callbywav import Accept, App, Clip, Encoded, EnumCode, RejectedError, wire
from examples.digits import asr
from examples.repeat import PATH, app, fixture, request


def test_contract():
    schema = app.describe(PATH)
    assert schema["schema"] == 7
    assert schema["operation"] == 1
    assert [f["id"] for f in schema["inputs"].values()] == [1, 2, 3]
    assert schema["inputs"]["copies"]["accept"] == ["VALUE", "SPEECH"]
    assert schema["inputs"]["copies"]["schema"]["maximum"] == 5
    assert schema["inputs"]["direction"]["codes"] == {0: "forward", 1: "reverse"}


@pytest.mark.parametrize("spoken", [False, True])
def test_reference(spoken, monkeypatch):
    label = "spoken" if spoken else "exact"
    if spoken:
        pytest.importorskip("pocketsphinx")
        monkeypatch.setitem(app.recognizers, "digit", asr)
    packet = request(spoken)
    assert packet.wav == fixture(label + "_request")
    reply = app.serve(packet.wav)
    assert reply == fixture(label + "_reply") == fixture("exact_reply")
    result = packet.receive(reply)
    assert result["summary"] == {"copies": 3, "direction": "forward"}
    assert result["output"] == bytes(6400).join([wire.samples(fixture("practice"))] * 3)
    with pytest.raises(ValueError, match="unexpected reply"):
        packet.receive(reply)


def test_reference_bytes():
    pcm = wire.samples(request().wav)
    assert wire.demod(pcm[: 32 * 640]).hex() == (
        "415202001785000701182a8383010219078083020003830304192c42d157ec58"
    )


def test_speech_scope(monkeypatch):
    packet = request(True)
    with pytest.raises(RejectedError, match="speech_disabled"):
        packet.receive(app.serve(packet.wav))
    seen = []
    monkeypatch.setitem(app.recognizers, "digit", lambda pcm: seen.append(pcm) or 3)
    assert app.serve(packet.wav) == fixture("exact_reply")
    assert seen == [wire.samples(fixture("three"))]


def test_reverse():
    packet = app.request(
        PATH, 1, direction=EnumCode(1), copies=Encoded(1), phrase=Clip(b"abcd")
    )
    assert packet.receive(app.serve(packet.wav))["output"] == b"cdab"


def test_nested():
    pcm = wire.samples(request().wav)
    blob = wire.encode(0, 7, 1, 1, [(1, wire.E, 0), (2, wire.V, 1), (3, wire.A, pcm)])
    assert wire.decode(app.serve(blob))[4][1][2] == pcm


@pytest.mark.parametrize(
    ("field", "tag", "value", "error"),
    [
        (1, wire.E, 2, "symbol"),
        (1, wire.S, b"xx", "symbol"),
        (2, wire.V, True, "count"),
        (2, wire.V, 0, "count"),
        (2, wire.V, 6, "count"),
        (2, wire.V, "3", "count"),
        (3, wire.T, b"xx", "mode"),
        (3, wire.A, bytes(320002), "mode"),
    ],
)
def test_invalid_before_speech(field, tag, value, error, monkeypatch):
    monkeypatch.setitem(app.recognizers, "digit", lambda _: pytest.fail("called ASR"))
    message = wire.decode(request(True).wav)
    message[4][field - 1] = [field, tag, value]
    assert wire.decode(app.serve(wire.encode(*message))) == [
        2,
        7,
        1,
        42,
        [[1, wire.V, error]],
    ]


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p[:-2],
        lambda p: b"00" + p[2:],
        lambda p: p + b"00",
        lambda p: p[:-2] + bytes([p[-2] ^ 1, p[-1]]),
    ],
)
def test_damage(change, monkeypatch):
    monkeypatch.setitem(app.recognizers, "digit", lambda _: pytest.fail("called ASR"))
    with pytest.raises(ValueError, match=r"crc|tone|trailing"):
        app.serve(wire.wav(change(wire.samples(request(True).wav))))


def test_bad_route_and_reply():
    unknown = wire.encode(0, 8, 1, 42, [])
    assert wire.decode(app.serve(unknown)) == [2, 8, 1, 42, [[1, 0, "unknown_route"]]]
    packet = request()
    for index in (1, 2, 3):
        msg = wire.decode(fixture("exact_reply"))
        msg[index] += 1
        with pytest.raises(ValueError, match="unexpected reply"):
            packet.receive(wire.encode(*msg))
    with pytest.raises(ValueError, match="expected request"):
        app.serve(fixture("exact_reply"))
    with pytest.raises(ValueError, match="Expected fields"):
        app.request(PATH, 1, phrase=Clip(b"ab"))


def test_bad_wire():
    for fields in [[(1, 0, 2), (1, 0, 3)], [(1, 7, 2)], [(1, wire.A, b"x")]]:
        with pytest.raises(ValueError, match=r"order or tag|media"):
            wire.encode(0, 1, 1, 1, fields)
    with pytest.raises(ValueError, match="size"):
        wire.decode(wire.wav(wire.mod(wire.MAGIC + b"\x00\x08" + bytes(8))))


def test_arbitrary_route():
    routes = App(2)

    class Result(NamedTuple):
        data: dict

    @routes.route("/echo", operation=8)
    def echo(data: dict) -> Result:
        return Result(data)

    data = {"x": ["007", 7, True, None, "नमस्ते", b"\x00\xff", -56]}
    packet = routes.request("/echo", 0, data=Encoded(data))
    assert packet.receive(routes.serve(packet.wav)) == {"data": data}
    with pytest.raises(ValueError, match="duplicate route"):
        routes.route("/other", operation=8)(echo)
    with pytest.raises(TypeError):
        routes.route("/bad", operation=9)(lambda x: x)


def test_revalidate_speech():
    routes = App(2, recognizers={"digit": lambda _: True})

    class Result(NamedTuple):
        count: int

    @routes.route("/count", operation=1)
    def count(n: Annotated[int, Accept(speech="digit")]) -> Result:
        pytest.fail("handler ran")

    assert (
        wire.decode(routes.serve(wire.encode(0, 2, 1, 9, [(1, wire.T, b"ab")])))[0] == 2
    )
