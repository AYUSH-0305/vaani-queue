"""Real PostgreSQL, Redis, API server and mock Sarvam. Each xdist worker has its own of each."""

import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[1]
_number = int(re.sub(r"\D", "", os.environ.get("PYTEST_XDIST_WORKER", "")) or 0)
_database = f"vaani_test_{_number}"
_server = os.environ.get("TEST_DATABASE_SERVER", "postgresql+psycopg://vaani:vaani@127.0.0.1:15432")
_redis = os.environ.get("TEST_REDIS_SERVER", "redis://127.0.0.1:16379")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


API_PORT, MOCK_PORT = _free_port(), _free_port()

# Settings are read when vaani modules are imported, so this has to come first. Times are short so
# that recovery can be watched in seconds; the logic is the same.
os.environ.update(
    DATABASE_URL=f"{_server}/{_database}",
    REDIS_URL=f"{_redis}/{_number + 1}",
    AUDIO_DIR=tempfile.mkdtemp(prefix="vaani-audio-"),
    MOCK_BASE_URL=f"http://127.0.0.1:{MOCK_PORT}",
    WEBHOOK_URL=f"http://127.0.0.1:{API_PORT}/webhooks/sarvam",
    WEBHOOK_TOKEN="test-token",
    MAX_REAL_AUDIO_MINUTES="0",
    SARVAM_API_KEY="",
    REST_REQUESTS_PER_MINUTE="100000",
    BATCH_REQUESTS_PER_MINUTE="100000",
    BACKOFF_BASE_SECONDS="0.05",
    BACKOFF_MAX_SECONDS="0.4",
    HTTP_TIMEOUT_SECONDS="2",
    LEASE_SECONDS="1.5",
    POLL_FIRST_SECONDS="0.3",
    POLL_MAX_SECONDS="0.6",
    REDISPATCH_SECONDS="2",
    LOG_LEVEL="ERROR",
)

import httpx  # noqa: E402
import pytest  # noqa: E402
import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from helpers import make_wav  # noqa: E402
from mock_sarvam.app import app as mock_app  # noqa: E402
from vaani.api import app as api_app  # noqa: E402
from vaani.api import get_container  # noqa: E402
from vaani.container import Container  # noqa: E402
from vaani.store import take_due  # noqa: E402


def _serve(app: Any, port: int) -> uvicorn.Server:
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.01)
    return server


@pytest.fixture(scope="session")
def _services() -> Iterator[None]:
    admin = create_engine(f"{_server}/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {_database} WITH (FORCE)"))
        connection.execute(text(f"CREATE DATABASE {_database}"))
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    servers = [_serve(mock_app, MOCK_PORT), _serve(api_app, API_PORT)]
    yield
    for server in servers:
        server.should_exit = True


@pytest.fixture
def container(_services: None) -> Container:
    built = get_container()
    built.redis.flushdb()
    with built.sessions.begin() as session:
        session.execute(
            text("TRUNCATE jobs, job_events, webhook_deliveries, alerts, spend_entries CASCADE")
        )
        session.execute(text("UPDATE queue_control SET paused = false, reason = NULL"))
    return built


@pytest.fixture
def mock(container: Container) -> Iterator["MockControl"]:
    with httpx.Client(base_url=container.settings.mock_base_url, timeout=10) as client:
        control = MockControl(client)
        client.post("/__mock/reset").raise_for_status()
        control.set()
        yield control


FINAL = {"completed", "rejected", "dead_letter"}


class MockControl:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def set(self, **faults: Any) -> None:
        fast = {"rest_seconds": 0.02, "processing_seconds": 0.1, "retry_after_seconds": None}
        self._client.put("/__mock/faults", json=fast | faults).raise_for_status()

    def stats(self) -> dict[str, Any]:
        reply: dict[str, Any] = self._client.get("/__mock/stats").json()
        return reply


class Service:
    """Talks to the API over HTTP, as a client would."""

    def __init__(self, container: Container) -> None:
        self.container = container
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{API_PORT}", timeout=30)

    def submit(self, seconds: float = 2, seed: int = 0, language: str = "hi-IN") -> dict[str, Any]:
        reply = self.http.post(
            "/jobs",
            files={"file": (f"clip-{seed}.wav", make_wav(seconds, seed), "audio/wav")},
            data={"language": language},
        )
        assert reply.status_code in {200, 201}, reply.text
        body: dict[str, Any] = reply.json()
        return body

    def job(self, job_id: str) -> dict[str, Any]:
        body: dict[str, Any] = self.http.get(f"/jobs/{job_id}").json()
        return body

    def states(self, job_id: str) -> list[str]:
        return [e["state"] for e in self.job(job_id)["events"] if e["kind"] == "transition"]

    def events(self, job_id: str, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.job(job_id)["events"] if e["kind"] == kind]

    def pump(self, until: Callable[[], bool], timeout: float = 20) -> None:
        """Do a worker's job inside the test process: sweep and run until the condition holds."""
        deadline = time.monotonic() + timeout
        with ThreadPoolExecutor(8) as pool:
            while not until():
                assert time.monotonic() < deadline, "condition not reached in time"
                with self.container.sessions.begin() as session:
                    due = take_due(session, redispatch_seconds=2)
                for future in [pool.submit(self.container.runner.run, job_id) for job_id in due]:
                    future.result()
                time.sleep(0.02)

    def finish(self, job_id: str, state: str = "completed", timeout: float = 20) -> dict[str, Any]:
        self.pump(lambda: self.job(job_id)["state"] in FINAL, timeout)
        job = self.job(job_id)
        assert job["state"] == state, job["error_message"]
        return job


@pytest.fixture
def service(container: Container, mock: "MockControl") -> Iterator[Service]:  # noqa: ARG001
    made = Service(container)
    yield made
    made.http.close()


@pytest.fixture
def start_worker() -> Iterator[Callable[[], "subprocess.Popen[bytes]"]]:
    """Real Celery worker processes, so killing one is a real death."""
    running: list[subprocess.Popen[bytes]] = []

    def start() -> "subprocess.Popen[bytes]":
        process = subprocess.Popen(
            [
                *(sys.executable, "-m", "celery", "-A", "vaani.worker", "worker"),
                *("--pool=threads", "--concurrency=8", "--loglevel=ERROR"),
                *("--without-gossip", "--without-mingle", "-n", f"w{time.monotonic_ns()}@test"),
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
        )
        running.append(process)
        return process

    yield start
    for process in running:
        process.kill()
        process.wait()
