"""Table persistence abstraction: LocalTable (in-memory) and DynamoTable (AWS DynamoDB)."""
from __future__ import annotations

import copy
import itertools
import threading

from common.config import aws_resource, get_settings
from common.http_envelope import from_dynamodb, to_dynamodb

LOCK = threading.RLock()


class ConditionalCheckFailedException(Exception):
    pass


class LocalTable:
    def __init__(self, name: str, pk: str, sk: str, stream: bool = False):
        self.name, self.pk, self.sk, self.stream = name, pk, sk, stream
        self.items: dict[tuple, dict] = {}
        self.stream_records: list[dict] = []
        self._seq = itertools.count(1)

    def _key(self, item: dict) -> tuple:
        return (item[self.pk], item[self.sk])

    def put_item(self, item: dict, if_not_exists: bool = False) -> None:
        key = self._key(item)
        with LOCK:
            old = self.items.get(key)
            if if_not_exists and old is not None:
                raise ConditionalCheckFailedException(f"{self.name}: {key} exists")
            self.items[key] = to_dynamodb(copy.deepcopy(item))
            if self.stream:
                self.stream_records.append({
                    "eventID": f"evt-{next(self._seq)}",
                    "eventName": "MODIFY" if old else "INSERT",
                    "eventSource": "aws:dynamodb",
                    "dynamodb": {"SequenceNumber": str(next(self._seq)).zfill(21),
                                 "Keys": {self.pk: key[0], self.sk: key[1]},
                                 "NewImage": copy.deepcopy(self.items[key]),
                                 "OldImage": copy.deepcopy(old) if old else None},
                })

    def get_item(self, pk, sk) -> dict | None:
        it = self.items.get((pk, sk))
        return from_dynamodb(copy.deepcopy(it)) if it else None

    def query(self, pk, sk_between: tuple | None = None) -> list[dict]:
        with LOCK:
            rows = [v for (p, s), v in self.items.items() if p == pk
                    and (sk_between is None or sk_between[0] <= s <= sk_between[1])]
        rows.sort(key=lambda r: r[self.sk])
        return [from_dynamodb(copy.deepcopy(r)) for r in rows]

    def query_gsi1(self, gsi_pk, lo: float, hi: float) -> list[dict]:
        with LOCK:
            rows = [v for v in self.items.values() if v.get("gsi1_pk") == gsi_pk
                    and lo <= float(v.get("gsi1_sk", -1)) <= hi]
        rows.sort(key=lambda r: r["gsi1_sk"])
        return [from_dynamodb(copy.deepcopy(r)) for r in rows]

    def delete_partition(self, pk) -> int:
        with LOCK:
            keys = [k for k in self.items if k[0] == pk]
            for k in keys:
                del self.items[k]
        return len(keys)

    def clear_all(self) -> int:
        with LOCK:
            count = len(self.items)
            self.items.clear()
        return count

    def drain_stream(self) -> list[dict]:
        with LOCK:
            recs, self.stream_records = self.stream_records, []
        return recs


