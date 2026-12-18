import json
from decimal import Decimal

from common.http_envelope import error_response, from_dynamodb, ok_response, to_dynamodb

CORS = {"Access-Control-Allow-Origin", "Access-Control-Allow-Headers",
        "Access-Control-Allow-Methods", "Content-Type"}


def test_from_dynamodb():
    out = from_dynamodb({"a": Decimal("29.58426"), "b": [Decimal("15")], "c": {"d": Decimal("1.5")}})
    assert out == {"a": 29.58426, "b": [15], "c": {"d": 1.5}}
    assert isinstance(out["b"][0], int)
    json.dumps(out)


def test_to_dynamodb():
    out = to_dynamodb({"x": 1.23456789, "y": [2.5, {"z": 3}], "t": True})
    assert out == {"x": Decimal("1.234568"), "y": [Decimal("2.5"), {"z": 3}], "t": True}


def test_envelopes_carry_cors():
    ok = ok_response({"v": Decimal("2")})
    err = error_response("BAD", "nope", 422)
    for r in (ok, err):
        assert CORS <= set(r["headers"])
        body = json.loads(r["body"])
        assert {"ok", "meta"} <= set(body) and body["meta"]["version"] == "1.0"
    assert json.loads(ok["body"])["data"] == {"v": 2}
    assert err["statusCode"] == 422 and json.loads(err["body"])["error"]["code"] == "BAD"
