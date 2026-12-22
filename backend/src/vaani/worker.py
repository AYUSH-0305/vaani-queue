"""Celery app. Messages only say "look at this job"; PostgreSQL decides whether there is work.

Tasks are acknowledged early on purpose. A lost message is picked up by the sweep, so Celery's own
redelivery would add nothing.
"""

import uuid
from functools import lru_cache
from typing import Any

import structlog
from celery import Celery
from celery.signals import setup_logging, worker_ready
from prometheus_client import start_http_server

from vaani.config import get_settings
from vaani.container import Container, build
from vaani.logs import configure_logging
from vaani.store import take_due

settings = get_settings()
log = structlog.get_logger()

app = Celery("vaani", broker=settings.redis_url)
app.conf.update(
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_timeout": 5, "socket_connect_timeout": 5},
    task_publish_retry=False,
    beat_schedule={
        "sweep": {
            "task": "vaani.sweep",
            "schedule": settings.sweep_seconds,
            # Sweeps that piled up while no worker was running are worthless.
            "options": {"expires": max(settings.sweep_seconds * 2, 2)},
        }
    },
)


@lru_cache
def container() -> Container:
    return build(settings)


@setup_logging.connect
def _setup_logging(**_: Any) -> None:
    configure_logging(settings.log_level)


@worker_ready.connect
def _serve_metrics(**_: Any) -> None:
    if settings.worker_metrics_port:
        start_http_server(settings.worker_metrics_port)


@app.task(name="vaani.advance")
def advance(job_id: str) -> None:
    container().runner.run(uuid.UUID(job_id))


@app.task(name="vaani.sweep")
def sweep() -> None:
    """Find every job that is due: new, waiting for a retry or poll, or left by a dead worker."""
    with container().sessions.begin() as session:
        due = take_due(session, settings.redispatch_seconds)
    for job_id in due:
        advance.delay(str(job_id))


def dispatch(job_id: uuid.UUID) -> None:
    """Start at once instead of at the next sweep. Failing here costs a second, not the job."""
    try:
        advance.delay(str(job_id))
    except advance.OperationalError:
        log.warning("dispatch_failed", job_id=str(job_id))
