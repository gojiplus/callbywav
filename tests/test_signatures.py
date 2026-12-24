from typing import Annotated

import pytest

from callbywav import Accept, App, Client, Clip, Encoded, Recording, RejectedError, wire
from examples import repeat
from examples.boomerang import app as boomerang


def test_ordinary_signature():
    app = App(12)

    @app.route("/palindrome", operation=1)
    def palindrome(text: str, ignore_case: bool = True) -> bool:
        if ignore_case:
            text = text.casefold()
        return text == text[::-1]

    assert palindrome("Racecar")
    for client in (app, Client(app.manifest())):
        plain = client.request("/palindrome", 7, text="Racecar")
        wrapped = client.request("/palindrome", 7, text=Encoded("Racecar"))
        assert plain.wav == wrapped.wav
        assert wire.decode(plain.wav)[4] == [[1, wire.V, "Racecar"]]
        assert plain.receive(app.serve(plain.wav)) == {"result": True}
        strict = client.request("/palindrome", 8, text="Racecar", ignore_case=False)
        assert strict.receive(app.serve(strict.wav)) == {"result": False}


def test_absence_is_distinct_from_null():
    app = App(12)

    @app.route("/label", operation=1)
    def label(
        prefix: str | None = "hello", *, name: str, suffix: str | None = None
    ) -> str:
        return f"{prefix}/{name}/{suffix}"

    for client in (app, Client(app.manifest())):
        absent = client.request("/label", 1, name="Alice")
        explicit = client.request("/label", 2, name="Alice", prefix=None)
        assert wire.decode(absent.wav)[4] == [[2, wire.V, "Alice"]]
        assert wire.decode(explicit.wav)[4] == [[1, wire.V, None], [2, wire.V, "Alice"]]
        assert absent.receive(app.serve(absent.wav))["result"] == "hello/Alice/None"
        assert explicit.receive(app.serve(explicit.wav))["result"] == "None/Alice/None"
        with pytest.raises(ValueError, match="Expected fields"):
            client.request("/label", 3, prefix="hi")
    for rows in ([], [(2, wire.V, "Alice"), (4, wire.V, None)]):
        error = app.serve(wire.encode(0, 12, 1, 5, rows))
        assert wire.decode(error)[4] == [[1, 0, "fields"]]


def test_defaults_change_the_contract(tmp_path):
    path = tmp_path / "schema.json"
    for value in (1, 2):
        app = App(12)

        @app.route("/count", operation=1)
        def count(n: int = value) -> int:
            return n

        if value == 1:
            app.publish(path)
        else:
            with pytest.raises(ValueError, match="Contract changed"):
                app.verify(path)


def test_invalid_defaults_and_untyped_return():
    app = App(12)

    def bad(n: int = True) -> int:
        return n

    def mutable(n: list[int] = []) -> int:  # noqa: B006 - invalid signature fixture
        return len(n)

    def media(n: Recording = None) -> int:
        return 0

    def untyped(n: int):
        return n

    async def asynchronous(n: int) -> int:
        return n

    for fn in [bad, mutable, media, untyped, asynchronous]:
        with pytest.raises((TypeError, RejectedError)):
            app.route("/test", operation=1)(fn)


def test_wrong_result_type():
    app = App(12)

    @app.route("/bad", operation=1)
    def bad() -> int:
        return True

    packet = app.request("/bad", 1)
    with pytest.raises(RejectedError):
        packet.receive(app.serve(packet.wav))


def test_exact_never_selects_speech(monkeypatch):
    monkeypatch.setitem(
        repeat.app.recognizers, "digit", lambda _: pytest.fail("speech ran")
    )
    client = Client(repeat.app.manifest())
    args = {
        "direction": client.sound(repeat.PATH, "direction", "forward"),
        "phrase": Clip(wire.samples(repeat.fixture("practice"))),
    }
    packet = client.request(repeat.PATH, 42, copies=3, **args)
    assert packet.wav == repeat.fixture("exact_request")
    assert repeat.app.serve(packet.wav) == repeat.fixture("exact_reply")
    with pytest.raises(ValueError, match="invalid value"):
        client.request(repeat.PATH, 43, copies=b"three", **args)


@pytest.mark.parametrize("pause", [None, 0, 50])
def test_boomerang(pause):
    args = {} if pause is None else {"pause_ms": pause}
    call = Client(boomerang.manifest()).request(
        "/boomerang", 42, phrase=Clip(b"abcd"), **args
    )
    reply = boomerang.serve(call.wav)
    assert wire.decode(reply)[4][0][1] == wire.A
    padding = bytes(6400 if pause is None else pause * 32)
    assert call.receive(reply)["result"] == b"abcd" + padding + b"cdab"


def test_audio_requires_explicit_mode():
    app = App(12)

    @app.route("/choose", operation=1)
    def choose(word: Annotated[str, Accept(speech="word")]) -> str:
        return word

    with pytest.raises(ValueError, match="Use Speech"):
        app.request("/choose", 1, word="hello")
