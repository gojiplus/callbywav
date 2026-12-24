"""Register typed local functions and dispatch acoustic requests."""

from inspect import Parameter, iscoroutinefunction, signature
from pathlib import Path
from typing import get_type_hints

from . import wire
from .fields import Field, RejectedError, bind, build_request


class App:
    """Bind operation numbers to functions in one shared schema."""

    def __init__(self, schema, *, recognizers=None):
        """Set the schema ID and optional field-specific speech decoders."""
        wire.check(wire.natural(schema, 65535) and schema, "schema")
        self.schema = schema
        self.recognizers = dict(recognizers or {})
        self._routes = {}
        self._paths = {}

    def route(self, path, *, operation):
        """Register a synchronous function under a unique path and numeric operation."""

        def register(fn):
            wire.check(wire.natural(operation, 65535) and operation, "operation")
            wire.check(
                path not in self._paths and operation not in self._routes,
                "duplicate route",
            )
            if iscoroutinefunction(fn):
                raise TypeError("Routes must be synchronous")
            hints = get_type_hints(fn, include_extras=True)
            fields = {}
            for name, param in signature(fn).parameters.items():
                if (
                    param.kind
                    not in (Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY)
                    or name not in hints
                ):
                    raise TypeError(f"Expected a typed keyword field: {name}")
                fields[name] = Field.from_annotation(hints[name], param.default)
            if "return" not in hints:
                raise TypeError("Annotate the route's return value")
            result = hints["return"]
            if hasattr(result, "_fields"):
                outputs = {
                    k: Field.from_annotation(v)
                    for k, v in get_type_hints(result, include_extras=True).items()
                }
            else:
                outputs = {"result": Field.from_annotation(result)}
                result = None
            wire.check(max(len(fields), len(outputs)) <= 32, "fields")
            wire.check(
                all(f.tags in ((wire.V,), (wire.A,)) for f in outputs.values()),
                "outputs require VALUE or CLIP",
            )
            self._routes[operation] = (fn, fields, outputs, result)
            self._paths[path] = operation
            return fn

        return register

    def describe(self, path):
        """Inspect the numbered inputs, outputs and accepted representations."""
        op = self._paths[path]
        _, fields, outputs, _ = self._routes[op]

        def describe(group):
            return {k: f.describe(i) for i, (k, f) in enumerate(group.items(), 1)}

        return {
            "schema": self.schema,
            "operation": op,
            "inputs": describe(fields),
            "outputs": describe(outputs),
        }

    def request(self, path, request_id, /, **args):
        """Build a correlated WAV request using this application's registry."""
        op = self._paths[path]
        _, fields, outputs, _ = self._routes[op]
        return build_request(self.schema, op, fields, outputs, request_id, args)

    def manifest(self):
        """Return a stable snapshot of the public routes and codebooks."""
        from .manifest import dump

        routes = {}
        for path, op in self._paths.items():
            _, inputs, outputs, _ = self._routes[op]
            routes[path] = (op, inputs, outputs)
        return dump(self.schema, routes)

    def publish(self, path):
        """Create once. On later runs reject any difference from the published file."""
        path = Path(path)
        contents = self.manifest()
        try:
            with path.open("x", encoding="utf-8") as file:
                file.write(contents)
        except FileExistsError:
            self.verify(path)

    def verify(self, path):
        """Fail before dispatch when a published contract has drifted."""
        if Path(path).read_text(encoding="utf-8") != self.manifest():
            raise ValueError("Contract changed. Review and publish a new schema ID.")

    def serve(self, blob):
        """Validate one request and encode its result or rejection as a reply WAV."""
        kind, schema, op, tx, rows = wire.decode(blob)
        wire.check(kind == 0, "expected request")
        try:
            if schema != self.schema or op not in self._routes:
                raise RejectedError("unknown_route")
            fn, fields, outputs, result_type = self._routes[op]
            args = bind(fields, rows, self.recognizers)
            result = fn(**args)
            if result_type is None:
                values = {"result": result}
            elif type(result) is result_type:
                values = result._asdict()
            else:
                raise RejectedError("return_type")
            reply = [
                (i, field.tags[0], field.validate(values[name]))
                for i, (name, field) in enumerate(outputs.items(), 1)
            ]
            return wire.encode(1, schema, op, tx, reply)
        except RejectedError as exc:
            return wire.encode(2, schema, op, tx, [(1, wire.V, str(exc))])
