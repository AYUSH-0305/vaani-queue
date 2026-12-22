"""Sarvam's batch callback.

A webhook is a hint, never a source of truth. It makes the job due now, and the worker then reads
the status itself. That one decision covers duplicates, late and out-of-order deliveries, and a
forged body.
"""

import hashlib
import hmac
import uuid
from enum import StrEnum

import structlog
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from vaani.models import WebhookDelivery
from vaani.store import wake

log = structlog.get_logger()


class WebhookBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    job_id: str
    job_state: str
    updated_at: str = ""


class Outcome(StrEnum):
    WOKE_JOB = "woke_job"
    DUPLICATE = "duplicate"
    IGNORED = "ignored"


def token_is_valid(received: str | None, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest((received or "").encode(), expected.encode())


def record(session: Session, body: WebhookBody) -> tuple[Outcome, uuid.UUID | None]:
    fingerprint = hashlib.sha256(
        "|".join((body.job_id, body.job_state, body.updated_at)).encode()
    ).hexdigest()
    times = session.scalar(
        insert(WebhookDelivery)
        .values(fingerprint=fingerprint, sarvam_job_id=body.job_id, job_state=body.job_state)
        .on_conflict_do_update(
            index_elements=[WebhookDelivery.fingerprint],
            set_={
                "times_received": WebhookDelivery.times_received + 1,
                "last_received_at": func.now(),
            },
        )
        .returning(WebhookDelivery.times_received)
    )
    duplicate = (times or 1) > 1
    job_id = wake(
        session,
        body.job_id,
        f"Webhook says {body.job_state}" + (" (repeat)" if duplicate else ""),
        job_state=body.job_state,
        duplicate=duplicate,
    )
    if duplicate:
        return Outcome.DUPLICATE, job_id
    return (Outcome.WOKE_JOB if job_id else Outcome.IGNORED), job_id
