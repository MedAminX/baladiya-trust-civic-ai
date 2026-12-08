
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import (
    PublicWorkProposal,
    PublicWorkProject,
    InspectionEvent,
    AnomalyAndForecastEvent,
    AgentLoopExecution,
)

logger = logging.getLogger(__name__)

ALLOWED_EVENTS = {
    "proposal.created",
    "project.progress.updated",
    "inspection.received",
    "anomaly.detected",
    "agent.status.updated",
    "settlement.confirmed",
}


def publish_event(event_name, municipality_id, using=None):

    if event_name not in ALLOWED_EVENTS:
        raise ValueError("Unsupported event")

    if not municipality_id:
        return

    payload = {
        "event": event_name,
        "municipality_id": municipality_id,
        "timestamp": timezone.now().isoformat(),
    }

    def send():
        try:
            async_to_sync(get_channel_layer().group_send)(
                f"municipality.{municipality_id}",
                {
                    "type": "dashboard.event",
                    "payload": payload,
                },
            )
        except Exception:
            logger.exception("Realtime publication failed")

    transaction.on_commit(send, using=using)


@receiver(post_save, sender=PublicWorkProposal)
def proposal_event(sender, instance, created, using, **kwargs):

    if created:
        publish_event(
            "proposal.created",
            instance.municipality_id,
            using,
        )


@receiver(post_save, sender=PublicWorkProject)
def project_event(sender, instance, using, **kwargs):

    publish_event(
        "project.progress.updated",
        instance.municipality_id,
        using,
    )


@receiver(post_save, sender=InspectionEvent)
def inspection_event(sender, instance, created, using, **kwargs):

    if created and (
        instance.municipality_id
        == instance.project.municipality_id
    ):
        publish_event(
            "inspection.received",
            instance.municipality_id,
            using,
        )


@receiver(post_save, sender=AnomalyAndForecastEvent)
def anomaly_event(sender, instance, using, **kwargs):

    if instance.is_anomaly and instance.project_id:
        publish_event(
            "anomaly.detected",
            instance.project.municipality_id,
            using,
        )


@receiver(post_save, sender=AgentLoopExecution)
def agent_event(sender, instance, using, **kwargs):

    municipality_id = None

    if instance.project_id:
        municipality_id = instance.project.municipality_id

    if instance.proposal_id:
        proposal_municipality = instance.proposal.municipality_id

        if municipality_id not in (None, proposal_municipality):
            return

        municipality_id = proposal_municipality

    publish_event(
        "agent.status.updated",
        municipality_id,
        using,
    )
