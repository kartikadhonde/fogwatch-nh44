import base64
import json

from common.stream_adapter import build_batch_failure_response, corridor_stream_filter, extract_pings


def test_extract_sqs_and_kinesis_and_poison():
    ev = {"Records": [
        {"eventSource": "aws:sqs", "messageId": "m1", "body": json.dumps({"vehicle_id": "A"})},
        {"eventSource": "aws:kinesis", "kinesis": {"sequenceNumber": "s2",
                                                     "data": base64.b64encode(b'{"vehicle_id":"B"}').decode()}},
        {"eventSource": "aws:sqs", "messageId": "m3", "body": "{not json"},
    ]}
    good, bad = extract_pings(ev)
    assert [(i, p["vehicle_id"]) for i, p in good] == [("m1", "A"), ("s2", "B")]
    assert bad == ["m3"]


def test_failure_response():
    assert build_batch_failure_response(["a", "b"]) == {
        "batchItemFailures": [{"itemIdentifier": "a"}, {"itemIdentifier": "b"}]}


def test_filter_criteria():
    rec = {"eventName": "MODIFY", "dynamodb": {"NewImage": {"status": "CONFIRMED_FOG"}}}
    assert corridor_stream_filter(rec)
    assert not corridor_stream_filter({**rec, "eventName": "REMOVE"})
    assert not corridor_stream_filter({"eventName": "MODIFY", "dynamodb": {"NewImage": {"status": "CLEARED"}}})
