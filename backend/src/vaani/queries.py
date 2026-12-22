"""Read-only queries behind the console."""

import uuid

from sqlalchemy import ColumnElement, Float, Integer, and_, cast, extract, func, or_, select, text
from sqlalchemy.orm import Session

from vaani.models import Alert, Job, JobEvent
from vaani.schemas import LatencyOut
from vaani.states import ACTIVE, JobState


def counts_by_state(session: Session) -> dict[str, int]:
    counts = {str(state): 0 for state in JobState}
    for state, count in session.execute(select(Job.state, func.count()).group_by(Job.state)):
        counts[state] = count
    return counts


def list_jobs(
    session: Session,
    states: list[str],
    route: str | None,
    language: str | None,
    search: str | None,
    limit: int,
    offset: int,
) -> tuple[list[Job], int]:
    conditions: list[ColumnElement[bool]] = []
    if states:
        conditions.append(Job.state.in_(states))
    if route:
        conditions.append(Job.route == route)
    if language:
        conditions.append(or_(Job.language == language, Job.detected_language == language))
    if search:
        conditions.append(Job.filename.icontains(search, autoescape=True))
    total = session.scalar(select(func.count()).select_from(Job).where(*conditions)) or 0
    rows = session.scalars(
        select(Job)
        .where(*conditions)
        .order_by(Job.created_at.desc(), Job.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total


def events_for(session: Session, job_id: uuid.UUID) -> list[JobEvent]:
    return list(
        session.scalars(select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id))
    )


def pauses_during(session: Session, job: Job) -> list[Alert]:
    """Pauses that overlapped this job's life, so its timeline can show why nothing happened."""
    conditions = [or_(Alert.resolved_at.is_(None), Alert.resolved_at >= job.created_at)]
    if job.finished_at is not None:
        conditions.append(Alert.raised_at <= job.finished_at)
    return list(session.scalars(select(Alert).where(and_(*conditions)).order_by(Alert.id)))


def recent_alerts(session: Session) -> list[Alert]:
    return list(session.scalars(select(Alert).order_by(Alert.id.desc()).limit(10)))


def backlog(session: Session) -> tuple[int, float | None]:
    row = session.execute(
        select(func.count(), cast(extract("epoch", func.now() - func.min(Job.next_run_at)), Float))
        .select_from(Job)
        .where(Job.state.in_(ACTIVE), Job.next_run_at <= func.now(), Job.lease_token.is_(None))
    ).one()
    return row[0], row[1]


def latency_last_hour(session: Session) -> list[LatencyOut]:
    endpoint = JobEvent.data["endpoint"].astext
    latency = cast(JobEvent.data["latency_ms"].astext, Float)
    status = cast(JobEvent.data["status"].astext, Integer)
    rows = session.execute(
        select(
            endpoint,
            func.count(),
            func.count().filter(or_(status.is_(None), status >= 400)),
            func.percentile_cont(0.5).within_group(latency),
            func.percentile_cont(0.95).within_group(latency),
        )
        .where(JobEvent.kind == "call", JobEvent.at > func.now() - text("interval '1 hour'"))
        .group_by(endpoint)
        .order_by(endpoint)
    )
    return [
        LatencyOut(endpoint=name, calls=calls, errors=errors, p50_ms=p50, p95_ms=p95)
        for name, calls, errors, p50, p95 in rows
    ]
