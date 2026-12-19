"""FogCorridors stream (CONFIRMED_FOG) -> upstream ETA cone -> idempotent bilingual alerts."""
from __future__ import annotations

import logging
import uuid

from common import stream_adapter
from common.aws_clients import get_sns_client
from common.clock import now_ms
from common.config import get_settings
from common.metrics import emit_metric
from common.store import OUTBOX, ConditionalCheckFailedException, get_table
from core.eta_filter import eta_to_fog, upstream_range

log = logging.getLogger("fogwatch.alert_engine")

DIR_EN = {"NB": "northbound (towards Kurukshetra)", "SB": "southbound (towards Panipat)"}
DIR_HI = {"NB": "उत्तर दिशा (कुरुक्षेत्र की ओर)", "SB": "दक्षिण दिशा (पानीपत की ओर)"}
SEV_HI = {"DENSE": "घना", "MODERATE": "मध्यम"}


VEHICLE_FRESH_MS = 180_000  # no report for 3 min => don't alert on a stale position

def build_messages(c: dict, dist: float, eta: float) -> tuple[str, str]:
    d, s, e = c["corridor_dir"].split("#")[1], int(c["start_km"]), int(c["end_km"])
    sev = c["severity"]
    limit = 30 if sev == "DENSE" else 50
    en = (f"FOG AHEAD: {sev.title()} fog on NH-44 {DIR_EN[d]} km {s}-{e + 1}, "
          f"{dist:.1f} km ahead (~{round(eta)} min). Slow to {limit} km/h, use low beam and fog lamps, "
          f"keep a safe gap. Do not stop on the carriageway.")
    hi = (f"आगे कोहरा: NH-44 {DIR_HI[d]} किमी {s}-{e + 1} पर {SEV_HI[sev]} कोहरा, "
          f"{dist:.1f} किमी आगे (~{round(eta)} मिनट)। गति {limit} किमी/घंटा रखें, लो बीम और फॉग लैंप "
          f"चालू करें, सुरक्षित दूरी बनाए रखें। सड़क पर न रुकें।")
    return en, hi


def publish(alert: dict) -> str:
    """Publish to SNS (AWS modes) or the local outbox. Returns the message id."""
    subject = f"FogWatch NH-44 {alert['severity']} fog alert"
    message = f"{alert['message_en']}\n\n{alert['message_hi']}"
    s = get_settings()
    if s.fog_alerts_topic_arn and (s.store_backend == "DYNAMODB" or s.ingestion_transport != "LOCAL"):
        res = get_sns_client().publish(
            TopicArn=s.fog_alerts_topic_arn,
            Subject=subject,
            Message=message,
            MessageAttributes={
                "corridor_dir": {"DataType": "String", "StringValue": alert["corridor_dir"]},
                "severity": {"DataType": "String", "StringValue": alert["severity"]},
            },
        )
        return res["MessageId"]
    mid = f"local-{uuid.uuid4()}"
    OUTBOX.append({"MessageId": mid, "Subject": subject, "Message": message})
    return mid


def process_corridor(c: dict, now: int) -> int:
    d = c["corridor_dir"].split("#")[1]
    lo, hi = upstream_range(d, float(c["start_km"]), float(c["end_km"]))
    vtab = get_table("vehicles")
    sent = 0
    for v in vtab.query_gsi1(f"DIR#NH44#{d}", lo, hi):
        if now - int(v.get("updated_ms", 0)) > VEHICLE_FRESH_MS:
            emit_metric("AlertSkipped_STALE_VEHICLE")  # signal lost: position and speed are unknown
            continue
        eta, status = eta_to_fog(d, float(v["exact_km"]), float(v["speed_kmh"]),
                                 float(c["start_km"]), float(c["end_km"]))
        if status != "ALERT_ELIGIBLE":
            emit_metric(f"AlertSkipped_{status}")
            continue
        alert_id = f"ALR-{uuid.uuid4().hex[:12]}"
        try:
            vtab.put_item({"pk": f"DEDUP#{c['corridor_id']}", "sk": f"VEH#{v['vehicle_id']}",
                           "corridor_id": c["corridor_id"], "vehicle_id": v["vehicle_id"],
                           "alert_id": alert_id, "sent_ms": now, "ttl_epoch": now // 1000 + 7200},
                          if_not_exists=True)
        except ConditionalCheckFailedException:
            emit_metric("AlertsDeduplicated")
            continue
        dist = (float(c["start_km"]) - float(v["exact_km"])) if d == "NB" \
            else (float(v["exact_km"]) - (float(c["end_km"]) + 1))
        en, hi_msg = build_messages(c, dist, eta)
        alert = {"pk": "ALERT_LOG#NH44", "sk": f"{now:013d}#{alert_id}", "alert_id": alert_id,
                 "corridor_id": c["corridor_id"], "corridor_dir": c["corridor_dir"],
                 "vehicle_id": v["vehicle_id"], "vehicle_km": float(v["exact_km"]),
                 "vehicle_speed_kmh": float(v["speed_kmh"]), "fog_start_km": int(c["start_km"]),
                 "fog_end_km": int(c["end_km"]), "distance_km": round(dist, 2), "eta_min": eta,
                 "severity": c["severity"], "message_en": en, "message_hi": hi_msg, "sent_ms": now,
                 "ttl_epoch": now // 1000 + 86400}
        try:
            alert["sns_message_id"] = publish(alert)
        except Exception:
            # release the lock so the stream retry can deliver this alert instead of deduping it away
            vtab.delete_item(f"DEDUP#{c['corridor_id']}", f"VEH#{v['vehicle_id']}")
            raise
        vtab.put_item(alert)
        sent += 1
    emit_metric("AlertsDispatched", sent)
    return sent


def lambda_handler(event, context):
    now = now_ms()
    failed = []
    for rec in event.get("Records", []):
        try:
            if not stream_adapter.corridor_stream_filter(rec):
                continue
            process_corridor(stream_adapter.deserialize_image(rec["dynamodb"]["NewImage"]), now)
        except Exception:
            log.exception("alert processing failed")
            seq = (rec.get("dynamodb") or {}).get("SequenceNumber")
            if seq:
                failed.append(seq)
    return stream_adapter.build_batch_failure_response(failed)
