"""Builds the objects a process needs. The only place that wires them together."""

from dataclasses import dataclass

import redis

from vaani.config import Settings
from vaani.crash import CrashSwitch
from vaani.db import SessionFactory, make_engine, make_session_factory
from vaani.limiter import Bucket, RateLimiter
from vaani.runner import JobRunner
from vaani.storage import AudioStore


@dataclass(frozen=True)
class Container:
    settings: Settings
    sessions: SessionFactory
    redis: "redis.Redis"
    limiter: RateLimiter
    audio: AudioStore
    crash: CrashSwitch
    runner: JobRunner


def build(settings: Settings) -> Container:
    sessions = make_session_factory(make_engine(settings.database_url))
    client = redis.Redis.from_url(settings.redis_url, socket_timeout=5, socket_connect_timeout=5)
    limiter = RateLimiter(
        client,
        {
            Bucket.REST: settings.rest_requests_per_minute,
            Bucket.BATCH: settings.batch_requests_per_minute,
        },
    )
    audio = AudioStore(settings.audio_dir)
    crash = CrashSwitch(client, enabled=not settings.real_mode)
    runner = JobRunner(settings, sessions, limiter, audio, crash)
    return Container(settings, sessions, client, limiter, audio, crash, runner)
