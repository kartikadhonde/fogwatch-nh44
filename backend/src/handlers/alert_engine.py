"""FogCorridors stream (CONFIRMED_FOG) -> upstream ETA cone -> idempotent bilingual alerts."""
from __future__ import annotations

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from common import stream_adapter
from common.aws_clients import get_sns_client
from common.clock import now_ms
from common.config import get_settings
from common.metrics import emit_metric
from common.store import OUTBOX, ConditionalCheckFailedException, get_table
from core.eta_filter import distance_to_fog, eta_to_fog, upstream_range

log = logging.getLogger("fogwatch.alert_engine")

DIR_EN = {"NB": "northbound (towards Kurukshetra)", "SB": "southbound (towards Panipat)"}
DIR_HI = {"NB": "उत्तर दिशा (कुरुक्षेत्र की ओर)", "SB": "दक्षिण दिशा (पानीपत की ओर)"}
SEV_HI = {"DENSE": "घना", "MODERATE": "मध्यम"}

VEHICLE_FRESH_MS = 180_000  # no report for 3 min => don't alert on a stale position
MAX_OUTBOX = 500
MAX_DISPATCH_WORKERS = 8


def build_messages(c: dict, dist: float, eta: float) -> tuple[str, str]:
    parts = str(c.get("corridor_dir", "")).split("#")
    if len(parts) != 2 or parts[1] not in DIR_EN:
        raise ValueError(f"invalid corridor_dir: {c.get('corridor_dir')}")
    d = parts[1]
    sev = str(c.get("severity", "MODERATE")).upper()
    if sev not in SEV_HI:
        sev = "MODERATE"
    s, e = int(c["start_km"]), int(c["end_km"])
    limit = 30 if sev == "DENSE" else 50
    eta_disp = round(eta)
    en = (f"FOG AHEAD: {sev.title()} fog on NH-44 {DIR_EN[d]} km {s}-{e + 1}, "
          f"{dist:.1f} km ahead (~{eta_disp} min). Slow to {limit} km/h, use low beam and fog lamps, "
          f"keep a safe gap. Do not stop on the carriageway.")
    hi = (f"आगे कोहरा: NH-44 {DIR_HI[d]} किमी {s}-{e + 1} पर {SEV_HI[sev]} कोहरा, "
          f"{dist:.1f} किमी आगे (~{eta_disp} मिनट)। गति {limit} किमी/घंटा रखें, लो बीम और फॉग लैंप "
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
    if len(OUTBOX) > MAX_OUTBOX:
        del OUTBOX[:-MAX_OUTBOX]
    return mid


def _put_alert_log_with_retry(vtab, alert: dict) -> None:
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            vtab.put_item(alert)
            return
        except Exception as exc:
            last_exc = exc
            time.sleep(0.05 * 2 ** attempt)
    log.error("SNS sent (%s) but alert log write failed for %s", alert.get("sns_message_id"), alert["alert_id"])
    assert last_exc is not None
    raise last_exc


def _dispatch_one(vtab, c: dict, d: str, v: dict, eta: float, now: int) -> bool:
    vid = v["vehicle_id"]
    parent_ids = list(dict.fromkeys(
        list(c.get("merged_from") or []) + ([c["split_from"]] if c.get("split_from") else [])
    ))
    for pid in parent_ids:
        if vtab.get_item(f"DEDUP#{pid}", f"VEH#{vid}") is not None:
            emit_metric("AlertsDeduplicated")
            return False

    alert_id = f"ALR-{uuid.uuid4().hex[:12]}"
    try:
        vtab.put_item({"pk": f"DEDUP#{c['corridor_id']}", "sk": f"VEH#{vid}",
                       "corridor_id": c["corridor_id"], "vehicle_id": vid,
                       "alert_id": alert_id, "sent_ms": now, "ttl_epoch": now // 1000 + 7200},
                      if_not_exists=True)
    except ConditionalCheckFailedException:
        emit_metric("AlertsDeduplicated")
        return False

    dist = distance_to_fog(d, float(v["exact_km"]), float(c["start_km"]), float(c["end_km"]))
    en, hi_msg = build_messages(c, dist, eta)
    alert = {"pk": "ALERT_LOG#NH44", "sk": f"{now:013d}#{alert_id}", "alert_id": alert_id,
             "corridor_id": c["corridor_id"], "corridor_dir": c["corridor_dir"],
             "vehicle_id": vid, "vehicle_km": float(v["exact_km"]),
             "vehicle_speed_kmh": float(v["speed_kmh"]), "fog_start_km": int(c["start_km"]),
             "fog_end_km": int(c["end_km"]), "distance_km": round(dist, 2), "eta_min": eta,
             "severity": c["severity"], "message_en": en, "message_hi": hi_msg, "sent_ms": now,
             "ttl_epoch": now // 1000 + 86400}
    try:
        alert["sns_message_id"] = publish(alert)
    except Exception:
        # release the lock so the stream retry can deliver this alert instead of deduping it away
        vtab.delete_item(f"DEDUP#{c['corridor_id']}", f"VEH#{vid}")
        raise
    _put_alert_log_with_retry(vtab, alert)
    return True


def process_corridor(c: dict, now: int) -> int:
    d = c["corridor_dir"].split("#")[1]
    lo, hi = upstream_range(d, float(c["start_km"]), float(c["end_km"]))
    vtab = get_table("vehicles")
    eligible: list[tuple[dict, float]] = []
    for v in vtab.query_gsi1(f"DIR#NH44#{d}", lo, hi):
        if now - int(v.get("updated_ms", 0)) > VEHICLE_FRESH_MS:
            emit_metric("AlertSkipped_STALE_VEHICLE")  # signal lost: position and speed are unknown
            continue
        eta, status = eta_to_fog(d, float(v["exact_km"]), float(v["speed_kmh"]),
                                 float(c["start_km"]), float(c["end_km"]))
        if status != "ALERT_ELIGIBLE" or eta is None:
            emit_metric(f"AlertSkipped_{status}")
            continue
        eligible.append((v, eta))

    s = get_settings()
    in_aws = s.store_backend == "DYNAMODB" or s.ingestion_transport != "LOCAL"
    if in_aws and len(eligible) > 1:
        with ThreadPoolExecutor(max_workers=min(MAX_DISPATCH_WORKERS, len(eligible))) as pool:
            results = list(pool.map(lambda item: _dispatch_one(vtab, c, d, item[0], item[1], now), eligible))
        sent = sum(1 for ok in results if ok)
    else:
        sent = sum(1 for v, eta in eligible if _dispatch_one(vtab, c, d, v, eta, now))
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
            if not seq:
                raise
            failed.append(seq)
    return stream_adapter.build_batch_failure_response(failed)
