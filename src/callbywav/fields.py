"""Compile typed functions into local Acoustic RPC v0.2 routes."""

from dataclasses import dataclass
from inspect import Parameter
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, cast, get_args, get_origin

from pydantic import TypeAdapter, ValidationError

from . import wire

if TYPE_CHECKING:
    from collections.abc import Mapping

MODES = ("VALUE", "ENUM", "SOUND", "SPEECH", "CLIP")


@dataclass(frozen=True)
class Argument:
    """Pair a representation tag with its original payload."""

    tag: int
    payload: object


class Encoded(Argument):
    """Send an exact value in the control section."""

    def __init__(self, value):
        """Store the supplied value with its representation tag."""
        super().__init__(wire.V, value)


class EnumCode(Argument):
    """Select an integer entry in the field's codebook."""

    def __init__(self, code):
        """Store the supplied code with its representation tag."""
        super().__init__(wire.E, code)


class Sound(Argument):
    """Match raw PCM against the field's sound dictionary."""

    def __init__(self, samples):
        """Store the supplied samples with its representation tag."""
        super().__init__(wire.S, samples)


class Speech(Argument):
    """Pass only these PCM samples to the field's recognizer."""

    def __init__(self, samples):
        """Store the supplied samples with its representation tag."""
        super().__init__(wire.T, samples)


class Clip(Argument):
    """Carry PCM samples without interpreting their contents."""

    def __init__(self, samples):
        """Store the supplied samples with its representation tag."""
        super().__init__(wire.A, samples)


@dataclass(frozen=True)
class Accept:
    """Declare allowed argument representations in an Annotated type."""

    value: bool = False
    enum: Mapping[int, object] | None = None
    sounds: Mapping[bytes, object] | None = None
    speech: str | None = None
    clip: bool = False
    error: str = "fields"


Recording = Annotated[bytes, Accept(clip=True)]


class RejectedError(ValueError):
    """An application error that can travel back to the caller."""


class Field:
    """Combine a type validator with one field's decoding policy."""

    @classmethod
    def from_annotation(cls, annotation, default: object = Parameter.empty):
        """Separate acoustic metadata from ordinary Python type constraints."""
        policy = Accept(value=True)
        if get_origin(annotation) is Annotated:
            base, *metadata = get_args(annotation)
            policies = [m for m in metadata if isinstance(m, Accept)]
            if policies:
                (policy,) = policies
                rest = [m for m in metadata if not isinstance(m, Accept)]
                annotation = Annotated[base, *rest] if rest else base
        return cls(TypeAdapter(cast("Any", annotation)), policy, default)

    def __init__(self, validator, policy, default: object = Parameter.empty):
        """Check the codebooks and defaults before accepting any requests."""
        self.validator = validator
        self.policy = policy
        self.codes = dict(policy.enum or {})
        self.sounds = dict(policy.sounds or {})
        for key in self.codes:
            wire.check(wire.natural(key, 65535), "enum")
        for sound in self.sounds:
            wire.check(type(sound) is bytes and sound and len(sound) % 2 == 0, "sound")
        for value in (*self.codes.values(), *self.sounds.values()):
            self.validate(value)
        enabled = (policy.value, self.codes, self.sounds, policy.speech, policy.clip)
        self.tags = tuple(i for i, allowed in enumerate(enabled) if allowed)
        wire.check(self.tags, "no representations")
        self.default = default
        if not self.required:
            if wire.V not in self.tags or type(default) not in (
                int,
                str,
                bool,
                type(None),
            ):
                raise TypeError(
                    "Defaults require a scalar VALUE (int, str, bool or None)"
                )
            wire.value(default)
            self.validate(default)

    @property
    def required(self):
        """Return whether the caller must supply this field."""
        return self.default is Parameter.empty

    def describe(self, index):
        """Describe a field using its one-based position in the signature."""
        info: dict[str, object] = {
            "id": index,
            "accept": [MODES[t] for t in self.tags],
            "schema": self.validator.json_schema(),
            "codes": self.codes.copy(),
            "speech": self.policy.speech,
            "error": self.policy.error,
        }

        if not self.required:
            info["default"] = self.default
        return info

    def validate(self, value):
        """Reject values that would require coercion."""
        try:
            return self.validator.validate_python(value, strict=True)
        except ValidationError as exc:
            raise RejectedError(self.policy.error) from exc

    def decode(self, tag, payload, recognizers):
        """Resolve a permitted wire representation and validate its meaning."""
        if tag in (wire.E, wire.S):
            book = self.codes if tag == wire.E else self.sounds
            if payload not in book:
                raise RejectedError("symbol")
            payload = book[payload]
        elif tag == wire.T:
            recognize = recognizers.get(self.policy.speech)
            if recognize is None:
                raise RejectedError("speech_disabled")
            payload = recognize(payload)
            if payload is None:
                raise RejectedError("unclear")
        return self.validate(payload)


def bind(fields, rows, recognizers):
    # IDs are positions in the signature, even when optional fields are absent.
    """Bind numbered inputs, resolving deterministic values before speech."""
    by_id = {index: (tag, value) for index, tag, value in rows}
    if any(index > len(fields) for index in by_id):
        raise RejectedError("fields")
    pending = []
    args = {}
    for index, (name, field) in enumerate(fields.items(), 1):
        if index not in by_id:
            if field.required:
                raise RejectedError("fields")
            args[name] = field.default
            continue
        tag, value = by_id[index]
        if tag not in field.tags:
            raise RejectedError("mode")
        pending.append((name, field, tag, value))
    # Finish deterministic validation before sending any span to recognition.
    for name, field, tag, value in sorted(pending, key=lambda item: item[2] == wire.T):
        args[name] = field.decode(tag, value, recognizers)
    return args


@dataclass
class Request:
    """Track the identifiers and expected response fields of a single call."""

    wav: bytes
    ids: tuple[int, int, int]
    outputs: dict
    completed: bool = False

    def save(self, path):
        """Write the complete request WAV to disk."""
        Path(path).write_bytes(self.wav)

    def receive(self, blob):
        """Validate a correlated reply and consume this call exactly once."""
        kind, schema, op, tx, rows = wire.decode(blob)
        wire.check(
            not self.completed and kind in (1, 2) and (schema, op, tx) == self.ids,
            "unexpected reply",
        )
        if kind == 2:
            self.completed = True
            raise RejectedError(rows[0][2])
        result = bind(self.outputs, rows, {})
        self.completed = True
        return result


def build_request(schema, op, fields, outputs, request_id, args):
    """Encode supplied arguments, preserving positions of omitted defaults."""
    missing = [k for k, f in fields.items() if f.required and k not in args]
    if missing or args.keys() - fields.keys():
        raise ValueError(f"Expected fields {list(fields)}, received {list(args)}")
    rows = []
    for i, (name, field) in enumerate(fields.items(), 1):
        if name not in args:
            continue
        arg = args[name]
        if not isinstance(arg, Argument) and wire.V in field.tags:
            arg = Encoded(arg)
        if not isinstance(arg, Argument) or arg.tag not in field.tags:
            wrappers = (Encoded, EnumCode, Sound, Speech, Clip)
            choices = " or ".join(f"{wrappers[t].__name__}(...)" for t in field.tags)
            raise ValueError(f"Use {choices} for {name}")
        if arg.tag != wire.T:
            field.decode(arg.tag, arg.payload, {})
        rows.append((i, arg.tag, arg.payload))
    ids = (schema, op, request_id)
    return Request(wire.encode(0, *ids, rows), ids, outputs)
