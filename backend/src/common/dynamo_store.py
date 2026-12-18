"""DynamoDB-backed table with the same interface as store.LocalTable."""
from __future__ import annotations

from common.aws_clients import get_table as get_ddb_table
from common.http_envelope import from_dynamodb, to_dynamodb


class ConditionalCheckFailedException(Exception):
    pass


class DynamoTable:
    def __init__(self, name: str, pk: str, sk: str, gsi1_name: str = "GSI1"):
        self.name, self.pk, self.sk, self.gsi1_name = name, pk, sk, gsi1_name

    @property
    def _t(self):
        return get_ddb_table(self.name)

    def put_item(self, item: dict, if_not_exists: bool = False) -> None:
        kw = {"Item": to_dynamodb(item)}
        if if_not_exists:
            kw["ConditionExpression"] = f"attribute_not_exists({self.pk})"
        try:
            self._t.put_item(**kw)
        except self._t.meta.client.exceptions.ConditionalCheckFailedException as exc:
            raise ConditionalCheckFailedException(str(exc)) from exc

    def get_item(self, pk, sk) -> dict | None:
        it = self._t.get_item(Key={self.pk: pk, self.sk: sk}, ConsistentRead=True).get("Item")
        return from_dynamodb(it) if it else None

    def _paged(self, **kw) -> list[dict]:
        out, t = [], self._t
        while True:
            res = t.query(**kw)
            out += res.get("Items", [])
            if "LastEvaluatedKey" not in res:
                return [from_dynamodb(i) for i in out]
            kw["ExclusiveStartKey"] = res["LastEvaluatedKey"]

    def query(self, pk, sk_between: tuple | None = None) -> list[dict]:
        from boto3.dynamodb.conditions import Key
        cond = Key(self.pk).eq(pk)
        if sk_between:
            cond = cond & Key(self.sk).between(*to_dynamodb(list(sk_between)))
        return self._paged(KeyConditionExpression=cond, ConsistentRead=True)

    def query_gsi1(self, gsi_pk, lo: float, hi: float) -> list[dict]:
        from boto3.dynamodb.conditions import Key
        cond = Key("gsi1_pk").eq(gsi_pk) & Key("gsi1_sk").between(*to_dynamodb([float(lo), float(hi)]))
        return self._paged(IndexName=self.gsi1_name, KeyConditionExpression=cond)

    def delete_item(self, pk, sk) -> None:
        self._t.delete_item(Key={self.pk: pk, self.sk: sk})

    def delete_partition(self, pk) -> int:
        rows = self.query(pk)
        with self._t.batch_writer() as bw:  # chunks into 25-item BatchWriteItem calls
            for r in rows:
                bw.delete_item(Key={self.pk: r[self.pk], self.sk: to_dynamodb(r[self.sk])})
        return len(rows)

    def drain_stream(self) -> list[dict]:
        return []  # real DynamoDB Streams invoke the alert engine directly
