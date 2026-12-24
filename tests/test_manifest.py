import json

import pytest

from callbywav import Client, Clip, Encoded, EnumCode, Speech, wire
from examples.photo_finish import CONTRACT
from examples.photo_finish import app as referee
from examples.race import run
from examples.repeat import FIXTURES, PATH, app, fixture


def recording(name):
    return wire.samples(fixture(name))


@pytest.mark.parametrize("spoken", [False, True])
def test_client_reference(tmp_path, spoken):
    path = tmp_path / "practice.json"
    app.publish(path)
    app.publish(path)
    client = Client.load(path)
    packet = client.request(
        PATH,
        42,
        direction=client.sound(PATH, "direction", "forward"),
        copies=Speech(recording("three")) if spoken else Encoded(3),
        phrase=Clip(recording("practice")),
    )
    label = "spoken" if spoken else "exact"
    assert packet.wav == fixture(label + "_request")
    assert packet.receive(fixture(label + "_reply"))["output"] == bytes(6400).join(
        [recording("practice")] * 3
    )


@pytest.mark.parametrize("kind", ["order", "tone", "bound", "speech"])
def test_drift(tmp_path, kind):
    data = json.loads(app.manifest())
    fields = data["routes"][PATH]["inputs"]
    if kind == "order":
        fields[0]["name"], fields[1]["name"] = fields[1]["name"], fields[0]["name"]
    if kind == "tone":
        a, b = fields[0]["sounds"]
        a[1], b[1] = b[1], a[1]
    if kind == "bound":
        fields[1]["rules"]["maximum"] = 6
    if kind == "speech":
        fields[1]["speech"] = "different"
    path = tmp_path / "published.json"
    original = json.dumps(data, sort_keys=True, indent=2) + "\n"
    path.write_text(original)
    with pytest.raises(ValueError, match="Contract changed"):
        app.publish(path)
    assert path.read_text() == original


def test_reject_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        app.verify(tmp_path / "missing.json")


@pytest.mark.parametrize("kind", ["duplicate", "foreign", "position", "mode"])
def test_invalid_manifest(kind):
    data = json.loads(app.manifest())
    fields = data["routes"][PATH]["inputs"]
    if kind == "duplicate":
        fields[0]["sounds"].append(fields[0]["sounds"][0])
    if kind == "foreign":
        fields[1]["rules"]["$ref"] = "https://example.invalid/schema"
    if kind == "position":
        fields[1]["id"] = 1
    if kind == "mode":
        fields[0]["accept"].append("OTHER")
    with pytest.raises(
        ValueError, match=r"duplicate code|inline schemas|invalid field|inconsistent"
    ):
        Client(json.dumps(data))


@pytest.mark.parametrize("arg", [Encoded(True), Encoded(6), Encoded("3"), EnumCode(1)])
def test_bad_client_input(arg):
    client = Client(app.manifest())
    with pytest.raises(ValueError, match=r"invalid value|Use Encoded"):
        client.request(PATH, 1, direction=EnumCode(0), copies=arg, phrase=Clip(b"ab"))


def test_client_reply_validation():
    client = Client.load(CONTRACT)
    packet = client.request(
        "/photo-finish", 1, left=Clip(b"ab"), right=Clip(b"cd"), target_ms=Encoded(1)
    )
    bad = wire.encode(1, 10, 1, 1, [(1, 0, "neither"), (2, 0, 1), (3, 0, 1)])
    with pytest.raises(ValueError, match="invalid value"):
        packet.receive(bad)
    assert packet.receive(referee.serve(packet.wav))["winner"] == "tie"


@pytest.mark.parametrize(("ms", "winner"), [(650, "right"), (700, "left")])
def test_separate_process(ms, winner):
    result = run(ms, FIXTURES / "practice.wav", FIXTURES / "three.wav")
    assert result == {"winner": winner, "left_samples": 11330, "right_samples": 10340}


def test_helpful_argument_error():
    with pytest.raises(ValueError, match=r"Use Clip\(\.\.\.\) for left"):
        Client.load(CONTRACT).request(
            "/photo-finish", 1, left=b"ab", right=Clip(b"cd"), target_ms=1
        )