class DynamoTable:
    """DynamoDB resource adapter implementing the same interface as LocalTable."""

    def __init__(self, name: str, pk: str, sk: str, region: str, gsi1_name: str = "GSI1"):
        self.name, self.pk, self.sk, self.gsi1_name = name, pk, sk, gsi1_name
        self._ddb = aws_resource("dynamodb", region)
        self.table = self._ddb.Table(name)

    def put_item(self, item: dict, if_not_exists: bool = False) -> None:
        from boto3.dynamodb.conditions import Attr

        ddb_item = to_dynamodb(copy.deepcopy(item))
        kwargs: dict = {"Item": ddb_item}
        if if_not_exists:
            kwargs["ConditionExpression"] = Attr(self.pk).not_exists()
        try:
            self.table.put_item(**kwargs)
        except self.table.meta.client.exceptions.ConditionalCheckFailedException as exc:
            raise ConditionalCheckFailedException(str(exc)) from exc

    def get_item(self, pk, sk) -> dict | None:
        resp = self.table.get_item(Key={self.pk: pk, self.sk: sk})
        item = resp.get("Item")
        return from_dynamodb(item) if item else None

    def query(self, pk, sk_between: tuple | None = None) -> list[dict]:
        from boto3.dynamodb.conditions import Key

        kce = Key(self.pk).eq(pk)
        if sk_between is not None:
            if sk_between[0] > sk_between[1]:
                return []
            kce = kce & Key(self.sk).between(to_dynamodb(sk_between[0]), to_dynamodb(sk_between[1]))
        paginator = self.table.meta.client.get_paginator("query")
        rows: list[dict] = []
        for page in paginator.paginate(TableName=self.name, KeyConditionExpression=kce):
            rows.extend(page.get("Items", []))
        rows.sort(key=lambda r: r[self.sk])
        return [from_dynamodb(r) for r in rows]

    def query_gsi1(self, gsi_pk, lo: float, hi: float) -> list[dict]:
        from boto3.dynamodb.conditions import Key

        if lo > hi:
            return []
        kce = Key("gsi1_pk").eq(gsi_pk) & Key("gsi1_sk").between(to_dynamodb(float(lo)), to_dynamodb(float(hi)))
        paginator = self.table.meta.client.get_paginator("query")
        rows: list[dict] = []
        for page in paginator.paginate(TableName=self.name, IndexName=self.gsi1_name, KeyConditionExpression=kce):
            rows.extend(page.get("Items", []))
        rows.sort(key=lambda r: r["gsi1_sk"])
        return [from_dynamodb(r) for r in rows]

    def delete_partition(self, pk) -> int:
        from boto3.dynamodb.conditions import Key

        paginator = self.table.meta.client.get_paginator("query")
        keys: list[dict] = []
        for page in paginator.paginate(
            TableName=self.name,
            KeyConditionExpression=Key(self.pk).eq(pk),
            ProjectionExpression="#pk, #sk",
            ExpressionAttributeNames={"#pk": self.pk, "#sk": self.sk},
        ):
            keys.extend(page.get("Items", []))
        with self.table.batch_writer() as batch:
            for k in keys:
                batch.delete_item(Key={self.pk: k[self.pk], self.sk: k[self.sk]})
        return len(keys)

    def clear_all(self) -> int:
        paginator = self.table.meta.client.get_paginator("scan")
        keys: list[dict] = []
        for page in paginator.paginate(
            TableName=self.name,
            ProjectionExpression="#pk, #sk",
            ExpressionAttributeNames={"#pk": self.pk, "#sk": self.sk},
        ):
            keys.extend(page.get("Items", []))
        with self.table.batch_writer() as batch:
            for k in keys:
                batch.delete_item(Key={self.pk: k[self.pk], self.sk: k[self.sk]})
        return len(keys)

    def drain_stream(self) -> list[dict]:
        return []


_TABLES: dict[str, LocalTable] = {}
_DDB_TABLES: dict[tuple[str, str], DynamoTable] = {}
OUTBOX: list[dict] = []  # local stand-in for SNS publishes


def get_table(kind: str) -> LocalTable | DynamoTable:
    s = get_settings()
    spec = {
        "cells": (s.cell_state_table, "corridor_dir", "km_index", False),
        "corridors": (s.fog_corridors_table, "corridor_dir", "corridor_id", True),
        "vehicles": (s.vehicle_state_table, "pk", "sk", False),
    }[kind]
    if s.store_backend == "DYNAMODB":
        cache_key = (s.aws_region, spec[0])
        if cache_key not in _DDB_TABLES:
            _DDB_TABLES[cache_key] = DynamoTable(spec[0], spec[1], spec[2], s.aws_region, s.vehicle_gsi1_name)
        return _DDB_TABLES[cache_key]
    if spec[0] not in _TABLES:
        _TABLES[spec[0]] = LocalTable(spec[0], spec[1], spec[2], spec[3])
    return _TABLES[spec[0]]


def reset_store() -> None:
    with LOCK:
        _TABLES.clear()
        _DDB_TABLES.clear()
        OUTBOX.clear()
