"""Acoustic RPC draft 0.2. Offline conformance example for trusted fixtures."""

import io
import wave
import zlib
from importlib.resources import files
from typing import Any

import cbor2

V, E, S, T, A = range(5)
MAGIC = b"AR\x02"


def check(cond, code):
    """Reject malformed input with the supplied reason."""
    if not cond:
        raise ValueError(code)


def natural(n, upper):
    """Check an unsigned integer bound while excluding booleans."""
    return type(n) is int and 0 <= n <= upper


def wav(pcm):
    """Wrap raw mono PCM16 samples in a 16 kHz WAV."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes(pcm)
    return out.getvalue()


def samples(file):
    """Extract PCM after checking the WAV profile and sample count."""
    with wave.open(io.BytesIO(file), "rb") as w:
        check(
            w.getparams()[:3] == (1, 2, 16000) and w.getcomptype() == "NONE", "format"
        )
        n = w.getnframes()
        check(0 < n <= 1920000, "limit")
        data = w.readframes(n)
        check(len(data) == 2 * n, "truncated")
    return data


# The draft defines these samples as authoritative across platforms.
_data = files(__package__).joinpath("symbols.pcm").read_bytes()
check(len(_data) == 5120, "tone table")
TABLE = tuple(_data[i : i + 320] for i in range(0, 5120, 320))


def tone(k):
    """Return the canonical 160 samples for one four-bit symbol."""
    return TABLE[k]


LOOKUP = {v: k for k, v in enumerate(TABLE)}


def mod(data):
    """Encode control bytes as pairs of symbols, high nibble first."""
    return b"".join(TABLE[n] for b in data for n in (b >> 4, b & 15))


def demod(data):
    """Require exact symbol matches at known sample boundaries."""
    check(len(data) % 640 == 0, "alignment")
    try:
        return bytes(
            (LOOKUP[data[i : i + 320]] << 4) | LOOKUP[data[i + 320 : i + 640]]
            for i in range(0, len(data), 640)
        )
    except KeyError:
        raise ValueError("noncanonical tone") from None


def value(x, d=0):
    """Check the depth and permitted types of a control value."""
    check(d <= 8, "depth")
    if type(x) is dict:
        check(all(type(k) is str for k in x), "map key")
        for y in x.values():
            value(y, d + 1)
    elif type(x) is list:
        for y in x:
            value(y, d + 1)
    elif type(x) is int:
        check(-(2**63) <= x < 2**63, "integer")
    else:
        check(type(x) in (type(None), bool, str, bytes), "type")


def shape(m: list[Any]):
    """Validate the header and strictly ordered field directory."""
    check(type(m) is list and len(m) == 5, "message")
    kind, schema, op, tx, fields = m
    check(
        natural(kind, 2)
        and natural(schema, 65535)
        and schema
        and natural(op, 65535)
        and op
        and natural(tx, 2**32 - 1),
        "header",
    )
    if type(fields) is not list or len(fields) > 32:
        raise ValueError("fields")
    last = 0
    for f in fields:
        if type(f) is not list or len(f) != 3:
            raise ValueError("field")
        k, tag, v = f
        check(natural(k, 255) and k > last and natural(tag, 4), "order or tag")
        last = k
        if tag == V:
            value(v)
        elif tag == E:
            check(natural(v, 65535), "enum")
        else:
            check(natural(v, 1920000) and v > 0, "length")
    if kind == 2:
        check(
            len(fields) == 1 and fields[0][:2] == [1, V] and type(fields[0][2]) is str,
            "error",
        )


def encode(kind, schema, op, tx, fields):
    """Build a complete WAV with length-delimited media and a checksum."""
    rows = []
    chunks = []
    for key, tag, v in fields:
        if tag in (S, T, A):
            check(type(v) is bytes and len(v) % 2 == 0, "media")
            chunks.append(v)
            v = len(v) // 2
        rows.append([key, tag, v])
    m = [kind, schema, op, tx, rows]
    shape(m)
    meta = cbor2.dumps(m, canonical=True)
    check(len(meta) <= 1024, "size")
    data = MAGIC + len(meta).to_bytes(2, "big") + meta
    raw = b"".join(chunks)
    crc = zlib.crc32(data + raw).to_bytes(4, "big")
    pcm = mod(data + crc) + raw
    check(len(pcm) <= 3840000, "limit")
    return wav(pcm)


def decode(file):
    """Verify a WAV and replace media lengths with the corresponding samples."""
    pcm = samples(file)
    header = demod(pcm[:3200])
    check(len(header) == 5 and header[:3] == MAGIC, "version")
    n = int.from_bytes(header[3:], "big")
    check(0 < n <= 1024 and len(pcm) >= 640 * (9 + n), "size")
    end = 640 * (9 + n)
    data = demod(pcm[:end])
    raw = pcm[end:]
    check(zlib.crc32(data[:-4] + raw) == int.from_bytes(data[-4:], "big"), "crc")
    m = cbor2.loads(data[5:-4])
    shape(m)
    check(cbor2.dumps(m, canonical=True) == data[5:-4], "canonical")
    i = 0
    for f in m[4]:
        if f[1] in (S, T, A):
            j = i + 2 * f[2]
            check(j <= len(raw), "overrun")
            f[2] = raw[i:j]
            i = j
    check(i == len(raw), "trailing data")
    return m
