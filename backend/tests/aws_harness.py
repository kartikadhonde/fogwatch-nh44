"""Moto v5 harness: creates the SAM resources and drives the event choreography by hand."""
from __future__ import annotations

import base64

import boto3

from common import stream_adapter
from common.aws_clients import reset_clients
from handlers import alert_engine, fog_aggregator

REGION = "ap-south-1"
TABLES = {"CELL_STATE_TABLE": "fw-cells", "FOG_CORRIDORS_TABLE": "fw-corridors",
          "VEHICLE_STATE_TABLE": "fw-vehicles"}


class AwsStack:
    def __init__(self, monkeypatch, transport: str):
        self.transport = transport
        for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                     "AWS_SECURITY_TOKEN": "testing", "AWS_SESSION_TOKEN": "testing",
                     "AWS_DEFAULT_REGION": REGION, "AWS_REGION": REGION,
                     "INGESTION_TRANSPORT": transport, **TABLES}.items():
            monkeypatch.setenv(k, v)
        reset_clients()
        ddb = boto3.client("dynamodb", region_name=REGION)
        ddb.create_table(TableName=TABLES["CELL_STATE_TABLE"], BillingMode="PAY_PER_REQUEST",
                         AttributeDefinitions=[{"AttributeName": "corridor_dir", "AttributeType": "S"},
                                               {"AttributeName": "km_index", "AttributeType": "N"}],
                         KeySchema=[{"AttributeName": "corridor_dir", "KeyType": "HASH"},
                                    {"AttributeName": "km_index", "KeyType": "RANGE"}])
        t = ddb.create_table(TableName=TABLES["FOG_CORRIDORS_TABLE"], BillingMode="PAY_PER_REQUEST",
                             AttributeDefinitions=[{"AttributeName": "corridor_dir", "AttributeType": "S"},
                                                   {"AttributeName": "corridor_id", "AttributeType": "S"}],
                             KeySchema=[{"AttributeName": "corridor_dir", "KeyType": "HASH"},
                                        {"AttributeName": "corridor_id", "KeyType": "RANGE"}],
                             StreamSpecification={"StreamEnabled": True, "StreamViewType": "NEW_AND_OLD_IMAGES"})
        self.stream_arn = t["TableDescription"]["LatestStreamArn"]
        ddb.create_table(TableName=TABLES["VEHICLE_STATE_TABLE"], BillingMode="PAY_PER_REQUEST",
                         AttributeDefinitions=[{"AttributeName": n, "AttributeType": ty} for n, ty in
                                               (("pk", "S"), ("sk", "S"), ("gsi1_pk", "S"), ("gsi1_sk", "N"))],
                         KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"},
                                    {"AttributeName": "sk", "KeyType": "RANGE"}],
                         GlobalSecondaryIndexes=[{"IndexName": "GSI1", "Projection": {"ProjectionType": "ALL"},
                                                  "KeySchema": [{"AttributeName": "gsi1_pk", "KeyType": "HASH"},
                                                                {"AttributeName": "gsi1_sk", "KeyType": "RANGE"}]}])
        self.sns = boto3.client("sns", region_name=REGION)
        self.topic_arn = self.sns.create_topic(Name="fw-alerts")["TopicArn"]
        monkeypatch.setenv("FOG_ALERTS_TOPIC_ARN", self.topic_arn)
        self.sqs = boto3.client("sqs", region_name=REGION)
        self.queue_url = self.sqs.create_queue(
            QueueName="fw-telemetry.fifo", Attributes={"FifoQueue": "true", "VisibilityTimeout": "60"})["QueueUrl"]
        monkeypatch.setenv("TELEMETRY_QUEUE_URL", self.queue_url)
        self.kinesis = boto3.client("kinesis", region_name=REGION)
        self.kinesis.create_stream(StreamName="fw-telemetry", ShardCount=1)
        monkeypatch.setenv("TELEMETRY_STREAM_NAME", "fw-telemetry")
        shard = self.kinesis.describe_stream(StreamName="fw-telemetry")["StreamDescription"]["Shards"][0]["ShardId"]
        self.kin_iter = self.kinesis.get_shard_iterator(StreamName="fw-telemetry", ShardId=shard,
                                                        ShardIteratorType="TRIM_HORIZON")["ShardIterator"]
        streams = boto3.client("dynamodbstreams", region_name=REGION)
        self.streams = streams
        sh = streams.describe_stream(StreamArn=self.stream_arn)["StreamDescription"]["Shards"][0]["ShardId"]
        self.ddb_iter = streams.get_shard_iterator(StreamArn=self.stream_arn, ShardId=sh,
                                                   ShardIteratorType="TRIM_HORIZON")["ShardIterator"]
        self.aggregator_results: list[dict] = []
        self.alert_results: list[dict] = []

    # -- event source mappings, done by hand -------------------------------------------
    def drain_telemetry(self) -> int:
        invocations = 0
        if self.transport == "SQS":
            while True:
                msgs = self.sqs.receive_message(QueueUrl=self.queue_url, MaxNumberOfMessages=10).get("Messages", [])
                if not msgs:
                    break
                ev = {"Records": [{"messageId": m["MessageId"], "eventSource": "aws:sqs", "body": m["Body"]}
                                  for m in msgs]}
                self.aggregator_results.append(fog_aggregator.lambda_handler(ev, None))
                for m in msgs:
                    self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=m["ReceiptHandle"])
                invocations += 1
        else:
            while True:
                res = self.kinesis.get_records(ShardIterator=self.kin_iter, Limit=100)
                self.kin_iter = res["NextShardIterator"]
                if not res["Records"]:
                    break
                ev = {"Records": [{"eventSource": "aws:kinesis",
                                   "kinesis": {"sequenceNumber": r["SequenceNumber"],
                                               "data": base64.b64encode(r["Data"]).decode()}}
                                  for r in res["Records"]]}
                self.aggregator_results.append(fog_aggregator.lambda_handler(ev, None))
                invocations += 1
        return invocations

    def drain_corridor_stream(self) -> int:
        res = self.streams.get_records(ShardIterator=self.ddb_iter)
        self.ddb_iter = res["NextShardIterator"]
        recs = [r for r in res["Records"] if stream_adapter.corridor_stream_filter(r)]
        if recs:
            self.alert_results.append(alert_engine.lambda_handler({"Records": recs}, None))
        return len(recs)

    def pump(self) -> None:
        self.drain_telemetry()
        self.drain_corridor_stream()
