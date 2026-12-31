"""M3: connector response schema validation."""
import pytest

from app.tool_safety.schemas import (
    FieldSpec,
    ResponseSchema,
    declared_schemas,
    register_response_schema,
    validate_response,
)

register_response_schema("test_connector", "lookup", ResponseSchema(
    fields={
        "ok": FieldSpec("boolean", required=True),
        "reference": FieldSpec("string", required=True, max_length=32),
        "count": FieldSpec("integer"),
        "items": FieldSpec("array", max_length=3,
                           items=FieldSpec("object", fields={
                               "name": FieldSpec("string", required=True)})),
    },
    max_bytes=512, max_depth=4, max_items=50, max_string=64))


def test_declared_catalog_actions_have_schemas():
    declared = set(declared_schemas())
    assert ("whatsapp", "message.send") in declared
    assert ("voice", "call.outbound") in declared
    assert ("portal", "lead.read") in declared


def test_valid_response_passes():
    result = validate_response("whatsapp", "message.send",
                               {"ok": True, "reference": "wamid.1",
                                "status": "sent"})
    assert result.ok and result.errors == ()


def test_undeclared_connector_action_never_validates():
    result = validate_response("resend", "resend_send_email", {"ok": True})
    assert not result.ok
    assert result.codes == ("no_declared_schema",)


@pytest.mark.parametrize("payload,code", [
    ({"reference": "x"}, "missing_required_field"),
    ({"ok": "yes", "reference": "x"}, "wrong_type"),
    ({"ok": True, "reference": "x", "count": True}, "wrong_type"),
    ({"ok": True, "reference": "x", "surprise": 1}, "unexpected_field"),
    ({"ok": True, "reference": "x" * 40}, "value_too_long"),
    ({"ok": True, "reference": "x", "items": [{"name": "a"}] * 4},
     "value_too_long"),
    ({"ok": True, "reference": "x", "items": [{"wrong": "a"}]},
     "missing_required_field"),
])
def test_malformed_responses_are_rejected(payload, code):
    result = validate_response("test_connector", "lookup", payload)
    assert not result.ok
    assert code in result.codes


def test_non_object_and_non_finite_rejected():
    assert validate_response("test_connector", "lookup", [1]).codes == (
        "response_not_object",)
    result = validate_response("test_connector", "lookup",
                               {"ok": True, "reference": "x",
                                "count": float("nan")})
    assert not result.ok  # not JSON-encodable with allow_nan=False


def test_secret_field_quarantined_without_echoing_value():
    secret = "sk-live-do-not-echo"
    result = validate_response("whatsapp", "message.send",
                               {"ok": True, "data": {"api_key": secret}})
    assert not result.ok
    assert "secret_field_present" in result.codes
    assert secret not in " ".join(str(e) for e in result.errors)


def test_size_depth_and_string_limits():
    big = {"ok": True, "reference": "x", "items": [{"name": "y" * 600}]}
    assert "response_too_large" in validate_response(
        "test_connector", "lookup", big).codes
    deep: dict = {"ok": True, "reference": "x"}
    node = deep
    for _ in range(6):
        node["items"] = [{"name": "a"}]
        node = node["items"][0]
    assert "too_deep" in validate_response(
        "test_connector", "lookup", deep).codes
    long_string = {"ok": True, "reference": "x",
                   "items": [{"name": "z" * 100}]}
    assert "string_too_long" in validate_response(
        "test_connector", "lookup", long_string).codes


def test_duplicate_declaration_refused():
    with pytest.raises(ValueError):
        register_response_schema("whatsapp", "message.send",
                                 ResponseSchema(fields={}))
