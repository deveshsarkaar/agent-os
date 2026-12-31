"""Declared connector-response schemas and their validator (M3).

Every (connector, action) pair that may return data to an agent must
declare the shape of that data here.  A response with no declared
schema, a malformed response, an oversized/deeply-nested response, or
a response carrying secret-looking fields is *quarantined*: the
gateway refuses to hand it to the agent instead of passing it through
and hoping.

Error reports contain field paths and stable codes only -- never
payload values -- so a quarantined response cannot leak a secret
through its own error message.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional

_TYPES = ("string", "integer", "number", "boolean", "object", "array", "any")
_SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")

# Keys that must never travel back from a connector into agent context.
_SECRET_KEYS = frozenset({
    "api_key", "apikey", "access_token", "refresh_token", "auth_token",
    "session_token", "id_token", "password", "passwd", "secret",
    "client_secret", "authorization", "private_key", "cookie",
    "set_cookie", "credential", "credentials", "bearer_token",
})
_SECRET_SUFFIXES = ("_secret", "_password", "_api_key", "_access_token",
                    "_private_key", "_auth_token")


@dataclass(frozen=True)
class FieldSpec:
    """One declared response field."""

    type: str = "any"
    required: bool = False
    max_length: Optional[int] = None  # strings and arrays
    items: Optional["FieldSpec"] = None  # array element spec
    fields: Optional[Mapping[str, "FieldSpec"]] = None  # nested object

    def __post_init__(self) -> None:
        if self.type not in _TYPES:
            raise ValueError(f"unknown field type: {self.type!r}")


@dataclass(frozen=True)
class ResponseSchema:
    """The declared shape of one connector action's response."""

    fields: Mapping[str, FieldSpec]
    allow_extra: bool = False
    max_bytes: int = 65_536
    max_depth: int = 8
    max_items: int = 1_000
    max_string: int = 8_192


@dataclass(frozen=True)
class SchemaError:
    code: str
    path: str = "$"

    def __str__(self) -> str:  # codes + paths only, never values
        return f"{self.code} at {self.path}"


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    errors: tuple[SchemaError, ...] = ()

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(error.code for error in self.errors)


_REGISTRY: dict[tuple[str, str], ResponseSchema] = {}


def register_response_schema(connector: str, action: str,
                             schema: ResponseSchema, *,
                             replace: bool = False) -> None:
    """Declare the response contract for one connector action."""
    key = (connector, action)
    if key in _REGISTRY and not replace:
        raise ValueError(f"response schema already declared for {connector}:{action}")
    _REGISTRY[key] = schema


def get_response_schema(connector: str, action: str) -> Optional[ResponseSchema]:
    return _REGISTRY.get((connector, action))


def declared_schemas() -> tuple[tuple[str, str], ...]:
    return tuple(sorted(_REGISTRY))


def _path(parent: str, key: Any) -> str:
    segment = key if isinstance(key, str) and _SAFE_PATH_SEGMENT.match(key) else "<key>"
    return f"{parent}.{segment}"


def _is_secret_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_").replace(" ", "_")
    return normalized in _SECRET_KEYS or normalized.endswith(_SECRET_SUFFIXES)


def _type_ok(spec_type: str, value: Any) -> bool:
    if spec_type == "any":
        return True
    if spec_type == "string":
        return isinstance(value, str)
    if spec_type == "boolean":
        return isinstance(value, bool)
    if spec_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if spec_type == "number":
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))
    if spec_type == "object":
        return isinstance(value, dict)
    if spec_type == "array":
        return isinstance(value, list)
    return False


class _Validator:
    def __init__(self, schema: ResponseSchema) -> None:
        self.schema = schema
        self.errors: list[SchemaError] = []
        self.items = 0

    def error(self, code: str, path: str) -> None:
        if len(self.errors) < 50:  # bounded report, still no values
            self.errors.append(SchemaError(code, path))

    def walk(self, value: Any, path: str, depth: int) -> None:
        """Structural limits + secret-field scan over the whole payload."""
        self.items += 1
        if self.items > self.schema.max_items:
            self.error("too_many_items", path)
            return
        if depth > self.schema.max_depth:
            self.error("too_deep", path)
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    self.error("non_string_key", path)
                    continue
                child = _path(path, key)
                if _is_secret_key(key):
                    self.error("secret_field_present", child)
                self.walk(item, child, depth + 1)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                self.walk(item, f"{path}[{index}]", depth + 1)
        elif isinstance(value, str):
            if len(value) > self.schema.max_string:
                self.error("string_too_long", path)
        elif isinstance(value, float):
            if not math.isfinite(value):
                self.error("non_finite_number", path)
        elif value is None or isinstance(value, (bool, int)):
            pass
        else:
            self.error("unsupported_value_type", path)

    def check_fields(self, payload: Mapping[str, Any],
                     fields: Mapping[str, FieldSpec], path: str,
                     allow_extra: bool) -> None:
        for name, spec in fields.items():
            child = _path(path, name)
            if name not in payload:
                if spec.required:
                    self.error("missing_required_field", child)
                continue
            self.check_value(payload[name], spec, child)
        if not allow_extra:
            for name in payload:
                if name not in fields:
                    self.error("unexpected_field", _path(path, name))

    def check_value(self, value: Any, spec: FieldSpec, path: str) -> None:
        if not _type_ok(spec.type, value):
            self.error("wrong_type", path)
            return
        if spec.max_length is not None and isinstance(value, (str, list)):
            if len(value) > spec.max_length:
                self.error("value_too_long", path)
        if spec.type == "object" and spec.fields is not None:
            self.check_fields(value, spec.fields, path, allow_extra=False)
        if spec.type == "array" and spec.items is not None:
            for index, item in enumerate(value):
                self.check_value(item, spec.items, f"{path}[{index}]")


