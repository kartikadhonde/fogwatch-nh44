"""Table access: in-memory stand-in or real DynamoDB, chosen by STORE_BACKEND
(defaults to LOCAL when INGESTION_TRANSPORT=LOCAL, else DYNAMODB).

Mirrors the key schema of the SAM tables: CellState (corridor_dir, km_index),
FogCorridors (corridor_dir, corridor_id) with a NEW_AND_OLD_IMAGES stream, and
VehicleState (pk, sk) with GSI1 (gsi1_pk, gsi1_sk). Items are stored DynamoDB-style
(Decimal numbers) via to_dynamodb, so swapping in boto3 later keeps handler code honest.
"""
from __future__ import annotations

import copy
import itertools
import threading

from common.config import get_settings
from common.http_envelope import from_dynamodb, to_dynamodb

LOCK = threading.RLock()


from common.dynamo_store import ConditionalCheckFailedException, DynamoTable  # noqa: E402

__all__ = ["ConditionalCheckFailedException", "DynamoTable", "LocalTable", "get_table", "reset_store"]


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

    def delete_item(self, pk, sk) -> None:
        with LOCK:
            self.items.pop((pk, sk), None)

    def delete_partition(self, pk) -> int:
        with LOCK:
            keys = [k for k in self.items if k[0] == pk]
            for k in keys:
                del self.items[k]
        return len(keys)

    def drain_stream(self) -> list[dict]:
        with LOCK:
            recs, self.stream_records = self.stream_records, []
        return recs


_TABLES: dict[str, LocalTable] = {}
OUTBOX: list[dict] = []  # local stand-in for SNS publishes


def get_table(kind: str) -> LocalTable:
    s = get_settings()
    spec = {
        "cells": (s.cell_state_table, "corridor_dir", "km_index", False),
        "corridors": (s.fog_corridors_table, "corridor_dir", "corridor_id", True),
        "vehicles": (s.vehicle_state_table, "pk", "sk", False),
    }[kind]
    if s.store_backend == "DYNAMODB":
        return DynamoTable(spec[0], spec[1], spec[2], s.vehicle_gsi1_name)
    if spec[0] not in _TABLES:
        _TABLES[spec[0]] = LocalTable(spec[0], spec[1], spec[2], spec[3])
    return _TABLES[spec[0]]


def reset_store() -> None:
    with LOCK:
        _TABLES.clear()
        OUTBOX.clear()
