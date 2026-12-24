"""Portable route declarations. No Python code is loaded from a contract."""

import json
from base64 import b64decode, b64encode
from inspect import Parameter
from pathlib import Path
from typing import Literal

import pydantic
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, JsonValue

from . import wire
from .fields import MODES, Accept, Field, RejectedError, Sound, build_request


class Model(BaseModel):
    """Require exact types and known keys in the shared JSON contract."""

    model_config = ConfigDict(extra="forbid", strict=True)


class Entry(Model):
    """Describe a single numbered argument or result."""

    id: int = pydantic.Field(ge=1, le=32)
    name: str = pydantic.Field(min_length=1)
    accept: list[str]
    rules: dict[str, JsonValue]
    codes: list[tuple[int, JsonValue]]
    sounds: list[tuple[str, JsonValue]]
    speech: str | None
    error: str
    default: int | str | bool | None = None

    def compile(self):
        """Restore binary sound keys and validate the representation table."""
        codes = dict(self.codes)
        sounds = {b64decode(key, validate=True): v for key, v in self.sounds}
        wire.check(
            len(codes) == len(self.codes) and len(sounds) == len(self.sounds),
            "duplicate code",
        )
        policy = Accept(
            value="VALUE" in self.accept,
            enum=codes,
            sounds=sounds,
            speech=self.speech,
            clip="CLIP" in self.accept,
            error=self.error,
        )
        default = (
            self.default if "default" in self.model_fields_set else Parameter.empty
        )
        field = Field(Rules(self.rules), policy, default)
        wire.check(
            [MODES[t] for t in field.tags] == self.accept,
            "inconsistent representations",
        )
        return field


def check_rules(obj, *, root=True):
    """Require inline schemas and top-level audio spans."""
    if isinstance(obj, dict):
        if not root and obj.get("format") == "binary":
            raise ValueError("Declare bytes as a top-level field")
        for key, value in obj.items():
            if key in ("$ref", "$dynamicRef", "$id", "$schema"):
                raise ValueError("Portable fields require inline schemas")
            check_rules(value, root=False)
    elif isinstance(obj, list):
        for value in obj:
            check_rules(value, root=False)


class Rules:
    """Validate portable fields without importing the handler."""

    def __init__(self, schema):
        """Check the schema once and prepare a reusable validator."""
        check_rules(schema)
        Draft202012Validator.check_schema(schema)
        self.validator = Draft202012Validator(schema)
        self.binary = schema.get("format") == "binary"

    def validate_python(self, value, *, strict):
        # One Latin-1 character per PCM byte preserves Pydantic's byte lengths.
        """Check the original value without converting its type."""
        wire.check(strict, "strict validation required")
        original = value
        if self.binary:
            if type(value) is not bytes:
                raise RejectedError("expected bytes")
            value = value.decode("latin1")
        if not self.validator.is_valid(value):
            raise RejectedError("invalid value")
        return original


class Route(Model):
    """Pair an operation ID with its input and output directories."""

    operation: int = pydantic.Field(ge=1, le=65535)
    inputs: list[Entry] = pydantic.Field(max_length=32)
    outputs: list[Entry] = pydantic.Field(max_length=32)


class Manifest(Model):
    """Identify a versioned collection of routes for the F16 carrier."""

    profile: Literal["AR02-F16"]
    schema_id: int = pydantic.Field(ge=1, le=65535)
    routes: dict[str, Route]


def dump(schema, routes):
    """Serialize codebooks and type constraints in stable order."""

    def group(fields):
        entries = []
        for index, (name, field) in enumerate(fields.items(), 1):
            info = field.describe(index)
            rules = info.pop("schema")
            check_rules(rules)
            codes = sorted(info.pop("codes").items())
            sounds = [
                (b64encode(k).decode("ascii"), v)
                for k, v in sorted(field.sounds.items())
            ]
            entries.append(
                Entry(name=name, rules=rules, codes=codes, sounds=sounds, **info)
            )
        return entries

    data = Manifest(
        profile="AR02-F16",
        schema_id=schema,
        routes={
            path: Route(operation=op, inputs=group(inputs), outputs=group(outputs))
            for path, (op, inputs, outputs) in routes.items()
        },
    )
    return (
        json.dumps(
            data.model_dump(mode="json", exclude_unset=True),
            sort_keys=True,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    )


def compile_group(entries):
    """Require consecutive positions and unique names within one directory."""
    fields = {}
    for index, entry in enumerate(entries, 1):
        wire.check(
            entry.id == index and entry.name not in fields, "invalid field directory"
        )
        fields[entry.name] = entry.compile()
    return fields


class Client:
    """Request builder for a trusted copy of the server's public manifest."""

    def __init__(self, manifest):
        """Load and validate a serialized contract."""
        data = Manifest.model_validate_json(manifest)
        self.schema = data.schema_id
        self.routes = {}
        seen = set()
        for path, route in data.routes.items():
            wire.check(route.operation not in seen, "duplicate operation")
            seen.add(route.operation)
            outputs = compile_group(route.outputs)
            wire.check(
                all(
                    f.required and f.tags in ((wire.V,), (wire.A,))
                    for f in outputs.values()
                ),
                "unsupported output",
            )
            self.routes[path] = (route.operation, compile_group(route.inputs), outputs)

    @classmethod
    def load(cls, path):
        """Read a published contract from a JSON file."""
        return cls(Path(path).read_bytes())

    def sound(self, path, field, meaning):
        """Select the first registered sound with the requested meaning."""
        _, inputs, _ = self.routes[path]
        for pcm, value in inputs[field].sounds.items():
            if value == meaning and type(value) is type(meaning):
                return Sound(pcm)
        raise ValueError("Unknown sound meaning")

    def request(self, path, request_id, /, **args):
        """Build a WAV request using only the shared contract."""
        op, inputs, outputs = self.routes[path]
        return build_request(self.schema, op, inputs, outputs, request_id, args)