def validate_response(connector: str, action: str, payload: Any) -> ValidationResult:
    """Validate one connector response against its declared schema.

    Deny-by-default: an undeclared (connector, action) pair never
    validates, so new connectors cannot silently feed unvetted data
    to agents.
    """
    schema = get_response_schema(connector, action)
    if schema is None:
        return ValidationResult(False, (SchemaError("no_declared_schema"),))
    if not isinstance(payload, dict):
        return ValidationResult(False, (SchemaError("response_not_object"),))
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError):
        return ValidationResult(False, (SchemaError("response_not_json"),))
    if len(encoded) > schema.max_bytes:
        return ValidationResult(False, (SchemaError("response_too_large"),))
    validator = _Validator(schema)
    validator.walk(payload, "$", 0)
    validator.check_fields(payload, schema.fields, "$", schema.allow_extra)
    # De-duplicate while keeping order (walk + field checks can overlap).
    seen: set[SchemaError] = set()
    errors = []
    for error in validator.errors:
        if error not in seen:
            seen.add(error)
            errors.append(error)
    return ValidationResult(not errors, tuple(errors))


# ------------------------------------------------------------ built-ins
# Declared contracts for the internal tool catalogue (app.tooling).
# These are the gateway's contract for what an executor may return --
# a bounded envelope -- not a claim about any provider's wire format.
# Provider adapters (app.integrations.adapters) have no declarations
# yet, so the gateway quarantines their output until one is declared
# alongside a seeded allowlist row; that is deliberate deny-by-default.

_ENVELOPE = ResponseSchema(fields={
    "ok": FieldSpec("boolean", required=True),
    "reference": FieldSpec("string", max_length=256),
    "status": FieldSpec("string", max_length=128),
    "count": FieldSpec("integer"),
    "data": FieldSpec("object"),
    "items": FieldSpec("array", max_length=200),
})

_READ_ENVELOPE = ResponseSchema(fields={
    "ok": FieldSpec("boolean", required=True),
    "reference": FieldSpec("string", max_length=256),
    "status": FieldSpec("string", max_length=128),
    "count": FieldSpec("integer"),
    "data": FieldSpec("object"),
    "items": FieldSpec("array", max_length=200,
                       items=FieldSpec("object")),
})

_BUILTIN_ACTIONS = (
    ("whatsapp", "message.send"), ("whatsapp", "message.receive"),
    ("gmail", "email.send"), ("gmail", "email.read"),
    ("calendar", "event.create"), ("calendar", "event.read"),
    ("crm", "lead.create"), ("crm", "deal.update"),
    ("portal", "lead.read"),
    ("voice", "call.outbound"),
    ("meta_ads", "campaign.update"), ("google_ads", "campaign.update"),
    ("search_console", "rank.read"),
    ("cms", "post.publish"),
    ("instagram", "post.publish"), ("instagram", "comment.reply"),
    ("helpdesk", "ticket.reply"),
    ("inventory", "stock.update"),
)
_READ_ACTIONS = frozenset({
    ("whatsapp", "message.receive"), ("gmail", "email.read"),
    ("calendar", "event.read"), ("portal", "lead.read"),
    ("search_console", "rank.read"),
})

for _connector, _action in _BUILTIN_ACTIONS:
    register_response_schema(
        _connector, _action,
        _READ_ENVELOPE if (_connector, _action) in _READ_ACTIONS else _ENVELOPE)

__all__ = [
    "FieldSpec", "ResponseSchema", "SchemaError", "ValidationResult",
    "register_response_schema", "get_response_schema", "declared_schemas",
    "validate_response",
]
