"""DynamoDB-backed table with the same interface as store.LocalTable."""
from __future__ import annotations

import random
import time

from common.aws_clients import get_dynamodb_resource
from common.aws_clients import get_table as get_ddb_table
from common.http_envelope import from_dynamodb, to_dynamodb


class ConditionalCheckFailedException(Exception):
    pass


class DynamoTable:
    def __init__(self, name: str, pk: str, sk: str):
        self.name, self.pk, self.sk = name, pk, sk

    @property
    def _t(self):
        return get_ddb_table(self.name)

    def put_item(self, item: dict, if_not_exists: bool = False,
                 expected_last_ping_ms: int | None = None,
                 expected_rev: int | None = None) -> None:
        from boto3.dynamodb.conditions import Attr
        kw: dict = {"Item": to_dynamodb(item)}
        cond = None
        if if_not_exists:
            cond = Attr(self.pk).not_exists()
        if expected_last_ping_ms is not None:
            ping_cond = Attr("last_ping_ms").eq(expected_last_ping_ms)
            cond = ping_cond if cond is None else (cond & ping_cond)
        if expected_rev is not None:
            rev_cond = (Attr("rev").not_exists() | Attr("rev").eq(0)) if expected_rev == 0 \
                else Attr("rev").eq(expected_rev)
            cond = rev_cond if cond is None else (cond & rev_cond)
        if cond is not None:
            kw["ConditionExpression"] = cond
        try:
            self._t.put_item(**kw)
        except self._t.meta.client.exceptions.ConditionalCheckFailedException as exc:
            raise ConditionalCheckFailedException(str(exc)) from exc

    def get_item(self, pk, sk) -> dict | None:
        it = self._t.get_item(Key={self.pk: pk, self.sk: sk}, ConsistentRead=True).get("Item")
        return from_dynamodb(it) if it else None

    def batch_get(self, keys: list[tuple]) -> list[dict]:
        if not keys:
            return []
        ddb = get_dynamodb_resource()
        out: list[dict] = []
        for i in range(0, len(keys), 100):
            req = {self.name: {"Keys": [{self.pk: pk, self.sk: sk} for pk, sk in keys[i:i + 100]],
                               "ConsistentRead": True}}
            for attempt in range(5):
                res = ddb.batch_get_item(RequestItems=req)
                out.extend(from_dynamodb(item) for item in res.get("Responses", {}).get(self.name, []))
                req = res.get("UnprocessedKeys") or {}
                if not req:
                    break
                time.sleep(min(1.0, 0.05 * 2 ** attempt) * random.uniform(0.5, 1.5))
            if req:
                remaining = sum(len(v.get("Keys", [])) for v in req.values())
                raise RuntimeError(f"DynamoDB batch_get on {self.name} left {remaining} unprocessed keys")
        return out

    def _paged(self, limit: int | None = None, **kw) -> list[dict]:
        out, t = [], self._t
        while True:
            if limit is not None:
                kw["Limit"] = max(1, limit - len(out))
            res = t.query(**kw)
            out += res.get("Items", [])
            if (limit is not None and len(out) >= limit) or "LastEvaluatedKey" not in res:
                return [from_dynamodb(i) for i in (out[:limit] if limit is not None else out)]
            kw["ExclusiveStartKey"] = res["LastEvaluatedKey"]

    def query(self, pk, sk_between: tuple | None = None,
              descending: bool = False, limit: int | None = None) -> list[dict]:
        from boto3.dynamodb.conditions import Key
        cond = Key(self.pk).eq(pk)
        if sk_between:
            cond = cond & Key(self.sk).between(*to_dynamodb(list(sk_between)))
        return self._paged(
            limit=limit,
            KeyConditionExpression=cond,
            ConsistentRead=True,
            ScanIndexForward=not descending,
        )

    def query_gsi1(self, gsi_pk, lo: float, hi: float) -> list[dict]:
        from boto3.dynamodb.conditions import Key
        if lo > hi:
            return []
        cond = Key("gsi1_pk").eq(gsi_pk) & Key("gsi1_sk").between(*to_dynamodb([float(lo), float(hi)]))
        return self._paged(IndexName="GSI1", KeyConditionExpression=cond)

    def delete_item(self, pk, sk) -> None:
        self._t.delete_item(Key={self.pk: pk, self.sk: sk})

    def delete_items(self, keys: list[tuple]) -> int:
        if not keys:
            return 0
        with self._t.batch_writer() as bw:
            for pk, sk in keys:
                bw.delete_item(Key={self.pk: pk, self.sk: to_dynamodb(sk)})
        return len(keys)

    def delete_partition(self, pk) -> int:
        rows = self.query(pk)
        return self.delete_items([(r[self.pk], r[self.sk]) for r in rows])

    def drain_stream(self) -> list[dict]:
        return []  # real DynamoDB Streams invoke the alert engine directly
