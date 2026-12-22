import hashlib
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import text

from helpers import make_wav


def _rows(container, table):
    with container.sessions() as session:
        return session.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608


def test_repeat_upload_returns_the_same_job(service, container):
    first = service.submit()
    second = service.submit()
    assert (first["deduplicated"], second["deduplicated"]) == (False, True)
    assert first["id"] == second["id"]
    assert _rows(container, "jobs") == 1


def test_other_language_is_another_job(service):
    assert service.submit(language="hi-IN")["id"] != service.submit(language="ta-IN")["id"]


def test_identical_requests_at_once_make_one_job(service, container, mock):
    with ThreadPoolExecutor(20) as pool:
        replies = list(pool.map(lambda _: service.submit(), range(20)))
    assert len({reply["id"] for reply in replies}) == 1
    assert sum(not reply["deduplicated"] for reply in replies) == 1
    assert _rows(container, "jobs") == 1
    service.finish(replies[0]["id"])
    assert list(mock.stats()["rest_processed"].values()) == [1]


def test_bad_uploads(service, container):
    def post(content, language="hi-IN"):
        return service.http.post(
            "/jobs", files={"file": ("x.wav", content)}, data={"language": language}
        )

    assert post(b"not audio").status_code == 422
    assert post(make_wav(1), language="xx-XX").status_code == 422
    assert _rows(container, "jobs") == 0
    assert list((container.settings.audio_dir / "incoming").iterdir()) == []


def test_audio_can_be_played_back_and_sought(service):
    job_id = service.submit()["id"]
    assert service.http.get(f"/jobs/{job_id}/audio").content == make_wav(2)
    part = service.http.get(f"/jobs/{job_id}/audio", headers={"Range": "bytes=0-3"})
    assert (part.status_code, part.content) == (206, b"RIFF")


def test_list_filters(service):
    done = service.finish(service.submit(seed=1)["id"])["id"]
    waiting = service.submit(seed=2, seconds=40, language="ta-IN")["id"]

    def ids(**params):
        return [job["id"] for job in service.http.get("/jobs", params=params).json()["items"]]

    assert ids() == [waiting, done]
    assert ids(state="completed") == [done]
    assert ids(route="batch") == [waiting]
    assert ids(language="ta-IN") == [waiting]
    assert ids(q="clip-1") == [done]
    assert ids(q="%") == []


def test_unknown_job(service):
    assert service.http.get("/jobs/00000000-0000-0000-0000-000000000000").status_code == 404


def test_health_and_metrics(service):
    assert service.http.get("/healthz").status_code == 200
    assert service.http.get("/readyz").json() == {"postgres": "ok", "redis": "ok"}
    service.finish(service.submit()["id"])
    metrics = service.http.get("/metrics").text
    assert 'vaani_jobs{state="completed"} 1.0' in metrics
    assert "vaani_queue_paused 0.0" in metrics


def test_uploading_again_repairs_a_damaged_copy(service, container):
    service.submit()
    path = container.audio.path_for(hashlib.sha256(make_wav(2)).hexdigest())
    path.write_bytes(b"damaged")
    service.submit()
    assert path.read_bytes() == make_wav(2)


_UPLOAD_WITHOUT_REDIS = """
import sys
from fastapi.testclient import TestClient
from vaani.api import app
client = TestClient(app)
reply = client.post("/jobs", files={"file": ("a.wav", open(sys.argv[1], "rb"))})
print(reply.status_code, client.get("/readyz").status_code, reply.json()["id"])
"""


def test_upload_is_accepted_while_redis_is_down(service, tmp_path):
    clip = tmp_path / "a.wav"
    clip.write_bytes(make_wav(2))
    reply = subprocess.run(
        [sys.executable, "-c", _UPLOAD_WITHOUT_REDIS, str(clip)],
        env={**os.environ, "REDIS_URL": "redis://127.0.0.1:1/0"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert reply.returncode == 0, reply.stderr
    created, ready, job_id = reply.stdout.split()
    assert (created, ready) == ("201", "503")
    # No message was ever sent. The sweep finds the job in PostgreSQL.
    service.finish(job_id)
