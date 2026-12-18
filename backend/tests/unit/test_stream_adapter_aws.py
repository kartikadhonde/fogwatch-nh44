"""Transport adapter against moto: chunking, packing and partial-failure retries."""
import json
from unittest import mock

import pytest
from moto import mock_aws

from aws_harness import AwsStack
from common import stream_adapter
from common.aws_clients import get_kinesis_client, get_sqs_client


def pings(n):
    return [{"vehicle_id": f"V{i}", "lat": 29.6, "lon": 76.98, "heading_deg": 0, "speed_kmh": 80, "ts_ms": 1}
            for i in range(n)]


@pytest.fixture
def stack(monkeypatch, request):
    with mock_aws():
        yield lambda t: AwsStack(monkeypatch, t)


def test_sqs_chunks_into_batches_of_10_messages(stack):
    s = stack("SQS")
    sqs = get_sqs_client()
    with mock.patch.object(sqs, "send_message_batch", wraps=sqs.send_message_batch) as spy:
        out = stream_adapter.publish_pings(pings(25 * stream_adapter.PINGS_PER_MESSAGE))
    assert [len(c.kwargs["Entries"]) for c in spy.call_args_list] == [10, 10, 5]
    assert all(e["MessageGroupId"] == "NH44" for c in spy.call_args_list for e in c.kwargs["Entries"])
    assert out["messages"] == 25
    msgs = s.sqs.receive_message(QueueUrl=s.queue_url, MaxNumberOfMessages=10)["Messages"]
    good, bad = stream_adapter.extract_pings(
        {"Records": [{"eventSource": "aws:sqs", "messageId": m["MessageId"], "body": m["Body"]} for m in msgs]})
    assert bad == [] and len(good) == 10 * stream_adapter.PINGS_PER_MESSAGE
    assert good[0][0] == msgs[0]["MessageId"]


def test_sqs_retries_only_failed_entries(stack):
    stack("SQS")
    sqs = get_sqs_client()
    real = sqs.send_message_batch
    calls = []

    def flaky(**kw):
        calls.append([e["Id"] for e in kw["Entries"]])
        res = real(**kw)
        if len(calls) == 1:
            res["Failed"] = [{"Id": "1", "SenderFault": False, "Code": "InternalError"}]
        return res
    with mock.patch.object(sqs, "send_message_batch", side_effect=flaky), mock.patch("time.sleep"):
        stream_adapter.publish_pings(pings(3 * stream_adapter.PINGS_PER_MESSAGE))
    assert calls == [["0", "1", "2"], ["1"]]


def test_kinesis_chunks_500_and_retries_failed(stack):
    s = stack("KINESIS")
    kin = get_kinesis_client()
    real = kin.put_records
    sizes = []

    def flaky(**kw):
        sizes.append(len(kw["Records"]))
        res = real(**kw)
        if len(sizes) == 1:
            res["FailedRecordCount"] = 2
            res["Records"][0] = {"ErrorCode": "ProvisionedThroughputExceededException", "ErrorMessage": "x"}
            res["Records"][7] = {"ErrorCode": "InternalFailure", "ErrorMessage": "x"}
        return res
    with mock.patch.object(kin, "put_records", side_effect=flaky), mock.patch("time.sleep"):
        stream_adapter.publish_pings(pings(550))
    assert sizes == [500, 2, 50]
    recs = s.kinesis.get_records(ShardIterator=s.kin_iter, Limit=10)["Records"]
    import base64
    good, bad = stream_adapter.extract_pings({"Records": [
        {"eventSource": "aws:kinesis", "kinesis": {"sequenceNumber": r["SequenceNumber"],
                                                    "data": base64.b64encode(r["Data"]).decode()}} for r in recs]})
    assert bad == [] and good[0][0] == recs[0]["SequenceNumber"] and good[0][1]["vehicle_id"] == "V0"


def test_kinesis_partition_key(stack):
    stack("KINESIS")
    kin = get_kinesis_client()
    with mock.patch.object(kin, "put_records", wraps=kin.put_records) as spy:
        stream_adapter.publish_pings(pings(2))
    assert [r["PartitionKey"] for r in spy.call_args.kwargs["Records"]] == ["NH44#V0", "NH44#V1"]


def test_typed_stream_image_filter_and_deserialize():
    rec = {"eventName": "INSERT", "dynamodb": {"NewImage": {"status": {"S": "CONFIRMED_FOG"},
                                                            "start_km": {"N": "28"}}}}
    assert stream_adapter.corridor_stream_filter(rec)
    img = stream_adapter.deserialize_image(rec["dynamodb"]["NewImage"])
    assert img["status"] == "CONFIRMED_FOG" and int(img["start_km"]) == 28
    assert json.dumps(stream_adapter.build_batch_failure_response(["a", "a"])) == \
        '{"batchItemFailures": [{"itemIdentifier": "a"}]}'
