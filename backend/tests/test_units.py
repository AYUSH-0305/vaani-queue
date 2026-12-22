"""Rules that need no services."""

from datetime import UTC, datetime
from email.utils import format_datetime

import httpx
import pytest
from pydantic import ValidationError

from helpers import make_wav
from vaani.audio import UnsupportedAudioError, probe
from vaani.backoff import retry_delay
from vaani.config import Settings
from vaani.sarvam import Failure, JobStatus, _error_from, parse_retry_after
from vaani.states import ACTIVE, TERMINAL, InvalidTransitionError, JobState, check_transition
from vaani.webhooks import token_is_valid


def test_every_active_state_can_be_dead_lettered():
    for state in ACTIVE:
        check_transition(state, JobState.DEAD_LETTER)


@pytest.mark.parametrize("state", [JobState.COMPLETED, JobState.REJECTED])
def test_finished_jobs_never_move(state):
    for target in JobState:
        with pytest.raises(InvalidTransitionError):
            check_transition(state, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (JobState.QUEUED, JobState.COMPLETED),
        (JobState.BATCH_CREATING, JobState.BATCH_PROCESSING),
        (JobState.BATCH_PROCESSING, JobState.BATCH_STARTING),
        (JobState.DEAD_LETTER, JobState.COMPLETED),
    ],
)
def test_steps_cannot_be_skipped_or_reversed(current, target):
    with pytest.raises(InvalidTransitionError):
        check_transition(current, target)


def test_every_state_is_active_or_terminal():
    assert set(JobState) == ACTIVE | TERMINAL


def test_backoff_grows_and_is_capped():
    for attempt, ceiling in [(1, 1), (2, 2), (3, 4), (10, 60)]:
        delays = [retry_delay(attempt, 1, 60, None) for _ in range(200)]
        assert ceiling / 2 <= min(delays)
        assert max(delays) <= ceiling
        assert len(set(delays)) > 100, "jitter should spread the delays"


def test_backoff_never_beats_retry_after():
    assert min(retry_delay(1, 1, 60, 90) for _ in range(200)) >= 90


def test_retry_after_formats():
    assert parse_retry_after("3") == 3
    assert parse_retry_after(None) is None
    assert parse_retry_after("soon") is None
    later = datetime(2026, 1, 1, 0, 0, 30, tzinfo=UTC)
    now = datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    assert parse_retry_after(format_datetime(later, usegmt=True), now=now) == 30


@pytest.mark.parametrize(
    ("status", "code", "failure"),
    [
        (400, "invalid_request_error", Failure.INVALID),
        (422, "unprocessable_entity_error", Failure.INVALID),
        (402, "insufficient_quota_error", Failure.PAUSE),
        (403, "invalid_api_key_error", Failure.PAUSE),
        (429, "rate_limit_exceeded_error", Failure.RETRY),
        (429, "seat_budget_exhausted_error", Failure.PAUSE),
        (500, "internal_server_error", Failure.RETRY),
        (502, "model_call_failed", Failure.RETRY),
        (503, "model_overloaded", Failure.RETRY),
    ],
)
def test_errors_are_sorted_as_documented(status, code, failure):
    body = {"error": {"code": code, "message": "x"}}
    error = _error_from(httpx.Response(status, json=body))
    assert (error.failure, error.code) == (failure, code)


def test_error_without_json_body():
    error = _error_from(httpx.Response(502, text="<html>bad gateway</html>"))
    assert (error.failure, error.code) == (Failure.RETRY, "http_502")


def test_partially_completed_with_no_output_counts_as_failed():
    status = JobStatus(job_id="x", job_state="PartiallyCompleted")
    assert status.finished
    assert status.output_file() is None


def test_probe(tmp_path):
    path = tmp_path / "clip"
    path.write_bytes(make_wav(3.5))
    info = probe(path, max_seconds=10)
    assert info.mime_type == "audio/wav"
    assert info.duration_seconds == pytest.approx(3.5, abs=0.01)
    with pytest.raises(UnsupportedAudioError, match="hours"):
        probe(path, max_seconds=3)


@pytest.mark.parametrize("content", [b"", b"hello", make_wav(0)])
def test_probe_refuses_what_is_not_audio(tmp_path, content):
    path = tmp_path / "clip"
    path.write_bytes(content)
    with pytest.raises(UnsupportedAudioError):
        probe(path, max_seconds=10)


@pytest.mark.parametrize("received", [None, "", "wrong"])
def test_bad_webhook_tokens(received):
    assert not token_is_valid(received, "secret")


def test_empty_expected_token_accepts_nothing():
    assert not token_is_valid("", "")


def test_default_settings_cannot_reach_sarvam(monkeypatch):
    monkeypatch.delenv("MAX_REAL_AUDIO_MINUTES")
    monkeypatch.setenv("SARVAM_API_KEY", "real-key")
    settings = Settings()
    assert not settings.real_mode
    assert "sarvam.ai" not in settings.base_url
    assert settings.api_key != "real-key"


def test_real_mode_needs_a_key():
    with pytest.raises(ValidationError, match="SARVAM_API_KEY"):
        Settings(max_real_audio_minutes=1, sarvam_api_key="")
