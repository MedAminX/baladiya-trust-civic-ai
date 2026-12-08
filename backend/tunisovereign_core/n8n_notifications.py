"""Optional authenticated n8n notifications; no personal data or settlement actions."""
import logging
import os

import requests
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import AnomalyAndForecastEvent

logger = logging.getLogger(__name__)


def anomaly_payload(anomaly):
    if not anomaly.is_anomaly or anomaly.severity not in ("HIGH", "CRITICAL") or not anomaly.project_id:
        return None
    project = anomaly.project
    if anomaly.inspection_event_id:
        inspection = anomaly.inspection_event
        if inspection.project_id != project.id or inspection.municipality_id != project.municipality_id:
            return None
    return {
        "event": "anomaly.detected",
        "alert_id": f"ANOM-{anomaly.pk}",
        "municipality_id": project.municipality_id,
        "project_code": project.project_code,
        "severity": anomaly.severity,
        "score": float(anomaly.anomaly_score),
        "timestamp": anomaly.detected_at.isoformat(),
        "demo": project.project_code.startswith("DEMO-"),
    }


def send_anomaly_notification(anomaly):
    """Return the n8n acknowledgement; callable for a labelled demo replay."""
    url = os.environ.get("N8N_ALERT_URL", "").strip()
    token = os.environ.get("N8N_ALERT_TOKEN", "").strip()
    if not url or not token:
        raise RuntimeError("Configure N8N_ALERT_URL and N8N_ALERT_TOKEN first")
    payload = anomaly_payload(anomaly)
    if payload is None:
        raise ValueError("No eligible anomaly")
    return _send(url, token, payload)


def _send(url, token, payload):
    response = requests.post(url, json=payload,
        headers={"X-Baladiya-Token": token}, timeout=(2, 5), allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError(f"n8n HTTP {response.status_code}")
    ack = response.json()
    if not isinstance(ack, dict) or ack.get("accepted") is not True or ack.get("alert_id") != payload["alert_id"]:
        raise RuntimeError("Unexpected n8n acknowledgement")
    return ack


@receiver(post_save, sender=AnomalyAndForecastEvent, dispatch_uid="student5.n8n.anomaly")
def notify_new_anomaly(sender, instance, created, using, raw=False, **kwargs):
    if raw or not created:
        return
    url = os.environ.get("N8N_ALERT_URL", "").strip()
    token = os.environ.get("N8N_ALERT_TOKEN", "").strip()
    if not url or not token:
        return
    payload = anomaly_payload(instance)
    if payload is None:
        return

    def deliver():
        try:
            _send(url, token, payload)
        except Exception as exc:
            # Do not log headers, secrets, or response bodies.
            logger.warning("n8n alert delivery failed (%s)", type(exc).__name__)

    transaction.on_commit(deliver, using=using)
