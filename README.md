# Call by WAV

<!-- SPHINX-START -->

Call by WAV is a Python package for sending a function call and its reply
as WAV files. The caller encodes the function ID and arguments in the
audio samples. The receiver runs a registered Python function and encodes
its answer the same way. Both sides agree on the function signature first.

Use it when the waveform has to carry the whole message. If you can send
ordinary data alongside the audio, a JSON request with file attachments
is simpler and usually smaller. This experimental implementation of
[Acoustic RPC](https://github.com/gojiplus/callbywav/blob/main/acoustic_rpc_v0.2.md) works with intact digital files.

In [the repeat example](https://github.com/gojiplus/callbywav/blob/main/examples/repeat.py), a short sound means “forward,”
an integer says how many copies to make, and a recording supplies the phrase.
Swap the integer for a recording of someone saying “three” and only that
field goes to a speech recognizer. Both requests produce the same reply.

## Your first call

Install the package from GitHub with Python 3.13 or newer and Git. The examples
below use the repository checkout.

```sh
git clone --depth=1 https://github.com/gojiplus/callbywav.git
cd callbywav
uv run python examples/boomerang.py
```

To use it in another project, run
`uv add git+https://github.com/gojiplus/callbywav.git`.
You can also run `python -m pip install .` from the checkout.

Try a plain Python function in `uv run python`. This example sends the text
as exact data in the tones.

```python
from callbywav import App

app = App(schema=12)


@app.route("/palindrome", operation=1)
def palindrome(text: str, ignore_case: bool = True) -> bool:
    if ignore_case:
        text = text.casefold()
    return text == text[::-1]


call = app.request("/palindrome", 1, text="Racecar")
reply = app.serve(call.wav)
print(call.receive(reply))
# {'result': True}
```

Try `ignore_case=False` in the request. The capital R makes the answer
false. The default travels in the shared contract. When you omit a field,
the sender leaves it out of the WAV and the server applies the default.

## Try the supplied recordings

From this folder with [uv](https://docs.astral.sh/uv/), run any of these
commands. The first run installs the dependencies. Processing runs locally.

```sh
uv run --python 3.13 python examples/repeat.py
uv run --python 3.13 --extra speech python examples/repeat.py --speech
uv run --python 3.13 python examples/parcel.py
uv run --python 3.13 python examples/boomerang.py --save boomerang.wav
```

Add `--save build/exact` to the first command to write the request, reply,
and extracted `output.wav` in a new directory. Listen at low volume.
The request and reply start with a burst of data tones. The output contains
only the repeated phrase.

| Input for copies | Request | Reply | Output samples |
|---|---:|---:|---:|
| [Integer 3](https://github.com/gojiplus/callbywav/blob/main/examples/fixtures/exact_request.wav) | 1.468125 s | [3.564375 s](https://github.com/gojiplus/callbywav/blob/main/examples/fixtures/exact_reply.wav) | 40,390 |
| [Spoken three](https://github.com/gojiplus/callbywav/blob/main/examples/fixtures/spoken_request.wav) | 2.154375 s | [3.564375 s](https://github.com/gojiplus/callbywav/blob/main/examples/fixtures/spoken_reply.wav) | 40,390 |

[Parcel](https://github.com/gojiplus/callbywav/blob/main/examples/parcel.py) encloses the entire first request inside another
call. Its receiver returns all 23,490 samples without executing them.
The recipient explicitly opens the parcel and runs the enclosed request.
This works because each recording has a declared length. Even a full
packet header can safely occur inside a recording.

[Boomerang](https://github.com/gojiplus/callbywav/blob/main/examples/boomerang.py) returns one recording. You hear the
original phrase, 200 ms of silence and the phrase backward. Add
`--pause-ms 0` to remove the silence. Supply a WAV path as the first
argument to try your own recording, up to 55 seconds. Choose a fresh
output path each time.

## Try a separate client and server

[Photo finish](https://github.com/gojiplus/callbywav/blob/main/examples/photo_finish.py) asks which recording ends closer
to a target time. The [client](https://github.com/gojiplus/callbywav/blob/main/examples/race.py) knows only the published
[JSON contract](https://github.com/gojiplus/callbywav/blob/main/examples/photo_finish.json). It starts a separate Python
process and sends one WAV through standard input. The server checks the
contract before it reads the request and returns one WAV through standard
output. Both recordings stay local. Neither enters speech recognition.

```sh
uv run python examples/race.py --target-ms 700
uv run python examples/race.py --target-ms 650
```

| Target | Left, “practice” | Right, “three” | Closer |
|---|---:|---:|---|
| 700 ms | 708.125 ms | 646.25 ms | Left |
| 650 ms | 708.125 ms | 646.25 ms | Right |

Supply your own files with `--left a.wav --right b.wav`. The comparison
counts all samples, including silence. A tie returns `tie`.

## Return several named fields

Use a typed named tuple for more than one result.

```python
from pathlib import Path
from typing import NamedTuple

from callbywav import App, Clip, Recording, wire

app = App(schema=9)


class Answer(NamedTuple):
    label: str
    samples: int


@app.route("/measure", operation=1)
def measure(label: str, recording: Recording) -> Answer:
    return Answer(label, len(recording) // 2)


pcm = wire.samples(Path("examples/fixtures/practice.wav").read_bytes())
call = app.request("/measure", 42, label="practice", recording=Clip(pcm))
reply = app.serve(call.wav)
print(call.receive(reply))
# {'label': 'practice', 'samples': 11330}
```

`app.describe("/measure")` shows the generated field IDs, representations
and validation rules. The route name is local. The WAV carries numeric
schema, operation and request IDs. Pick a unique ID for each outstanding
request. A request object accepts one matching reply. Use `call.save(path)`
to send the WAV to a separate process with the same registered schema.

### Share a route without sharing its implementation

After registering the routes, run `app.publish("measure.json")` once and
distribute that file to clients. On server startup, call
`app.verify("measure.json")` after registration. Verification requires
an existing file. Publishing again checks the existing file and refuses
to overwrite a different contract.

A client can then use the following code with the same recording.

```python
from pathlib import Path

from callbywav import Client, Clip, wire

client = Client.load("measure.json")
pcm = wire.samples(Path("examples/fixtures/practice.wav").read_bytes())
call = client.request("/measure", 42, label="practice", recording=Clip(pcm))
```

Send `call.wav` to the server and pass the returned bytes to
`call.receive(reply)`. For a registered sound, the JSON contains the
exact PCM as Base64. For example, a client loaded from the repeat contract
can call `client.sound("/practice/repeat", "direction", "forward")`
to get the correct argument without copying tone definitions.

The contract is a Python package convention outside the draft's WAV format.
The file contains the public sound dictionary, so review it before sharing.
It supports inline JSON schemas, JSON dictionary values, and top-level
binary fields. Application code and recognizer behavior cannot be compared
by inspecting JSON. The server remains responsible for validating values.
Verification compares the complete generated file, including formatting.
Keep the original file under version control. For an incompatible change,
assign a new schema ID and publish a separate file.

### What the signature controls

Each parameter and each named result receives a field ID starting
at 1 in declaration order. Both peers must agree on the signature,
dictionaries and recognizer profiles. Allocate a new schema ID whenever
their meaning or order changes. The library cannot detect a reused ID
across processes.

| Caller supplies | Field declaration | Receiver behavior |
|---|---|---|
| `3` or `Encoded(3)` | `int` | Validate the decoded value strictly |
| `EnumCode(0)` | `Annotated[str, Accept(enum={0: "forward"})]` | Look up a field-specific index |
| `Sound(pcm)` | `Annotated[str, Accept(sounds={pcm: "forward"})]` | Match the exact registered samples |
| `Speech(pcm)` | `Annotated[int, Accept(value=True, speech="digit")]` | Use the named recognizer or accept an exact integer |
| `Clip(pcm)` | `Recording` | Preserve the samples unchanged |

Audio fields take raw 16 kHz mono little-endian signed PCM16 bytes.
Use `wire.samples(wav_bytes)` and `wire.wav(pcm)` at file boundaries.
Register a callable with `app.recognizers["digit"] = recognize`. It receives
only that field's samples and returns a typed value or `None` to abstain.
All deterministic fields are checked first. The [PocketSphinx example](https://github.com/gojiplus/callbywav/blob/main/examples/digits.py)
has a small English vocabulary and can mishear unrelated speech.

An ordinary return annotation creates one field named `result`. Use
`Recording` for raw audio and `bytes` for a small exact binary value.
The caller must explicitly mark every audio argument with `Clip`, `Sound`
or `Speech`. Plain values always select VALUE. The draft supports signed
64-bit integers, booleans, text, bytes, null, lists and text-keyed maps.
It excludes floats. Defaults may be integers, strings, booleans or
`None` on fields accepting VALUE. Passing `None` explicitly sends null
and requires a nullable annotation. Defaults are public. Changing one
requires a new schema ID.

A malformed envelope raises an exception before
dispatch. A valid envelope with an unknown route or invalid arguments
returns an error WAV. Receiving it raises `RejectedError` with the error code.

## Verify the implementation

```sh
uv run --python 3.13 --all-extras make check
make ci-docker
```

The tests compare both requests and replies against the supplied WAVs,
check the published control bytes, and exercise corruption, wrong reply IDs,
strict types and speech isolation. The [draft](https://github.com/gojiplus/callbywav/blob/main/acoustic_rpc_v0.2.md) defines
the format. The [original kit](https://github.com/gojiplus/callbywav/blob/main/acoustic_rpc_kit.zip) supplies the reference
codec, tone table, digit recognizer and fixtures. The package reads the
frozen tone table and compiles routes from annotations using Pydantic.

The original kit pins older dependencies. Use this checkout and its lockfile
for the current examples. Use only trusted local files. The checksum detects damage. It provides no
authentication or replay protection. This profile expects intact samples
starting at sample zero. Gain changes, added leading silence and lossy
compression can break decoding. There is no microphone transport, language
model or OpenAPI importer.
